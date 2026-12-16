"""playhead-import --receipts against real records written by receipt 0.5.0
(tests/fixtures/receipt/README.md)."""
from __future__ import annotations

import json
import pathlib
import shutil

from playhead_hook import store
from playhead_hook.receipts import events_from_receipts
from playhead_hook.transcript import main

FIXTURES = pathlib.Path(__file__).parent / "fixtures" / "receipt"
SESSION = "3f6c2a91-5d7e-4b8a-9c0d-1e2f3a4b5c6d"


def test_custody_receipts_become_events_keyed_by_tool_use_id():
    events, skipped = events_from_receipts(FIXTURES / "custody")
    assert skipped == []
    assert [e["tool_use_id"] for e in events] == [f"toolu_01Demo0{i}" for i in range(1, 9)]
    assert {e["session_id"] for e in events} == {SESSION}
    by_id = {e["tool_use_id"]: e for e in events}
    edit = by_id["toolu_01Demo01"]
    assert (edit["tool_name"], edit["file_path"], edit["receipt_status"]) == ("Edit", "app/auth.py", "pass")
    assert edit["receipt_detail"].endswith("matches exactly what Edit reported writing")
    assert 1.0 < edit["ts_end"] - edit["ts_start"] < 2.0  # duration_ms from the hook
    assert by_id["toolu_01Demo06"]["receipt_status"] == "fail"
    assert by_id["toolu_01Demo08"]["file_path"] == "../infra/deploy.yml"
    shell = by_id["toolu_01Demo02"]
    assert (shell["tool_name"], shell["file_path"], shell["receipt_status"]) == ("Bash", None, "unverified")
    assert all(e["before_content"] is None and e["after_content"] is None for e in events)


def test_receipt_run_records_become_shell_blocks():
    events, skipped = events_from_receipts(FIXTURES / "run")
    assert skipped == []
    assert [e["receipt_status"] for e in events] == ["pass", "fail"]
    tidy = events[1]
    assert (tidy["session_id"], tidy["tool_name"], tidy["cwd"]) == ("receipt run: .", "receipt run", ".")
    assert tidy["bash_command"].startswith("python3 -c ")
    assert (tidy["bash_output"], tidy["tool_reported_success"]) == ("tidied 2 files\n", True)
    assert tidy["receipt_detail"] == "touched 1 undeclared file(s): app/payments.py"
    assert tidy["ts_end"] - tidy["ts_start"] < 1


def test_a_record_changed_after_it_was_written_shows_as_fail(tmp_path):
    shutil.copytree(FIXTURES / "custody", tmp_path / "custody")
    shutil.copytree(FIXTURES / "run", tmp_path / "run")
    bundle = tmp_path / "custody" / "toolu_01Demo06.json"
    record = json.loads(bundle.read_text())
    record["payload"]["status"] = "pass"  # someone hides the failure
    bundle.write_text(json.dumps(record))
    run = sorted((tmp_path / "run").glob("*.json"))[0]
    record = json.loads(run.read_text())
    record["receipt"]["stdout"] = "nothing to see"
    run.write_text(json.dumps(record))

    by_id = {e["tool_use_id"]: e for e in events_from_receipts(tmp_path / "custody")[0]}
    assert by_id["toolu_01Demo06"]["receipt_status"] == "fail"
    assert by_id["toolu_01Demo06"]["receipt_detail"].startswith("sha256 mismatch")
    assert by_id["toolu_01Demo01"]["receipt_status"] == "pass"  # untouched records still verify
    tampered_run = events_from_receipts(tmp_path / "run")[0][0]
    assert (tampered_run["receipt_status"], tampered_run["receipt_detail"][:15]) == ("fail", "sha256 mismatch")


def test_a_bundle_without_a_usable_tool_use_id_gets_one_from_its_file_name(tmp_path):
    record = json.loads((FIXTURES / "custody" / "toolu_01Demo01.json").read_text())
    record["payload"]["tool_use_id"] = 42  # the sha256 no longer matches either
    (tmp_path / "odd.json").write_text(json.dumps(record))
    [event], _ = events_from_receipts(tmp_path)
    assert (event["tool_use_id"], event["receipt_status"]) == ("receipt-odd", "fail")


def test_other_files_are_skipped(tmp_path):
    (tmp_path / "notes.json").write_text('{"hello": 1}')
    (tmp_path / "broken.json").write_text("{not json")
    (tmp_path / "list.json").write_text("[]")
    assert events_from_receipts(tmp_path) == ([], ["broken.json", "list.json", "notes.json"])


def test_cli_spools_receipts_without_replacing_the_hooks_own_events(tmp_path, monkeypatch, capsys,
                                                                     playhead_home):
    monkeypatch.chdir(tmp_path)
    hook_event = store.write(store.spool_dir("events"), "toolu_01Demo01",
                             {"tool_use_id": "toolu_01Demo01", "tool_name": "Edit", "cwd": "/shop"})
    assert main(["--receipts", str(FIXTURES / "custody"), "--receipts", str(FIXTURES / "run")]) == 0
    spooled = sorted(p.name for p in (playhead_home / "events").glob("*.json"))
    assert len(spooled) == 1 + 8 + 2
    assert json.loads(hook_event.read_text())["cwd"] == "/shop"
    assert json.loads((playhead_home / "events" / "receipt-toolu_01Demo01.json").read_text())[
        "receipt_status"] == "pass"
    out = capsys.readouterr().out
    assert "8 receipt(s)" in out and "10 event(s) spooled" in out
    assert main(["--receipts", str(tmp_path / "missing")]) == 1
