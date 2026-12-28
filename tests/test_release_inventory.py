import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile

import pytest

import release_inventory as ci
from generate_partial_manifest import parse_filename
from stage_release import stage

ROOT = Path(__file__).resolve().parents[1]
REPO = "IBM/python-versions-pz"
TAG = "3.13.13"


def release(tag=TAG, arch="ppc64le"):
    name = f"python-{tag}-linux-24.04-{arch}.tar.gz"
    url = f"https://github.com/{REPO}/releases/download/{tag}/{name}"
    return dict(tag_name=tag, draft=False, assets=[
        dict(name=name, state="uploaded", size=10, browser_download_url=url)
    ])


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    ci.MANIFEST.write_text("[]")
    return ci.inventory([release()], REPO)


@pytest.mark.parametrize("tag", [TAG, "3.15.0-alpha.1", "3.15.0-beta.1", "3.15.0-rc.2"])
def test_parse_native_tags(tag):
    assert parse_filename(release(tag)["assets"][0]["name"]) == dict(
        version=tag, arch="ppc64le", platform="linux", platform_version="24.04")


@pytest.mark.parametrize("field,value", [
    ("state", "starter"), ("size", 0), ("browser_download_url", "https://example.org/file"),
    ("name", "python-3.10.2-linux-24.04-ppc64le.tar.gz"),
])
def test_invalid_asset_fails_closed(field, value):
    item = release()
    item["assets"][0][field] = value
    with pytest.raises(ValueError):
        ci.inventory([item], REPO)


def test_duplicate_and_empty_inventory_rejected():
    for items in ([], [release(), release()]):
        with pytest.raises(ValueError):
            ci.inventory(items, REPO)


def test_partial_and_complete_build_plan(workspace):
    missing = ci.plan([TAG], workspace)
    assert len(missing) == 5
    assert dict(tag=TAG, arch="ppc64le", ubuntu="24.04") not in missing
    complete = {f"python-{TAG}-linux-{u}-{a}.tar.gz" for u in ci.TARGETS for a in ci.ARCHES}
    assert ci.plan([TAG], complete) == []


def test_repair_is_idempotent_and_preserves_upstream(workspace):
    with pytest.raises(ValueError, match="drift"):
        ci.reconcile(workspace, check=True)
    upstream = [dict(version=TAG, stable=True, release_url="", files=[
        dict(arch="x64", filename="upstream", platform="linux",
             download_url="https://github.com/actions/python-versions/releases/download/v/upstream")])]
    ci.reconcile(workspace, upstream)
    ci.reconcile(workspace, check=True)
    before = ci.MANIFEST.read_bytes()
    assert len(json.loads(before)[0]["files"]) == 2
    path = ci.PARTS / f"{TAG}-ppc64le.json"
    path.unlink()
    ci.reconcile(workspace)
    assert path.exists()
    assert ci.MANIFEST.read_bytes() == before
    data = json.loads(path.read_text())
    data[0]["files"] *= 2
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="duplicate"):
        ci.reconcile(workspace)


def test_prerelease_requires_explicit_selection(workspace):
    tag = "3.15.0-alpha.1"
    assets = ci.inventory([release(tag)], REPO)
    ci.reconcile(assets)
    assert not list(ci.PARTS.glob("*.json"))
    ci.reconcile(assets, include=[tag])
    assert json.loads(ci.MANIFEST.read_text())[0]["stable"] is False
    ci.reconcile(assets, check=True)


@pytest.mark.parametrize("auto,series,enabled", [
    ("false", "3.13", False), ("true", "", False), ("true", "3.13", True)])
def test_discovery_requires_both_settings(workspace, monkeypatch, auto, series, enabled):
    Path("inventory").write_text(json.dumps([release()]))
    Path("upstream").write_text(json.dumps([dict(version=TAG, release_url=
        f"https://github.com/actions/python-versions/releases/tag/{TAG}-123")]))
    for key, value in dict(GITHUB_REPOSITORY=REPO, GITHUB_OUTPUT="out",
                           AUTO_RELEASE=auto, PYTHON_SERIES=series).items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(sys, "argv", ["ci", "discover", "--inventory", "inventory",
                                      "--upstream", "upstream"])
    ci.main()
    assert Path("out").exists() == enabled
    if enabled:
        assert f'"source": "{TAG}-123"' in Path("out").read_text()


def test_stage_checks_gate_and_separates_reports(tmp_path):
    root = tmp_path / "artifacts"
    dest = tmp_path / "publish"
    assert stage(root, dest, TAG) == []
    for arch in ci.ARCHES:
        folder = root / f"python-tar-{TAG}-{arch}-24.04"
        folder.mkdir(parents=True)
        stem = f"python-{TAG}-linux-24.04-{arch}"
        with tarfile.open(folder / f"{stem}.tar.gz", "w:gz") as archive:
            archive.addfile(tarfile.TarInfo("bin/python"))
        for report in (f"{stem}.sbom.json", f"trivy-{stem}-vuln.json",
                       f"trivy-{stem}-secret.json", "trivy-gate.log"):
            (folder / report).write_text("{}")
        (folder / "trivy-gate-result.json").write_text('{"block":false}')
    assert len(stage(root, dest, TAG)) == 2
    assert len(list(dest.glob("*-trivy-gate.log"))) == 2
    (folder / "trivy-gate-result.json").write_text('{"block":true}')
    with pytest.raises(ValueError, match="gate failed"):
        stage(root, dest, TAG)


@pytest.mark.parametrize("message,count", [("connection reset", 3), ("compiler error", 1)])
def test_retry_limit_and_failure_code(tmp_path, message, count):
    sleep = tmp_path / "sleep"
    sleep.write_text("#!/bin/sh\nexit 0\n")
    sleep.chmod(0o755)
    result = subprocess.run([ROOT / "scripts/retry-network.sh", "bash", "-c",
                             f"echo '{message}'; exit 7"], capture_output=True, text=True,
                            env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}"})
    assert result.returncode == 7
    assert result.stdout.count(message) == count
