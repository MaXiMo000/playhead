"""What may reach disk: secret redaction, size caps, and the content opt-in.

`clean()` is applied to every record before it is written (see store.py),
so the hook, the transcript importer and the receipt importer share one
policy:

- File contents (`before_content`, `after_content`) are dropped unless
  PLAYHEAD_RECORD_CONTENT=1.
- Every string is swept for secret-shaped text and the secret is replaced
  with [REDACTED]. A dotenv file's values are all masked, shaped or not,
  in its recorded content and in the output of a command that names one.
- Shell output and other text are cut to MAX_TEXT_CHARS (head and tail
  kept); a file's content over MAX_CONTENT_BYTES is dropped whole, so the
  viewer shows "too large" instead of a corrupted diff.

Redaction is a regex net for common shapes, not a guarantee: a secret with
no recognisable shape or name gets through.
"""
from __future__ import annotations

import os
import re

MASK = "[REDACTED]"
CONTENT_FIELDS = ("before_content", "after_content")
MAX_CONTENT_BYTES = 2_000_000
MAX_TEXT_CHARS = 64_000

# Possessive, bounded repeats: a backtracking name or scheme turns a long
# identifier-like line (minified code, a dotted path) into quadratic time.
_SECRET_WORD = re.compile(r"(?i)secret|token|api[_-]?key|access[_-]?key|private[_-]?key|"
                          r"passw(?:or)?d|pwd|(?<![a-z])pass(?![a-z])|credential|auth(?!or)|"
                          r"cookie|session[_-]?key|signature|dsn")
_KEYED = re.compile(r"""(["']?)(?<![A-Za-z0-9_.-])([A-Za-z0-9_.-]{1,80}+)\1(\s*+[:=]\s*+)"""
                    r"""("[^"\n]*+"|'[^'\n]*+'|[^\s,;&]++)""")


# --password value, --api-key=value; a value starting with "-" is the next flag.
_FLAG = re.compile(r"((?:^|\s)--?[A-Za-z0-9-]{1,40}+)(\s++|=)(?!-)(\S+)")
_SECRET_FLAG = re.compile(r"(?i)(password|passwd|token|secret|api-?key)$")


def _mask_flag(m: re.Match) -> str:
    if not _SECRET_FLAG.search(m.group(1)):
        return m.group(0)
    return f"{m.group(1)}{m.group(2)}{MASK}"


def _mask_keyed(m: re.Match) -> str:
    """NAME=value, NAME: value, "name": "value" where the name says it is a secret."""
    if not _SECRET_WORD.search(m.group(2)):
        return m.group(0)
    return f"{m.group(1)}{m.group(2)}{m.group(1)}{m.group(3)}{MASK}"


_PEM_BEGIN = re.compile(r"-----BEGIN [A-Z ]{0,40}PRIVATE KEY-----")
_PEM_END = re.compile(r"-----END [A-Z ]{0,40}PRIVATE KEY-----")
_PEM_BODY = re.compile(r"(?:\s*+[A-Za-z0-9+/=]++(?=[\r\n]|\Z))*+")  # whole base64 lines only


def _mask_pem(text: str) -> str:
    """A PEM private key through its END line; one that was cut off, through
    its base64 body. Each END is searched for once, so many BEGIN markers
    can't make this quadratic."""
    out, pos, ends_left = [], 0, True
    for begin in _PEM_BEGIN.finditer(text):
        if begin.start() < pos:
            continue
        end = _PEM_END.search(text, begin.end()) if ends_left else None
        ends_left = end is not None
        out += [text[pos:begin.start()], MASK]
        pos = end.end() if end else _PEM_BODY.match(text, begin.end()).end()
    return "".join(out) + text[pos:]


_PATTERNS: list[tuple[re.Pattern, object]] = [
    # scheme://user:password@host, and scheme://:password@host (Redis)
    (re.compile(r"\b([a-zA-Z][a-zA-Z0-9+.\-]{0,30}+://[^:/\s@]{0,256}+):([^@/\s]++)@"), rf"\1:{MASK}@"),
    # HTTP auth headers, quoted or not: everything after the colon.
    (re.compile(r"(?i)\b((?:proxy-)?authorization|x-api-key|x-auth-token|cookie|set-cookie)"
                r"([\"']?\s*[:=]\s*[\"']?)[^\r\n\"']+"), rf"\1\2{MASK}"),
    (re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._~+/=-]{8,}"), rf"\1 {MASK}"),
    # curl -u user:password; sshpass -p password; mysql -ppassword
    (re.compile(r"((?:^|\s)(?:-u|--user)[\s=]+[^\s:]++):(\S+)"), rf"\1:{MASK}"),
    (re.compile(r"(\bsshpass\b[^\n]{0,200}?\s-p)[ \t]*+(\S+)"), rf"\1 {MASK}"),
    (re.compile(r"(\b(?:mysql|mysqldump|mysqladmin|mariadb)\b[^\n]{0,200}?\s-p)(\S+)"), rf"\1{MASK}"),
    (_FLAG, _mask_flag),
    (_KEYED, _mask_keyed),
    # Provider tokens that are secrets on sight.
    (re.compile(r"\b(?:sk-[A-Za-z0-9_-]{16,}|(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{10,}|"
                r"gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|glpat-[A-Za-z0-9_-]{20,}|"
                r"xox[abposr]-[A-Za-z0-9-]{10,}|(?:AKIA|ASIA)[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{30,}|"
                r"npm_[A-Za-z0-9]{30,}|hf_[A-Za-z0-9]{30,})\b"), MASK),
    # JSON Web Tokens, matched only from the start of a token-character run.
    (re.compile(r"(?<![A-Za-z0-9_-])eyJ[A-Za-z0-9_-]{5,}+\.eyJ[A-Za-z0-9_-]{5,}+\.[A-Za-z0-9_-]++"), MASK),
]

# KEY=value lines of a dotenv file: every value is masked, not only shaped ones.
_DOTENV_LINE = re.compile(r"(?m)^([ \t]*+(?:export[ \t]++)?[A-Za-z_][A-Za-z0-9_.-]*+[ \t]*+=[ \t]*+)\S.*$")
_DOTENV_REF = re.compile(r"\.env\b")


def record_content() -> bool:
    return os.environ.get("PLAYHEAD_RECORD_CONTENT", "").lower() in ("1", "true", "yes")


def is_dotenv(path: str | None) -> bool:
    name = re.split(r"[/\\]", path or "")[-1].lower()
    return name == ".env" or name.startswith(".env.") or name.endswith(".env")


def _mask_dotenv(text: str) -> str:
    return _DOTENV_LINE.sub(rf"\1{MASK}", text)


def redact(text: str) -> str:
    text = _mask_pem(text)
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    return text


def cap(text: str, limit: int = MAX_TEXT_CHARS) -> str:
    if len(text) <= limit:
        return text
    half = limit // 2
    return f"{text[:half]}\n[... {len(text) - 2 * half} characters cut ...]\n{text[-half:]}"


def _clean_value(value):
    if isinstance(value, str):
        return cap(redact(value))
    if isinstance(value, dict):
        return {k: _clean_value(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_clean_value(v) for v in value]
    return value


def clean(record: dict) -> dict:
    """A copy of `record` that is safe to write: see the module docstring.
    Redaction runs before the cut, so a secret is never split in two."""
    record = dict(record)
    keep_content = record_content()
    dotenv = is_dotenv(record.get("file_path"))
    command, output = record.get("bash_command") or record.get("command"), record.get("bash_output")
    if isinstance(output, str) and isinstance(command, str) and _DOTENV_REF.search(command):
        record["bash_output"] = _mask_dotenv(output)
    for field in CONTENT_FIELDS:
        text = record.get(field)
        if not isinstance(text, str):
            continue
        if not keep_content or len(text.encode("utf-8", errors="replace")) > MAX_CONTENT_BYTES:
            record[field] = None
            continue
        record[field] = redact(_mask_dotenv(text) if dotenv else text)
    return {k: v if k in CONTENT_FIELDS else _clean_value(v) for k, v in record.items()}
