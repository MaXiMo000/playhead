"""Nothing secret reaches disk, and nothing lands inside the recorded project.

Known secrets are fed through every event type Playhead records (the live
hook's Edit, Write, Bash and PowerShell; the transcript importer's Edit,
Write, MultiEdit, Bash and PowerShell; receipt's custody-hook and `receipt
run` records), with file contents opted in (the worst case) and not, and
then every file Playhead wrote is searched for them.
"""
from __future__ import annotations

import hashlib
import json
import os
import pathlib
import shutil
import subprocess
import time

import pytest

from playhead_hook import hook, privacy, store, transcript
from playhead_hook.receipts import events_from_receipts

# (text an agent might see, the secret inside it that must never be written)
SHAPED = [
    ("export OPENAI_API_KEY=sk-proj-Abc123Def456Ghi789Jkl0", "sk-proj-Abc123Def456Ghi789Jkl0"),
    ("pushed with ghp_Q1w2E3r4T5y6U7i8O9p0A1s2D3f4G5h6J7k8", "ghp_Q1w2E3r4T5y6U7i8O9p0A1s2D3f4G5h6J7k8"),
    ("aws_secret_access_key = wJalrXUtnFEMI/K7MDENG/bPxRfiCYzEXAMPLE", "wJalrXUtnFEMI/K7MDENG/bPxRfiCYzEXAMPLE"),
    ("key id AKIAQWERTYUIOPASDFGH", "AKIAQWERTYUIOPASDFGH"),
    ('curl -H "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ1c2VyIn0.kX9fLm2Qp8"', "kX9fLm2Qp8"),
    ("Authorization: Basic YWRtaW46czNjcjN0UGFzcw==", "YWRtaW46czNjcjN0UGFzcw=="),
    ("DATABASE_URL=postgres://app:Pg-Pa55-w0rd@db:5432/app", "Pg-Pa55-w0rd"),
    ('{"password": "correct horse battery staple"}', "correct horse battery staple"),
    ("mysql -u root --password Hunter2Hunter2", "Hunter2Hunter2"),
    ("curl -u deploy:Tr0ub4dor3x https://example.com", "Tr0ub4dor3x"),
    ("Set-Cookie: session=9f8e7d6c5b4a; HttpOnly", "9f8e7d6c5b4a"),
    ("SLACK_HOOK=xoxb-1234567890-abcdefghijkl", "xoxb-1234567890-abcdefghijkl"),
    ("STRIPE=sk_live_51HabcdefghijKLMN", "sk_live_51HabcdefghijKLMN"),
    ("DB_PASS=plain-value-77", "plain-value-77"),
    ("-----BEGIN OPENSSH PRIVATE KEY-----\nb3BlbnNzaC1rZXktdjEAAAAAx\n-----END OPENSSH PRIVATE KEY-----",
     "b3BlbnNzaC1rZXktdjEAAAAAx"),
    ("REDIS_URL=redis://:R3dis-pass-99@cache:6379/0", "R3dis-pass-99"),
    ("sshpass -p Ssh-Pa55word ssh deploy@host", "Ssh-Pa55word"),
    ("mysql -u root -pMy5ql-pw shop", "My5ql-pw"),
    ("output cut mid-key: -----BEGIN RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEAcutoff", "MIIEowIBAAKCAQEAcutoff"),
]
# A dotenv value with no secret-looking shape: masked because of where it is.
DOTENV = ("FEATURE_SEED=n0t-shaped-but-private", "n0t-shaped-but-private")
SECRETS = [secret for _, secret in SHAPED + [DOTENV]]
SHAPED_TEXT = "# settings\n" + "\n".join(text for text, _ in SHAPED) + "\n"
DOTENV_TEXT = SHAPED_TEXT + DOTENV[0] + "\n"


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from _strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from _strings(v)


def _assert_no_secret_under(*roots: pathlib.Path) -> list[dict]:
    records = []
    for root in roots:
        for path in root.rglob("*"):
            if not path.is_file() or ".git" in path.parts:
                continue
            raw = path.read_text(encoding="utf-8")
            texts = [raw]
            if path.suffix == ".json":
                record = json.loads(raw)
                records.append(record)
                texts += list(_strings(record))
            for secret in SECRETS:
                assert not any(secret in t for t in texts), f"{secret!r} reached {path}"
    return records


def _hook_session(project: pathlib.Path) -> None:
    """Edit, Write, Bash and PowerShell through the live hook, secrets everywhere."""
    config, env = project / "config.py", project / ".env"
    config.write_text(SHAPED_TEXT)
    env.write_text(DOTENV_TEXT)
    calls = [
        ("Edit", {"file_path": str(config)}, lambda: config.write_text(SHAPED_TEXT + "x = 1\n"), {}),
        ("Write", {"file_path": str(env)}, lambda: env.write_text(DOTENV_TEXT + "Y=2\n"), {}),
        ("Bash", {"command": SHAPED[0][0] + " && " + SHAPED[8][0]}, None,
         {"stdout": SHAPED_TEXT, "stderr": SHAPED[4][0]}),
        ("Bash", {"command": "cat .env"}, None, {"stdout": DOTENV_TEXT, "stderr": ""}),
        ("PowerShell", {"command": "Get-Content .env.local"}, None, {"stdout": DOTENV_TEXT, "stderr": ""}),
    ]
    for i, (tool, tool_input, act, response) in enumerate(calls):
        base = {"tool_name": tool, "tool_use_id": f"toolu_{i}", "session_id": "s", "cwd": str(project)}
        hook.pre_tool_use({**base, "hook_event_name": "PreToolUse", "tool_input": tool_input})
        if act:
            act()
        hook.post_tool_use({**base, "hook_event_name": "PostToolUse", "tool_response": response})


def _transcript_lines(project: pathlib.Path) -> list[str]:
    """Edit, Write, MultiEdit, Bash and PowerShell as a Claude Code transcript."""
    def use(uid, name, inputs):
        return json.dumps({"timestamp": "2026-12-01T10:00:00Z", "sessionId": "t", "cwd": str(project),
                           "message": {"content": [{"type": "tool_use", "id": uid, "name": name,
                                                    "input": inputs}]}})

    def result(uid, tur):
        return json.dumps({"timestamp": "2026-12-01T10:00:01Z", "toolUseResult": tur,
                           "message": {"content": [{"type": "tool_result", "tool_use_id": uid}]}})

    env = str(project / ".env")
    return [
        use("i1", "Edit", {"file_path": env, "old_string": DOTENV[0], "new_string": SHAPED[1][0]}),
        result("i1", {"originalFile": DOTENV_TEXT}),
        use("i2", "Write", {"file_path": str(project / "app.py"), "content": SHAPED_TEXT}),
        result("i2", {"originalFile": None}),
        use("i3", "MultiEdit", {"file_path": str(project / "app.py"),
                                "edits": [{"old_string": "# settings", "new_string": SHAPED[2][0]}]}),
        result("i3", {"originalFile": SHAPED_TEXT}),
        use("i4", "Bash", {"command": SHAPED[9][0]}),
        result("i4", {"stdout": SHAPED_TEXT, "stderr": SHAPED[10][0]}),
        use("i5", "PowerShell", {"command": "type .env"}),
        result("i5", {"stdout": DOTENV_TEXT, "stderr": ""}),
    ]


def _receipt_dir(root: pathlib.Path) -> pathlib.Path:
    """One custody-hook bundle and one `receipt run` record, with valid hashes,
    carrying secrets receipt's own redaction would not catch."""
    root.mkdir()
    payload = {"tool_name": "Bash", "tool_use_id": "toolu_r", "session_id": "s", "status": "unverified",
               "detail": SHAPED_TEXT}
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    (root / "toolu_r.json").write_text(json.dumps({
        "providence_version": 1, "generated_at": 1.0, "tool": "custody", "payload": payload,
        "sha256": hashlib.sha256(canonical.encode()).hexdigest()}))
    receipt = {"command": ["sh", "-c", "cat .env; " + SHAPED[13][0]], "watch_dir": ".", "stdout": SHAPED_TEXT,
               "stderr": DOTENV_TEXT, "exit_code": 0, "seconds": 0.1, "status": "pass", "detail": "ok"}
    (root / "run1.json").write_text(json.dumps({
        "schema_version": 1, "written_at": 2.0, "receipt": receipt,
        "sha256": hashlib.sha256(json.dumps(receipt, indent=2, sort_keys=True).encode()).hexdigest()}))
    return root


@pytest.mark.parametrize("record_content", [True, False])
def test_no_secret_reaches_disk_from_any_event_type(tmp_path, monkeypatch, playhead_home, record_content):
    if record_content:
        monkeypatch.setenv("PLAYHEAD_RECORD_CONTENT", "1")
    project = tmp_path / "project"
    project.mkdir()
    _hook_session(project)
    transcript.spool(transcript.events_from_transcript(_transcript_lines(project)))
    receipts, _ = events_from_receipts(_receipt_dir(tmp_path / "receipts"))
    transcript.spool(receipts, prefix="receipt-")

    records = _assert_no_secret_under(playhead_home)
    events = {r["tool_use_id"]: r for r in records}
    assert sorted(events) == (["i1", "i2", "i3", "i4", "i5", "receipt-run1"]
                              + [f"toolu_{i}" for i in range(5)] + ["toolu_r"])
    assert [events[i]["receipt_status"] for i in ("toolu_r", "receipt-run1")] == ["unverified", "pass"]
    assert list((playhead_home / "pending").iterdir()) == []
    assert "[REDACTED]" in events["toolu_2"]["bash_command"]
    assert "# settings" in events["toolu_2"]["bash_output"]  # the rest of the output survives
    contents = [e[f] for e in events.values() for f in privacy.CONTENT_FIELDS]
    if record_content:
        assert "# settings" in events["toolu_0"]["after_content"]
        assert "FEATURE_SEED=[REDACTED]" in events["toolu_1"]["after_content"]
    else:
        assert contents == [None] * len(contents)


def test_shell_output_is_capped_after_redaction():
    secret_at_the_cut = "x" * (privacy.MAX_TEXT_CHARS // 2 - 10) + " API_TOKEN=abcdefghijklmnop " + "y" * 200_000
    event = privacy.clean({"bash_command": "make", "bash_output": secret_at_the_cut})
    assert len(event["bash_output"]) < privacy.MAX_TEXT_CHARS + 100
    assert "characters cut" in event["bash_output"]
    assert "abcdefghijklmnop" not in event["bash_output"]


def test_oversized_file_content_is_dropped_not_cut(monkeypatch):
    monkeypatch.setenv("PLAYHEAD_RECORD_CONTENT", "1")
    event = privacy.clean({"file_path": "big.txt", "before_content": "a" * (privacy.MAX_CONTENT_BYTES + 1),
                           "after_content": "small"})
    assert (event["before_content"], event["after_content"]) == (None, "small")


@pytest.mark.parametrize("unit", ["a-", "a.", "a=b ", " -a", "-eyJ", "\n", " \n", "sshpass ", "mysql ",
                                  "-----BEGIN RSA PRIVATE KEY-----x"])
def test_redaction_stays_linear_on_hostile_text(unit):
    # 100 KB takes ~0.1 s when linear; a quadratic pattern takes seconds to minutes.
    hostile = unit * (100_000 // len(unit))
    started = time.monotonic()
    privacy.clean({"bash_command": "cat .env", "bash_output": hostile})  # dotenv masking too
    assert time.monotonic() - started < 2


def test_a_private_key_marker_in_source_code_masks_only_the_marker():
    source = 'MARKER = "-----BEGIN RSA PRIVATE KEY-----"\n\ndef parse(text):\n    return text\n'
    assert privacy.redact(source) == 'MARKER = "[REDACTED]"\n\ndef parse(text):\n    return text\n'


def test_a_crafted_tool_use_id_stays_inside_the_spool(playhead_home):
    path = store.write(store.spool_dir("events"), "../../../escape", {"tool_use_id": "x"})
    assert path.parent == playhead_home / "events"


def _git(cwd: pathlib.Path, *args: str) -> str:
    # Without the developer's own git config, whose global ignore may list .env.
    env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                          cwd=cwd, env=env, check=True, capture_output=True, text=True).stdout


def _repo(path: pathlib.Path) -> pathlib.Path:
    path.mkdir()
    _git(path, "init", "-q")
    (path / "main.py").write_text("print('hi')\n")
    _git(path, "add", "main.py")
    _git(path, "commit", "-q", "-m", "init")
    return path


requires_git = pytest.mark.skipif(shutil.which("git") is None, reason="needs git")


@requires_git
def test_default_location_is_outside_the_project(tmp_path, monkeypatch):
    user_home = tmp_path / "user"
    for var in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(var, str(user_home))
    monkeypatch.setenv("XDG_DATA_HOME", str(user_home / ".local" / "share"))
    monkeypatch.setenv("LOCALAPPDATA", str(user_home / "AppData" / "Local"))
    monkeypatch.delenv("PLAYHEAD_HOME")
    project = _repo(tmp_path / "project")
    _hook_session(project)
    transcript.spool(transcript.events_from_transcript(_transcript_lines(project)))

    assert user_home in store.home().parents
    assert len(list((store.home() / "events").glob("*.json"))) == 10
    changed = _git(project, "status", "--porcelain", "--untracked-files=all", "--ignored")
    assert changed.split() == ["??", ".env", "??", "config.py"]  # the agent's own files, nothing else


@requires_git
def test_a_recording_home_inside_a_repository_is_never_tracked(tmp_path, monkeypatch):
    project = _repo(tmp_path / "project")
    monkeypatch.setenv("PLAYHEAD_HOME", str(project / "recordings"))
    monkeypatch.setenv("PLAYHEAD_RECORD_CONTENT", "1")
    _hook_session(project)

    assert len(list((project / "recordings" / "events").glob("*.json"))) == 5
    _git(project, "add", "-A")
    staged = _git(project, "diff", "--cached", "--name-only").split()
    assert sorted(staged) == [".env", "config.py"]  # the agent's own files, no recording
