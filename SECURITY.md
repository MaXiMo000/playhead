# Security

## Reporting a problem

Please report a vulnerability privately through GitHub: the repository's
**Security** tab, **Report a vulnerability**. If that isn't available, open
an issue asking for a private contact, without details. Expect a reply
within a week.

## Protections

- Recordings are written outside the recorded project, to an owner-only
  per-user directory that git ignores, and file contents are recorded only
  when you opt in.
- Secret-shaped text is redacted before anything is written to disk, and
  recorded text is size-capped. Redaction is pattern-based: it reduces
  exposure, it does not guarantee it.
- The recorder hook makes no network calls; uploads happen only when you
  run `playhead-sync`.
- The API requires a bearer key once `PLAYHEAD_API_KEY` is set, allows only
  listed CORS origins, rate-limits writes, caps request bodies, and sends
  standard security headers. It is meant for a single user: the key is
  embedded in the built viewer.
- Imported receipt records are hash-checked, and one whose content no longer
  matches its hash is shown as failed. The hash has no key, so this catches
  accidental edits, not deliberate ones; `receipt verify` and its signed
  ledger provide tamper evidence.
