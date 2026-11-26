"""The project must not carry two organisation-specific names.

The words are assembled from code points rather than written literally, so this guard does
not itself put the forbidden text into the repository it is protecting. They are checked as
substrings, because a name can appear in a title, an example, a fixture or a comment and any
one of those is still the same prohibited reference.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Code-point sequences, deliberately not literals. See the module docstring.
FORBIDDEN = tuple(
    "".join(chr(codepoint) for codepoint in sequence)
    for sequence in (
        (0x6570, 0x636E, 0x5DE5, 0x5382),
        (0x798F, 0x5EFA, 0x7701, 0x5927, 0x6570, 0x636E, 0x96C6, 0x56E2),
        (0x798F, 0x5EFA, 0x7701, 0x5927, 0x6570, 0x636E),
        (0x798F, 0x5EFA, 0x5927, 0x6570, 0x636E, 0x96C6, 0x56E2),
        (0x798F, 0x5EFA, 0x5927, 0x6570, 0x636E),
        (0x5927, 0x6570, 0x636E, 0x96C6, 0x56E2),
    )
)

SKIPPED_DIRECTORIES = {
    ".git",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".venv",
    "build",
    "dist",
    "node_modules",
}


def _files() -> list[Path]:
    found: list[Path] = []
    for path in ROOT.rglob("*"):
        if not path.is_file():
            continue
        if any(part in SKIPPED_DIRECTORIES for part in path.relative_to(ROOT).parts):
            continue
        # SQLite and image files are data, not prose; reading them as UTF-8 would only add
        # noise. The guard is about names somebody could read in the project.
        if path.suffix.lower() in {".sqlite3", ".db", ".png", ".jpg", ".jpeg", ".gif", ".ico", ".woff", ".woff2"}:
            continue
        found.append(path)
    return found


def test_no_forbidden_organisation_names_appear_anywhere_in_the_project() -> None:
    findings: list[str] = []
    for path in _files():
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        if any(term in text for term in FORBIDDEN):
            findings.append(str(path.relative_to(ROOT)))
    assert not findings, "项目中出现了被禁止的组织名称，请删除相关字样：\n  " + "\n  ".join(sorted(findings))
