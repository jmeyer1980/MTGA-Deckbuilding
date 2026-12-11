#!/usr/bin/env python3
"""Unit tests for scripts/trustworthiness_report.py — M4 acceptance criteria.

Tests collection_health, categorize_error, load_pool, and validate_decks
using synthetic pool data so no live Scryfall calls or Player.log are needed.
"""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

from trustworthiness_report import (
    categorize_error,
    collection_health,
    load_pool,
    validate_decks,
)


def make_entry(qty=1, standard="legal", competitivebrawl="legal",
               standardbrawl="legal", rarity="rare"):
    return {
        "qty": qty,
        "standard": standard,
        "competitivebrawl": competitivebrawl,
        "standardbrawl": standardbrawl,
        "rarity": rarity,
    }


def write_pool(pool, missing=None):
    """Write a temporary pool.json and return its path."""
    fd, path = tempfile.mkstemp(suffix=".json", prefix="test_pool_")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump({"pool": pool, "missing": missing or []}, fh)
    return path


def test_load_pool_missing_file():
    pool, missing = load_pool("/nonexistent/pool.json")
    assert pool is None
    assert missing == []


def test_load_pool_existing_file():
    pool = {"Sol Ring": make_entry(qty=2), "Lightning Bolt": make_entry()}
    path = write_pool(pool)
    try:
        loaded, missing = load_pool(path)
        assert "Sol Ring" in loaded
        assert loaded["Sol Ring"]["qty"] == 2
        assert missing == []
    finally:
        os.remove(path)


def test_collection_health_counts_banned_owned():
    pool = {
        "Heartfire Hero": make_entry(qty=1, standard="banned"),
        "Hopeless Nightmare": make_entry(qty=0, standard="banned"),
        "Sorcerous Spyglass": make_entry(qty=1, competitivebrawl="banned"),
        "Island": make_entry(),
        "Lightning Bolt": make_entry(),
    }
    path = write_pool(pool)
    try:
        loaded, _ = load_pool(path)
        health = collection_health(loaded, [])
        assert health["distinct_cards"] == 5
        assert health["total_copies"] == 4
        assert health["standard_legal"] == 3
        assert health["standard_banned_owned"] == ["Heartfire Hero"]
        assert health["standard_banned_unowned"] == ["Hopeless Nightmare"]
        assert health["competitive_brawl_banned_owned"] == ["Sorcerous Spyglass"]
    finally:
        os.remove(path)


def test_categorize_error():
    assert categorize_error("BANNED in standard: Black Lotus") == "banned"
    assert categorize_error("Not legal in standard: Card (not legal)") == "illegal"
    assert categorize_error("Unresolved card names: No Such Card") == "unresolved"
    assert categorize_error("Not enough wildcards: 2 more rare") == "wildcard"
    assert categorize_error("Singleton violation: 2 x Island") == "singleton"
    assert categorize_error("More than 4 copies: 5 x Lightning Bolt") == "four_of"
    assert categorize_error("Colour identity: Card adds {R} outside commander") == "color_identity"
    assert categorize_error("Commander must be a legendary creature: X") == "commander"
    assert categorize_error("Some random error message") == "other"


def test_validate_decks_missing_file():
    results, aggregate = validate_decks(["/nonexistent/deck.txt"])
    assert aggregate["total"] == 1
    assert aggregate["legal"] == 0
    assert aggregate["missing"] == 1
    assert results[0]["ok"] is False
    assert results[0]["error"] == "missing file"


def test_validate_decks_no_matches():
    results, aggregate = validate_decks(["/nonexistent/*.txt"])
    assert aggregate["total"] == 1
    assert results[0]["ok"] is False


if __name__ == "__main__":
    import pytest
    sys.exit(pytest.main([__file__, "-v"]))
