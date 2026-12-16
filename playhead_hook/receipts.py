"""Turn receipt's records into Playhead events, so a timeline can replay what
receipt (github.com/MaXiMo000/receipt) proved about each step.

Two record shapes are read:

- custody-hook, one per agent tool call (`.custody/receipts/<id>.json`): a
  Providence single-file bundle `{providence_version, generated_at, tool,
  payload, sha256}`. Its payload carries the call's `tool_use_id`, so the
  verdict lands on the very block the Playhead hook recorded for that call;
  a call Playhead never saw becomes a block of its own.
- `receipt run`, one per wrapped command (`receipts/<stamp>.json`):
  `{schema_version, receipt, sha256, written_at}`, shown as a shell block in
  a session per watched directory.

Each record's sha256 is recomputed the way its writer computed it, and a
record whose content no longer matches it is shown as `fail`. The hash has
no key, so this catches accidental edits, not deliberate ones: tamper
evidence is the signed ledger's job (`receipt verify`), not this one.
"""
from __future__ import annotations

import hashlib
import json
import pathlib
import shlex

STATUSES = ("pass", "fail", "unverified")
TAMPERED = ("sha256 mismatch: this receipt was changed after it was written, "
            "so its verdict ({status}) can't be trusted")


def _sha256(blob: str) -> str:
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _verdict(status, detail, intact: bool) -> tuple[str, str]:
    status = status if status in STATUSES else "unverified"
    detail = detail if isinstance(detail, str) else ""
    return (status, detail) if intact else ("fail", TAMPERED.format(status=status))


def _event(**fields) -> dict:
    return {"session_id": None, "cwd": None, "file_path": None, "before_content": None,
            "after_content": None, "bash_command": None, "bash_output": None,
            "tool_reported_success": None, **fields}


def _from_bundle(record: dict, stem: str) -> dict | None:
    payload = record.get("payload")
    if not isinstance(payload, dict) or not isinstance(record.get("generated_at"), (int, float)):
        return None
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    status, detail = _verdict(payload.get("status"), payload.get("detail"),
                              _sha256(canonical) == record.get("sha256"))
    end = float(record["generated_at"])
    duration = payload.get("duration_ms")
    start = end - duration / 1000 if isinstance(duration, (int, float)) and duration >= 0 else end
    scope = payload.get("declared_scope")
    tool = payload.get("tool_name") if isinstance(payload.get("tool_name"), str) else "unknown"
    success = payload.get("tool_reported_success")
    tool_use_id = payload.get("tool_use_id")
    return _event(
        session_id=payload.get("session_id") if isinstance(payload.get("session_id"), str) else None,
        tool_use_id=tool_use_id if isinstance(tool_use_id, str) and tool_use_id else f"receipt-{stem}",
        tool_name=tool,
        ts_start=start, ts_end=end,
        file_path=scope[0] if isinstance(scope, list) and scope and isinstance(scope[0], str) else None,
        tool_reported_success=success if isinstance(success, bool) else None,
        receipt_status=status, receipt_detail=detail,
    )


def _from_run(record: dict, stem: str) -> dict | None:
    receipt = record.get("receipt")
    if not isinstance(receipt, dict) or not isinstance(record.get("written_at"), (int, float)):
        return None
    blob = json.dumps(receipt, indent=2, sort_keys=True, default=str)
    status, detail = _verdict(receipt.get("status"), receipt.get("detail"),
                              _sha256(blob) == record.get("sha256"))
    end = float(record["written_at"])
    seconds = receipt.get("seconds")
    command = receipt.get("command")
    watch_dir = receipt.get("watch_dir") if isinstance(receipt.get("watch_dir"), str) else "."
    output = "\n".join(s for s in (receipt.get("stdout"), receipt.get("stderr")) if isinstance(s, str) and s)
    exit_code = receipt.get("exit_code")
    return _event(
        session_id=f"receipt run: {watch_dir}", tool_use_id=f"receipt-{stem}", tool_name="receipt run",
        ts_start=end - seconds if isinstance(seconds, (int, float)) and seconds >= 0 else end, ts_end=end,
        cwd=watch_dir,
        bash_command=shlex.join(map(str, command)) if isinstance(command, list) else None,
        bash_output=output or None,
        tool_reported_success=exit_code == 0 if isinstance(exit_code, int) else None,
        receipt_status=status, receipt_detail=detail,
    )


def events_from_receipts(directory: str | pathlib.Path) -> tuple[list[dict], list[str]]:
    """(events, skipped file names) for every receipt record in `directory`.
    Anything else there (ledger.jsonl, its signature, other JSON) is skipped."""
    events, skipped = [], []
    for path in sorted(pathlib.Path(directory).glob("*.json")):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            record = None
        event = None
        if isinstance(record, dict) and record.get("providence_version") == 1:
            event = _from_bundle(record, path.stem)
        elif isinstance(record, dict) and record.get("schema_version") == 1:
            event = _from_run(record, path.stem)
        if event is None:
            skipped.append(path.name)
        else:
            events.append(event)
    return events, skipped
