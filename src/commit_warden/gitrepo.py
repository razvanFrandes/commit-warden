"""A thin wrapper around the git command line, scoped to one repository."""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass
from typing import List, Tuple

GIT_ENV_VARS = ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "GIT_PREFIX")


def run_git(*args: str, cwd: str | None = None) -> Tuple[int, str]:
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, errors="replace")
    return r.returncode, r.stdout


def find_root(cwd: str | None = None) -> str | None:
    code, out = run_git("rev-parse", "--show-toplevel", cwd=cwd)
    return out.strip() if code == 0 and out.strip() else None


@dataclass(frozen=True)
class StagedFile:
    status: str  # A, M, D, R, C, T
    path: str  # path in the staged version
    old_path: str | None = None  # set for renames and copies

    @property
    def was(self) -> str:
        return self.old_path or self.path


class Repo:
    def __init__(self, root: str):
        self.root = root

    @classmethod
    def at(cls, cwd: str | None = None) -> Repo | None:
        root = find_root(cwd)
        return cls(root) if root else None

    def git(self, *args: str) -> str:
        code, out = run_git(*args, cwd=self.root)
        return out if code == 0 else ""

    def ok(self, *args: str) -> bool:
        return run_git(*args, cwd=self.root)[0] == 0

    @property
    def common_dir(self) -> str:
        d = self.git("rev-parse", "--git-common-dir").strip()
        return os.path.realpath(os.path.join(self.root, d)) if d else ""

    @property
    def head(self) -> str:
        return self.git("rev-parse", "--verify", "-q", "HEAD").strip()

    def base_ref(self) -> str:
        """Where "tests that already existed" are measured from: the fork point off the main branch."""
        head = self.head
        if not head:
            return ""
        current = self.git("symbolic-ref", "--short", "-q", "HEAD").strip()
        main = self.git("symbolic-ref", "--short", "-q", "refs/remotes/origin/HEAD").strip()
        for cand in (main, "main", "master"):
            if not cand or cand == current or cand.endswith("/" + current):
                continue
            mb = self.git("merge-base", "HEAD", cand).strip()
            if mb and mb != head:
                return mb
        return head

    def exists_at(self, ref: str, path: str) -> bool:
        return bool(ref) and self.ok("cat-file", "-e", f"{ref}:{path}")

    def show(self, spec: str) -> str:
        return self.git("show", spec)

    def staged(self) -> List[StagedFile]:
        parts = [p for p in self.git("diff", "--cached", "--name-status", "-M", "-z").split("\0") if p]
        files, i = [], 0
        while i < len(parts):
            status = parts[i][0]
            if status in "RC":
                files.append(StagedFile(status, parts[i + 2], parts[i + 1]))
                i += 3
            else:
                files.append(StagedFile(status, parts[i + 1]))
                i += 2
        return files

    def is_binary(self, path: str) -> bool:
        return self.git("diff", "--cached", "--numstat", "--", path).startswith("-")

    def added_lines(self, path: str) -> List[Tuple[int, str]]:
        """(line number, text) for every line the staged change adds to a file."""
        res, n = [], 0
        for line in self.git("diff", "--cached", "-U0", "--no-color", "--", path).splitlines():
            m = re.match(r"@@ -\d+(?:,\d+)? \+(\d+)", line)
            if m:
                n = int(m.group(1))
            elif line.startswith("+") and not line.startswith("+++"):
                res.append((n, line[1:]))
                n += 1
        return res

    def staged_blob(self, path: str) -> str:
        return self.git("rev-parse", f":{path}").strip()

    def write_tree(self) -> str:
        return self.git("write-tree").strip()

    def hook_path(self) -> str:
        custom = self.git("config", "core.hooksPath").strip()
        d = os.path.join(self.root, custom) if custom else os.path.join(self.common_dir, "hooks")
        return os.path.join(d, "pre-commit")
