"""The events API through FastAPI's TestClient, against a throwaway SQLite
database (DATABASE_URL is read at import, so it's set first)."""
from __future__ import annotations

import os
import tempfile

_db = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
_db.close()
os.environ["DATABASE_URL"] = f"sqlite:///{_db.name}"
os.environ.pop("PLAYHEAD_API_KEY", None)

from fastapi.testclient import TestClient  # noqa: E402

from app.main import MAX_BATCH, app  # noqa: E402

client = TestClient(app)


def _event(i: int, session: str = "s-api", **extra) -> dict:
    return {"session_id": session, "tool_use_id": f"{session}-{i}", "tool_name": "Edit",
            "ts_start": 1000.0 + i, "ts_end": 1001.0 + i, "cwd": "/repo",
            "file_path": "/repo/a.py", "before_content": "a", "after_content": "b",
            "tool_reported_success": True, **extra}


def test_single_event_is_idempotent():
    first = client.post("/events", json=_event(0, "s-single"))
    again = client.post("/events", json=_event(0, "s-single"))
    assert first.status_code == 201 and again.status_code == 201
    assert first.json()["id"] == again.json()["id"]


def test_batch_creates_skips_existing_and_in_batch_duplicates():
    events = [_event(i, "s-batch") for i in range(5)]
    assert client.post("/events/batch", json=events).json() == {"created": 5, "existing": 0}
    replay = events[:3] + [_event(9, "s-batch"), _event(9, "s-batch")]
    assert client.post("/events/batch", json=replay).json() == {"created": 1, "existing": 4}
    sessions = {s["session_id"]: s["event_count"] for s in client.get("/sessions").json()}
    assert sessions["s-batch"] == 6


def test_batch_flags_out_of_scope_files_like_the_single_endpoint():
    client.post("/events/batch", json=[_event(0, "s-scope", file_path="/home/me/.ssh/config")])
    events = client.get("/sessions/s-scope/events").json()
    assert events[0]["is_anomalous"] is True


def test_batch_size_is_capped():
    too_many = [_event(i, "s-big") for i in range(MAX_BATCH + 1)]
    assert client.post("/events/batch", json=too_many).status_code == 413


def _receipt(i: int, session: str, status: str = "pass") -> dict:
    return {"session_id": session, "tool_use_id": f"{session}-{i}", "tool_name": "Edit",
            "ts_start": 1000.5 + i, "ts_end": 1001.5 + i, "file_path": "/repo/a.py",
            "receipt_status": status, "receipt_detail": "matches what Edit reported writing"}


def test_hook_event_and_receipt_merge_in_either_order():
    client.post("/events/batch", json=[_event(0, "s-merge")])
    assert client.post("/events/batch", json=[_receipt(0, "s-merge")]).json() == {"created": 0, "existing": 1}
    client.post("/events", json=_receipt(1, "s-merge", "fail"))
    client.post("/events", json=_event(1, "s-merge"))
    for row in client.get("/sessions/s-merge/events").json():
        # Whichever arrives second only fills what the row lacks.
        assert (row["file_path"], row["before_content"], row["cwd"]) == ("/repo/a.py", "a", "/repo")
        assert row["receipt_detail"] == "matches what Edit reported writing"
    statuses = [r["receipt_status"] for r in client.get("/sessions/s-merge/events").json()]
    assert statuses == ["pass", "fail"]


def test_recorded_fields_win_over_a_receipts_in_either_order():
    # A receipt carries a project-relative path and its own timing; the hook
    # carries the absolute path and the call's real timing.
    receipt = {**_receipt(0, "s-win"), "file_path": "a.py", "ts_start": 990.0, "ts_end": 999.0}
    client.post("/events/batch", json=[receipt, _event(0, "s-win")])  # receipt first, one batch
    client.post("/events", json=_event(1, "s-win"))
    client.post("/events", json={**receipt, "tool_use_id": "s-win-1"})  # receipt second
    client.post("/events", json={**_event(1, "s-win"), "after_content": "changed"})  # a later re-import
    rows = client.get("/sessions/s-win/events").json()
    assert [(r["file_path"], r["ts_start"], r["cwd"], r["receipt_status"]) for r in rows] == [
        ("/repo/a.py", 1000.0, "/repo", "pass"), ("/repo/a.py", 1001.0, "/repo", "pass")]
    assert rows[1]["after_content"] == "b"  # the first recording stays


def test_receipt_status_must_be_one_of_receipts_three():
    assert client.post("/events", json=_receipt(0, "s-bad", "maybe")).status_code == 422


def test_an_older_database_gains_the_new_columns():
    from sqlalchemy import create_engine, inspect, text

    from app.database import add_missing_columns
    from app.models import Event

    old = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    old.close()
    engine = create_engine(f"sqlite:///{old.name}")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE events (id INTEGER PRIMARY KEY, tool_use_id VARCHAR)"))
        conn.execute(text("INSERT INTO events (tool_use_id) VALUES ('kept')"))
    add_missing_columns(engine, Event.__table__)
    add_missing_columns(engine, Event.__table__)  # a second start changes nothing
    columns = {c["name"] for c in inspect(engine).get_columns("events")}
    assert {"receipt_status", "receipt_detail", "bash_output"} <= columns
    with engine.connect() as conn:
        assert conn.execute(text("SELECT tool_use_id FROM events")).scalar() == "kept"
    engine.dispose()
    os.unlink(old.name)
