"""Tests for blocklist filtering (src/filters.py)."""

from __future__ import annotations

import pytest

from digest.config import SourceConfig
from digest.domain.editorial import candidate_policy
from digest.filters import is_blocked


def test_blocked_when_keyword_present() -> None:
    assert is_blocked("Trump signs new bill", ["trump", "election"]) is True


def test_not_blocked_when_no_keyword() -> None:
    assert is_blocked("Kubernetes 1.30 released", ["trump", "election"]) is False


def test_case_insensitive() -> None:
    assert is_blocked("ELECTION results are in", ["election"]) is True
    assert is_blocked("election", ["ELECTION"]) is True


def test_empty_blocklist_never_blocks() -> None:
    assert is_blocked("anything goes", []) is False


def test_empty_text_not_blocked() -> None:
    assert is_blocked("", ["trump"]) is False


def test_keyword_matches_whole_words_only() -> None:
    assert is_blocked("trumpeter plays jazz", ["trump"]) is False
    assert is_blocked("Esports league opens a new season", ["sports"]) is False
    assert is_blocked("Sports results from the weekend", ["sports"]) is True
    assert is_blocked("Weekend sports.", ["SPORTS"]) is True


def test_whole_word_keyword_still_blocks_its_own_word_in_every_context() -> None:
    # The rule narrows substring matches only; a blocked word stays blocked.
    assert is_blocked("Celebrity culture and the art market", ["celebrity"]) is True
    assert is_blocked("Celebrities on the red carpet", ["celebrity"]) is False


def test_trailing_star_matches_a_word_prefix() -> None:
    assert is_blocked("Sportsman of the year", ["sport*"]) is True
    assert is_blocked("Sport news", ["sport*"]) is True
    assert is_blocked("Esports finals", ["sport*"]) is False
    assert is_blocked("Celebrities on the red carpet", ["celebrit*"]) is True


def test_cyrillic_keywords_use_word_boundaries() -> None:
    assert is_blocked("Перевыборов не будет", ["выборов"]) is False
    assert is_blocked("ВЫБОРОВ не будет", ["выборов"]) is True
    assert is_blocked("Выборы в парламент", ["выбор*"]) is True


def test_keywords_with_punctuation_are_literal() -> None:
    assert is_blocked("Why C++ still matters", ["c++"]) is True
    assert is_blocked("C, C++ and Rust", ["c."]) is False


def test_blank_and_bare_star_keywords_are_ignored() -> None:
    assert is_blocked("anything goes", ["", "  ", "*"]) is False
    assert is_blocked("trump wins", ["", " trump "]) is True


def test_keyword_with_spaces() -> None:
    assert is_blocked("breaking news today", ["breaking news"]) is True


def test_unicode_keyword() -> None:
    assert is_blocked("Новости выборов сегодня", ["выборов"]) is True


def test_single_char_keyword() -> None:
    assert is_blocked("plan a b", ["a"]) is True
    assert is_blocked("abc", ["a"]) is False


def test_match_rule_is_part_of_the_eligibility_policy(monkeypatch: pytest.MonkeyPatch) -> None:
    sources = [SourceConfig(name="A", url="https://a.example/feed", category="Tech", enabled=True)]
    current = candidate_policy.eligibility_policy(sources, ["sports"])
    monkeypatch.setattr(candidate_policy, "BLOCKLIST_MATCH_RULE", "substring")
    assert candidate_policy.eligibility_policy(sources, ["sports"]) != current
