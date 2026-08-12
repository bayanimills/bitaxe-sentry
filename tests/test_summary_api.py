import datetime
import os
import pathlib
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).parents[1] / "bitaxe_sentry"))
_TEST_DIR = tempfile.mkdtemp(prefix="sentry-summary-tests-")
os.environ["DB_PATH"] = str(pathlib.Path(_TEST_DIR) / "sentry.db")
os.environ["DB_DATA_DIR"] = _TEST_DIR

from sentry import db
from sentry.webapp import app

from fastapi.testclient import TestClient
from sqlmodel import Session


def _load_app():
    db.SQLModel.metadata.drop_all(db.engine)
    db.SQLModel.metadata.create_all(db.engine)
    return db, TestClient(app)


def test_summary_is_consistent_sanitized_and_aggregated():
    db, client = _load_app()
    now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    with Session(db.engine) as session:
        live = db.Miner(name="garage", endpoint="http://bitaxe.local")
        stale = db.Miner(name="shed", endpoint="http://secret-host")
        empty = db.Miner(name="new", endpoint="http://another-secret")
        session.add_all([live, stale, empty])
        session.commit()
        session.refresh(live)
        session.refresh(stale)
        session.add(db.Reading(
            miner_id=live.id, timestamp=now, hash_rate=1180.4,
            temperature=61.2, best_diff="1.25G", voltage=1.2,
            error_percentage=.3, response_time=84, vr_temp=72.8,
            fan_rpm=4820, fan_pct=72,
            pool_url="stratum+tcp://worker:password@secret.pool",
            using_fallback=False, best_session_diff="84.2M"))
        session.add(db.Reading(
            miner_id=stale.id, timestamp=now-datetime.timedelta(hours=1),
            hash_rate=1100, temperature=65, best_diff="900M"))
        session.commit()

    response = client.get("/api/v1/summary")
    assert response.status_code == 200
    payload = response.json()
    assert payload["stale_after_seconds"] == 45 * 60
    assert payload["totals"] == {
        "configured": 3, "online": 1, "offline": 2,
        "hash_rate_ghs": 1180.4,
    }
    assert set(payload["miners"][0]) == set(payload["miners"][2])
    assert payload["miners"][2]["hash_rate_ghs"] is None
    serialized = response.text
    assert "pool_url" not in serialized
    assert "password" not in serialized
    assert "endpoint" not in serialized


def test_summary_empty_database():
    _db, client = _load_app()
    payload = client.get("/api/v1/summary").json()
    assert payload["miners"] == []
    assert payload["totals"] == {
        "configured": 0, "online": 0, "offline": 0,
        "hash_rate_ghs": 0.0,
    }
