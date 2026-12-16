# receipt fixtures

Real records written by [receipt](https://github.com/MaXiMo000/receipt)
0.5.0 (`pip install receipt-evidence==0.5.0`), unedited, so the importer is
tested against what receipt actually writes.

- `custody/`: `custody-hook` driven with Claude Code-shaped `PreToolUse` and
  `PostToolUse` events for one eight-call session (`Edit`, `Bash`, `Write`),
  run from the project directory with project-relative file paths. One `Edit`
  was followed by a formatter rewriting the file, so its receipt is `fail`;
  one `Edit` targets `../infra/deploy.yml`, outside the project.
- `run/`: two `receipt run --declare app/auth.py` commands, one that stayed
  in scope (`pass`) and one that also changed `app/payments.py` (`fail`).

Each directory keeps receipt's `ledger.jsonl`, which the importer skips.
