"""The fixed rules a staged change is scanned against.

Every finding here can be accepted by a person with `commit-warden allow`.
Failing project checks are handled in checks.py and can never be accepted.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Iterable, List

from .gitrepo import Repo, StagedFile

GUARDED_SCRIPTS = ("typecheck", "check-types", "lint", "test")
MAX_LINE = 2000  # longer added lines are minified or generated; skip them

TEST_FILE = re.compile(
    r"(^|/)(__tests__|__snapshots__|tests?|spec|e2e)/|"
    r"\.(test|spec)\.[a-z0-9]+$|\.snap$|"
    r"(^|/)test_[^/]+\.py$|_test\.(py|go|rb)$|Tests?\.(php|java|kt|swift|cs)$",
    re.I,
)
SKIP_MARK = re.compile(
    r"\b(it|test|describe|suite)\.(skip|only|todo)\b|(?<![.\w])x(it|describe|test)\s*\(|(?<![.\w])f(it|describe)\s*\(|"
    r"@pytest\.mark\.(skip|xfail)|@unittest\.skip|\bt\.Skip(f|Now)?\(|@Disabled\b|@Ignore\b|markTestSkipped"
)
CONFIG_FILE = re.compile(
    r"(^|/)(\.?eslint(rc|\.config)[^/]*|\.oxlintrc[^/]*|oxlint\.json|biome\.jsonc?|\.prettierrc[^/]*|"
    r"(vitest|jest|playwright|karma|cypress)\.(config|workspace)\.[a-z]+|pytest\.ini|tox\.ini|\.flake8|"
    r"ruff\.toml|\.ruff\.toml|phpunit\.xml(\.dist)?|phpstan\.neon(\.dist)?|\.golangci\.ya?ml|"
    r"knip\.jsonc?|lefthook\.ya?ml|\.pre-commit-config\.ya?ml)$|"
    r"(^|/)(\.husky|\.githooks)/|(^|/)\.github/workflows/"
)
FILE_DISABLE = re.compile(
    r"@ts-nocheck|/\*\s*(eslint|oxlint)-disable\s*\*/|//\s*(eslint|oxlint)-disable\s*$|"
    r"#\s*(ruff:\s*noqa\s*$|flake8:\s*noqa\s*$|pylint:\s*skip-file|mypy:\s*ignore-errors)|"
    r"@phpstan-ignore-file|//\s*nolint:all|//go:build ignore"
)
SECRETS = (
    ("private-key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("aws-key", re.compile(r"\b(AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("github-token", re.compile(r"\b(gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{40,})")),
    ("api-key", re.compile(r"\bsk-(ant-|or-v1-|proj-)?[A-Za-z0-9_-]{24,}")),
    ("stripe-key", re.compile(r"\b[sr]k_live_[A-Za-z0-9]{20,}")),
    ("slack-token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{20,}")),
    ("google-key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{15,}\.eyJ[A-Za-z0-9_-]{15,}\.[A-Za-z0-9_-]{10,}")),
    ("url-password", re.compile(r"\b[a-z][a-z0-9+.-]*://[^\s:/@'\"]+:[^\s:/@'\"${}<>]{6,}@[^\s'\"]+")),
    (
        "assigned-secret",
        re.compile(
            r"(?i)\b[\w.-]*(secret|passwd|password|api[_-]?key|access[_-]?token|auth[_-]?token|private[_-]?key)\b"
            r"['\"]?\s*[:=]\s*['\"]([^'\"\s]{16,})['\"]"
        ),
    ),
)
SOFT_SECRETS = ("assigned-secret", "url-password")  # these skip obvious placeholders
PLACEHOLDER = re.compile(
    r"(?i)(example|placeholder|changeme|your[_-]|xxxx|\*\*\*\*|<[^>]+>|\$\{|process\.env|dummy|test[_-]?key|fake)"
)
ENV_FILE = re.compile(r"(^|/)\.env(\.(?!example$|sample$|template$|dist$)[^/]+)?$")


@dataclass(frozen=True, order=True)
class Finding:
    rule: str  # secret, tests, config, disable
    path: str
    line: int  # 0 when the finding is about the whole file
    message: str

    def where(self) -> str:
        return f"{self.path}:{self.line}" if self.line else self.path


def removed_lines(repo: Repo, base: str, was: str, path: str) -> int:
    """How many non-blank lines of the base version of a file are gone from the staged version."""
    remaining: dict = {}
    for line in repo.show(f":{path}").splitlines():
        remaining[line] = remaining.get(line, 0) + 1
    gone = 0
    for line in repo.show(f"{base}:{was}").splitlines():
        if not line.strip():
            continue
        if remaining.get(line, 0) > 0:
            remaining[line] -= 1
        else:
            gone += 1
    return gone


def script_changes(repo: Repo) -> List[str]:
    """Guarded package.json scripts that the staged change rewrites or removes."""
    try:
        old = json.loads(repo.show("HEAD:package.json") or "{}").get("scripts", {}) or {}
        new = json.loads(repo.show(":package.json") or "{}").get("scripts", {}) or {}
    except (ValueError, AttributeError):
        return []
    return [n for n in GUARDED_SCRIPTS if n in old and old[n] != new.get(n)]


def _existing_file_findings(repo: Repo, f: StagedFile, base: str) -> List[Finding]:
    """An existing test that is deleted or loses lines; an existing check config that changes."""
    deleted = f.status == "D"
    target = f.was if deleted else f.path
    out: List[Finding] = []
    if TEST_FILE.search(f.was):
        gone = 0 if deleted else removed_lines(repo, base, f.was, f.path)
        if deleted:
            out.append(Finding("tests", f.was, 0, "an existing test file is deleted"))
        elif gone:
            out.append(Finding("tests", f.path, 0, f"{gone} line(s) of an existing test are removed or rewritten"))
    if CONFIG_FILE.search(target):
        out.append(Finding("config", target, 0, f"a check configuration file is {'deleted' if deleted else 'edited'}"))
    return out


def file_findings(repo: Repo, f: StagedFile, base: str) -> List[Finding]:
    """Findings about whole files: deleted or rewritten tests, config edits, env files."""
    out = _existing_file_findings(repo, f, base) if repo.exists_at(base, f.was) else []
    if f.status == "D":
        return out
    if f.path == "package.json":
        out += [Finding("config", f.path, 0, f'the "{n}" script is changed or removed') for n in script_changes(repo)]
    if ENV_FILE.search(f.path):
        out.append(Finding("secret", f.path, 0, "an environment file is being committed"))
    return out


def secret_in(text: str) -> str:
    """The name of the first secret pattern found in a line, or ""."""
    for name, rx in SECRETS:
        m = rx.search(text)
        if m and not (name in SOFT_SECRETS and PLACEHOLDER.search(m.group(0))):
            return name
    return ""


def line_findings(repo: Repo, path: str) -> List[Finding]:
    """Findings about added lines: skip markers, whole-file disables, secrets."""
    if repo.is_binary(path):
        return []
    is_test = bool(TEST_FILE.search(path))
    out: List[Finding] = []
    for n, text in repo.added_lines(path):
        if len(text) > MAX_LINE:
            continue
        if is_test and SKIP_MARK.search(text):
            out.append(Finding("tests", path, n, "a test is skipped, focused or marked todo"))
        if FILE_DISABLE.search(text):
            out.append(Finding("disable", path, n, "checks are switched off for a whole file"))
        name = secret_in(text)
        if name:
            out.append(Finding("secret", path, n, f"looks like a secret ({name})"))
    return out


def scan(repo: Repo) -> List[Finding]:
    """Every finding in the staged change, sorted."""
    base = repo.base_ref()
    found: List[Finding] = []
    for f in repo.staged():
        found += file_findings(repo, f, base)
        if f.status != "D":
            found += line_findings(repo, f.path)
    return sorted(set(found))


def fingerprint(repo: Repo, findings: Iterable[Finding]) -> str:
    """Ties an approval to these exact findings on this exact staged content."""
    h = hashlib.sha256()
    for f in sorted(findings):
        h.update(f"{f.rule}|{f.path}|{f.line}|{f.message}|{repo.staged_blob(f.path)}\n".encode())
    return h.hexdigest()
