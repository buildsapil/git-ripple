import json
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest


def git(cwd, *args):
    result = subprocess.run(["git", *args], cwd=cwd, text=True, capture_output=True)
    if result.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed:\n{result.stderr}")
    return result.stdout.strip()


def commit(cwd, filename, content, message):
    Path(cwd, filename).write_text(content)
    git(cwd, "add", filename)
    git(cwd, "commit", "-q", "-m", message)
    return git(cwd, "rev-parse", "HEAD")


def contains(cwd, ancestor, ref):
    result = subprocess.run(["git", "merge-base", "--is-ancestor", ancestor, ref], cwd=cwd)
    return result.returncode == 0


@dataclass
class Stack:
    remote: Path
    work: Path
    teammate: Path
    config_dir: Path
    branches: list

    def write_config(self, name="demo", **overrides):
        config = {
            "name": name,
            "repo": str(self.work),
            "trunk": "origin/main",
            "branches": self.branches,
            **overrides,
        }
        path = self.config_dir / f"{name}.json"
        path.write_text(json.dumps(config))
        return path


@pytest.fixture(autouse=True)
def isolated_git(tmp_path, monkeypatch):
    """Keep the user's own git config, hooks and stack configs out of the tests."""
    gitconfig = tmp_path / "gitconfig"
    gitconfig.write_text(
        "[user]\n\tname = Test\n\temail = test@example.com\n"
        "[init]\n\tdefaultBranch = main\n"
        "[advice]\n\tdetachedHead = false\n"
    )
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(gitconfig))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))


@pytest.fixture
def stack(tmp_path):
    """A remote, my clone with p1 -> p2 -> p3 stacked on main, and a teammate's clone."""
    remote = tmp_path / "remote.git"
    work = tmp_path / "work"
    teammate = tmp_path / "teammate"

    git(tmp_path, "init", "-q", "--bare", str(remote))
    git(tmp_path, "clone", "-q", str(remote), str(work))
    commit(work, "app.txt", "line one\nline two\n", "Initial commit")
    git(work, "push", "-q", "origin", "main")

    branches = ["p1", "p2", "p3"]
    parent = "main"
    for branch in branches:
        git(work, "switch", "-q", "-c", branch, parent)
        commit(work, f"{branch}.txt", f"{branch}\n", f"Work on {branch}")
        git(work, "push", "-q", "origin", branch)
        parent = branch
    git(work, "switch", "-q", "main")

    git(tmp_path, "clone", "-q", str(remote), str(teammate))

    config_dir = tmp_path / "xdg" / "git-ripple"
    config_dir.mkdir(parents=True)
    result = Stack(remote, work, teammate, config_dir, branches)
    result.write_config()
    return result
