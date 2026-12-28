"""Tests for blueprint evolution text-list merging."""

from omnix_cli.blueprint.evolution import _merge_text_lists, evolve_blueprint
from omnix_cli.schemas.blueprint import ProjectBlueprint


def test_merge_text_lists_normalizes_spacing_and_case() -> None:
    existing = ["  Read only  ", "", "Offline"]
    proposed = ["read   ONLY", "  ", "Fast startup"]

    merged = _merge_text_lists(existing, proposed)

    assert merged == ["Read only", "Offline", "Fast startup"]
    assert existing == ["  Read only  ", "", "Offline"]
    assert proposed == ["read   ONLY", "  ", "Fast startup"]


def test_merge_text_lists_keeps_distinct_phrase_separate() -> None:
    existing = ["Read only"]
    proposed = ["Read only mode", " read   ONLY "]

    merged = _merge_text_lists(existing, proposed)

    assert merged == ["Read only", "Read only mode"]
    assert existing == ["Read only"]
    assert proposed == ["Read only mode", " read   ONLY "]


def test_evolve_blueprint_normalizes_assumptions() -> None:
    existing = ProjectBlueprint(assumptions=["  Read only  ", "", "Offline"])
    proposed = ProjectBlueprint(
        assumptions=["read   ONLY", "  ", "Fast startup", "Read only mode"]
    )
    existing_assumptions = list(existing.assumptions)
    proposed_assumptions = list(proposed.assumptions)

    evolved = evolve_blueprint(existing, proposed)

    assert evolved.assumptions == [
        "Read only",
        "Offline",
        "Fast startup",
        "Read only mode",
    ]
    assert existing.assumptions == existing_assumptions
    assert proposed.assumptions == proposed_assumptions
