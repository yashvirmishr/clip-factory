from fastapi.testclient import TestClient

from clipper import db
from clipper.api import app


def test_tour_seen_is_app_data_not_browser_state():
    """A second origin (or a new browser profile) must still see it."""
    previous = db.get_state("tour_seen", False)
    try:
        with TestClient(app) as client:
            db.set_state("tour_seen", False)
            assert client.get("/api/onboarding").json() == {"tour_seen": False}
            assert client.post("/api/onboarding", json={"seen": True}).json() == {
                "tour_seen": True
            }
            with TestClient(app) as other:
                assert other.get("/api/onboarding").json() == {"tour_seen": True}
    finally:
        db.set_state("tour_seen", previous)
