"""stdin/stdout glue for Claude Code's PreToolUse/PostToolUse hooks.

Reads the JSON Claude Code sends on stdin (see
https://docs.claude.com/en/docs/claude-code/hooks), captures the before/after
state of the tool's declared file (Edit, Write) or command (Bash), and writes
one event per tool call to the per-user spool (store.py), never into the
project. Purely local: `playhead-sync` uploads later, because this hook runs
synchronously inside the agent's turn and must never add latency to it.

Never blocks a tool call and always exits 0.
"""
from __future__ import annotations

import json
import sys
import time

from . import core, store
from .privacy import record_content

# PowerShell is Claude Code's other shell tool, with the same input and
# output as Bash.
SHELLS = {"Bash", "PowerShell"}
WATCHED_TOOLS = {"Edit", "Write"} | SHELLS


def pre_tool_use(event: dict) -> None:
    tool_name = event.get("tool_name")
    if tool_name not in WATCHED_TOOLS:
        return
    tool_use_id = event["tool_use_id"]
    cwd = event.get("cwd", ".")
    session_id = event.get("session_id")
    ts_start = time.time()

    if tool_name in ("Edit", "Write"):
        file_path = event["tool_input"]["file_path"]
        state = {
            "tool_name": tool_name, "file_path": file_path,
            "before_content": core.read_file_text(file_path) if record_content() else None,
            "session_id": session_id, "cwd": cwd, "ts_start": ts_start,
        }
    else:  # a shell
        command = event.get("tool_input", {}).get("command")
        state = {
            "tool_name": tool_name, "command": command,
            "session_id": session_id, "cwd": cwd, "ts_start": ts_start,
        }

    store.write(store.spool_dir("pending"), tool_use_id, state)


def post_tool_use(event: dict, failed: bool = False) -> None:
    tool_name = event.get("tool_name")
    if tool_name not in WATCHED_TOOLS:
        return
    tool_use_id = event["tool_use_id"]
    state_path = store.record_path(store.spool_dir("pending"), tool_use_id)

    if not state_path.exists():
        # A crash between the two hooks, or the hook being added mid-session:
        # with no start point there is nothing to place on a timeline, so the
        # call is skipped rather than recorded half-empty.
        return

    state = json.loads(state_path.read_text(encoding="utf-8"))
    ts_end = time.time()
    tool_response = event.get("tool_response")

    if state["tool_name"] in ("Edit", "Write"):
        result = core.build_edit_event(
            file_path=state["file_path"], before_content=state["before_content"],
            tool_name=state["tool_name"], tool_use_id=tool_use_id,
            session_id=state["session_id"], cwd=state["cwd"],
            ts_start=state["ts_start"], ts_end=ts_end, tool_response=tool_response,
        )
    else:  # a shell
        result = core.build_bash_event(
            command=state["command"], tool_use_id=tool_use_id, tool_name=state["tool_name"],
            session_id=state["session_id"], cwd=state["cwd"],
            ts_start=state["ts_start"], ts_end=ts_end, tool_response=tool_response,
        )

    if failed:
        result["tool_reported_success"] = False
    store.write(store.spool_dir("events"), tool_use_id, result)
    state_path.unlink(missing_ok=True)


# Claude Code sends PostToolUseFailure, not PostToolUse, when a call fails.
_HANDLERS = {"PreToolUse": pre_tool_use, "PostToolUse": post_tool_use,
             "PostToolUseFailure": lambda event: post_tool_use(event, failed=True)}


def main() -> int:
    try:
        event = json.load(sys.stdin)
    except json.JSONDecodeError as exc:
        sys.stderr.write(f"playhead-hook: could not parse hook input as JSON: {exc}\n")
        return 0
    handler = _HANDLERS.get(event.get("hook_event_name"))
    if handler:
        try:
            handler(event)
        except Exception as exc:  # noqa: BLE001 -- a hook that crashes must never break the agent's turn
            sys.stderr.write(f"playhead-hook: {type(exc).__name__}: {exc}\n")
    return 0  # never blocks: this is a witness, not a gate


if __name__ == "__main__":
    sys.exit(main())
