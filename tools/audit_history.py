"""Audit every commit of the repository for things that must not be published.

Checks every file version in the history (every blob reachable from any branch or tag), not only the current
tree:

- secrets: private keys, cloud and GitHub tokens, passwords in connection strings;
- personal details: e-mail addresses (other than GitHub no-reply addresses) and personal Windows paths;
- author and committer e-mail addresses of every commit;
- real-world coordinates in data files: rows with a UTM-sized easting and northing. These fail only in the
  current tree; older versions are listed as warnings so a reviewer can decide whether to rewrite history.

Run from the repository root: ``python tools/audit_history.py``. Exit code 1 when anything fails.
"""

from __future__ import annotations

import re
import subprocess
import sys

SECRET_PATTERNS = {
    "private key": re.compile(rb"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "AWS access key": re.compile(rb"\bAKIA[0-9A-Z]{16}\b"),
    "GitHub token": re.compile(rb"\bgh[pousr]_[A-Za-z0-9]{36,}\b|\bgithub_pat_[A-Za-z0-9_]{40,}"),
    "Slack token": re.compile(rb"\bxox[abpors]-[A-Za-z0-9-]{10,}"),
    "Google API key": re.compile(rb"\bAIza[0-9A-Za-z_-]{35}\b"),
    "password in a connection string": re.compile(rb"(?i)\b(password|pwd)\s*=\s*(?!\s*[;\"'<{$])[^;\s\"']{3,}"),
}
PERSONAL_PATTERNS = {
    "e-mail address": re.compile(rb"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}"),
    "personal Windows path": re.compile(rb"(?i)\b[A-Z]:\\\\?Users\\\\?(?!Public\b|<|\{|%)[A-Za-z0-9._-]+"),
    "network share": re.compile(rb"\\\\[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+\\"),
}
ALLOWED_EMAIL = re.compile(rb"(?i)(noreply@|@users\.noreply\.github\.com|@example\.(com|org)|"
                           rb"^git@github\.com|@anthropic\.com$)")
UTM_ROW = re.compile(rb"(?<![\d.])([1-8]\d{5}(?:\.\d+)?)\s*[,;\t]\s*([1-9]\d{6}(?:\.\d+)?)(?![\d.])")
DATA_SUFFIXES = (".csv", ".txt", ".asc", ".xyz", ".dxf", ".str")
THIS_FILE = "tools/audit_history.py"


def git(*args: str) -> bytes:
    return subprocess.run(["git", *args], check=True, capture_output=True).stdout


def blobs() -> dict[str, tuple[str, set[str]]]:
    """blob id -> (one path, set of commits) for every file version reachable from any ref."""
    out: dict[str, tuple[str, set[str]]] = {}
    for commit in git("rev-list", "--all").decode().split():
        for line in git("ls-tree", "-r", commit).decode("utf-8", "replace").splitlines():
            meta, path = line.split("\t", 1)
            _, kind, sha = meta.split()
            if kind == "blob":
                out.setdefault(sha, (path, set()))[1].add(commit[:7])
    return out


def main() -> int:
    failures, warnings = [], []
    head = {line.split()[2] for line in git("ls-tree", "-r", "HEAD").decode().splitlines()}
    for sha, (path, commits) in blobs().items():
        if path == THIS_FILE:
            continue
        data = git("cat-file", "-p", sha)
        where = f"{path} (in {len(commits)} commit(s), e.g. {sorted(commits)[0]})"
        for label, pat in SECRET_PATTERNS.items():
            if pat.search(data):
                failures.append(f"{label}: {where}")
        for label, pat in PERSONAL_PATTERNS.items():
            for m in pat.finditer(data):
                if label == "e-mail address" and ALLOWED_EMAIL.search(m.group(0)):
                    continue
                failures.append(f"{label} {m.group(0)[:40]!r}: {where}")
                break
        if path.lower().endswith(DATA_SUFFIXES):
            hits = len(UTM_ROW.findall(data))
            if hits:
                msg = f"{hits} UTM-sized coordinate row(s): {where}"
                (failures if sha in head else warnings).append(msg)
    for line in git("log", "--all", "--format=%ae %ce").decode().split("\n"):
        for email in line.split():
            if not ALLOWED_EMAIL.search(email.encode()):
                failures.append(f"commit e-mail address not a no-reply address: {email}")
    n_commits = len(git("rev-list", "--all").split())
    print(f"audited {n_commits} commits")
    for w in sorted(set(warnings)):
        print("WARNING (older version only):", w)
    for f in sorted(set(failures)):
        print("FAIL:", f)
    print("result:", "FAIL" if failures else "pass", f"({len(set(failures))} failures, {len(set(warnings))} warnings)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
