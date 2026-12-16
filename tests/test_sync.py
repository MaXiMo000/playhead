"""playhead-sync against a stand-in HTTP session: uploaded events leave the
spool, failed ones stay for the next run."""
from __future__ import annotations

import requests

from playhead_hook import store, sync


class _Response:
    def __init__(self, status_code: int):
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))


def _fake_session(monkeypatch, status_code: int) -> list:
    posted = []

    class Session:
        def post(self, url, json, headers, timeout):
            posted.append((url, json, headers))
            return _Response(status_code)

    monkeypatch.setattr(sync.requests, "Session", Session)
    return posted


def _spool_two():
    events = store.spool_dir("events")
    for i in range(2):
        store.write(events, f"t{i}", {"tool_use_id": f"t{i}", "tool_name": "Bash"})
    return events


def test_uploaded_events_are_deleted_from_the_spool(monkeypatch):
    posted = _fake_session(monkeypatch, 201)
    events = _spool_two()
    assert sync.sync_once("http://api", "key") == (2, 0)
    assert list(events.glob("*.json")) == []
    url, payload, headers = posted[0]
    assert (url, len(payload), headers) == ("http://api/events/batch", 2, {"Authorization": "Bearer key"})


def test_failed_uploads_stay_for_the_next_run(monkeypatch):
    _fake_session(monkeypatch, 500)
    events = _spool_two()
    assert sync.sync_once("http://api") == (0, 2)
    assert len(list(events.glob("*.json"))) == 2
