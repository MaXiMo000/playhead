# Changelog

## 0.2.0 (unreleased)

### Breaking

- Recordings are written to a per-user data directory (`PLAYHEAD_HOME`, or
  the platform's data directory) instead of `<project>/.playhead/`. Review
  and delete any `.playhead/` left in a project by 0.1; `playhead-sync`
  warns when it finds one.
- File contents are recorded only with `PLAYHEAD_RECORD_CONTENT=1`.
- `playhead-sync` deletes an event once uploaded instead of keeping a copy.
- Python 3.11 or newer.

### Added

- Secret redaction before anything is written: key=value pairs with secret
  names, auth headers, bearer tokens, credentialed URLs (Redis's
  `:password@` too), `curl -u`, `sshpass -p`, `mysql -p`, `--password`-style
  flags, provider tokens, JWTs, PEM private keys (complete or cut off), and
  every value of a dotenv file. Text is capped at 64,000 characters.
- Failed tool calls (`PostToolUseFailure`) are recorded as failed; add it to
  existing hook settings (see `hooks/settings.snippet.json`).
- `playhead-import --receipts DIR` shows
  [receipt](https://github.com/MaXiMo000/receipt)'s records on the timeline,
  each record's sha256 checked (an accidental-edit check; `receipt verify`
  gives tamper evidence).
- The viewer marks each block with receipt's verdict and works on phones.
- Backend: `receipt_status` and `receipt_detail` columns, added to an
  existing database on start. A repeated event changes nothing it already
  has; a receipt only adds its verdict, and a recorded event replaces what a
  receipt alone had put on a row.

### Fixed

- A relative file path is no longer flagged as outside the working directory.

## 0.1.0

- Claude Code hook, `playhead-sync`, `playhead-import`, backend and timeline viewer.
