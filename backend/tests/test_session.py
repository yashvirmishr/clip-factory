"""What the app remembers between launches.

The failure this guards against is concrete: the workspace selection used to
live in localStorage, and the same install is reachable as localhost, 127.0.0.1
and the desktop shell - so each origin greeted the user as though the app were
brand new. These tests pin the server-side memory that replaced it.
"""

from __future__ import annotations

from clipper import session


def test_a_first_launch_has_no_source(clean_db):
    state = session.load()
    assert state["source_id"] == ""
    assert state["preferences"]["clips_per_source"] == 10


def test_a_saved_source_survives_a_reload(clean_db):
    session.save({"source_id": "abc123"})
    assert session.load()["source_id"] == "abc123"


def test_preferences_merge_rather_than_replace(clean_db):
    session.save({"preferences": {"target_platform": "tiktok"}})
    session.save({"preferences": {"clips_per_source": 5}})
    prefs = session.load()["preferences"]
    assert prefs["target_platform"] == "tiktok"
    assert prefs["clips_per_source"] == 5


def test_unknown_keys_are_not_stored(clean_db):
    # A stray key from an older client would otherwise persist forever.
    session.save({"source_id": "x", "nonsense": 1})
    assert "nonsense" not in session.load()


def test_an_unknown_preference_is_ignored(clean_db):
    session.save({"preferences": {"made_up": "yes"}})
    assert "made_up" not in session.load()["preferences"]


def test_a_corrupt_payload_reads_as_empty_rather_than_crashing(clean_db):
    from clipper import db

    db.set_state(session.KEY, ["not", "a", "dict"])
    assert session.load()["source_id"] == ""


def test_a_future_schema_reads_as_empty(clean_db):
    from clipper import db

    db.set_state(session.KEY, {"schema": 99, "source_id": "stale"})
    assert session.load()["source_id"] == ""


def test_remembering_a_deleted_source_clears_it(clean_db):
    """A removed source would otherwise send the next launch to a dead id."""
    session.save({"source_id": "gone"})
    session.remember_existing("other")
    assert session.load()["source_id"] == ""
