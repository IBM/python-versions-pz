"""Plan missing native builds and reconcile published assets without rebuilding."""
import argparse
import json
import os
import re
from pathlib import Path

import yaml

from generate_partial_manifest import parse_filename
from get_python_version import PythonManifestParser

ARCHES = ("ppc64le", "s390x")
TARGETS = ("22.04", "24.04", "26.04")
STABLE = re.compile(r"\d+\.\d+\.\d+")
MANIFEST = Path("versions-manifest.json")
PARTS = Path("versions-manifests")


def inventory(releases, repo):
    result = {}
    for release in releases:
        if release["draft"]:
            continue
        tag = release["tag_name"]
        for asset in release["assets"]:
            name = asset["name"]
            if name.endswith("-freethreaded.tar.gz"):
                continue  # Separate ABI, outside this build matrix.
            if not name.startswith("python-") or not name.endswith(".tar.gz"):
                continue
            parsed = parse_filename(name)
            url = f"https://github.com/{repo}/releases/download/{tag}/{name}"
            if (not parsed or parsed.pop("version") != tag or asset["state"] != "uploaded"
                    or asset["size"] <= 0 or asset["browser_download_url"] != url or name in result):
                raise ValueError(f"Unexpected or duplicate release asset: {tag}/{name}")
            result[name] = dict(filename=name, **parsed, download_url=url)
    if not result:
        raise ValueError("Empty release inventory, refusing to infer missing builds")
    return result


def select_tags(upstream, mode):
    parser = PythonManifestParser(upstream)
    if mode == "latest":
        override = Path(".github/release/python-tag-override.txt")
        tag = override.read_text().strip() if override.exists() else ""
        tags = [tag or parser.get_latest_version()]
    elif mode == "discover":
        # Report only. Supported series must be explicitly configured before automation.
        series = os.getenv("PYTHON_SERIES", "").split()
        tags = [v for v in parser.list_versions() if STABLE.fullmatch(v)
                and (not series or v.rsplit(".", 1)[0] in series)]
    else:
        path = Path(".github/release/python-tag-filter.yml")
        config = (yaml.safe_load(path.read_text()) or {}) if path.exists() else {}
        pattern = config.get("version") or parser.get_latest_version().rsplit(".", 1)[0] + ".*"
        types = config.get("release_types", ["stable"])
        if isinstance(types, str):
            types = types.split()
        if not types or set(types) - {"stable", "alpha", "beta", "rc"}:
            raise ValueError("Invalid release_types")
        tags = parser.list_versions(types, pattern)
    for tag in tags:
        if not tag or not parse_filename(f"python-{tag}-linux-24.04-s390x.tar.gz"):
            raise ValueError(f"Unsupported tag {tag!r}")
    return list(dict.fromkeys(tags))


def plan(tags, assets):
    return [dict(tag=tag, arch=arch, ubuntu=ubuntu)
            for tag in tags for arch in ARCHES for ubuntu in TARGETS
            if f"python-{tag}-linux-{ubuntu}-{arch}.tar.gz" not in assets]


def read_native(entries, assets, partial=False):
    seen = set()
    versions = set()
    for entry in entries:
        if entry["version"] in versions:
            raise ValueError(f"Duplicate version: {entry['version']}")
        versions.add(entry["version"])
        for item in entry["files"]:
            name = item["filename"]
            if (not partial and item["arch"] not in ARCHES and name not in assets
                    and not parse_filename(name)):
                continue
            if name not in assets:
                raise ValueError(f"Missing published asset: {name}")
            if (item != assets[name] or name in seen or parse_filename(name)["version"] != entry["version"]
                    or entry["stable"] != bool(STABLE.fullmatch(entry["version"]))):
                raise ValueError(f"Inconsistent or duplicate entry: {name}")
            seen.add(name)
    return seen


def reconcile(assets, upstream=None, include=(), check=False):
    current = json.loads(MANIFEST.read_text())
    aggregate = read_native(current, assets)
    native_order = [item["filename"] for entry in current for item in entry["files"]
                    if item["filename"] in aggregate]
    tracked = set()
    files = {}
    for path in sorted(PARTS.glob("*.json")):
        entries = json.loads(path.read_text())
        names = read_native(entries, assets, partial=True)
        if len(entries) != 1 or not names or tracked & names or any(
            path.stem != f"{parse_filename(n)['version']}-{assets[n]['arch']}" for n in names
        ):
            raise ValueError(f"Incorrect manifest location: {path}")
        files[path] = entries
        tracked.update(names)

    # Retain existing prereleases. New prereleases require explicit selection.
    wanted = tracked | aggregate
    for name in assets:
        tag = parse_filename(name)["version"]
        if STABLE.fullmatch(tag) or tag in include:
            wanted.add(name)
    print(f"{len(assets)} assets, {len(assets.keys() - wanted)} unlisted prerelease assets")
    for name in sorted(wanted - tracked):
        print(f"Missing architecture entry: {name}")
    for name in sorted(wanted - aggregate):
        print(f"Missing aggregate entry: {name}")
    if check:
        if wanted != tracked or wanted != aggregate:
            raise ValueError("Manifest drift detected")
        return

    if upstream is not None and (not upstream or not isinstance(upstream, list)):
        raise ValueError("Invalid upstream manifest")
    source = current if upstream is None else upstream
    if upstream is not None:
        for entry in source:
            if not entry.get("files") or not isinstance(entry.get("stable"), bool):
                raise ValueError(f"Invalid upstream entry: {entry.get('version')}")
            for item in entry["files"]:
                # Preserve the existing schema for platforms without an OS version.
                url = item.pop("download_url")
                if not url.startswith("https://github.com/actions/python-versions/releases/download/"):
                    raise ValueError(f"Unexpected upstream URL: {url}")
                item.setdefault("platform_version", None)
                item["download_url"] = url
    present = read_native(source, assets)
    merged = {entry["version"]: entry for entry in source}
    for name in native_order + sorted(wanted - aggregate):
        item = assets[name]
        tag = parse_filename(name)["version"]
        base = dict(version=tag, stable=bool(STABLE.fullmatch(tag)), release_url="")
        if name not in tracked:
            path = PARTS / f"{tag}-{item['arch']}.json"
            files.setdefault(path, [dict(base, files=[])])[0]["files"].append(item)
        if name not in present:
            merged.setdefault(tag, dict(base, files=[]))["files"].append(item)
    read_native(merged.values(), assets)
    PARTS.mkdir(exist_ok=True)
    for path, data in [*files.items(), (MANIFEST, list(merged.values()))]:
        if not path.exists() or json.loads(path.read_text()) != data:
            path.write_text(json.dumps(data, indent=2))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["latest", "matching", "discover", "sync", "check"])
    parser.add_argument("--inventory", type=Path, required=True)
    parser.add_argument("--upstream", type=Path)
    parser.add_argument("--include", default="[]")
    args = parser.parse_args()
    assets = inventory(json.loads(args.inventory.read_text()), os.environ["GITHUB_REPOSITORY"])
    upstream = json.loads(args.upstream.read_text()) if args.upstream else None
    if args.mode in ("sync", "check"):
        reconcile(assets, upstream, json.loads(args.include), args.mode == "check")
        return
    tags = select_tags(upstream, args.mode)
    cells = plan(tags, assets)
    pending = sorted({c["tag"] for c in cells})
    print(f"{len(tags)} selected tags, {len(cells)} missing builds")
    for cell in cells:
        print(cell)
    if args.mode == "discover":
        if os.getenv("AUTO_RELEASE") != "true" or not os.getenv("PYTHON_SERIES", "").strip():
            print("Discovery only. Scheduled publishing disabled.")
            return
    if len(cells) > 256:
        raise ValueError("Narrow the filter to at most 256 missing builds")
    if args.mode != "discover" and not tags:
        raise ValueError("No upstream versions matched")
    # Resolve the upstream git tag once, including releases beyond API page one.
    urls = {entry["version"]: entry["release_url"] for entry in upstream}
    for cell in cells:
        tag = cell["tag"]
        prefix = "https://github.com/actions/python-versions/releases/tag/"
        source = urls.get(tag, "").removeprefix(prefix)
        if not re.fullmatch(re.escape(tag) + r"-\d+", source):
            raise ValueError(f"Missing or unexpected upstream source tag for {tag}")
        cell["source"] = source
    if "GITHUB_OUTPUT" in os.environ:
        with open(os.environ["GITHUB_OUTPUT"], "a") as output:
            for key, value in dict(cells=cells, pending=pending, selected=tags).items():
                print(f"{key}={json.dumps(value)}", file=output)


if __name__ == "__main__":
    main()
