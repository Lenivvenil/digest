"""Publication-only rendering policies, separate from canonical editorial evidence."""

from typing import Any


def publication_language(config: Any) -> str:
    """Static reader copy follows the target even when generated prose falls back."""
    translation = getattr(config, "translation", None)
    if getattr(translation, "enabled", False):
        return str(getattr(translation, "target_language", "en"))
    return str(getattr(getattr(config, "radar", None), "language", "en"))


def translated_overview_basis(language: str) -> str:
    """Lead that accompanies a translation status line in the compact reader notice."""
    return "Автоматический обзор RSS-выдержек. " if language == "ru" else "Automated overview of RSS excerpts. "
