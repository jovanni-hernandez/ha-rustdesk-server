"""Fail on common committed-secret filenames and high-signal secret patterns."""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SECRET_NAMES = {
    "id_ed25519",
    "id_ed25519.pub",
    "secrets.yaml",
    "secrets.yml",
}
SECRET_SUFFIXES = {".key", ".pem", ".p12", ".pfx"}
PATTERNS = (
    (
        "private-key block",
        re.compile("-----BEGIN " + r"(?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    ),
    ("GitHub token", re.compile(r"\b(?:gh[pousr]_|github_pat_)[A-Za-z0-9_]{20,}\b")),
    ("AWS access key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("Slack token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{20,}\b")),
)


def is_secret_path(path: Path) -> bool:
    name = path.name
    return (
        name in SECRET_NAMES
        or (name.startswith(".env") and name != ".env.example")
        or path.suffix.lower() in SECRET_SUFFIXES
    )


def main() -> int:
    violations: list[tuple[str, str]] = []

    for path in ROOT.rglob("*"):
        if path.is_symlink() or not path.is_file() or ".git" in path.parts:
            continue

        relative = path.relative_to(ROOT).as_posix()
        if is_secret_path(path):
            violations.append((relative, "sensitive filename"))
            continue

        try:
            content = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue

        for label, pattern in PATTERNS:
            if pattern.search(content):
                violations.append((relative, label))

    if violations:
        print(
            "Secret-hygiene check failed. Contents are intentionally not shown:",
            file=sys.stderr,
        )
        for relative, label in sorted(set(violations)):
            print(f" - {relative}: {label}", file=sys.stderr)
        return 1

    print("Secret-hygiene check passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
