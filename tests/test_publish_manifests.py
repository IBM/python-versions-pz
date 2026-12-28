"""Exercise the real writer against isolated local Git repositories."""
import os
from pathlib import Path
import subprocess

import pytest

WRITER = Path(__file__).resolve().parents[1] / "scripts/publish-manifests.sh"


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "outputs"))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary"))
    git("init", "--bare", "-b", "main", "remote.git")
    git("init", "-b", "main", "work")
    monkeypatch.chdir("work")
    git("remote", "add", "origin", str(tmp_path / "remote.git"))
    git("config", "user.name", "test")
    git("config", "user.email", "test@example.org")
    git("config", "commit.gpgsign", "false")
    Path("versions-manifest.json").write_text("[]")
    git("add", "versions-manifest.json")
    git("commit", "-m", "initial")
    git("push", "origin", "main")
    Path("versions-manifests").mkdir()
    Path("versions-manifests/3.14.0-s390x.json").write_text("[{}]")
    Path("versions-manifest.json").write_text("[{}]")
    Path("unrelated").write_text("leave untouched")
    return tmp_path / "remote.git"


def test_publish_together_then_skip_unchanged(repo):
    subprocess.run([WRITER], check=True)
    head = git("rev-parse", "HEAD")
    assert git("--git-dir", str(repo), "rev-parse", "main") == head
    assert git("show", "--pretty=", "--name-only", "HEAD").splitlines() == [
        "versions-manifest.json", "versions-manifests/3.14.0-s390x.json"]
    subprocess.run([WRITER], check=True)
    assert git("rev-parse", "HEAD") == head


@pytest.mark.parametrize("reason,protected", [("GH006: Protected branch", True), ("storage error", False)])
def test_rejection_only_falls_back_for_policy(repo, reason, protected):
    hook = repo / "hooks/pre-receive"
    hook.write_text(f"#!/bin/sh\necho '{reason}' >&2\nexit 1\n")
    hook.chmod(0o755)
    base = git("rev-parse", "HEAD")
    result = subprocess.run([WRITER])
    assert git("--git-dir", str(repo), "rev-parse", "main") == base
    output = Path(os.environ["GITHUB_OUTPUT"])
    if protected:
        assert result.returncode == 0
        assert output.read_text().strip() == "fallback=true"
        assert git("rev-parse", "HEAD") == base
        assert len(git("diff", "--cached", "--name-only").splitlines()) == 2
    else:
        assert result.returncode != 0
        assert not output.exists()
