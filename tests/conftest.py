import os
import subprocess

import pytest

from commit_warden.gitrepo import Repo


class Project:
    """A throwaway git repository with helpers to stage and commit."""

    def __init__(self, root):
        self.root = str(root)
        self.repo = Repo(self.root)

    def git(self, *args, check=True):
        return subprocess.run(["git", *args], cwd=self.root, capture_output=True, text=True, check=check)

    def write(self, path, text):
        full = os.path.join(self.root, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w") as f:
            f.write(text)
        self.git("add", path)

    def delete(self, path):
        self.git("rm", "-q", path)

    def commit(self, msg="commit", verify=False):
        args = ["commit", "-q", "-m", msg] + ([] if verify else ["--no-verify"])
        return self.git(*args, check=False)


@pytest.fixture
def home(tmp_path, monkeypatch):
    h = tmp_path / "warden-home"
    monkeypatch.setenv("WARDEN_HOME", str(h))
    return h


@pytest.fixture
def project(tmp_path, home, monkeypatch):
    root = tmp_path / "proj"
    root.mkdir()
    for k in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):
        monkeypatch.delenv(k, raising=False)
    p = Project(root)
    p.git("init", "-q", "-b", "main")
    p.git("config", "user.email", "test@example.com")
    p.git("config", "user.name", "Test")
    p.git("config", "commit.gpgsign", "false")
    p.write("README.md", "hello\n")
    p.commit("initial")
    monkeypatch.chdir(root)
    return p


@pytest.fixture
def no_checks(project):
    """Settings with no project checks, so tests exercise the rules alone."""
    from commit_warden import state
    from commit_warden.state import Store

    state.write_json(Store(project.repo).path("config.json"), {"checks": []})
    return project
