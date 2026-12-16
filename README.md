# Playhead

[![ci](https://github.com/MaXiMo000/playhead/actions/workflows/ci.yml/badge.svg)](https://github.com/MaXiMo000/playhead/actions/workflows/ci.yml)

**Scrub through what an AI coding agent did, like a video timeline.**

A git diff shows where a session ended up. Playhead shows how it got there:
every file edit and shell command an agent ran, in order, on a multi-track
timeline you can drag a playhead across. With
[receipt](https://github.com/MaXiMo000/receipt), each step also shows whether
it was independently confirmed.

<p align="center"><img src="https://raw.githubusercontent.com/MaXiMo000/playhead/master/docs/timeline.png" alt="The Playhead viewer: one track per file and a shell track, a playhead on an Edit of app/payments.py that the agent reported as a success and receipt marked as fail, the animated diff, the shell output and a graph of the files touched" width="100%"></p>

*A recorded demo session. The agent's `Edit` of `app/payments.py` claims
success; receipt says the file on disk is not what the tool reported writing,
because a formatter rewrote it afterwards. The red spikes on the ruler mark
that failure and an edit outside the project (`../infra/deploy.yml`).*

- **One track per file, one block per tool call** (Edit, Write, Bash,
  PowerShell), placed by real timestamps.
- **Diff theater**: the file's change animates in as you scrub onto a block.
- **Shell strip**: a command's output plays back in step with the playhead.
- **Blast radius**: a graph of the files touched, pulsing on the active one.
- **Spikes on the ruler** for an edit outside the session's working
  directory and for a step receipt marked as `fail`.

## Quick start

Playhead is three parts: a recorder (`pip` package), an API (FastAPI and
SQLite), and the viewer (React). From a clone of this repository:

```bash
pip install .                                    # playhead-hook, playhead-import, playhead-sync
pip install -r backend/requirements.txt
(cd backend && uvicorn app.main:app --port 8000) &
(cd frontend && npm ci && npm run dev) &         # http://localhost:5173
```

Then, in any project where you have used Claude Code:

```bash
playhead-import --latest --sync
```

That rebuilds the project's most recent Claude Code session from its
transcript (`~/.claude/projects/<project>/<session>.jsonl`) and uploads it.
`--all` imports every session of the project. Open the viewer and pick the
session.

## Record sessions live

The `playhead-hook` command records each `Edit`, `Write`, `Bash` and
`PowerShell` call as it happens, failed calls included, and with contents
opted in, the file as read back from disk after the call. Add [`hooks/settings.snippet.json`](hooks/settings.snippet.json) to a
project's `.claude/settings.json`, or to `~/.claude/settings.json` for every
project.

Claude Code runs hooks with your login `PATH`, and a project's virtualenv is
not on it: a hook command that doesn't resolve fails silently. Install with
`pipx install .` (or a `pip` outside any virtualenv), and check with
`command -v playhead-hook`.

The hook never makes a network call and never blocks a tool call. Run
`playhead-sync` to upload what it recorded.

## Replay what receipt proved

[receipt](https://github.com/MaXiMo000/receipt) checks an agent's claims
against reality: its `custody-hook` confirms that each file on disk is
exactly what the tool reported writing, and `receipt run` checks a command
against the files it was allowed to touch. Playhead shows those verdicts on
the same timeline:

```bash
playhead-import --receipts .custody/receipts --receipts receipts --sync
```

- A custody receipt lands on the block the Playhead hook recorded for the
  same tool call, as a pass, fail or unverified seal with receipt's reason.
  A call Playhead didn't record gets a block of its own.
- Each `receipt run` record becomes a shell block, in a session per watched
  directory.
- Every record's sha256 is recomputed, and a record whose content no longer
  matches it shows as `fail`. That catches careless or accidental edits, not
  deliberate ones: the hash has no key, so whoever edits a record can
  recompute it. For tamper evidence, run `receipt verify` against its signed
  ledger.

## What it records, and what it never records

Recordings live in a per-user data directory, never inside the project being
recorded: `PLAYHEAD_HOME` if set, otherwise `~/Library/Application
Support/playhead` (macOS), `$XDG_DATA_HOME/playhead` or
`~/.local/share/playhead` (Linux), `%LOCALAPPDATA%\playhead` (Windows). It
is created owner-only on macOS and Linux and holds a `.gitignore` of `*`, so
git ignores it even when it sits inside a repository.

| Recorded | Not recorded |
|---|---|
| Tool name, timing, session id, working directory | File contents, unless you set `PLAYHEAD_RECORD_CONTENT=1` |
| The file path an edit targeted | Secret-shaped text: replaced with `[REDACTED]` before anything is written |
| A shell command and its output, redacted and cut to 64,000 characters | Every value in a dotenv file, or in the output of a command that names one |
| Whether the tool reported success; receipt's verdict, if imported | File contents over 2 MB (dropped whole, never cut mid-file) |

Redaction covers secret-named `KEY=value` and `"key": "value"` pairs, HTTP
auth and cookie headers, bearer tokens, `user:password@` and `:password@`
URLs, `curl -u`, `sshpass -p`, `mysql -p`, `--password`-style flags, common
provider tokens (OpenAI, Anthropic, GitHub,
GitLab, Slack, Stripe, AWS, Google, npm, Hugging Face), JWTs and PEM private
keys, including one cut off mid-body. An upload deletes the event from the
data directory; the API keeps it.

## Configuration

| Variable | Used by | Default |
|---|---|---|
| `PLAYHEAD_HOME` | hook, import, sync | the platform data directory above |
| `PLAYHEAD_RECORD_CONTENT` | hook, import | off; `1` records file contents for the diff theater |
| `PLAYHEAD_API_URL` | sync, import | `http://127.0.0.1:8000` |
| `PLAYHEAD_API_KEY` | sync, import, API | unset: the API runs open and warns at start |
| `DATABASE_URL` | API | `sqlite:///./playhead.db`; any SQLAlchemy URL, e.g. Postgres |
| `ALLOWED_ORIGINS` | API | the local Vite ports |
| `VITE_API_URL`, `VITE_API_KEY` | viewer | `http://localhost:8000`, unset |

Templates: [`backend/.env.example`](backend/.env.example),
[`frontend/.env.example`](frontend/.env.example).

## Limits

- Redaction is a pattern net, not a guarantee: a secret with no recognisable
  shape or name, outside a dotenv file, gets through. Leave file contents off
  for sessions that handle secrets.
- Built for one person on one machine. The API key ships inside the built
  viewer, so it keeps out scanners, not someone who can load the page. SQLite
  is not encrypted at rest; use Postgres with encryption for anything shared.
- The live hook is for Claude Code. Cursor and Codex sessions appear through
  receipt's records only, without file contents or command output.
- An imported transcript has no read of the file after each call: the
  after-content is what the tool reported writing.
- The edit-outside-the-project flag compares paths only; shell commands are
  never flagged.

## Project layout

```
playhead_hook/      the recorder (pip package "playhead-hook")
  hook.py           Claude Code PreToolUse/PostToolUse hook
  core.py           event shapes for one tool call
  transcript.py     playhead-import: transcripts and receipt records
  receipts.py       receipt's two record shapes, sha256-checked
  privacy.py        redaction, size caps, the content opt-in
  store.py          the per-user data directory; the one writer
  sync.py           playhead-sync: upload, then delete
backend/app/        FastAPI + SQLAlchemy API (events, sessions, anomaly flag)
frontend/src/       React viewer (timeline canvas, diff theater, shell strip, graph)
hooks/              Claude Code settings snippet
tests/              recorder tests and recorded receipt fixtures
docs/               README image
```

## Tests

```bash
pip install -e . pytest && python -m pytest tests
cd backend && pip install -r requirements.txt pytest httpx && python -m pytest tests
cd frontend && npm ci && npm run build && npm run lint
```

CI runs the recorder on Linux, Windows and macOS and on Python 3.11 to 3.13,
the API tests, the viewer's type check, build and lint, and a package job
that builds the wheel and runs its commands from a clean install.

## Security

See [SECURITY.md](SECURITY.md). MIT licensed.
