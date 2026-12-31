"""Offline contract tests for the post-delivery, evidence-bound Irritator."""

from __future__ import annotations

import asyncio
import hashlib
import json
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from digest.adapters.models.execution import ModelExecution
from digest.application.review_request import build_evidence_bundle
from digest.config import Config, ProviderConfig
from digest.domain.editorial.reviews import EvidenceBundle
from digest.domain.investigation.delivered import DeliveredCard, DeliveredInvestigationInput
from digest.irritator.documents import DocumentSnapshot
from digest.irritator.evidence_stage import (
    MAX_OUTPUT_TOKENS,
    MAX_RANKING_CANDIDATES,
    MAX_RANKING_JSON_CHARS,
    MAX_SOURCE_RESULTS,
    DeliveredNarrative,
    NarrativeQuoteMismatch,
    _admit_ranking,
    _bounded_signals,
    _parse_narrative,
    _parse_rankings,
    _ranking_signal_payload,
    run_evidence_irritator,
)
from digest.irritator.ranker import RANK_RELATION_CONTRACT
from digest.llm import LLMRole
from digest.review_checkpoint import FullSourceEvidence
from scripts.review_fixture import fixture_articles, fixture_config
from tests.factories import make_article, make_signal
from tests.test_review_checkpoint import _full_source_evidence


@pytest.mark.asyncio
@pytest.mark.parametrize("scheduled_day", ["2026-10-07", "2026-10-08", "2026-10-09"])
async def test_frozen_publication_day_reaches_every_request_without_rewriting_dates(scheduled_day: str) -> None:
    from datetime import datetime, timezone

    from digest.domain.catalog.occurrences import occurrence_sha256

    config = fixture_config()
    config.irritator.sources = ["arxiv"]
    quote = f"The operator says the migration will begin on {scheduled_day}."
    published = datetime(2026, 10, 5, 12, tzinfo=timezone.utc)
    articles = fixture_articles()
    for group in articles.values():
        for article in group:
            article.description, article.pub_date = quote, published
    bundle = build_evidence_bundle(articles, config.review)
    origin = delivered_input(bundle)
    card = origin.cards[0]
    occurrence = replace(card.occurrence, description=quote, published=bundle.items[0].published)
    card = replace(
        card,
        canonical=replace(card.canonical, summary=quote),
        occurrence=occurrence,
        occurrence_sha256=occurrence_sha256(occurrence),
    )
    origin = replace(origin, cards=(card,))
    response = _narrative(bundle)
    response["narratives"][0].update(
        implicit_assumptions=[],
        quotes={card.card_id: quote},
        target_card_id=card.card_id,
        delivered_quote={"field": "summary", "text": quote},
    )
    original = asdict(bundle), asdict(origin)
    requests = []
    hashes = []
    for day in ("2026-10-08", "2026-10-10"):
        model = AsyncMock(
            side_effect=[
                (json.dumps(response), {}), (json.dumps(_research_plan()), {}),
                (json.dumps(_research_ranking(quote)), {}),
            ]
        )
        search = AsyncMock(
            return_value=[make_signal(
            url="https://external.example/caveat", title="Deployment limitations", source_name="arxiv",
        )]
        )
        with (
            patch("digest.irritator.evidence_stage.complete", model),
            patch(
                "digest.irritator.evidence_stage.acquire_document", AsyncMock(return_value=_original_document(origin)),
            ),
            patch("digest.irritator.evidence_stage.search_arxiv", search),
        ):
            async with _offline_client() as client:
                result = await run_evidence_irritator(
                    bundle, config, client, execution=ModelExecution(), delivered=replace(origin, publication_day=day)
                )
        assert result.status == "complete" and model.await_count == 3 and search.await_count == 1
        messages = [call.args[1] for call in model.await_args_list]
        requests.append(messages)
        hashes.append([item.prompt_sha256 for item in result.diagnostics if item.prompt_sha256])
        for message, digest in zip(messages, hashes[-1], strict=True):
            instruction = message[0]["content"]
            payload = json.loads(message[1]["content"])
            assert payload["publication_day"] == day
            assert "originating edition's UTC publication reference, not the execution date" in instruction
            assert "source publication time, scheduled event dates" in instruction
            assert "before publication_day is not still upcoming" in instruction
            assert "do not infer completion" in instruction
            assert (
                "date alone supplies no execution instant and establishes neither upcoming nor completed" in instruction
            )
            assert "source-attributed announced/scheduled-date wording" in instruction
            assert "future-relative wording explicitly to publication_day" in instruction
            assert "future-tense quotations byte-for-byte" in instruction
            assert payload["evidence"]["items"] == [asdict(bundle.items[0])]
            assert payload["evidence"]["items"][0]["published"] == published.isoformat()
            assert hashlib.sha256(json.dumps(message, sort_keys=True).encode()).hexdigest() == digest
        assert result.narratives[0].quotes == {card.card_id: quote}
        assert asdict(result.narratives[0])["delivered_quote"] == {"field": "summary", "text": quote}
    for first, second, first_hash, second_hash in zip(*requests, *hashes, strict=True):
        assert first_hash != second_hash
        assert first[0] == second[0]
        first_payload, second_payload = (json.loads(message[1]["content"]) for message in (first, second))
        assert first_payload.pop("publication_day") == "2026-10-08"
        assert second_payload.pop("publication_day") == "2026-10-10"
        assert first_payload == second_payload
    assert (asdict(bundle), asdict(origin)) == original


@pytest.mark.asyncio
@pytest.mark.parametrize("full_source", [False, True], ids=["rss", "full-source"])
async def test_unbound_requests_retain_pre_publication_context_prompt_bytes(tmp_path: Path, full_source: bool) -> None:
    # These hashes bind complete serialized messages captured before the context repair.
    expected = (
        [
            "89e5bde87e1661aea53d1389a7bf8aeb2c4711a87975a8525201ab0ae3f1818c",
            "c1452784f65754cf2c4405ec89bdd37a65851b3edbad097703b0b622395ff5c3",
            "7ab14ab5d0e4bdca1dd28c0370ee8a0254523acf1832b7c9ae545246dbdf700c",
        ]
        if full_source
        else [
            "11459123e81ba3bdc77b7f01fdfb4644e3b6a54825ba572e34b82dd128ceaa50",
            "081512b09bd6237f64d2cbb3016b517e997e4e30b7e97a7e89d603fca54742dc",
            "ff004ad44f764b3046b0de87f637daec0dbfcd8fe6accf6f83c2b9f5256c953c",
        ]
    )
    config = fixture_config()
    config.irritator.sources = ["hackernews"]
    bundle = _bundle(config)
    source = _full_source_evidence(tmp_path, bundle) if full_source else None
    response = _narrative(source or bundle)
    if source is not None:
        response["narratives"][0]["quotes"] = {source.items[0].evidence_id: source.items[0].excerpt}
    model = AsyncMock(
        side_effect=[(json.dumps(response), {}), (json.dumps(_queries()), {}), (json.dumps(_ranking()), {})]
    )
    with (
        patch("digest.irritator.evidence_stage.complete", model),
        patch("digest.source_admission.count_gpt_input", return_value=1000),
        patch(
            "digest.irritator.evidence_stage.search_hackernews",
            AsyncMock(
                return_value=[make_signal(url="https://external.example/caveat", title="Deployment limitations")]
            ),
        ),
    ):
        async with _offline_client() as client:
            result = await run_evidence_irritator(
                bundle, config, client, execution=ModelExecution(), source_evidence=source
            )
    assert result.status == "complete" and model.await_count == 3
    assert [item.prompt_sha256 for item in result.diagnostics if item.prompt_sha256] == expected
    for call, digest in zip(model.await_args_list, expected, strict=True):
        serialized = json.dumps(call.args[1], sort_keys=True)
        assert "publication_day" not in serialized
        assert hashlib.sha256(serialized.encode()).hexdigest() == digest


@pytest.mark.asyncio
async def test_delivered_full_source_admits_exact_date_bound_messages(tmp_path: Path) -> None:
    from digest.review_checkpoint import _identity_hash
    from digest.source_admission import admit_request, request_sha256, route_profile

    config = fixture_config()
    config.irritator.sources = ["arxiv"]
    bundle = _bundle(config)
    origin = delivered_input(bundle)
    card = origin.cards[0]
    source = _full_source_evidence(tmp_path, bundle)
    items = tuple(
        replace(
            item,
            article_id=card.card_id,
            title=card.canonical.title,
            url=card.canonical.link,
            source=card.canonical.source,
            category=card.canonical.category,
        )
        for item in source.items
    )
    source = replace(
        source, items=tuple(replace(item, evidence_id=_identity_hash(item, "evidence_id")) for item in items)
    )
    source = replace(source, bundle_id=_identity_hash(source, "bundle_id"))
    response = _narrative(source)
    response["narratives"][0].update(
        implicit_assumptions=[],
        quotes={source.items[0].evidence_id: source.items[0].excerpt},
        target_card_id=card.card_id,
        delivered_quote={"field": "summary", "text": card.canonical.summary},
    )
    model = AsyncMock(
        side_effect=[
            (json.dumps(response), {}), (json.dumps(_research_plan()), {}),
            (json.dumps(_research_ranking(card.canonical.summary)), {}),
        ]
    )
    admission = AsyncMock(wraps=admit_request)
    search = AsyncMock(
        return_value=[make_signal(
            url="https://external.example/caveat", title="Deployment limitations", source_name="arxiv",
        )]
    )
    with (
        patch("digest.irritator.evidence_stage.complete", model),
        patch(
            "digest.irritator.evidence_stage.acquire_document", AsyncMock(return_value=_original_document(origin)),
        ),
        patch("digest.irritator.evidence_stage.admit_request", admission),
        patch("digest.source_admission.count_gpt_input", return_value=1000),
        patch("digest.irritator.evidence_stage.search_arxiv", search),
    ):
        async with _offline_client() as client:
            result = await run_evidence_irritator(
                bundle, config, client, execution=ModelExecution(), delivered=origin, source_evidence=source
            )
    assert result.status == "complete" and model.await_count == admission.await_count == 3 and search.await_count == 1
    diagnostics = [item for item in result.diagnostics if item.admission is not None]
    for admitted, generated, diagnostic in zip(
        admission.await_args_list, model.await_args_list, diagnostics, strict=True
    ):
        assert admitted.args[0] == generated.args[1]
        assert json.loads(generated.args[1][1]["content"])["publication_day"] == origin.publication_day
        for key in ("provider_override", "temperature", "max_output_tokens", "execution"):
            assert admitted.kwargs[key] == generated.kwargs[key]
        provider = generated.kwargs["provider_override"]
        route = route_profile(provider.name, provider.model, generated.kwargs["max_output_tokens"])
        assert route is not None and diagnostic.admission is not None and diagnostic.admission.admitted
        assert diagnostic.admission.request_sha256 == request_sha256(route, generated.args[1], 0.2)
        assert diagnostic.admission.output_reserve == generated.kwargs["max_output_tokens"] == MAX_OUTPUT_TOKENS
        assert (diagnostic.admission.provider, diagnostic.admission.model) == (provider.name, provider.model)
    assert len({call.kwargs["deadline"] for call in admission.await_args_list}) == 1


def delivered_input(
    bundle: EvidenceBundle, articles: dict[str, list[Any]] | None = None
) -> DeliveredInvestigationInput:
    from digest.domain.catalog.articles import article_hash
    from digest.domain.catalog.occurrences import SourceOccurrence, occurrence_sha256
    from digest.domain.editorial.summaries import ArticleSummary

    article = next(
        item
        for group in (articles or fixture_articles()).values()
        for item in group
        if article_hash(item.title, item.link) == bundle.items[0].evidence_id
    )
    source = SourceOccurrence(
        article.title,
        article.link,
        article.description,
        article.source,
        article.category,
        None,
        "https://example.com/feed",
    )
    canonical = ArticleSummary(
        article.title,
        article.link,
        article.source,
        article.category,
        "Delivered canonical assertion with its material qualification.",
    )
    presented = replace(canonical, summary="Delivered assertion with its material qualification.")
    card = DeliveredCard(bundle.items[0].evidence_id, canonical, presented, source, occurrence_sha256(source), (0,))
    return DeliveredInvestigationInput(
        "a" * 32, *("b" * 64 for _ in range(4)), "2026-10-08", *("c" * 64 for _ in range(4)), bundle.bundle_id, (card,)
    )


@pytest.mark.asyncio
async def test_delivered_target_preserves_labelled_hypotheses_and_whole_canonical_field() -> None:
    config = fixture_config()
    config.irritator.sources = ["arxiv"]
    bundle = _bundle(config)
    origin = delivered_input(bundle)
    response = _narrative(bundle)
    response["narratives"][0].update(
        claim="A stronger model paraphrase must not become the target.",
        implicit_assumptions=["Unverified question: do the reported trial conditions transfer to deployment?"],
        target_card_id=origin.cards[0].card_id,
        delivered_quote={"field": "summary", "text": "Delivered canonical assertion"},
    )
    model = AsyncMock(
        side_effect=[
            (json.dumps(response), {}), (json.dumps(_research_plan()), {}),
            (json.dumps(_research_ranking(origin.cards[0].canonical.summary)), {}),
        ]
    )
    signal = make_signal(url="https://external.example/caveat", title="Deployment limitations", source_name="arxiv")
    with (
        patch("digest.irritator.evidence_stage.complete", model),
        patch(
            "digest.irritator.evidence_stage.acquire_document", AsyncMock(return_value=_original_document(origin)),
        ),
        patch("digest.irritator.evidence_stage.search_arxiv", AsyncMock(return_value=[signal])),
    ):
        async with _offline_client() as client:
            result = await run_evidence_irritator(bundle, config, client, execution=ModelExecution(), delivered=origin)
    assert result.status == "complete" and model.await_count == 3
    payloads = [json.loads(call.args[1][1]["content"]) for call in model.await_args_list]
    assert payloads[0]["evidence"]["bundle_id"] == bundle.bundle_id
    assert payloads[0]["evidence"]["items"] == [asdict(bundle.items[0])]
    assert payloads[0]["delivered_cards"][0]["summary"] == origin.cards[0].canonical.summary
    assert all(origin.cards[0].presentation.summary not in json.dumps(payload) for payload in payloads)
    assert all("receipts_sha256" not in json.dumps(payload) for payload in payloads)
    assert "exploratory_hypotheses" not in payloads[0]
    expected_hypotheses = {
        "implicit_assumptions": response["narratives"][0]["implicit_assumptions"],
        "why_worth_challenging": response["narratives"][0]["why_worth_challenging"],
        "status": "unverified interpretation, not source facts or reader beliefs",
    }
    for payload in payloads[1:]:
        assert payload["narrative"]["target_card_id"] == origin.cards[0].card_id
        assert payload["narrative"]["delivered_quote"] == {
            "field": "summary", "text": origin.cards[0].canonical.summary,
        }
        assert payload["narrative"]["claim"] == origin.cards[0].canonical.summary
        assert payload["exploratory_hypotheses"] == expected_hypotheses
        assert "implicit_assumptions" not in payload["narrative"]
        assert "why_worth_challenging" not in payload["narrative"]
    assert result.narratives[0].claim == origin.cards[0].canonical.summary
    assert result.ranked_signals[0].narrative_claim == origin.cards[0].canonical.summary
    assert asdict(result.narratives[0])["delivered_quote"]["text"] == origin.cards[0].canonical.summary
    translated = replace(
        origin,
        presentation_sha256="d" * 64,
        cards=(
            replace(
                origin.cards[0],
                presentation=replace(origin.cards[0].presentation, summary="Sharing changed to use."),
            ),
        ),
    )
    model.reset_mock()
    # A translated category label is model metadata, not the delivered source's identity.
    response["narratives"][0]["category"] = "Искусственный интеллект"
    model.side_effect = [
        (json.dumps(response), {}), (json.dumps(_research_plan()), {}),
        (json.dumps(_research_ranking(origin.cards[0].canonical.summary)), {}),
    ]
    with (
        patch("digest.irritator.evidence_stage.complete", model),
        patch(
            "digest.irritator.evidence_stage.acquire_document", AsyncMock(return_value=_original_document(origin)),
        ),
        patch("digest.irritator.evidence_stage.search_arxiv", AsyncMock(return_value=[signal])),
    ):
        async with _offline_client() as client:
            translated_result = await run_evidence_irritator(
                bundle,
                config,
                client,
                execution=ModelExecution(),
                delivered=translated,
            )
    assert translated_result.status == "complete" and model.await_count == 3
    assert translated_result.narratives == result.narratives
    assert [json.loads(call.args[1][1]["content"]) for call in model.await_args_list] == payloads
    response["narratives"][0]["delivered_quote"]["text"] = translated.cards[0].presentation.summary
    with pytest.raises(ValueError, match="canonical field"):
        _parse_narrative(json.dumps(response), bundle, delivered=translated)


@pytest.mark.asyncio
@pytest.mark.parametrize("blocked_stage,expected_starts", [("original", 1), ("search", 2), ("external", 3)])
async def test_delivered_timeout_retains_actual_request_starts_during_cancellation(
    blocked_stage: str, expected_starts: int,
) -> None:
    from digest.irritator.documents import SourceRequestBudget

    config = fixture_config()
    config.irritator.sources = ["hackernews"]
    bundle = _bundle(config)
    origin = delivered_input(bundle)
    response = _narrative(bundle)
    response["narratives"][0].update(
        implicit_assumptions=[], target_card_id=origin.cards[0].card_id,
        delivered_quote={"field": "summary", "text": origin.cards[0].canonical.summary},
    )
    plan = _research_plan("hackernews")
    plan["read_query_index"] = 0
    model = AsyncMock(side_effect=[(json.dumps(response), {}), (json.dumps(plan), {})])
    signal = make_signal(url="https://external.example/caveat", title="Deployment limitations")
    starts: list[str] = []
    cancelled: list[str] = []

    async def block(stage: str) -> None:
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cancelled.append(stage)
            raise

    async def acquire(url: str, *, budget: SourceRequestBudget) -> DocumentSnapshot:
        budget.consume()
        stage = "original" if url == origin.cards[0].canonical.link else "external"
        starts.append(stage)
        if blocked_stage == stage:
            await block(stage)
        return _original_document(origin)

    async def search(*args: Any, **kwargs: Any) -> list[Any]:
        kwargs["before_request"]()
        starts.append("search")
        if blocked_stage == "search":
            await block("search")
        return [signal]

    with (
        patch("digest.irritator.evidence_stage.complete", model),
        patch("digest.irritator.evidence_stage.acquire_document", side_effect=acquire),
        patch("digest.irritator.evidence_stage.search_hackernews", side_effect=search),
    ):
        async with _offline_client() as client:
            result = await run_evidence_irritator(
                bundle, config, client, execution=ModelExecution(), delivered=origin, timeout_seconds=0.05,
            )
    assert cancelled == [blocked_stage]
    assert result.status == "incomplete" and not result.ranked_signals
    assert result.source_request_starts == len(starts) == expected_starts
    assert model.await_count == (1 if blocked_stage == "original" else 2)
    assert any(diagnostic.error == "TimeoutError" for diagnostic in result.diagnostics)


@pytest.mark.asyncio
async def test_query_document_selection_skips_original_source_fragment_without_spending_a_read() -> None:
    from digest.irritator.documents import SourceRequestBudget
    from digest.irritator.evidence_stage import EvidenceIrritatorResult, _acquire_research_evidence
    from digest.irritator.research import QueryRoute, ResearchPlan, signal_identity

    bundle = _bundle(fixture_config())
    origin = delivered_input(bundle)
    original_url = origin.cards[0].canonical.link
    repeated = make_signal(url=original_url + "#apparently-external", source_name="devto")
    external = make_signal(url="https://external.example/independent", source_name="devto")
    result = EvidenceIrritatorResult(2, bundle.bundle_id, research_plan=ResearchPlan(
        "Which conditions affect deployment?", "Independent operational findings.",
        (QueryRoute(0, ("devto",)),), (), 0,
    ))
    lineage = {signal_identity(repeated): {0}, signal_identity(external): {0}}
    snapshot = replace(_original_document(origin), requested_url=external.url, final_url=external.url)
    budget = SourceRequestBudget()

    async def acquire(url: str, *, budget: SourceRequestBudget) -> DocumentSnapshot:
        budget.consume()
        return snapshot

    with patch("digest.irritator.evidence_stage.acquire_document", side_effect=acquire) as read:
        acquired = await _acquire_research_evidence(
            result, [repeated, external], (), lineage, budget, {original_url},
        )
    read.assert_awaited_once_with(external.url, budget=budget)
    assert budget.requests_started == result.source_request_starts == 1
    assert len(acquired) == 1 and acquired[0].url == external.url
    assert lineage[signal_identity(acquired[0])] == {0}
    assert result.documents[0].discovery_signal is external


@pytest.mark.parametrize("mutation,error", [
    ("other_card", "delivered"), ("other_source", "source quote"), ("mixed_sources", "source quote"),
    ("paraphrase", "canonical field"), ("stitched", "canonical field"), ("empty", "canonical field"),
    ("unknown_field", "Invalid delivered"), ("unknown_id", "narrative evidence IDs"),
    ("duplicate_id", "narrative evidence IDs"), ("missing_quote", "exactly one quote"),
    ("fabricated_quote", "original evidence"),
])
def test_delivered_quotes_reject_cross_card_source_and_nonliteral_targets(mutation: str, error: str) -> None:
    bundle = _bundle(fixture_config())
    origin = delivered_input(bundle)
    response = _narrative(bundle)
    narrative = response["narratives"][0]
    narrative.update(
        category="Incorrect copied category",
        target_card_id=origin.cards[0].card_id,
        implicit_assumptions=[],
        delivered_quote={"field": "summary", "text": origin.cards[0].canonical.summary},
    )
    if mutation == "other_card":
        narrative["target_card_id"] = bundle.items[1].evidence_id
    elif mutation == "other_source":
        narrative["evidence_ids"] = [bundle.items[1].evidence_id]
        narrative["quotes"] = {bundle.items[1].evidence_id: bundle.items[1].title}
    elif mutation == "mixed_sources":
        assert bundle.items[1].category != bundle.items[0].category
        narrative["evidence_ids"].append(bundle.items[1].evidence_id)
        narrative["quotes"][bundle.items[1].evidence_id] = bundle.items[1].title
    elif mutation == "paraphrase":
        narrative["delivered_quote"]["text"] = "A paraphrased assertion"
    elif mutation == "stitched":
        narrative["delivered_quote"]["text"] = origin.cards[0].presentation.title + " Delivered assertion"
    elif mutation == "empty":
        narrative["delivered_quote"]["text"] = " "
    elif mutation == "unknown_field":
        narrative["delivered_quote"]["field"] = "source"
    elif mutation == "unknown_id":
        narrative["evidence_ids"] = ["unknown-source"]
    elif mutation == "duplicate_id":
        narrative["evidence_ids"] *= 2
    elif mutation == "missing_quote":
        narrative["quotes"] = {}
    else:
        narrative["quotes"][bundle.items[0].evidence_id] = "A fabricated source statement."
    with pytest.raises(ValueError, match=error):
        _parse_narrative(json.dumps(response), bundle, delivered=origin)


def test_delivered_abstention_does_not_relax_unbound_assumption_contract() -> None:
    bundle = _bundle(fixture_config())
    origin = delivered_input(bundle)
    assert (
        _parse_narrative(
            '{"narratives": [], "limitations": ["No supported delivered assertion."]}', bundle, delivered=origin
        )[0]
        == []
    )
    response = _narrative(bundle)
    response["narratives"][0]["implicit_assumptions"] = []
    with pytest.raises(ValueError, match="assumptions count"):
        _parse_narrative(json.dumps(response), bundle)


@pytest.mark.parametrize("mutation", ["source", "category", "mixed_category", "other_article"])
def test_targeted_full_source_quote_requires_the_same_delivered_source_identity(tmp_path: Path, mutation: str) -> None:
    from digest.review_checkpoint import _identity_hash, validate_full_source_evidence

    bundle = _bundle(fixture_config())
    origin = delivered_input(bundle)
    card = origin.cards[0]
    source = _full_source_evidence(tmp_path, bundle)
    passages = tuple(
        replace(
            item,
            article_id=card.card_id,
            title=card.canonical.title,
            url=card.canonical.link,
            source=card.canonical.source,
            category=card.canonical.category,
            published="2026-10-01T00:00:00+00:00",
        )
        for item in source.items
    )
    passages = tuple(replace(item, evidence_id=_identity_hash(item, "evidence_id")) for item in passages)
    assert len(passages) == 2
    source = replace(source, items=passages)
    source = replace(source, bundle_id=_identity_hash(source, "bundle_id"))
    validate_full_source_evidence(source, bundle)
    response = _narrative(source)
    response["narratives"][0].update(
        implicit_assumptions=[],
        target_card_id=card.card_id,
        delivered_quote={"field": "summary", "text": card.canonical.summary},
        evidence_ids=[item.evidence_id for item in passages],
        quotes={item.evidence_id: item.excerpt for item in passages},
    )
    expected, _ = _parse_narrative(json.dumps(response), source, delivered=origin)
    assert expected[0].category == card.canonical.category
    response["narratives"][0]["category"] = "Incorrect copied category"
    assert _parse_narrative(json.dumps(response), source, delivered=origin)[0] == expected
    # Both citation orders choose the same validated occurrence category.
    response["narratives"][0]["evidence_ids"].reverse()
    assert _parse_narrative(json.dumps(response), source, delivered=origin)[0][0].category == expected[0].category
    if mutation == "source":
        invalid = (replace(passages[0], source="Different source"), passages[1])
    elif mutation == "category":
        invalid = tuple(replace(item, category="Other category") for item in passages)
    elif mutation == "mixed_category":
        invalid = (passages[0], replace(passages[1], category="Other category"))
    else:
        other = bundle.items[1]
        invalid = (passages[0], replace(
            passages[1], article_id=other.evidence_id, title=other.title, url=other.url,
            source=other.source, category=other.category,
        ))
    invalid = tuple(replace(item, evidence_id=_identity_hash(item, "evidence_id")) for item in invalid)
    source = replace(source, items=invalid)
    source = replace(source, bundle_id=_identity_hash(source, "bundle_id"))
    validate_full_source_evidence(source, bundle)
    response["narratives"][0].update(
        evidence_ids=[item.evidence_id for item in invalid],
        quotes={item.evidence_id: item.excerpt for item in invalid},
    )
    with pytest.raises(ValueError, match="delivered occurrence|source quote"):
        _parse_narrative(json.dumps(response), source, delivered=origin)


def test_delivered_category_retains_bounded_source_projection_and_model_schema(tmp_path: Path) -> None:
    from digest.domain.catalog.occurrences import occurrence_sha256
    from digest.domain.editorial.evidence import evidence_bundle_from_items
    from digest.domain.investigation.delivered import validate_delivered_input

    bundle = _bundle(fixture_config())
    origin = delivered_input(bundle)
    # The existing RSS contract retains the first 200 category characters, verbatim.
    category = " Canonical " + "x" * 188 + " continued in original occurrence"
    item = replace(bundle.items[0], category=category[:200])
    bundle = evidence_bundle_from_items((item,), omitted_articles=0)
    card = origin.cards[0]
    occurrence = replace(card.occurrence, category=category)
    card = replace(
        card, canonical=replace(card.canonical, category=category),
        presentation=replace(card.presentation, category=category), occurrence=occurrence,
        occurrence_sha256=occurrence_sha256(occurrence),
    )
    origin = replace(origin, bundle_id=bundle.bundle_id, cards=(card,))
    validate_delivered_input(origin, bundle)
    response = _narrative(bundle)
    response["narratives"][0].update(
        target_card_id=card.card_id, delivered_quote={"field": "summary", "text": card.canonical.summary},
        category="Incorrect copied category",
    )
    parsed, _ = _parse_narrative(json.dumps(response), bundle, delivered=origin)
    assert parsed[0].category == item.category and len(parsed[0].category) == 200
    assert parsed[0].category.startswith(" ") and parsed[0].category.endswith(" ")
    for invalid in (None, "", " ", "x" * 201):
        response["narratives"][0]["category"] = invalid
        with pytest.raises(ValueError, match="category:"):
            _parse_narrative(json.dumps(response), bundle, delivered=origin)
    del response["narratives"][0]["category"]
    with pytest.raises(ValueError, match="Invalid narrative fields"):
        _parse_narrative(json.dumps(response), bundle, delivered=origin)
    # Full-source categories are not pre-truncated: retain the same narrative bound.
    source = _full_source_evidence(tmp_path, bundle)
    passage = replace(
        source.items[0], article_id=card.card_id, title=card.canonical.title, url=card.canonical.link,
        source=card.canonical.source, category=category,
    )
    source = replace(source, items=(passage,))
    response["narratives"][0].update(
        category="Incorrect copied category", evidence_ids=[passage.evidence_id],
        quotes={passage.evidence_id: passage.excerpt},
    )
    with pytest.raises(ValueError, match="category:too_long"):
        _parse_narrative(json.dumps(response), source, delivered=origin)
    source = replace(source, items=(replace(passage, category=" "),))
    origin = replace(origin, cards=(replace(card, canonical=replace(card.canonical, category=" ")),))
    with pytest.raises(ValueError, match="category:empty"):
        _parse_narrative(json.dumps(response), source, delivered=origin)


def test_unbound_category_membership_and_values_remain_unchanged(tmp_path: Path) -> None:
    bundle = _bundle(fixture_config())
    for evidence in (bundle, _full_source_evidence(tmp_path, bundle)):
        response = _narrative(evidence)
        response["narratives"][0]["quotes"] = {evidence.items[0].evidence_id: evidence.items[0].excerpt}
        parsed, _ = _parse_narrative(json.dumps(response), evidence)
        assert asdict(parsed[0]) == {**response["narratives"][0], "typography_normalized": []}
        response["narratives"][0]["category"] = "Incorrect copied category"
        with pytest.raises(ValueError, match="Narrative category is not in cited evidence"):
            _parse_narrative(json.dumps(response), evidence)


def _bundle(config: Config) -> EvidenceBundle:
    return build_evidence_bundle(fixture_articles(), config.review)


def _narrative(bundle: EvidenceBundle | FullSourceEvidence) -> dict[str, Any]:
    item = bundle.items[0]
    return {
        "narratives": [
            {
                "claim": "The proposed rollout can improve reliability.",
                "category": item.category,
                "implicit_assumptions": ["Benchmarks transfer to deployments."],
                "why_worth_challenging": "Operational constraints may change the outcome.",
                "evidence_ids": [item.evidence_id],
                "quotes": {item.evidence_id: item.title},
            }
        ],
        "limitations": ["Only the supplied RSS excerpts were considered."],
    }


def _queries(count: int = 1, *, anchor: str = "Benchmark") -> dict[str, Any]:
    return {
        "queries": [
            {
                "query": anchor if index == 0 else f"rollout documented limitations {index}",
                "intent": "Find deployment caveats.",
            }
            for index in range(count)
        ],
        "limitations": [],
    }


def _ranking(url: str = "https://external.example/caveat") -> dict[str, Any]:
    quote_id = _ranking_signal_payload(make_signal(url=url, title="Deployment limitations"))["title"][0]["id"]
    return {
        "rankings": [
            {
                "url": url,
                "score": 8,
                "relation": "complicates",
                "reasoning": "Documented deployment limitations complicate the rollout claim.",
                "quote_id": quote_id,
            }
        ],
        "limitations": [],
    }



def _original_document(origin: DeliveredInvestigationInput) -> DocumentSnapshot:
    text = "Complete synthetic original article with its material qualification."
    return DocumentSnapshot(
        requested_url=origin.cards[0].canonical.link,
        final_url=origin.cards[0].canonical.link,
        fetched_at="2026-10-08T12:00:00+00:00",
        content_sha256=hashlib.sha256(text.encode()).hexdigest(),
        text=text,
        status="complete",
        text_sha256=hashlib.sha256(text.encode()).hexdigest(),
        extraction_status="complete",
    )


def _research_plan(source: str = "arxiv") -> dict[str, Any]:
    return {
        "question": "Which deployment conditions materially qualify the delivered result?",
        "evidence_needed": "Independent reported operational constraints with their scope.",
        "queries": [{"query": "Benchmark", "intent": "Find deployment caveats.", "sources": [source]}],
        "document_ids": [],
        "read_query_index": None,
        "limitations": [],
    }


def _research_ranking(target: str) -> dict[str, Any]:
    signal = make_signal(url="https://external.example/caveat", title="Deployment limitations")
    return {
        "rankings": [{
            "url": signal.url,
            "score": 8,
            "relation": "complicates",
            "finding": "The external report identifies an operational constraint.",
            "applicability": "If that constraint applies to the deployment, the reported benefit is conditional.",
            "material_change": "Check the deployment conditions before treating the reported result as transferable.",
            "target_quote": target,
            "evidence_quote_ids": [_ranking_signal_payload(signal)["snippet"][0]["id"]],
        }],
        "limitations": [],
    }


def _mock_model(bundle: EvidenceBundle, *, query_count: int = 1) -> AsyncMock:
    return AsyncMock(
        side_effect=[
            (json.dumps(_narrative(bundle)), {"resolved_model": "approved-model", "completion_tokens": 100}),
            (json.dumps(_queries(query_count)), {}),
            (json.dumps(_ranking()), {}),
        ]
    )


def _offline_client() -> httpx.AsyncClient:
    def forbidden(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"Unexpected HTTP: {request.method} {request.url}")

    return httpx.AsyncClient(transport=httpx.MockTransport(forbidden))


@pytest.mark.asyncio
async def test_original_bundle_and_config_preserved_with_strict_llm_budget() -> None:
    execution = ModelExecution()
    config = fixture_config()
    config.llm.max_retries = 3
    config.llm.max_concurrent_requests = 4
    config.llm.min_request_interval_seconds = 0
    config.llm.providers = [ProviderConfig("gemini", "unapproved-fallback", ["fallback"])]
    config.irritator.sources = ["hackernews"]
    bundle = _bundle(config)
    original_bundle, original_config = asdict(bundle), asdict(config)
    caller_state = execution.request_state(config.llm)
    caller_state.request_limit = 0
    caller_state.unavailable_until[(config.review.secondary.provider, config.review.secondary.model)] = float("inf")
    original_narrative = _narrative(bundle)["narratives"][0]
    model = _mock_model(bundle)
    signal = make_signal(url="https://external.example/caveat", title="Deployment limitations")
    with (
        patch("digest.irritator.evidence_stage.complete", model),
        patch("digest.irritator.evidence_stage.search_hackernews", AsyncMock(return_value=[signal])),
    ):
        async with _offline_client() as client:
            result = await run_evidence_irritator(bundle, config, client, execution=execution)
    assert result.status == "complete"
    assert result.ranked_signals[0].signal.url == signal.url
    assert result.ranked_signals[0].relation == "complicates"
    assert result.ranked_signals[0].quote == signal.title
    assert model.await_count == 3
    assert RANK_RELATION_CONTRACT in model.await_args_list[2].args[1][0]["content"]
    extraction = model.await_args_list[0].args[1][0]["content"]
    assert "source-attributed assertion or announced decision" in extraction
    assert "Duplicate reports of one event are not independent support" in extraction
    assert asdict(bundle) == original_bundle
    assert asdict(config) == original_config
    assert result.bundle_id == bundle.bundle_id
    assert "Limited coverage" in result.coverage
    assert [call.args[0] for call in model.await_args_list] == [
        LLMRole.EXTRACT_NARRATIVES,
        LLMRole.GENERATE_QUERIES,
        LLMRole.RANK_SIGNALS,
    ]
    copied_configs = []
    derived = model.await_args_list[0].kwargs["execution"]
    assert derived is not execution
    for index, call in enumerate(model.await_args_list):
        payload = json.loads(call.args[1][1]["content"])
        if index == 0:
            assert payload["evidence"] == json.loads(json.dumps(original_bundle))
        else:
            assert payload["narrative"] == {
                "claim": original_narrative["claim"],
                "category": original_narrative["category"],
                "evidence_ids": original_narrative["evidence_ids"],
                "quotes": original_narrative["quotes"],
            }
            if index == 1:
                assert payload["exploratory_hypotheses"] == {
                    "implicit_assumptions": original_narrative["implicit_assumptions"],
                    "why_worth_challenging": original_narrative["why_worth_challenging"],
                }
                assert "unverified model interpretation" in call.args[1][0]["content"]
            else:
                assert "exploratory_hypotheses" not in payload
                for hypothesis in [
                    *original_narrative["implicit_assumptions"],
                    original_narrative["why_worth_challenging"],
                ]:
                    assert hypothesis not in call.args[1][1]["content"]
            assert payload["evidence"]["bundle_id"] == bundle.bundle_id
            assert payload["evidence"]["items"] == [asdict(bundle.items[0])]
            assert payload["evidence"]["limited_to_narrative_citations"] is True
        bounded = call.args[2]
        copied_configs.append(bounded)
        assert bounded is not config and bounded.llm is not config.llm
        assert bounded.llm.max_retries == 0
        assert bounded.llm.max_concurrent_requests == 1
        assert call.kwargs["execution"] is derived
        state = derived.request_state(bounded.llm)
        assert state is not caller_state and state.semaphore._value == 1
        assert state.request_limit is None and state.unavailable_until == {}
        assert bounded.llm.min_request_interval_seconds >= 65
        assert call.kwargs["max_output_tokens"] <= MAX_OUTPUT_TOKENS
        override = call.kwargs["provider_override"]
        assert (override.name, override.model) == (config.review.secondary.provider, config.review.secondary.model)
    assert all(item is copied_configs[0] for item in copied_configs)
    assert asdict(result.narratives[0]) == {**original_narrative, "typography_normalized": []}
    serialized = json.loads(json.dumps(asdict(result)))
    assert serialized["narratives"][0] == {**original_narrative, "typography_normalized": []}
    assert len(serialized["diagnostics"]) == 6
    assert next(d for d in result.diagnostics if d.stage == "narrative").resolved_model == "approved-model"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "mutation",
    [
        "unknown_id",
        "duplicate_id",
        "unmatched_quote_id",
        "fabricated_quote",
        "empty_quote",
        "too_many",
        "extra_field",
        "unknown_category",
        "overlong_response",
        "bad_assumptions",
        "invalid_json",
    ],
)
async def test_narrative_contract_rejects_malformed_ids_quotes_or_unbounded_output(mutation: str) -> None:
    execution = ModelExecution()
    config = fixture_config()
    bundle = _bundle(config)
    response = _narrative(bundle)
    item = response["narratives"][0]
    identity = bundle.items[0].evidence_id
    if mutation == "unknown_id":
        item["evidence_ids"] = ["not-in-original-evidence"]
    elif mutation == "duplicate_id":
        item["evidence_ids"] *= 2
    elif mutation == "unmatched_quote_id":
        item["quotes"]["not-in-original-evidence"] = "invented"
    elif mutation == "fabricated_quote":
        item["quotes"][identity] = "A model opinion is not original evidence."
    elif mutation == "empty_quote":
        item["quotes"][identity] = ""
    elif mutation == "too_many":
        response["narratives"] *= 2
    elif mutation == "extra_field":
        item["url"] = "https://invented.example/"
    elif mutation == "unknown_category":
        item["category"] = "invented-category"
    elif mutation == "overlong_response":
        item["claim"] = "x" * 16000
    elif mutation == "bad_assumptions":
        item["implicit_assumptions"] = [None]
    text = "not JSON" if mutation == "invalid_json" else json.dumps(response)
    model = AsyncMock(return_value=(text, {}))
    with patch("digest.irritator.evidence_stage.complete", model):
        async with _offline_client() as client:
            result = await run_evidence_irritator(bundle, config, client, execution=execution)
    assert result.status == "error"
    assert not result.narratives
    assert next(d for d in result.diagnostics if d.stage == "narrative").status == "error"
    assert model.await_count == 1
    assert not result.source_attempts


@pytest.mark.asyncio
async def test_invalid_evidence_hash_is_rejected_before_any_model_or_search() -> None:
    execution = ModelExecution()
    config = fixture_config()
    bundle = replace(_bundle(config), bundle_id="forged-checkpoint")
    with patch("digest.irritator.evidence_stage.complete", AsyncMock()) as model:
        async with _offline_client() as client:
            result = await run_evidence_irritator(bundle, config, client, execution=execution)
    assert result.status == "error"
    assert result.diagnostics[0].error == "ValueError"
    model.assert_not_awaited()


@pytest.mark.asyncio
async def test_search_fanout_result_input_and_output_caps_are_enforced() -> None:
    execution = ModelExecution()
    config = fixture_config()
    config.irritator.queries_per_narrative = 20
    config.irritator.top_signals = 20
    config.irritator.sources = ["devto", "reddit", "hackernews", "hackernews", "arxiv", "lobsters"]
    bundle = _bundle(config)
    model = _mock_model(bundle, query_count=3)
    raw = [make_signal(url=f"https://external.example/{i}", title="Deployment limitations") for i in range(25)]
    ranking = _ranking(raw[0].url)
    model.side_effect = [(json.dumps(_narrative(bundle)), {}), (json.dumps(_queries(3)), {}), (json.dumps(ranking), {})]
    active, peak = 0, 0

    async def concurrent_search(*args: Any) -> list[Any]:
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0)
        active -= 1
        return raw

    search = AsyncMock(side_effect=concurrent_search)
    with (
        patch("digest.irritator.evidence_stage.complete", model),
        patch("digest.irritator.evidence_stage.search_hackernews", search),
        patch("digest.irritator.evidence_stage.search_arxiv", search),
        patch("digest.irritator.evidence_stage.search_devto", search),
    ):
        async with _offline_client() as client:
            result = await run_evidence_irritator(bundle, config, client, execution=execution)
    assert result.status == "complete"
    assert model.await_count == 3
    assert search.await_count == 9
    assert peak == 3 and active == 0
    assert len(result.source_attempts) == 9
    assert all(attempt.result_count == MAX_SOURCE_RESULTS for attempt in result.source_attempts)
    assert all(attempt.omitted_count == 15 for attempt in result.source_attempts)
    assert {attempt.source for attempt in result.source_attempts} == {"hackernews", "arxiv", "devto"}
    assert result.ranking_audit is not None
    assert all(candidate.query_indices == [0, 1, 2] for candidate in result.ranking_audit.candidates)
    ranking_payload = json.loads(model.await_args_list[2].args[1][1]["content"])
    assert len(ranking_payload["signals"]) <= MAX_RANKING_CANDIDATES
    assert len(json.dumps(ranking_payload["signals"], ensure_ascii=False)) <= MAX_RANKING_JSON_CHARS
    assert ranking_payload["max_ranked"] == 3
    assert len(result.ranked_signals) <= 3


@pytest.mark.asyncio
async def test_all_sources_failed_is_error_not_empty() -> None:
    execution = ModelExecution()
    config = fixture_config()
    config.irritator.sources = ["hackernews", "arxiv", "devto"]
    bundle = _bundle(config)
    model = _mock_model(bundle)
    search = AsyncMock(side_effect=httpx.ConnectError("sensitive transport error body"))
    with (
        patch("digest.irritator.evidence_stage.complete", model),
        patch("digest.irritator.evidence_stage.search_hackernews", search),
        patch("digest.irritator.evidence_stage.search_arxiv", search),
        patch("digest.irritator.evidence_stage.search_devto", search),
    ):
        async with _offline_client() as client:
            result = await run_evidence_irritator(bundle, config, client, execution=execution)
    assert result.status == "error"
    assert all(attempt.status == "error" for attempt in result.source_attempts)
    assert all(attempt.error == "ConnectError" for attempt in result.source_attempts)
    assert "sensitive transport" not in json.dumps(asdict(result))
    assert model.await_count == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("found_signal", [True, False])
async def test_partial_source_failure_is_incomplete_even_with_zero_results(found_signal: bool) -> None:
    execution = ModelExecution()
    config = fixture_config()
    config.irritator.sources = ["hackernews", "devto"]
    bundle = _bundle(config)
    model = _mock_model(bundle)
    raw = [make_signal(url="https://external.example/caveat", title="Deployment limitations")] if found_signal else []
    with (
        patch("digest.irritator.evidence_stage.complete", model),
        patch("digest.irritator.evidence_stage.search_hackernews", AsyncMock(return_value=raw)),
        patch("digest.irritator.evidence_stage.search_devto", AsyncMock(side_effect=RuntimeError("failure"))),
    ):
        async with _offline_client() as client:
            result = await run_evidence_irritator(bundle, config, client, execution=execution)
    assert result.status == "incomplete"
    assert len(result.ranked_signals) == int(found_signal)
    assert model.await_count == (3 if found_signal else 2)
    assert next(d for d in result.diagnostics if d.stage == "search").status == "incomplete"


def test_mixed_relations_preserve_genuine_complication_and_exact_quote() -> None:
    bundle = _bundle(fixture_config())
    narrative = _parse_narrative(json.dumps(_narrative(bundle)), bundle)[0][0]
    supportive = make_signal(url="https://external.example/support", title="Staged rollout reduces failures")
    complication = make_signal(
        url="https://external.example/caveat", title="Stateful services require a maintenance window for rollout"
    )
    low_score = make_signal(url="https://external.example/weak", title="Limited rollout caveat")
    entries = []
    for signal, relation, score, reason in [
        (supportive, "supports", 10, "The measured failure reduction supports improved reliability."),
        (complication, "complicates", 5, "The required maintenance window limits reliability during rollout."),
        (low_score, "complicates", 4, "The caveat has limited relevance."),
    ]:
        entries.append(
            {
                "url": signal.url,
                "relation": relation,
                "score": score,
                "reasoning": reason,
                "quote_id": _ranking_signal_payload(signal)["title"][0]["id"],
            }
        )
    admission = _admit_ranking([supportive, complication, low_score], 5, 3, {})
    response = _parse_rankings(
        json.dumps({"rankings": entries, "limitations": ["Search is limited."]}),
        admission,
        narrative,
    )
    ranked = response.ranked_signals
    assert len(ranked) == 1
    assert ranked[0].signal == complication and ranked[0].relation == "complicates"
    assert ranked[0].quote == complication.title and ranked[0].score == 5
    assert set(asdict(ranked[0])) == {
        "signal",
        "score",
        "reasoning",
        "narrative_claim",
        "relation",
        "quote",
        "typography_normalized",
    }
    assert response.limitations == [
        "Search is limited.",
        "Ranking omitted non-counter signals: supports=1, context=0, insufficient=0.",
    ]


@pytest.mark.asyncio
async def test_all_non_counter_relations_are_honest_empty_with_omission_counts() -> None:
    execution = ModelExecution()
    config = fixture_config()
    config.irritator.sources = ["hackernews"]
    bundle = _bundle(config)
    signals = [
        make_signal(url=f"https://external.example/{relation}", title="Deployment limitations")
        for relation in ("supports", "context", "insufficient")
    ]
    entries = []
    for signal, relation in zip(signals, ("supports", "context", "insufficient"), strict=True):
        item = _ranking(signal.url)["rankings"][0]
        item.update(relation=relation, score=10)
        entries.append(item)
    model = AsyncMock(
        side_effect=[
            (json.dumps(_narrative(bundle)), {}),
            (json.dumps(_queries()), {}),
            (json.dumps({"rankings": entries, "limitations": []}), {}),
        ]
    )
    with (
        patch("digest.irritator.evidence_stage.complete", model),
        patch("digest.irritator.evidence_stage.search_hackernews", AsyncMock(return_value=signals)),
    ):
        async with _offline_client() as client:
            result = await run_evidence_irritator(bundle, config, client, execution=execution)
    assert result.status == "empty" and result.ranked_signals == []
    assert all(d.status not in {"error", "incomplete"} for d in result.diagnostics)
    ranking_stage = next(d for d in result.diagnostics if d.stage == "ranking")
    assert ranking_stage.status == "empty" and ranking_stage.output_count == 0
    assert "Ranking omitted non-counter signals: supports=1, context=1, insufficient=1." in result.limitations
    assert model.await_count == 3


@pytest.mark.asyncio
@pytest.mark.parametrize("stage", ["narrative", "queries", "search", "validation", "ranking"])
async def test_true_empty_has_no_failure_diagnostics(stage: str) -> None:
    execution = ModelExecution()
    config = fixture_config()
    config.irritator.sources = ["hackernews"]
    if stage == "validation":
        config.filters.blocklist_keywords = ["Deployment"]
    bundle = _bundle(config)
    narrative = (
        _narrative(bundle)
        if stage != "narrative"
        else {
            "narratives": [],
            "limitations": ["No defensible narrative in the supplied excerpts."],
        }
    )
    queries = (
        _queries()
        if stage != "queries"
        else {
            "queries": [],
            "limitations": ["No useful independent search query can be derived."],
        }
    )
    ranking = (
        _ranking()
        if stage != "ranking"
        else {
            "rankings": [],
            "limitations": ["None of these external snippets contradict or complicate the claim."],
        }
    )
    raw = (
        []
        if stage == "search"
        else [
            make_signal(url="https://external.example/caveat", title="Deployment limitations"),
        ]
    )
    with (
        patch(
            "digest.irritator.evidence_stage.complete",
            AsyncMock(
                side_effect=[
                    (json.dumps(narrative), {}),
                    (json.dumps(queries), {}),
                    (json.dumps(ranking), {}),
                ]
            ),
        ),
        patch("digest.irritator.evidence_stage.search_hackernews", AsyncMock(return_value=raw)),
    ):
        async with _offline_client() as client:
            result = await run_evidence_irritator(bundle, config, client, execution=execution)
    assert result.status == "empty"
    assert all(d.status not in {"error", "incomplete"} for d in result.diagnostics)
    assert next(d for d in result.diagnostics if d.stage == stage).status == "empty"


@pytest.mark.asyncio
async def test_no_safe_sources_is_error_and_does_not_query_other_adapters() -> None:
    execution = ModelExecution()
    config = fixture_config()
    config.irritator.sources = ["reddit", "lobsters"]
    bundle = _bundle(config)
    with patch("digest.irritator.evidence_stage.complete", _mock_model(bundle)) as model:
        async with _offline_client() as client:
            result = await run_evidence_irritator(bundle, config, client, execution=execution)
    assert result.status == "error"
    assert next(d for d in result.diagnostics if d.stage == "search").error == "NoConfiguredSafeSources"
    assert not result.source_attempts
    assert model.await_count == 2


@pytest.mark.asyncio
async def test_timeout_returns_diagnostic_and_does_not_mutate_evidence() -> None:
    execution = ModelExecution()
    config = fixture_config()
    bundle = _bundle(config)
    original = asdict(bundle)

    async def slow(*args: Any, **kwargs: Any) -> tuple[str, dict[str, Any]]:
        await asyncio.sleep(5)
        raise AssertionError("Deadline was not applied")

    with patch("digest.irritator.evidence_stage.complete", side_effect=slow) as model:
        async with _offline_client() as client:
            result = await run_evidence_irritator(bundle, config, client, timeout_seconds=0.005, execution=execution)
    assert result.status == "error"
    assert next(d for d in result.diagnostics if d.stage == "narrative").error == "TimeoutError"
    assert model.await_count == 1
    assert asdict(bundle) == original


@pytest.mark.asyncio
@pytest.mark.parametrize("third_source,expected_requests", [("lobsters", 2), ("devto", 3)])
async def test_existing_search_adapters_and_validator_run_with_mock_http(
    third_source: str,
    expected_requests: int,
) -> None:
    execution = ModelExecution()
    config = fixture_config()
    config.irritator.sources = ["hackernews", "arxiv", third_source]
    config.irritator.check_liveness = True
    bundle = _bundle(config)
    requests: list[httpx.Request] = []

    def adapter(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        assert request.method == "GET", "Liveness HTTP is outside this bounded experiment"
        if request.url.host == "hn.algolia.com":
            return httpx.Response(
                200,
                json={
                    "hits": [
                        {"title": "Deployment limitations", "url": "https://external.example/caveat", "points": 10}
                    ]
                },
            )
        if request.url.host == "export.arxiv.org":
            return httpx.Response(200, text='<feed xmlns="http://www.w3.org/2005/Atom"></feed>')
        if request.url.host == "dev.to":
            return httpx.Response(200, json=[])
        raise AssertionError("Unexpected endpoint")

    with patch("digest.irritator.evidence_stage.complete", _mock_model(bundle)):
        async with httpx.AsyncClient(transport=httpx.MockTransport(adapter)) as client:
            result = await run_evidence_irritator(bundle, config, client, execution=execution)
    assert result.status == "complete"
    assert len(requests) == expected_requests
    assert result.ranked_signals[0].signal.url == "https://external.example/caveat"
    assert any("liveness" in limitation for limitation in result.limitations)
    expected_statuses = {"hackernews": "complete", "arxiv": "empty"}
    if third_source == "devto":
        expected_statuses["devto"] = "empty"
    assert {attempt.source: attempt.status for attempt in result.source_attempts} == expected_statuses


@pytest.mark.asyncio
async def test_llm_provider_429_is_one_http_request_without_retry_or_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    execution = ModelExecution()
    config = fixture_config()
    config.llm.max_retries = 3
    config.llm.providers = [ProviderConfig("gemini", "fallback-model", ["fallback"])]
    bundle = _bundle(config)
    monkeypatch.setenv("GROQ_API_KEY", "synthetic-test-key")
    monkeypatch.setenv("GEMINI_API_KEY", "synthetic-test-key")
    requests: list[httpx.Request] = []

    def rejected(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        assert request.url.host == "api.groq.com"
        assert json.loads(request.content)["max_completion_tokens"] == MAX_OUTPUT_TOKENS
        return httpx.Response(429, json={"error": {"code": "quota", "message": "Synthetic error"}})

    real_client = httpx.AsyncClient
    llm_client = real_client(transport=httpx.MockTransport(rejected))
    async with _offline_client() as search_client:
        with patch("digest.llm.httpx.AsyncClient", return_value=llm_client):
            result = await run_evidence_irritator(bundle, config, search_client, execution=execution)
    assert result.status == "error"
    assert len(requests) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "source,body",
    [
        ("hackernews", "{}"),
        ("arxiv", "<html><body>Temporarily unavailable</body></html>"),
    ],
)
async def test_malformed_success_response_is_failure_not_empty(source: str, body: str) -> None:
    execution = ModelExecution()
    config = fixture_config()
    config.irritator.sources = [source]
    bundle = _bundle(config)

    def invalid_response(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=body)

    with patch("digest.irritator.evidence_stage.complete", _mock_model(bundle)) as model:
        async with httpx.AsyncClient(transport=httpx.MockTransport(invalid_response)) as client:
            original_hooks = list(client.event_hooks["response"])
            result = await run_evidence_irritator(bundle, config, client, execution=execution)
            assert client.event_hooks["response"] == original_hooks
    assert result.status == "error"
    assert result.source_attempts[0].status == "error"
    assert result.source_attempts[0].error_detail
    assert model.await_count == 2


@pytest.mark.asyncio
async def test_search_redirect_is_not_followed_by_redirect_enabled_client() -> None:
    execution = ModelExecution()
    config = fixture_config()
    config.irritator.sources = ["hackernews"]
    bundle = _bundle(config)
    requests = []

    def redirect(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(302, headers={"location": "https://unexpected.example/"})

    with patch("digest.irritator.evidence_stage.complete", _mock_model(bundle)):
        async with httpx.AsyncClient(transport=httpx.MockTransport(redirect), follow_redirects=True) as client:
            result = await run_evidence_irritator(bundle, config, client, execution=execution)
    assert result.status == "error"
    assert len(requests) == 1
    assert requests[0].url.host == "hn.algolia.com"


@pytest.mark.asyncio
async def test_large_external_urls_respect_serialized_ranking_budget() -> None:
    execution = ModelExecution()
    config = fixture_config()
    config.irritator.sources = ["hackernews", "arxiv"]
    bundle = _bundle(config)
    raw = [
        make_signal(
            url=f"https://external.example/{index}/" + "a" * 1800,
            title="Deployment limitations " * 10,
            snippet="Full snippet. " * 100,
        )
        for index in range(10)
    ]
    model = AsyncMock(
        side_effect=[
            (json.dumps(_narrative(bundle)), {}),
            (json.dumps(_queries()), {}),
            (json.dumps({"rankings": [], "limitations": ["No strong counter-evidence."]}), {}),
        ]
    )
    with (
        patch("digest.irritator.evidence_stage.complete", model),
        patch("digest.irritator.evidence_stage.search_hackernews", AsyncMock(return_value=raw)),
        patch("digest.irritator.evidence_stage.search_arxiv", AsyncMock(return_value=[])),
    ):
        async with _offline_client() as client:
            result = await run_evidence_irritator(bundle, config, client, execution=execution)
    payload = json.loads(model.await_args_list[2].args[1][1]["content"])
    assert len(json.dumps(payload["signals"], ensure_ascii=False)) <= MAX_RANKING_JSON_CHARS
    assert 0 < len(payload["signals"]) < 10
    assert result.status == "incomplete"
    diagnostic = next(item for item in result.diagnostics if item.stage == "ranking")
    assert diagnostic.omitted_count == len(raw) - len(payload["signals"])


@pytest.mark.asyncio
async def test_quote_failure_preserves_bounded_private_evidence_but_no_raw_response(
    caplog: pytest.LogCaptureFixture,
) -> None:
    execution = ModelExecution()
    config = fixture_config()
    bundle = _bundle(config)
    narrative = _narrative(bundle)
    narrative["narratives"][0]["quotes"][bundle.items[0].evidence_id] = "Fabricated source quotation"
    with patch("digest.irritator.evidence_stage.complete", AsyncMock(return_value=(json.dumps(narrative), {}))):
        async with _offline_client() as client:
            result = await run_evidence_irritator(bundle, config, client, execution=execution)
    diagnostic = next(item for item in result.diagnostics if item.stage == "narrative")
    assert diagnostic.error == "NarrativeQuoteMismatch"
    assert diagnostic.error_detail == "Narrative quote is not in original evidence."
    assert asdict(diagnostic.rejected_quote) == {
        "bundle_id": bundle.bundle_id,
        "evidence_id": bundle.items[0].evidence_id,
        "quote": "Fabricated source quotation",
    }
    assert result.status == "error" and not result.narratives and not result.source_attempts
    assert "Fabricated source quotation" not in caplog.text
    assert "raw_response" not in asdict(diagnostic) and diagnostic.response_sha256
    # Unknown IDs and overlong fields are rejected before a quote diagnostic exists.
    evidence = bundle.items[0]
    overlong = "x" * (max(len(evidence.title), len(evidence.excerpt)) + 1)
    for identity, quote in (("unknown-source", "Synthetic quote"), (evidence.evidence_id, overlong)):
        rejected = _narrative(bundle)
        rejected["narratives"][0]["evidence_ids"] = [identity]
        rejected["narratives"][0]["quotes"] = {identity: quote}
        with patch("digest.irritator.evidence_stage.complete", AsyncMock(return_value=(json.dumps(rejected), {}))):
            async with _offline_client() as client:
                failed = await run_evidence_irritator(bundle, config, client, execution=execution)
        assert all(item.rejected_quote is None for item in failed.diagnostics)


@pytest.mark.asyncio
@pytest.mark.parametrize("source,pacing", [("hackernews", False), ("devto", False), ("devto", True)])
async def test_search_deadline_marks_attempt_and_restores_client_hooks(source: str, pacing: bool) -> None:
    execution = ModelExecution()
    config = fixture_config()
    config.irritator.sources = [source]
    bundle = _bundle(config)
    requests: list[httpx.Request] = []
    if pacing:
        from digest.irritator.sources.devto import _request_state

        _request_state().next_start = asyncio.get_running_loop().time() + 60

    async def slow(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        await asyncio.sleep(5)
        raise AssertionError("Search deadline was not applied")

    with patch("digest.irritator.evidence_stage.complete", _mock_model(bundle)):
        async with httpx.AsyncClient(transport=httpx.MockTransport(slow)) as client:
            original_hooks = list(client.event_hooks["response"])
            result = await run_evidence_irritator(bundle, config, client, timeout_seconds=0.01, execution=execution)
            assert client.event_hooks["response"] == original_hooks
    assert result.status == "incomplete"
    diagnostic = next(item for item in result.diagnostics if item.stage == "search")
    assert diagnostic.status == "error" and diagnostic.error == "TimeoutError"
    assert result.source_attempts[0].status == "error"
    assert result.source_attempts[0].error == "CancelledError"
    assert len(requests) == (0 if pacing else 1)


@pytest.mark.asyncio
async def test_more_than_three_generated_queries_is_rejected_without_search() -> None:
    execution = ModelExecution()
    config = fixture_config()
    bundle = _bundle(config)
    model = AsyncMock(side_effect=[(json.dumps(_narrative(bundle)), {}), (json.dumps(_queries(4)), {})])
    with patch("digest.irritator.evidence_stage.complete", model):
        async with _offline_client() as client:
            result = await run_evidence_irritator(bundle, config, client, execution=execution)
    assert result.status == "incomplete"
    assert not result.source_attempts
    diagnostic = next(item for item in result.diagnostics if item.stage == "queries")
    assert diagnostic.error_detail == "Invalid response entry count."


@pytest.mark.parametrize(("source_hyphen", "model_hyphen"), [("-", "-"), ("\u2011", "-")])
def test_narrative_hyphen_alignment_recovers_exact_original_quote(source_hyphen: str, model_hyphen: str) -> None:
    config = fixture_config()
    article = make_article(title=f"API{source_hyphen}powered systems")
    bundle = build_evidence_bundle({article.category: [article]}, config.review)
    original = asdict(bundle)
    response = _narrative(bundle)
    identity = bundle.items[0].evidence_id
    response["narratives"][0]["quotes"][identity] = f"API{model_hyphen}powered systems"
    narratives, _ = _parse_narrative(json.dumps(response), bundle)
    assert narratives[0].quotes[identity] == article.title
    assert narratives[0].quotes[identity] in bundle.items[0].title
    assert narratives[0].typography_normalized == ([identity] if source_hyphen != model_hyphen else [])
    assert asdict(bundle) == original


def _delivered_hyphen_case(quote: str) -> tuple[EvidenceBundle, Any, dict[str, Any]]:
    config = fixture_config()
    article = make_article(
        title="Lender adopts risk-based pricing",
        description="The lender said risk-based pricing applies to new loans only.",
    )
    articles = {article.category: [article]}
    bundle = build_evidence_bundle(articles, config.review)
    origin = delivered_input(bundle, articles)
    response = _narrative(bundle)
    identity = bundle.items[0].evidence_id
    response["narratives"][0].update(
        target_card_id=origin.cards[0].card_id,
        implicit_assumptions=[],
        delivered_quote={"field": "summary", "text": origin.cards[0].canonical.summary},
        quotes={identity: quote},
    )
    return bundle, origin, response


@pytest.mark.parametrize("model_hyphen", ["-", "\u2010", "\u2011"])
def test_delivered_rss_quote_keeps_the_exact_source_slice_through_revalidation(model_hyphen: str) -> None:
    from digest.irritator.evidence_stage import _validate_delivered_narrative

    quote = f"risk{model_hyphen}based pricing applies to new loans only"
    bundle, origin, response = _delivered_hyphen_case(quote)
    identity = bundle.items[0].evidence_id
    narratives, _ = _parse_narrative(json.dumps(response), bundle, delivered=origin)
    narrative = narratives[0]
    assert narrative.quotes[identity] == "risk-based pricing applies to new loans only"
    assert narrative.quotes[identity] in bundle.items[0].excerpt
    assert narrative.typography_normalized == ([identity] if model_hyphen != "-" else [])
    assert isinstance(narrative, DeliveredNarrative)
    _validate_delivered_narrative(narrative, bundle, origin)


@pytest.mark.parametrize("quote", ["risk-adjusted pricing applies to new loans only", "risk\u2013based pricing"])
def test_delivered_rss_quote_still_rejects_a_changed_word(quote: str) -> None:
    bundle, origin, response = _delivered_hyphen_case(quote)
    with pytest.raises(NarrativeQuoteMismatch):
        _parse_narrative(json.dumps(response), bundle, delivered=origin)


def test_delivered_card_field_keeps_literal_matching() -> None:
    bundle, origin, response = _delivered_hyphen_case("risk-based pricing")
    canonical = origin.cards[0].canonical.summary
    assert "-" not in canonical
    response["narratives"][0]["delivered_quote"]["text"] = canonical.replace(" ", "\u00a0", 1)
    with pytest.raises(ValueError, match="exact canonical field"):
        _parse_narrative(json.dumps(response), bundle, delivered=origin)


@pytest.mark.parametrize(
    "text",
    [
        "API-powered limitations",
        "API\u2011powered limitations",
        "tradeofff",
        "literal ... text",
    ],
)
def test_ranking_selected_id_preserves_exact_source_text(text: str) -> None:
    bundle = _bundle(fixture_config())
    narrative = _parse_narrative(json.dumps(_narrative(bundle)), bundle)[0][0]
    signal = make_signal(url="https://external.example/caveat", title=text)
    original = asdict(signal)
    ranking = _ranking(signal.url)
    ranking["rankings"][0]["quote_id"] = _ranking_signal_payload(signal)["title"][0]["id"]
    admission = _admit_ranking([signal], 5, 3, {})
    ranked = _parse_rankings(json.dumps(ranking), admission, narrative).ranked_signals
    assert ranked[0].quote == text and not ranked[0].typography_normalized
    assert asdict(signal) == original
    # Archive shape remains literal text; no new ID is needed to read old outcomes.
    assert "quote_id" not in asdict(ranked[0]) and asdict(ranked[0])["quote"] == text
    other = replace(signal, url="https://other.example/same-text")
    ranking["rankings"][0]["url"] = other.url
    with pytest.raises(ValueError, match="not bound"):
        _parse_rankings(json.dumps(ranking), _admit_ranking([other], 5, 3, {}), narrative)


@pytest.mark.parametrize(
    "bad_quote",
    [
        "API\u2212powered systems",
        "API\u2013powered systems",
        "API\u2014powered systems",
        "API-powered platforms",
        "API-powered ... systems",
        "API-powered … systems",
    ],
)
def test_typography_tolerance_still_rejects_semantic_changes_or_splicing(bad_quote: str) -> None:
    config = fixture_config()
    article = make_article(title="API-powered systems", description="Original evidence describing API-powered systems.")
    bundle = build_evidence_bundle({article.category: [article]}, config.review)
    response = _narrative(bundle)
    response["narratives"][0]["quotes"][bundle.items[0].evidence_id] = bad_quote
    with pytest.raises(ValueError, match="not in original evidence"):
        _parse_narrative(json.dumps(response), bundle)


@pytest.mark.parametrize("model_hyphen", ["-", "\u2011"])
def test_narrative_quote_length_is_bound_to_source_before_typography_repair(model_hyphen: str) -> None:
    config = fixture_config()
    article = make_article(description="API-powered systems " * 10 + "end.")
    bundle = build_evidence_bundle({article.category: [article]}, config.review)
    response = _narrative(bundle)
    identity = bundle.items[0].evidence_id
    quote = article.description.replace("-", model_hyphen)
    assert len(quote) == len(bundle.items[0].excerpt) == 204
    response["narratives"][0]["quotes"][identity] = quote
    narrative = _parse_narrative(json.dumps(response), bundle)[0][0]
    assert narrative.quotes[identity] == bundle.items[0].excerpt
    assert narrative.typography_normalized == ([identity] if model_hyphen != "-" else [])
    response["narratives"][0]["quotes"][identity] = quote + "!"
    with patch("digest.irritator.evidence_stage.canonical_evidence_quote", side_effect=AssertionError("Too early")):
        with pytest.raises(ValueError, match="source_quote:too_long"):
            _parse_narrative(json.dumps(response), bundle)


def test_one_bad_citation_rejects_whole_narrative_after_an_allowed_repair() -> None:
    config = fixture_config()
    articles = [
        make_article(title="API-powered systems"),
        make_article(link="https://example.com/2", title="Other item"),
    ]
    bundle = build_evidence_bundle({articles[0].category: articles}, config.review)
    response = _narrative(bundle)
    cited = response["narratives"][0]
    cited["evidence_ids"] = [item.evidence_id for item in bundle.items]
    cited["quotes"] = {
        bundle.items[0].evidence_id: bundle.items[0].title.replace("-", "\u2011"),
        bundle.items[1].evidence_id: "Invented evidence",
    }
    with pytest.raises(ValueError, match="not in original evidence"):
        _parse_narrative(json.dumps(response), bundle)


@pytest.mark.asyncio
@pytest.mark.parametrize("initialized", [False, True])
async def test_opt_in_translation_observes_the_stage_runtime_pacing(initialized: bool) -> None:
    execution = ModelExecution()
    from digest.config import TranslationConfig
    from digest.llm import _request_state

    config = fixture_config()
    config.translation = TranslationConfig(enabled=True)
    config.llm.max_concurrent_requests = 6
    if initialized:
        execution.request_state(config.llm)
    caller_execution = execution

    async def stages(bundle, bounded, client, result, *, execution):
        shared = caller_execution.request_state(config.llm)
        assert execution is not caller_execution
        assert _request_state(bounded, execution) is shared
        assert shared.semaphore._value == 6 and bounded.llm.max_concurrent_requests == 1
        assert bounded.llm.min_request_interval_seconds == 65
        shared.next_request_at = 195.0
        result.status = "empty"

    with patch("digest.irritator.evidence_stage._run_stages", side_effect=stages):
        async with httpx.AsyncClient() as client:
            result = await run_evidence_irritator(_bundle(config), config, client, execution=execution)
    assert result.status == "empty" and _request_state(config, execution).next_request_at == 195.0


def test_generated_prose_uses_whole_response_budget_and_safe_field_diagnostics() -> None:
    from digest.irritator.evidence_stage import MAX_RESPONSE_CHARS, _safe_error_detail

    bundle = _bundle(fixture_config())
    raw = _narrative(bundle)
    raw["narratives"][0]["claim"] = "Useful context. " * 50
    narrative = _parse_narrative(json.dumps(raw), bundle)[0][0]
    signal = make_signal(url="https://external.example/caveat", title="Deployment limitations")
    ranking = _ranking(signal.url)
    reasoning = "Relevant qualification. " * 40
    ranking["rankings"][0]["reasoning"] = reasoning
    ranking["limitations"] = ["Incomplete external evidence. " * 20]
    admission = _admit_ranking([signal], 5, 3, {})
    parsed = _parse_rankings(json.dumps(ranking), admission, narrative)
    assert parsed.ranked_signals[0].reasoning == reasoning.strip() and len(parsed.limitations[0]) > 400
    for value, code in [(None, "invalid_type"), ("  ", "empty")]:
        ranking["rankings"][0]["reasoning"] = value
        with pytest.raises(ValueError) as error:
            _parse_rankings(json.dumps(ranking), admission, narrative)
        assert _safe_error_detail(error.value) == f"reasoning:{code}"
    ranking["rankings"][0]["reasoning"] = "x" * MAX_RESPONSE_CHARS
    with pytest.raises(ValueError, match="Response exceeds"):
        _parse_rankings(json.dumps(ranking), admission, narrative)


@pytest.mark.asyncio
async def test_full_source_narrative_uses_late_literal_passages_instead_of_rss(tmp_path: Path) -> None:
    execution = ModelExecution()
    config = fixture_config()
    rss_bundle = _bundle(config)
    source_evidence = _full_source_evidence(tmp_path, rss_bundle)
    response = _narrative(source_evidence)
    item = source_evidence.items[0]
    response["narratives"][0]["quotes"][item.evidence_id] = item.excerpt
    response["limitations"] = ["These are provider-reported results from selected source passages."]
    model = AsyncMock(
        side_effect=[
            (json.dumps(response), {}),
            (json.dumps({"queries": [], "limitations": ["No useful external query was identified."]}), {}),
        ]
    )
    before = asdict(source_evidence)
    with (
        patch("digest.irritator.evidence_stage.complete", model),
        patch("digest.source_admission.count_gpt_input", return_value=1000),
    ):
        async with _offline_client() as client:
            result = await run_evidence_irritator(
                rss_bundle,
                config,
                client,
                source_evidence=source_evidence,
                require_full_source=True,
                execution=execution,
            )
    assert result.status == "empty"
    assert result.bundle_id == rss_bundle.bundle_id
    assert result.source_bundle_id == source_evidence.bundle_id
    assert result.narratives[0].quotes == {item.evidence_id: item.excerpt}
    assert not result.narratives[0].typography_normalized
    assert item.start > 500
    assert model.await_count == 2 and not result.source_attempts
    for index, call in enumerate(model.await_args_list):
        payload = json.loads(call.args[1][1]["content"])
        assert payload["evidence"]["bundle_id"] == source_evidence.bundle_id
        if index == 0:
            assert payload["evidence"] == json.loads(json.dumps(before))
            assert "not independent confirmation" in call.args[1][0]["content"]
        else:
            assert payload["evidence"]["items"] == [json.loads(json.dumps(asdict(item)))]
        assert "A model-only reading angle" not in call.args[1][1]["content"]
    assert asdict(source_evidence) == before


@pytest.mark.parametrize("mutation", ["title", "translated", "hyphen", "other_span", "rss_id"])
def test_full_source_quotes_require_exact_text_from_the_identified_span(mutation: str, tmp_path: Path) -> None:
    rss_bundle = _bundle(fixture_config())
    evidence = _full_source_evidence(tmp_path, rss_bundle)
    response = _narrative(evidence)
    narrative = response["narratives"][0]
    item = evidence.items[0]
    quote = item.excerpt
    if mutation == "title":
        quote = item.title
    elif mutation == "translated":
        quote = "The system definitely makes every deployment reliable."
    elif mutation == "hyphen":
        quote = item.excerpt.replace("API-powered", "API\u2011powered")
    elif mutation == "other_span":
        quote = evidence.items[1].excerpt
    else:
        narrative["evidence_ids"] = [rss_bundle.items[0].evidence_id]
        narrative["quotes"] = {rss_bundle.items[0].evidence_id: rss_bundle.items[0].title}
    if mutation != "rss_id":
        narrative["quotes"] = {item.evidence_id: quote}
    with pytest.raises(ValueError):
        _parse_narrative(json.dumps(response), evidence)


@pytest.mark.asyncio
async def test_required_full_source_without_provenance_stays_pending_without_model_or_search() -> None:
    execution = ModelExecution()
    config = fixture_config()
    with patch("digest.irritator.evidence_stage.complete", AsyncMock()) as model:
        async with _offline_client() as client:
            result = await run_evidence_irritator(
                _bundle(config), config, client, require_full_source=True, execution=execution
            )
    assert result.status == "incomplete"
    assert result.diagnostics[0].error == "FullSourceEvidencePending"
    assert result.diagnostics[1].status == "not_run"
    assert not result.narratives and not result.source_attempts
    model.assert_not_awaited()


@pytest.mark.asyncio
async def test_invalid_full_source_hash_fails_before_model_and_never_falls_back_to_rss(tmp_path: Path) -> None:
    execution = ModelExecution()
    config = fixture_config()
    rss_bundle = _bundle(config)
    evidence = replace(_full_source_evidence(tmp_path, rss_bundle), bundle_id="tampered")
    with patch("digest.irritator.evidence_stage.complete", AsyncMock()) as model:
        async with _offline_client() as client:
            result = await run_evidence_irritator(
                rss_bundle, config, client, source_evidence=evidence, execution=execution
            )
    assert result.status == "error"
    assert result.diagnostics[0].error_detail == "Full-source evidence hash mismatch."
    assert result.diagnostics[1].status == "not_run"
    assert not result.source_attempts
    model.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "query",
    [
        "empirical studies on frequency of AI‑generated malware or phishing attacks "
        "bypassing existing security controls",
        "evaluations of macOS Full Disk Access permission changes and their actual impact on preventing AI‑based abuse",
        "research on limitations of current AI agents in automating credential theft "
        "or account abuse compared to human attackers",
    ],
)
async def test_research_prose_is_incomplete_before_any_source_request(query: str) -> None:
    execution = ModelExecution()
    config = fixture_config()
    bundle = _bundle(config)
    model = AsyncMock(
        side_effect=[
            (json.dumps(_narrative(bundle)), {}),
            (json.dumps({"queries": [{"query": query, "intent": "Find limitations"}], "limitations": []}), {}),
        ]
    )
    with (
        patch("digest.irritator.evidence_stage.complete", model),
        patch("digest.irritator.evidence_stage.search_hackernews", AsyncMock()) as search,
    ):
        async with _offline_client() as client:
            result = await run_evidence_irritator(bundle, config, client, execution=execution)
    assert result.status == "incomplete"
    assert model.await_count == 2
    search.assert_not_awaited()
    assert any(item.error_detail == "Invalid lexical query contract." for item in result.diagnostics)


def test_rank_segments_preserve_whole_fields_and_bind_changed_evidence() -> None:
    text = "  tradeofff. " + "Long exact source phrase. " * 35 + "\nFinal qualification.  "
    signal = make_signal(title="😀 Exact title", snippet=text)
    before = asdict(signal)
    payload = _ranking_signal_payload(signal)
    for field in ("title", "snippet"):
        assert "".join(item["text"] for item in payload[field]) == getattr(signal, field)
        assert all(0 < len(item["text"]) <= 200 for item in payload[field])
        assert len({item["id"] for item in payload[field]}) == len(payload[field])
    assert payload == _ranking_signal_payload(signal) and asdict(signal) == before
    changed = _ranking_signal_payload(replace(signal, snippet=text.replace("tradeofff", "tradeoff")))
    assert payload["snippet"][0]["id"] != changed["snippet"][0]["id"]


def test_complete_abstract_preserves_exact_late_evidence_before_packet_admission() -> None:
    abstract = (
        "Background  with exact spacing. " * 30
        + "Our evaluation preserves utility while reducing the measured attacks. "
        + "Only the tested deployment was evaluated; tradeofff remains workload dependent."
    )
    signal = make_signal(title="Exact  title", snippet=abstract)
    validated = _bounded_signals([signal], "arxiv")
    assert validated[0].title == signal.title
    assert validated[0].snippet == abstract
    candidates = _admit_ranking(validated, 5, 3, {}).signals
    assert len(candidates) == 1
    payload = _ranking_signal_payload(candidates[0])
    assert "".join(part["text"] for part in payload["snippet"]) == abstract
    assert len(json.dumps([payload], ensure_ascii=False)) <= MAX_RANKING_JSON_CHARS
    oversized = make_signal(url="https://example.org/too-large", snippet="x" * 9000)
    assert _admit_ranking(_bounded_signals([oversized, signal], "arxiv"), 5, 3, {}).signals == tuple(validated)


@pytest.mark.asyncio
async def test_known_late_qualification_reaches_queries_and_ranking(tmp_path: Path) -> None:
    execution = ModelExecution()
    config = fixture_config()
    config.irritator.sources = ["hackernews"]
    rss = _bundle(config)
    source = _full_source_evidence(tmp_path, rss)
    response = _narrative(source)
    cited, qualification = source.items
    response["narratives"][0]["quotes"][cited.evidence_id] = cited.excerpt
    model = AsyncMock(
        side_effect=[
            (json.dumps(response), {}),
            (json.dumps(_queries(anchor="rollout")), {}),
            (json.dumps(_ranking()), {}),
        ]
    )
    before = asdict(source)
    with (
        patch("digest.irritator.evidence_stage.complete", model),
        patch("digest.source_admission.count_gpt_input", return_value=1000),
        patch(
            "digest.irritator.evidence_stage.search_hackernews",
            AsyncMock(
                return_value=[
                    make_signal(url="https://external.example/caveat", title="Deployment limitations"),
                ]
            ),
        ),
    ):
        async with _offline_client() as client:
            result = await run_evidence_irritator(rss, config, client, source_evidence=source, execution=execution)
    assert result.status == "complete" and model.await_count == 3
    assert result.narratives[0].claim == response["narratives"][0]["claim"]
    assert result.narratives[0].evidence_ids == [cited.evidence_id]
    assert result.narratives[0].quotes == {cited.evidence_id: cited.excerpt}
    for index, call in enumerate(model.await_args_list[1:], start=1):
        payload = json.loads(call.args[1][1]["content"])
        assert ("exploratory_hypotheses" in payload) is (index == 1)
        assert "implicit_assumptions" not in payload["narrative"]
        assert payload["evidence"]["items"] == [json.loads(json.dumps(asdict(cited)))]
        assert payload["evidence"]["qualification_context"] == [json.loads(json.dumps(asdict(qualification)))]
        assert payload["evidence"]["limited_to_narrative_citations"] is False
        assert payload["evidence"]["complete_article_context"] is False
        assert "not new narrative claims or complete article context" in call.args[1][0]["content"]
    assert asdict(source) == before


@pytest.mark.parametrize("difference", ["article", "snapshot", "body"])
def test_qualification_context_does_not_cross_source_bindings(tmp_path: Path, difference: str) -> None:
    from digest.irritator.evidence_stage import _narrative_context
    from digest.review_checkpoint import _identity_hash

    config = fixture_config()
    source = _full_source_evidence(tmp_path, _bundle(config))
    cited, qualification = source.items
    response = _narrative(source)
    response["narratives"][0]["quotes"][cited.evidence_id] = cited.excerpt
    narrative = _parse_narrative(json.dumps(response), source)[0][0]
    if difference == "article":
        from digest.radar.collector import article_hash

        title, url = "Another source article", "https://another.example/announcement"
        unrelated = replace(qualification, article_id=article_hash(title, url), title=title, url=url, span_id=99)
    else:
        field = "source_sha256" if difference == "snapshot" else "body_sha256"
        unrelated = replace(qualification, **{field: "b" * 64}, span_id=99)
    unrelated = replace(unrelated, evidence_id=_identity_hash(unrelated, "evidence_id"))
    context = _narrative_context(replace(source, items=(*source.items, unrelated)), narrative)
    assert [item["evidence_id"] for item in context["qualification_context"]] == [qualification.evidence_id]
    assert unrelated.evidence_id not in json.dumps(context)
    # A qualification already cited remains in the citation set, without duplication.
    narrative.evidence_ids.append(qualification.evidence_id)
    context = _narrative_context(source, narrative)
    assert context["qualification_context"] == [] and len(context["items"]) == 2


@pytest.mark.asyncio
async def test_oversized_complete_context_stops_before_optional_queries(tmp_path: Path) -> None:
    execution = ModelExecution()
    import hashlib

    from digest.domain.editorial.reviews import MAX_EVIDENCE_JSON_CHARS
    from digest.review_checkpoint import _identity_hash

    config = fixture_config()
    rss = _bundle(config)
    source = _full_source_evidence(tmp_path, rss)
    cited, qualification = source.items
    # Valid source-context metadata, rather than excerpt text alone, exceeds the envelope.
    qualification = replace(qualification, source="Publisher " + "x" * MAX_EVIDENCE_JSON_CHARS)
    qualification = replace(qualification, evidence_id=_identity_hash(qualification, "evidence_id"))
    source = replace(source, items=(cited, qualification))
    source = replace(source, bundle_id=_identity_hash(source, "bundle_id"))
    response = _narrative(source)
    response["narratives"][0]["quotes"][cited.evidence_id] = cited.excerpt
    model = AsyncMock(return_value=(json.dumps(response), {}))
    before = hashlib.sha256(json.dumps(asdict(source), sort_keys=True).encode()).hexdigest()
    with (
        patch("digest.irritator.evidence_stage.complete", model),
        patch("digest.source_admission.count_gpt_input", return_value=1000),
        patch("digest.irritator.evidence_stage.search_hackernews", AsyncMock()) as search,
    ):
        async with _offline_client() as client:
            result = await run_evidence_irritator(rss, config, client, source_evidence=source, execution=execution)
    assert result.status == "incomplete" and model.await_count == 1
    search.assert_not_awaited()
    assert result.narratives and not result.queries and not result.ranked_signals
    assert next(d for d in result.diagnostics if d.stage == "queries").error == "QualificationContextBudget"
    assert any("not provider token admission" in item for item in result.limitations)
    assert hashlib.sha256(json.dumps(asdict(source), sort_keys=True).encode()).hexdigest() == before


@pytest.mark.asyncio
@pytest.mark.parametrize("hold", ["unsupported", "oversized", "budget"])
async def test_full_source_stage_holds_before_unadmitted_generation(tmp_path: Path, hold: str) -> None:
    execution = ModelExecution()
    from digest import llm
    from digest.config import ReviewModelConfig

    config = fixture_config()
    rss = _bundle(config)
    source = _full_source_evidence(tmp_path, rss)
    if hold == "unsupported":
        config.review.secondary = ReviewModelConfig("groq", "unverified-model")
    if hold == "budget":
        llm.set_request_limit(config, execution, 0)
    with (
        patch("digest.source_admission.count_gpt_input", return_value=100_000 if hold == "oversized" else 1000),
        patch("digest.irritator.evidence_stage.complete", AsyncMock()) as generate,
        patch("digest.irritator.evidence_stage.search_hackernews", AsyncMock()) as search,
    ):
        async with _offline_client() as client:
            result = await run_evidence_irritator(rss, config, client, source_evidence=source, execution=execution)
    assert result.status == "incomplete"
    generate.assert_not_awaited()
    search.assert_not_awaited()
    diagnostic = next(item for item in result.diagnostics if item.stage == "narrative")
    assert diagnostic.admission is not None and not diagnostic.admission.admitted
    assert (
        diagnostic.error
        == {
            "unsupported": "technical_unknown_profile",
            "oversized": "technical_admission_capacity",
            "budget": "technical_request_budget",
        }[hold]
    )
    assert diagnostic.admission.output_reserve == MAX_OUTPUT_TOKENS
    if hold == "oversized":
        assert diagnostic.admission.method == "estimated" and diagnostic.admission.exact_count is None
        assert diagnostic.admission.input_estimate is not None
    if hold == "budget":
        assert llm.request_budget_remaining(config, execution) == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("mutation", ["provider", "model", "output_reserve", "request_sha256"])
async def test_full_source_dispatch_requires_exact_admission_binding(tmp_path: Path, mutation: str) -> None:
    execution = ModelExecution()
    from digest.source_admission import RequestAdmission, admit_request

    config = fixture_config()
    rss = _bundle(config)
    source = _full_source_evidence(tmp_path, rss)

    async def changed(*args: Any, **kwargs: Any) -> RequestAdmission:
        record = await admit_request(*args, **kwargs)
        assert record.admitted
        return replace(record, **{mutation: 1 if mutation == "output_reserve" else "different"})

    with (
        patch("digest.source_admission.count_gpt_input", return_value=1000),
        patch("digest.irritator.evidence_stage.admit_request", side_effect=changed),
        patch("digest.irritator.evidence_stage.complete", AsyncMock()) as generate,
    ):
        async with _offline_client() as client:
            result = await run_evidence_irritator(rss, config, client, source_evidence=source, execution=execution)
    assert result.status == "incomplete"
    generate.assert_not_awaited()
    assert next(item for item in result.diagnostics if item.stage == "narrative").error == "technical_request_binding"


@pytest.mark.asyncio
async def test_legacy_rss_path_does_not_add_source_count_or_admission() -> None:
    execution = ModelExecution()
    config = fixture_config()
    rss = _bundle(config)
    model = AsyncMock(
        side_effect=[
            (json.dumps(_narrative(rss)), {}),
            (json.dumps({"queries": [], "limitations": ["No useful query."]}), {}),
        ]
    )
    with (
        patch("digest.irritator.evidence_stage.complete", model),
        patch("digest.irritator.evidence_stage.admit_request", side_effect=AssertionError("No source admission")),
    ):
        async with _offline_client() as client:
            result = await run_evidence_irritator(rss, config, client, execution=execution)
    assert result.status == "empty" and model.await_count == 2
    assert all(item.admission is None for item in result.diagnostics)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "provider,configured,expected,attempts",
    [
        ("gemini", 20.0, 20.0, 6),
        ("groq", 20.0, 65.0, 3),
        ("gemini", 90.0, 90.0, 6),
        ("groq", 90.0, 90.0, 3),
    ],
)
async def test_full_source_route_pacing_keeps_one_deadline_and_counter(
    tmp_path: Path,
    provider: str,
    configured: float,
    expected: float,
    attempts: int,
) -> None:
    execution = ModelExecution()
    import time

    from digest import llm
    from digest.config import ReviewModelConfig
    from digest.source_admission import RequestAdmission, admit_request

    config = fixture_config()
    config.review.secondary = ReviewModelConfig(
        provider,
        "gemini-3.8-flash" if provider == "gemini" else "openai/gpt-oss-120b",
    )
    config.llm.min_request_interval_seconds = configured
    config.irritator.sources = ["hackernews"]
    llm.set_request_limit(config, execution, 10)
    shared = llm._request_state(config, execution)
    rss = _bundle(config)
    source = _full_source_evidence(tmp_path, rss)
    narrative = _narrative(source)
    narrative["narratives"][0]["quotes"][source.items[0].evidence_id] = source.items[0].excerpt
    responses = iter([narrative, _queries(anchor="rollout"), _ranking()])
    deadlines: list[float] = []

    async def admission(messages: Any, bounded: Any, **kwargs: Any) -> RequestAdmission:
        assert kwargs["execution"] is not execution
        assert llm._request_state(bounded, kwargs["execution"]) is shared
        assert shared.semaphore._value == config.llm.max_concurrent_requests == 4
        assert bounded.llm.max_concurrent_requests == 1
        assert bounded.llm.min_request_interval_seconds == expected
        deadlines.append(kwargs["deadline"])
        return await admit_request(messages, bounded, **kwargs)

    async def count(messages: Any, bounded: Any, **kwargs: Any) -> int:
        actual = kwargs["provider_override"]
        assert actual.name == provider and actual.model == config.review.secondary.model
        await llm._pace_request(shared, bounded.llm.min_request_interval_seconds)
        llm._reserve_request(shared, actual.name, actual.model, "count")
        return 1000

    async def generate(client: Any, actual: Any, messages: Any, *args: Any, **kwargs: Any) -> Any:
        assert actual.name == provider and actual.model == config.review.secondary.model
        return json.dumps(next(responses)), {"finish_reason": "stop"}

    started = time.monotonic()
    with (
        patch("digest.irritator.evidence_stage.admit_request", side_effect=admission),
        patch("digest.source_admission.count_gpt_input", return_value=1000),
        patch("digest.llm.count_gemini_tokens", side_effect=count),
        patch("digest.llm._pace_request", AsyncMock()) as pace,
        patch("digest.llm._call_provider", side_effect=generate),
        patch(
            "digest.irritator.evidence_stage.search_hackernews",
            AsyncMock(
                return_value=[
                    make_signal(url="https://external.example/caveat", title="Deployment limitations"),
                ]
            ),
        ),
    ):
        async with _offline_client() as client:
            result = await run_evidence_irritator(rss, config, client, source_evidence=source, execution=execution)
    assert result.status == "complete"
    assert len(deadlines) == 3 and len(set(deadlines)) == 1
    assert started + 180 <= deadlines[0] <= started + 181
    assert llm.request_budget_remaining(config, execution) == 10 - attempts
    assert [call.args[1] for call in pace.call_args_list] == [expected] * attempts
    assert config.llm.min_request_interval_seconds == configured


@pytest.mark.asyncio
@pytest.mark.parametrize("full_source", [False, True], ids=["rss", "full-source"])
async def test_queries_without_literal_source_anchor_reach_search(tmp_path: Path, full_source: bool) -> None:
    execution = ModelExecution()
    config = fixture_config()
    config.irritator.sources = ["hackernews", "arxiv", "devto"]
    bundle = _bundle(config)
    source = _full_source_evidence(tmp_path, bundle) if full_source else None
    narrative = _narrative(source or bundle)
    if source is not None:
        narrative["narratives"][0]["quotes"][source.items[0].evidence_id] = source.items[0].excerpt
    # Preserve the formerly blocked set; reaching mocked search makes no quality claim.
    queries = ["Benchmark reports cancelled", "Vendor benchmark controversy", "Model latency scandal"]
    # A phrase occurring only in model hypotheses must never become source provenance.
    narrative["narratives"][0]["implicit_assumptions"] = [queries[0]]
    response = {
        "queries": [{"query": query, "intent": "Test a possible opposing hypothesis."} for query in queries],
        "limitations": [],
    }
    model = AsyncMock(side_effect=[(json.dumps(narrative), {}), (json.dumps(response), {})])
    with (
        patch("digest.irritator.evidence_stage.complete", model),
        patch("digest.source_admission.count_gpt_input", return_value=1000),
        patch("digest.irritator.evidence_stage.search_hackernews", AsyncMock(return_value=[])) as hn,
        patch("digest.irritator.evidence_stage.search_arxiv", AsyncMock(return_value=[])) as arxiv,
        patch("digest.irritator.evidence_stage.search_devto", AsyncMock(return_value=[])) as devto,
    ):
        async with _offline_client() as client:
            result = await run_evidence_irritator(bundle, config, client, source_evidence=source, execution=execution)
    assert result.status == "empty" and model.await_count == 2
    assert [item.query for item in result.queries] == queries and result.query_anchor is None
    assert [item.intent for item in result.queries] == [item["intent"] for item in response["queries"]]
    diagnostic = next(item for item in result.diagnostics if item.stage == "queries")
    assert diagnostic.status == "complete" and diagnostic.error == ""
    assert diagnostic.output_count == 3 and len(result.source_attempts) == 9
    assert all(item.status == "empty" for item in result.source_attempts)
    for search in (hn, arxiv, devto):
        assert [call.args[0] for call in search.await_args_list] == queries
    assert not any("source-text anchor" in item for item in result.limitations)


@pytest.mark.asyncio
@pytest.mark.parametrize("mutation", ["missing_intent", "extra_field", "invalid_entries"])
async def test_invalid_query_schema_still_stops_before_search(mutation: str) -> None:
    execution = ModelExecution()
    config = fixture_config()
    config.irritator.sources = ["hackernews"]
    bundle = _bundle(config)
    response = _queries(anchor="reliability evaluation")
    if mutation == "missing_intent":
        del response["queries"][0]["intent"]
    elif mutation == "extra_field":
        response["queries"][0]["source_fact"] = "Unsupported claim"
    else:
        response["queries"] = {"query": "reliability evaluation", "intent": "Explore a hypothesis."}
    model = AsyncMock(side_effect=[(json.dumps(_narrative(bundle)), {}), (json.dumps(response), {})])
    with (
        patch("digest.irritator.evidence_stage.complete", model),
        patch("digest.irritator.evidence_stage.search_hackernews", AsyncMock()) as search,
    ):
        async with _offline_client() as client:
            result = await run_evidence_irritator(bundle, config, client, execution=execution)
    assert result.status == "incomplete" and model.await_count == 2
    assert not result.queries and not result.source_attempts and result.query_anchor is None
    diagnostic = next(item for item in result.diagnostics if item.stage == "queries")
    assert diagnostic.status == "error" and diagnostic.error == "ValueError"
    search.assert_not_awaited()


@pytest.mark.asyncio
async def test_source_anchor_preserves_three_queries_and_exploratory_hypotheses() -> None:
    execution = ModelExecution()
    config = fixture_config()
    config.irritator.sources = ["hackernews"]
    bundle = _bundle(config)
    queries = ['"benchmark reports"', "latency measurement", "model comparison"]
    response = {
        "queries": [{"query": query, "intent": "Evaluate the stated finding."} for query in queries],
        "limitations": [],
    }
    model = AsyncMock(side_effect=[(json.dumps(_narrative(bundle)), {}), (json.dumps(response), {})])
    with (
        patch("digest.irritator.evidence_stage.complete", model),
        patch("digest.irritator.evidence_stage.search_hackernews", AsyncMock(return_value=[])) as search,
    ):
        async with _offline_client() as client:
            result = await run_evidence_irritator(bundle, config, client, execution=execution)
    assert result.status == "empty" and model.await_count == 2 and search.await_count == 3
    assert [item.query for item in result.queries] == queries
    anchor = result.query_anchor
    assert anchor is not None and anchor.query_index == 0 and anchor.query == queries[0]
    assert anchor.evidence_bundle_id == bundle.bundle_id and anchor.evidence_id == bundle.items[0].evidence_id
    assert anchor.field == "title" and anchor.matched_text == bundle.items[0].title[anchor.start : anchor.end]
    assert anchor.matched_text == "Benchmark reports"
    assert any("neutrality and retrieval usefulness are not certified" in item for item in result.limitations)


@pytest.mark.asyncio
async def test_uncited_evidence_cannot_supply_the_query_anchor() -> None:
    execution = ModelExecution()
    config = fixture_config()
    config.irritator.sources = ["hackernews"]
    bundle = _bundle(config)
    response = _queries(anchor=bundle.items[1].title)
    model = AsyncMock(side_effect=[(json.dumps(_narrative(bundle)), {}), (json.dumps(response), {})])
    with (
        patch("digest.irritator.evidence_stage.complete", model),
        patch("digest.irritator.evidence_stage.search_hackernews", AsyncMock(return_value=[])) as search,
    ):
        async with _offline_client() as client:
            result = await run_evidence_irritator(bundle, config, client, execution=execution)
    assert result.status == "empty" and result.query_anchor is None and len(result.source_attempts) == 1
    assert model.await_count == 2
    assert next(item for item in result.diagnostics if item.stage == "queries").status == "complete"
    assert search.await_args is not None and search.await_args.args[0] == bundle.items[1].title


@pytest.mark.asyncio
async def test_query_anchor_binds_actual_full_source_qualification_context(tmp_path: Path) -> None:
    execution = ModelExecution()
    config = fixture_config()
    config.irritator.sources = ["hackernews"]
    rss = _bundle(config)
    source = _full_source_evidence(tmp_path, rss)
    cited, qualification = source.items
    narrative = _narrative(source)
    narrative["narratives"][0]["quotes"][cited.evidence_id] = cited.excerpt
    model = AsyncMock(
        side_effect=[
            (json.dumps(narrative), {}),
            (json.dumps(_queries(anchor="trial deployment")), {}),
        ]
    )
    with (
        patch("digest.irritator.evidence_stage.complete", model),
        patch("digest.source_admission.count_gpt_input", return_value=1000),
        patch("digest.irritator.evidence_stage.search_hackernews", AsyncMock(return_value=[])),
    ):
        async with _offline_client() as client:
            result = await run_evidence_irritator(rss, config, client, source_evidence=source, execution=execution)
    assert result.status == "empty" and model.await_count == 2
    anchor = result.query_anchor
    assert anchor is not None and anchor.evidence_bundle_id == source.bundle_id != rss.bundle_id
    assert anchor.evidence_id == qualification.evidence_id and anchor.field == "excerpt"
    assert qualification.excerpt[anchor.start : anchor.end] == anchor.matched_text == "trial deployment"
    assert result.narratives[0].evidence_ids == [cited.evidence_id]


@pytest.mark.asyncio
async def test_exact_cited_url_is_not_ranked_as_external_evidence() -> None:
    execution = ModelExecution()
    config = fixture_config()
    config.irritator.sources = ["devto"]
    bundle = _bundle(config)
    cited_url = bundle.items[0].url
    other_document = "https://example.com/another-document"
    description = "  Observed benefit only in a controlled trial.\nOutside that scope, results are unknown.  "
    raw = [
        make_signal(url=url, title="Deployment limitations", snippet=description)
        for url in (
            cited_url,
            other_document,
            "https://another.example/evidence",
        )
    ]
    ranking = _ranking(other_document)
    ranking["rankings"][0]["quote_id"] = _ranking_signal_payload(raw[1])["snippet"][0]["id"]
    model = AsyncMock(
        side_effect=[
            (json.dumps(_narrative(bundle)), {}),
            (json.dumps(_queries()), {}),
            (json.dumps(ranking), {}),
        ]
    )
    requests: list[httpx.Request] = []

    def search(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        assert request.url.host == "dev.to" and request.url.path == "/api/articles/search"
        return httpx.Response(
            200,
            json=[
                {
                    "url": item.url,
                    "title": item.title,
                    "description": item.snippet,
                    "published_at": "2026-10-08T10:00:00Z",
                }
                for item in raw
            ],
        )

    with patch("digest.irritator.evidence_stage.complete", model):
        async with httpx.AsyncClient(transport=httpx.MockTransport(search)) as client:
            result = await run_evidence_irritator(bundle, config, client, execution=execution)
    assert result.status == "complete" and model.await_count == 3
    assert len(requests) == 1
    assert result.excluded_cited_source_urls == [cited_url]
    ranking_payload = json.loads(model.await_args_list[2].args[1][1]["content"])
    assert {item["url"] for item in ranking_payload["signals"]} == {other_document, "https://another.example/evidence"}
    assert result.ranked_signals[0].signal.url == other_document
    assert result.ranked_signals[0].quote == description
    assert result.ranked_signals[0].signal.source_name == "devto"
    assert result.ranking_audit is not None
    assert all(
        candidate.signal.snippet == description and candidate.query_indices == [0]
        for candidate in result.ranking_audit.candidates
    )
    validation = next(item for item in result.diagnostics if item.stage == "validation")
    assert (validation.input_count, validation.output_count, validation.omitted_count) == (3, 2, 1)
    assert result.source_attempts[0].result_count == 3


@pytest.mark.asyncio
async def test_verified_final_url_exclusion_preserves_counts_and_different_documents(tmp_path: Path) -> None:
    execution = ModelExecution()
    config = fixture_config()
    config.irritator.sources = ["hackernews"]
    rss = _bundle(config)
    final_url = "https://provider.example/canonical-announcement"
    source = _full_source_evidence(tmp_path, rss, final_url=final_url)
    cited = source.items[0]
    other_document = "https://provider.example/followup-document"
    raw = [
        make_signal(url=url, title="Deployment limitations")
        for url in (
            cited.url,
            cited.url,
            final_url,
            other_document,
        )
    ]
    narrative = _narrative(source)
    narrative["narratives"][0]["quotes"][cited.evidence_id] = cited.excerpt
    model = AsyncMock(
        side_effect=[
            (json.dumps(narrative), {}),
            (json.dumps(_queries(anchor="rollout")), {}),
            (json.dumps(_ranking(other_document)), {}),
        ]
    )
    with (
        patch("digest.irritator.evidence_stage.complete", model),
        patch("digest.source_admission.count_gpt_input", return_value=1000),
        patch("digest.irritator.evidence_stage.search_hackernews", AsyncMock(return_value=raw)),
    ):
        async with _offline_client() as client:
            result = await run_evidence_irritator(rss, config, client, source_evidence=source, execution=execution)
    assert result.status == "complete" and model.await_count == 3
    assert result.excluded_cited_source_urls == sorted([cited.url, final_url])
    ranking_payload = json.loads(model.await_args_list[2].args[1][1]["content"])
    assert [item["url"] for item in ranking_payload["signals"]] == [other_document]
    validation = next(item for item in result.diagnostics if item.stage == "validation")
    assert (validation.input_count, validation.output_count, validation.omitted_count) == (4, 1, 3)
    assert result.source_attempts[0].result_count == 4


@pytest.mark.asyncio
async def test_only_self_source_hits_skip_ranking_with_explicit_exclusion() -> None:
    execution = ModelExecution()
    config = fixture_config()
    config.irritator.sources = ["hackernews"]
    bundle = _bundle(config)
    cited_url = bundle.items[0].url
    model = AsyncMock(side_effect=[(json.dumps(_narrative(bundle)), {}), (json.dumps(_queries()), {})])
    with (
        patch("digest.irritator.evidence_stage.complete", model),
        patch(
            "digest.irritator.evidence_stage.search_hackernews",
            AsyncMock(
                return_value=[
                    make_signal(url=cited_url),
                ]
            ),
        ) as search,
    ):
        async with _offline_client() as client:
            result = await run_evidence_irritator(bundle, config, client, execution=execution)
    assert result.status == "empty" and model.await_count == 2 and search.await_count == 1
    assert result.excluded_cited_source_urls == [cited_url] and not result.ranked_signals
    assert next(item for item in result.diagnostics if item.stage == "ranking").status == "not_run"
    assert any("repeat known cited sources" in limitation for limitation in result.limitations)
    assert "not confirmation" in result.coverage


@pytest.mark.asyncio
async def test_model_text_follows_the_configured_route() -> None:
    from dataclasses import replace as _replace
    from unittest.mock import AsyncMock as _AsyncMock
    from unittest.mock import MagicMock as _MagicMock
    from unittest.mock import patch as _patch

    from digest.irritator.evidence_stage import StageDiagnostic, _model_text
    from digest.llm import LLMRole

    config = fixture_config()
    config.irritator = _replace(config.irritator, route="primary")
    diagnostic = StageDiagnostic("narrative")
    complete = _AsyncMock(return_value=("{}", {}))
    with _patch("digest.irritator.evidence_stage.complete", complete):
        await _model_text(diagnostic, LLMRole.EXTRACT_NARRATIVES, "x", {}, config, execution=_MagicMock())
    override = complete.call_args.kwargs["provider_override"]
    assert (override.name, override.model) == (config.review.primary.provider, config.review.primary.model)
    assert (diagnostic.provider, diagnostic.model) == (override.name, override.model)
