"""Tests for configuration loading and validation (src/config.py v2)."""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from digest.config import (
    Config,
    DiscoveryConfig,
    LLMConfig,
    load_config,
)


def _write_config(tmp_path: Path, content: str) -> str:
    cfg = tmp_path / "config.yaml"
    cfg.write_text(textwrap.dedent(content), encoding="utf-8")
    return str(cfg)


MINIMAL_CONFIG = """
    llm:
      providers:
        - name: groq
          model: llama-3.3-70b-versatile
          role: [summarize]
    sources:
      - name: Test Feed
        url: https://example.com/feed
        category: Test
        enabled: true
"""


def test_defaults_applied(tmp_path: Path) -> None:
    cfg_path = _write_config(tmp_path, MINIMAL_CONFIG)
    config = load_config(cfg_path)

    assert isinstance(config, Config)
    assert isinstance(config.llm, LLMConfig)
    assert len(config.llm.providers) == 1
    assert config.llm.providers[0].name == "groq"
    assert config.llm.providers[0].model == "llama-3.3-70b-versatile"
    assert config.llm.providers[0].role == ["summarize"]
    assert len(config.sources) == 1
    assert config.sources[0].name == "Test Feed"

    assert config.radar.language == "ru"
    assert config.radar.max_articles_per_category == 5
    assert config.radar.summary_style == "analytical"
    assert config.radar.perspectives is False
    assert config.irritator.max_narratives == 5
    assert config.irritator.min_signal_score == 5
    assert config.telegram.enabled is True
    assert config.telegram.split_messages is True
    assert config.obsidian.enabled is True
    assert config.obsidian.output_dir == "digests"
    assert config.filters.blocklist_keywords == []
    assert config.discovery.exploration_areas == [
        "fintech/banking/architecture",
        "science",
        "society/institutions",
        "history/culture",
        "environment",
        "design",
    ]


def test_discovery_configuration_does_not_change_professional_sources(tmp_path: Path) -> None:
    path = _write_config(
        tmp_path, textwrap.dedent(MINIMAL_CONFIG) + "\ndiscovery:\n  exploration_areas: ['  history  ', 'biology']\n"
    )
    config = load_config(path)
    assert config.discovery.exploration_areas == ["history", "biology"]
    assert config.sources[0].category == "Test"
    assert config.sources[0].priority == 3
    config.discovery.exploration_areas.append("art")
    assert "art" not in DiscoveryConfig().exploration_areas


@pytest.mark.parametrize(
    "value",
    [
        "[]",
        "science",
        "[null]",
        "['  ']",
        "[science, SCIENCE]",
        "['" + "a" * 81 + "']",
        "[" + ",".join(str(n) for n in range(17)) + "]",
    ],
)
def test_discovery_configuration_rejects_invalid_areas(tmp_path: Path, value: str) -> None:
    path = _write_config(tmp_path, textwrap.dedent(MINIMAL_CONFIG) + f"\ndiscovery:\n  exploration_areas: {value}\n")
    with pytest.raises(ValueError, match="discovery.exploration_areas"):
        load_config(path)


def test_provider_roles(tmp_path: Path) -> None:
    cfg_path = _write_config(
        tmp_path,
        """
        llm:
          providers:
            - name: groq
              model: llama
              role: [summarize, extract_narratives]
            - name: gemini
              model: gemini-2.5-flash
              role: [generate_queries, rank_signals]
            - name: deepseek
              model: deepseek-chat
              role: [fallback]
        sources:
          - name: Feed
            url: https://example.com/feed
            category: Tech
            enabled: true
    """,
    )
    config = load_config(cfg_path)
    assert len(config.llm.providers) == 3
    assert config.llm.providers[0].role == ["summarize", "extract_narratives"]
    assert config.llm.providers[2].role == ["fallback"]


def test_irritator_custom_config(tmp_path: Path) -> None:
    cfg_path = _write_config(
        tmp_path,
        """
        llm:
          providers:
            - name: groq
              model: llama
              role: [summarize]
        irritator:
          max_narratives: 3
          queries_per_narrative: 2
          top_signals: 5
          min_signal_score: 8
          sources: [hackernews, arxiv]
          reddit_subreddits: [python, rust]
        sources:
          - name: Feed
            url: https://example.com/feed
            category: Tech
            enabled: true
    """,
    )
    config = load_config(cfg_path)
    assert config.irritator.max_narratives == 3
    assert config.irritator.queries_per_narrative == 2
    assert config.irritator.top_signals == 5
    assert config.irritator.min_signal_score == 8
    assert config.irritator.sources == ["hackernews", "arxiv"]
    assert config.irritator.reddit_subreddits == ["python", "rust"]
    assert config.irritator.check_liveness is False


def test_irritator_check_liveness_true(tmp_path: Path) -> None:
    cfg_path = _write_config(
        tmp_path,
        """
        llm:
          providers:
            - name: groq
              model: llama
              role: [fallback]
        irritator:
          check_liveness: true
        sources:
          - name: Feed
            url: https://example.com/feed
            category: Tech
            enabled: true
    """,
    )
    config = load_config(cfg_path)
    assert config.irritator.check_liveness is True


def test_irritator_check_liveness_invalid(tmp_path: Path) -> None:
    cfg_path = _write_config(
        tmp_path,
        """
        llm:
          providers:
            - name: groq
              model: llama
              role: [fallback]
        irritator:
          check_liveness: "yes"
        sources:
          - name: Feed
            url: https://example.com/feed
            category: Tech
            enabled: true
    """,
    )
    with pytest.raises(ValueError, match="check_liveness"):
        load_config(cfg_path)


def test_filters_and_delivery(tmp_path: Path) -> None:
    cfg_path = _write_config(
        tmp_path,
        """
        llm:
          providers:
            - name: groq
              model: llama
              role: [fallback]
        filters:
          blocklist_keywords: [trump, election, sports]
        telegram:
          enabled: false
          split_messages: false
        obsidian:
          enabled: false
          output_dir: my_notes
        sources:
          - name: Feed
            url: https://example.com/feed
            category: Tech
            enabled: true
    """,
    )
    config = load_config(cfg_path)
    assert config.filters.blocklist_keywords == ["trump", "election", "sports"]
    assert config.telegram.enabled is False
    assert config.telegram.split_messages is False
    assert config.obsidian.enabled is False
    assert config.obsidian.output_dir == "my_notes"


@pytest.mark.parametrize("section", ["telegram", "obsidian"])
def test_quoted_false_delivery_flag_is_rejected(tmp_path: Path, section: str) -> None:
    path = _write_config(tmp_path, textwrap.dedent(MINIMAL_CONFIG) + f'\n{section}: {{enabled: "false"}}\n')
    with pytest.raises(ValueError, match=f"'enabled' in section '{section}' must be a boolean"):
        load_config(path)


@pytest.mark.parametrize("value", ["null", "0"])
def test_present_nonboolean_delivery_flag_is_not_an_omitted_default(tmp_path: Path, value: str) -> None:
    path = _write_config(tmp_path, textwrap.dedent(MINIMAL_CONFIG) + f"\ntelegram: {{enabled: {value}}}\n")
    with pytest.raises(ValueError, match="must be a boolean"):
        load_config(path)


def test_delivery_sections_without_enabled_keep_defaults(tmp_path: Path) -> None:
    path = _write_config(tmp_path, textwrap.dedent(MINIMAL_CONFIG) + "\ntelegram: {}\nobsidian: {}\n")
    config = load_config(path)
    assert config.telegram.enabled is True
    assert config.obsidian.enabled is True


def test_source_fields(tmp_path: Path) -> None:
    cfg_path = _write_config(
        tmp_path,
        """
        llm:
          providers:
            - name: groq
              model: llama
              role: [summarize]
        sources:
          - name: High Priority Feed
            url: https://example.com/feed
            category: Architecture
            enabled: true
            priority: 5
            recency_hours: 168
          - name: Disabled Feed
            url: https://example.org/rss
            category: Cloud
            enabled: false
    """,
    )
    config = load_config(cfg_path)
    assert len(config.sources) == 2
    assert config.sources[0].priority == 5
    assert config.sources[0].recency_hours == 168
    assert config.sources[1].enabled is False
    assert config.sources[1].priority == 3  # default
    assert config.sources[1].recency_hours == 24  # default


def test_enabled_sources_property(tmp_path: Path) -> None:
    cfg_path = _write_config(
        tmp_path,
        """
        llm:
          providers:
            - name: groq
              model: llama
              role: [summarize]
        sources:
          - name: Active
            url: https://example.com/feed
            category: Tech
            enabled: true
          - name: Inactive
            url: https://example.org/feed
            category: Tech
            enabled: false
    """,
    )
    config = load_config(cfg_path)
    assert len(config.enabled_sources) == 1
    assert config.enabled_sources[0].name == "Active"


# ---------------------------------------------------------------------------
# Error paths
# ---------------------------------------------------------------------------


def test_missing_llm_section(tmp_path: Path) -> None:
    cfg_path = _write_config(
        tmp_path,
        """
        sources:
          - name: Feed
            url: https://example.com/feed
            category: Tech
            enabled: true
    """,
    )
    with pytest.raises(ValueError, match="llm"):
        load_config(cfg_path)


def test_invalid_provider_name(tmp_path: Path) -> None:
    cfg_path = _write_config(
        tmp_path,
        """
        llm:
          providers:
            - name: invalidprovider
              model: some-model
              role: [summarize]
        sources:
          - name: Feed
            url: https://example.com/feed
            category: Tech
            enabled: true
    """,
    )
    with pytest.raises(ValueError, match="invalidprovider"):
        load_config(cfg_path)


def test_invalid_role(tmp_path: Path) -> None:
    cfg_path = _write_config(
        tmp_path,
        """
        llm:
          providers:
            - name: groq
              model: llama
              role: [summarize, invalid_role]
        sources:
          - name: Feed
            url: https://example.com/feed
            category: Tech
            enabled: true
    """,
    )
    with pytest.raises(ValueError, match="invalid_role"):
        load_config(cfg_path)


def test_no_summarize_or_fallback_role(tmp_path: Path) -> None:
    cfg_path = _write_config(
        tmp_path,
        """
        llm:
          providers:
            - name: groq
              model: llama
              role: [generate_queries]
        sources:
          - name: Feed
            url: https://example.com/feed
            category: Tech
            enabled: true
    """,
    )
    with pytest.raises(ValueError, match="summarize.*fallback|fallback.*summarize"):
        load_config(cfg_path)


def test_duplicate_provider(tmp_path: Path) -> None:
    cfg_path = _write_config(
        tmp_path,
        """
        llm:
          providers:
            - name: groq
              model: llama
              role: [summarize]
            - name: groq
              model: llama2
              role: [fallback]
        sources:
          - name: Feed
            url: https://example.com/feed
            category: Tech
            enabled: true
    """,
    )
    with pytest.raises(ValueError, match="[Dd]uplicate"):
        load_config(cfg_path)


def test_invalid_radar_language(tmp_path: Path) -> None:
    cfg_path = _write_config(
        tmp_path,
        """
        llm:
          providers:
            - name: groq
              model: llama
              role: [summarize]
        radar:
          language: fr
        sources:
          - name: Feed
            url: https://example.com/feed
            category: Tech
            enabled: true
    """,
    )
    with pytest.raises(ValueError, match="fr"):
        load_config(cfg_path)


def test_invalid_summary_style(tmp_path: Path) -> None:
    cfg_path = _write_config(
        tmp_path,
        """
        llm:
          providers:
            - name: groq
              model: llama
              role: [summarize]
        radar:
          summary_style: verbose
        sources:
          - name: Feed
            url: https://example.com/feed
            category: Tech
            enabled: true
    """,
    )
    with pytest.raises(ValueError, match="verbose"):
        load_config(cfg_path)


def test_invalid_irritator_source(tmp_path: Path) -> None:
    cfg_path = _write_config(
        tmp_path,
        """
        llm:
          providers:
            - name: groq
              model: llama
              role: [summarize]
        irritator:
          sources: [hackernews, twitter]
        sources:
          - name: Feed
            url: https://example.com/feed
            category: Tech
            enabled: true
    """,
    )
    with pytest.raises(ValueError, match="twitter"):
        load_config(cfg_path)


def test_irritator_signal_score_out_of_range(tmp_path: Path) -> None:
    cfg_path = _write_config(
        tmp_path,
        """
        llm:
          providers:
            - name: groq
              model: llama
              role: [summarize]
        irritator:
          min_signal_score: 11
        sources:
          - name: Feed
            url: https://example.com/feed
            category: Tech
            enabled: true
    """,
    )
    with pytest.raises(ValueError, match="11"):
        load_config(cfg_path)


def test_missing_sources(tmp_path: Path) -> None:
    cfg_path = _write_config(
        tmp_path,
        """
        llm:
          providers:
            - name: groq
              model: llama
              role: [summarize]
    """,
    )
    with pytest.raises(ValueError, match="sources"):
        load_config(cfg_path)


def test_empty_sources(tmp_path: Path) -> None:
    cfg_path = _write_config(
        tmp_path,
        """
        llm:
          providers:
            - name: groq
              model: llama
              role: [summarize]
        sources: []
    """,
    )
    with pytest.raises(ValueError):
        load_config(cfg_path)


def test_invalid_url_scheme(tmp_path: Path) -> None:
    cfg_path = _write_config(
        tmp_path,
        """
        llm:
          providers:
            - name: groq
              model: llama
              role: [summarize]
        sources:
          - name: Bad Feed
            url: ftp://example.com/feed
            category: Tech
            enabled: true
    """,
    )
    with pytest.raises(ValueError, match="[Uu]RL|scheme"):
        load_config(cfg_path)


def test_priority_out_of_range(tmp_path: Path) -> None:
    cfg_path = _write_config(
        tmp_path,
        """
        llm:
          providers:
            - name: groq
              model: llama
              role: [summarize]
        sources:
          - name: Feed
            url: https://example.com/feed
            category: Tech
            enabled: true
            priority: 6
    """,
    )
    with pytest.raises(ValueError, match="priority"):
        load_config(cfg_path)


def test_duplicate_source_name(tmp_path: Path) -> None:
    cfg_path = _write_config(
        tmp_path,
        """
        llm:
          providers:
            - name: groq
              model: llama
              role: [summarize]
        sources:
          - name: Same Feed
            url: https://example.com/feed
            category: Tech
            enabled: true
          - name: Same Feed
            url: https://example.org/feed
            category: Cloud
            enabled: true
    """,
    )
    with pytest.raises(ValueError, match="[Dd]uplicate"):
        load_config(cfg_path)


def test_file_not_found(tmp_path: Path) -> None:
    missing = tmp_path / "missing.yaml"
    with pytest.raises(FileNotFoundError) as exc:
        load_config(missing)
    assert str(exc.value) == (
        f"Config file not found: {missing.resolve()}. "
        "Create a separate runtime config from the disabled example; see "
        "https://github.com/Lenivvenil/digest/blob/main/docs/CONFIGURATION.md#runtime-configuration."
    )
    assert not missing.exists()


def test_invalid_yaml(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.yaml"
    cfg_path.write_text("key: [unclosed bracket", encoding="utf-8")
    with pytest.raises(ValueError, match="[Yy]AML|yaml"):
        load_config(str(cfg_path))


def test_non_mapping_yaml(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.yaml"
    cfg_path.write_text("- item1\n- item2\n", encoding="utf-8")
    with pytest.raises(ValueError, match="mapping"):
        load_config(str(cfg_path))


def test_effective_sources_filters_demoted(tmp_path: Path) -> None:
    """Config.effective_sources excludes sources marked demoted in cache."""
    from digest.source_scorer import SourceStateStore

    cfg_path = _write_config(
        tmp_path,
        """
        llm:
          providers:
            - name: groq
              model: llama-3.3-70b-versatile
              role: [summarize]
        sources:
          - name: GoodFeed
            url: https://example.com/feed
            category: Test
            enabled: true
          - name: DemotedFeed
            url: https://example.com/other
            category: Test
            enabled: true
    """,
    )
    config = load_config(cfg_path)

    store = SourceStateStore()
    store.mark_demoted("DemotedFeed")

    effective = config.effective_sources(store)
    assert len(effective) == 1
    assert effective[0].name == "GoodFeed"


def test_effective_sources_empty_state_same_as_enabled(tmp_path: Path) -> None:
    """With empty cache, effective_sources equals enabled_sources."""
    from digest.source_scorer import SourceStateStore

    cfg_path = _write_config(tmp_path, MINIMAL_CONFIG)
    config = load_config(cfg_path)

    store = SourceStateStore()
    assert config.effective_sources(store) == config.enabled_sources


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("max_concurrent_requests", 0),
        ("max_concurrent_requests", 21),
        ("max_retries", -1),
        ("max_retries", 4),
        ("min_request_interval_seconds", -1),
        ("min_request_interval_seconds", float("nan")),
        ("retry_max_wait_seconds", float("inf")),
        ("retry_max_wait_seconds", 301),
    ],
)
def test_invalid_llm_limits_rejected(key: str, value: object) -> None:
    from digest.config import _load_llm_limits

    with pytest.raises(ValueError):
        _load_llm_limits({key: value})


def test_llm_limits_preserve_optional_defaults() -> None:
    from digest.config import _load_llm_limits

    assert _load_llm_limits({}) == {
        "max_concurrent_requests": 4,
        "max_retries": 0,
        "min_request_interval_seconds": 0.0,
        "retry_max_wait_seconds": 60.0,
    }


@pytest.mark.parametrize("telegram", [{"required": "true"}, {"required": True, "enabled": False}])
def test_required_telegram_policy_rejects_invalid_config(telegram: dict) -> None:
    from digest.config import _load_telegram

    with pytest.raises(ValueError):
        _load_telegram({"telegram": telegram})


def test_required_telegram_policy_is_opt_in() -> None:
    from digest.config import _load_telegram

    assert not _load_telegram({}).required
    assert _load_telegram({"telegram": {"required": True}}).required


def test_telegram_vote_username_is_optional_and_cannot_change_link_destination() -> None:
    from digest.config import _load_telegram

    assert _load_telegram({}).bot_username == ""
    assert _load_telegram({"telegram": {"bot_username": "example_digest_bot"}}).bot_username == "example_digest_bot"
    for username in ["https://other.example/bot", "@example_digest_bot", "bot?start=other", None]:
        with pytest.raises(ValueError, match="bot_username"):
            _load_telegram({"telegram": {"bot_username": username}})


def test_compact_delivery_is_explicit_and_legacy_default_is_preserved(tmp_path: Path) -> None:
    assert load_config(_write_config(tmp_path, MINIMAL_CONFIG)).telegram.delivery_mode == "cards"
    cfg = _write_config(tmp_path, textwrap.dedent(MINIMAL_CONFIG) + "\ntelegram: {delivery_mode: compact}\n")
    assert load_config(cfg).telegram.delivery_mode == "compact"
    with pytest.raises(ValueError, match="delivery_mode"):
        cfg = _write_config(tmp_path, textwrap.dedent(MINIMAL_CONFIG) + "\ntelegram: {delivery_mode: arbitrary}\n")
        load_config(cfg)


def test_reading_brief_is_opt_in_and_uses_only_explicit_configured_routes(tmp_path: Path) -> None:
    import yaml

    base = yaml.safe_load(textwrap.dedent(MINIMAL_CONFIG))
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(base))
    assert not load_config(path).reading_brief.enabled
    base.update(
        {
            "radar": {"language": "en"},
            "review": {
                "enabled": True,
                "review_led_only": True,
                "primary": {"provider": "gemini", "model": "gemini-3.8-flash"},
            },
            "reading_brief": {"enabled": True, "provider": "gemini", "model": "gemini-3.8-flash"},
        }
    )
    path.write_text(yaml.safe_dump(base))
    loaded = load_config(path)
    settings = loaded.reading_brief
    assert settings.max_requests_per_run == 10 and settings.max_output_tokens == 2048
    assert (settings.provider, settings.model) == ("gemini", "gemini-3.8-flash")
    base["reading_brief"]["model"] = "unconfigured-model"
    path.write_text(yaml.safe_dump(base))
    with pytest.raises(ValueError, match="explicit existing"):
        load_config(path)
    base["reading_brief"]["model"] = "gemini-3.8-flash"
    base["review"].pop("primary")
    path.write_text(yaml.safe_dump(base))
    with pytest.raises(ValueError, match="explicit existing"):
        load_config(path)
    base["reading_brief"]["enabled"] = False
    path.write_text(yaml.safe_dump(base))
    assert not load_config(path).reading_brief.enabled


@pytest.mark.parametrize("setting,enabled", [("", False), ("{}", False), ("{enabled: false}", False),
                                            ("{enabled: true}", True)])
def test_synthesis_is_default_off_and_publication_defaults_on(tmp_path: Path, setting: str, enabled: bool) -> None:
    from digest.config import VALID_ROLES, SynthesisConfig

    suffix = "\nsynthesis: " + setting + "\n" if setting else ""
    path = _write_config(tmp_path, textwrap.dedent(MINIMAL_CONFIG) + suffix)
    assert load_config(path).synthesis == SynthesisConfig(enabled)
    assert "synthesize_evidence" not in VALID_ROLES


@pytest.mark.parametrize("setting", ["null", "[]", "true", '{enabled: "true"}', "{enabled: 1}",
                                     "{enabled: null}", "{enabled: true, provider: groq}",
                                     '{publish: "false"}', "{publish: 0}", "{publish: null}"])
def test_synthesis_rejects_non_boolean_or_extra_settings(tmp_path: Path, setting: str) -> None:
    path = _write_config(tmp_path, textwrap.dedent(MINIMAL_CONFIG) + "\nsynthesis: " + setting + "\n")
    with pytest.raises(ValueError, match="synthesis"):
        load_config(path)


@pytest.mark.parametrize("enabled", [False, True])
@pytest.mark.parametrize("publish", [False, True])
def test_synthesis_publication_is_a_separate_strict_boolean(tmp_path: Path, enabled: bool, publish: bool) -> None:
    from digest.config import SynthesisConfig

    setting = f"\nsynthesis: {{enabled: {str(enabled).lower()}, publish: {str(publish).lower()}}}\n"
    path = _write_config(tmp_path, textwrap.dedent(MINIMAL_CONFIG) + setting)
    assert load_config(path).synthesis == SynthesisConfig(enabled, publish)


@pytest.mark.parametrize("route,expected", [(None, "secondary"), ("secondary", "secondary"), ("primary", "primary")])
def test_irritator_route_picks_the_review_model(tmp_path: Path, route: str | None, expected: str) -> None:
    line = f"\n          route: {route}" if route else ""
    cfg_path = _write_config(
        tmp_path,
        f"""
        llm:
          providers:
            - name: groq
              model: llama
              role: [fallback]
        irritator:
          top_signals: 3{line}
        sources:
          - name: Feed
            url: https://example.com/feed
            category: Tech
            enabled: true
    """,
    )
    config = load_config(cfg_path)
    assert config.irritator.route == expected
    assert config.irritator_model is getattr(config.review, expected)


def test_irritator_route_rejects_other_values(tmp_path: Path) -> None:
    cfg_path = _write_config(
        tmp_path,
        """
        llm:
          providers:
            - name: groq
              model: llama
              role: [fallback]
        irritator:
          route: tie_breaker
        sources:
          - name: Feed
            url: https://example.com/feed
            category: Tech
            enabled: true
    """,
    )
    with pytest.raises(ValueError, match="irritator.route"):
        load_config(cfg_path)
