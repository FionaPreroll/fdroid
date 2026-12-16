#!/usr/bin/env python3
"""Collect the APKs listed in apps.yml into the APK archive, then fetch the
archive into fdroid/repo/ for `fdroid update`.

The archive is the release `apk-archive` of this repository: one asset per
version, named <id>_<versionCode>.apk, plus state.json, which records which
source assets were already archived, so an unchanged release is not
downloaded again. For a trial run without GitHub writes, --local-archive DIR
uses a directory instead.

Every new APK is checked before it is archived: its package ID must be the
one in apps.yml and its signing certificate must have the SHA-256 given
there. A failing app is reported and skipped; the other apps go on.

Writes changed=true|false and errors=N to $GITHUB_OUTPUT when it is set.
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
STATE = "state.json"


def log(msg):
    print(msg, flush=True)


def error(msg):
    # Shown as an annotation on the workflow run.
    print(f"::error::{msg}", flush=True)


def gh(*args, capture=True):
    res = subprocess.run(["gh", *args], check=True, text=True,
                         stdout=subprocess.PIPE if capture else None)
    return res.stdout


def gh_json(*args):
    return json.loads(gh(*args))


class ReleaseArchive:
    """The archive as assets of a GitHub release."""

    def __init__(self, repo, tag):
        self.repo, self.tag = repo, tag
        try:
            info = gh_json("release", "view", tag, "-R", repo, "--json", "assets")
        except subprocess.CalledProcessError:
            log(f"Creating release {tag} in {repo}")
            gh("release", "create", tag, "-R", repo, "--title", "APK archive",
               "--latest=false", "--notes",
               "Storage for the APKs of the F-Droid repo; updated by the "
               "workflow sync.yml. Install the apps through the repo instead: "
               f"https://github.com/{repo}#readme")
            info = {"assets": []}
        self.names = {a["name"] for a in info["assets"]}

    def load_state(self):
        if STATE not in self.names:
            return {}
        with tempfile.TemporaryDirectory() as tmp:
            gh("release", "download", self.tag, "-R", self.repo, "-p", STATE, "-D", tmp)
            return json.loads((Path(tmp) / STATE).read_text())

    def save_state(self, state):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / STATE
            p.write_text(json.dumps(state, indent=1, sort_keys=True) + "\n")
            gh("release", "upload", self.tag, "-R", self.repo, str(p), "--clobber")
        self.names.add(STATE)

    def add(self, path, name):
        target = Path(path).with_name(name)
        if Path(path) != target:
            shutil.copyfile(path, target)
        gh("release", "upload", self.tag, "-R", self.repo, str(target), "--clobber")
        self.names.add(name)

    def remove(self, name):
        gh("release", "delete-asset", self.tag, name, "-R", self.repo, "-y")
        self.names.discard(name)

    def fetch(self, names, dest):
        for name in names:
            if not (dest / name).exists():
                gh("release", "download", self.tag, "-R", self.repo, "-p", name, "-D", str(dest))


class LocalArchive:
    """The archive as a local directory, for trial runs."""

    def __init__(self, path):
        self.path = Path(path)
        self.path.mkdir(parents=True, exist_ok=True)
        self.names = {p.name for p in self.path.iterdir()}

    def load_state(self):
        p = self.path / STATE
        return json.loads(p.read_text()) if p.exists() else {}

    def save_state(self, state):
        (self.path / STATE).write_text(json.dumps(state, indent=1, sort_keys=True) + "\n")
        self.names.add(STATE)

    def add(self, path, name):
        shutil.copyfile(path, self.path / name)
        self.names.add(name)

    def remove(self, name):
        (self.path / name).unlink()
        self.names.discard(name)

    def fetch(self, names, dest):
        for name in names:
            if not (dest / name).exists():
                shutil.copyfile(self.path / name, dest / name)


def apk_info(path):
    # fdroidserver reads the manifest and the signature without the Android SDK.
    import fdroidserver.common as common
    common.config = common.config or {}
    appid, version_code, version_name = common.get_apk_id(str(path))
    return appid, int(version_code), version_name, common.apk_signer_fingerprint(str(path))


def candidates(app, keep):
    """The newest `keep` matching assets of the app's repo, newest first."""
    tag_re, asset_re = re.compile(app["tag"]), re.compile(app["asset"])
    releases = gh_json("api", f"repos/{app['repo']}/releases?per_page=50")
    found = []
    for rel in releases:
        if rel["draft"] or rel["prerelease"] or not tag_re.search(rel["tag_name"]):
            continue
        for asset in rel["assets"]:
            if asset_re.search(asset["name"]):
                found.append((rel, asset))
                break
        if len(found) >= keep:
            break
    return found


def download(url, dest):
    with urllib.request.urlopen(url) as resp, open(dest, "wb") as out:
        shutil.copyfileobj(resp, out)


def versions_of(names, appid):
    pat = re.compile(re.escape(appid) + r"_(\d+)\.apk$")
    return sorted((int(m.group(1)) for n in names if (m := pat.match(n))), reverse=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--config", default=ROOT / "apps.yml", type=Path)
    ap.add_argument("--archive-repo", default=os.environ.get("GITHUB_REPOSITORY", "FionaPreroll/fdroid"))
    ap.add_argument("--archive-tag", default="apk-archive")
    ap.add_argument("--local-archive", type=Path, help="use this directory instead of the release")
    ap.add_argument("--fetch", type=Path, help="afterwards copy the archived APKs of all apps here")
    args = ap.parse_args()

    cfg = yaml.safe_load(args.config.read_text())
    keep = int(cfg.get("keep_versions", 3))
    archive = LocalArchive(args.local_archive) if args.local_archive else ReleaseArchive(args.archive_repo, args.archive_tag)
    state = archive.load_state()
    changed, errors = False, 0

    with tempfile.TemporaryDirectory() as tmp:
        for app in cfg["apps"]:
            appid = app["id"]
            log(f"== {appid} ({app['repo']})")
            try:
                found = candidates(app, keep)
            except subprocess.CalledProcessError as e:
                error(f"{appid}: cannot list the releases of {app['repo']}: {e}")
                errors += 1
                continue
            if not found:
                log("   no matching release yet")
            before = versions_of(archive.names, appid)
            for rel, asset in found:
                key = f"{app['repo']}#{asset['id']}@{asset['updated_at']}"
                if key in state:
                    log(f"   {rel['tag_name']}/{asset['name']}: known, {state[key]}")
                    continue
                path = Path(tmp) / asset["name"]
                download(asset["browser_download_url"], path)
                got_id, code, name, signer = apk_info(path)
                where = f"{rel['tag_name']}/{asset['name']} ({name}, {code})"
                if got_id != appid:
                    error(f"{appid}: {where} has the package ID {got_id}; skipped")
                    errors += 1
                    continue
                if signer.lower() != app["signer"].lower():
                    error(f"{appid}: {where} is signed by {signer}, expected {app['signer']}; skipped")
                    errors += 1
                    continue
                target = f"{appid}_{code}.apk"
                if target in archive.names:
                    log(f"   {where}: already archived")
                else:
                    if before and code < before[0]:
                        log(f"::warning::{appid}: {where} is older than the archived {before[0]}")
                    archive.add(path, target)
                    changed = True
                    log(f"   {where}: archived as {target}")
                state[key] = target
                path.unlink(missing_ok=True)

            for code in versions_of(archive.names, appid)[keep:]:
                archive.remove(f"{appid}_{code}.apk")
                changed = True
                log(f"   removed {appid}_{code}.apk (only {keep} versions are kept)")

    # Forget sources whose archived file is gone, so state.json stays small.
    state = {k: v for k, v in state.items() if v in archive.names}
    archive.save_state(state)

    if args.fetch:
        args.fetch.mkdir(parents=True, exist_ok=True)
        ids = {a["id"] for a in cfg["apps"]}
        names = sorted(n for n in archive.names
                       if n.endswith(".apk") and n.rsplit("_", 1)[0] in ids)
        archive.fetch(names, args.fetch)
        log(f"Fetched {len(names)} APKs into {args.fetch}")

    log(f"changed={str(changed).lower()} errors={errors}")
    if out := os.environ.get("GITHUB_OUTPUT"):
        with open(out, "a") as f:
            f.write(f"changed={str(changed).lower()}\nerrors={errors}\n")


if __name__ == "__main__":
    sys.exit(main())
