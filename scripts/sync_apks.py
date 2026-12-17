#!/usr/bin/env python3
"""Keep the APK archive up to date with the app releases listed in apps.yml.

The archive is the release `apk-archive` of this repository: one asset per
version, named <id>_<versionCode>.apk, plus state.json, which records which
source assets were already archived, so that an unchanged release is not
downloaded again. With --local-archive DIR, a directory stands in for it.

Two steps, run in different jobs of sync.yml:

  collect  Needs no write access and no key. Lists the app releases,
           downloads new APKs, reads package name, versionCode and signer
           with fdroidserver, and keeps only APKs with the package name and
           signer from apps.yml. Writes them, renamed, to --out together
           with plan.json.

  fetch    Copies the APKs that will stay, archived and new, to --dest for
           `fdroid update`.

  publish  Runs in the job that may write. Trusts nothing from collect: it
           checks every new APK again with apksigner from the Android SDK
           (not with the parser that read the untrusted downloads), then
           uploads it, removes versions beyond keep_versions and saves
           state.json.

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
PLAN = "plan.json"
APK_NAME = re.compile(r"^([A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)+)_(\d+)\.apk$")


SIGNER_RE = re.compile(r"^(?:V\d+(?:\.\d+)? )?Signer[^:\n]*?:? *certificate SHA-256 digest: *([0-9a-fA-F]{64})\s*$", re.M)

def log(msg):
    print(msg, flush=True)


def error(msg):
    # Shown as an annotation on the workflow run.
    print(f"::error::{msg}", flush=True)


def output(**values):
    log(" ".join(f"{k}={v}" for k, v in values.items()))
    if out := os.environ.get("GITHUB_OUTPUT"):
        with open(out, "a") as f:
            f.writelines(f"{k}={v}\n" for k, v in values.items())


def gh(*args):
    return subprocess.run(["gh", *args], check=True, text=True, stdout=subprocess.PIPE).stdout


class ReleaseArchive:
    """The archive as assets of a GitHub release."""

    def __init__(self, repo, tag, create=False):
        self.repo, self.tag = repo, tag
        try:
            info = json.loads(gh("release", "view", tag, "-R", repo, "--json", "assets"))
        except subprocess.CalledProcessError:
            if not create:
                log(f"No release {tag} in {repo} yet")
                self.names = set()
                return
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

    def add(self, path):
        gh("release", "upload", self.tag, "-R", self.repo, str(path), "--clobber")
        self.names.add(Path(path).name)

    def remove(self, name):
        gh("release", "delete-asset", self.tag, name, "-R", self.repo, "-y")
        self.names.discard(name)

    def fetch(self, name, dest):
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

    def add(self, path):
        shutil.copyfile(path, self.path / Path(path).name)
        self.names.add(Path(path).name)

    def remove(self, name):
        (self.path / name).unlink()
        self.names.discard(name)

    def fetch(self, name, dest):
        shutil.copyfile(self.path / name, Path(dest) / name)


def open_archive(args, create=False):
    if args.local_archive:
        return LocalArchive(args.local_archive)
    return ReleaseArchive(args.archive_repo, args.archive_tag, create)


def versions_of(names, appid):
    found = [(m.group(1), int(m.group(2))) for n in names if (m := APK_NAME.match(n))]
    return sorted((code for i, code in found if i == appid), reverse=True)


def keep_names(names, apps, keep):
    """The archived APKs of the listed apps that stay: the newest `keep` each."""
    return {f"{a['id']}_{c}.apk" for a in apps for c in versions_of(names, a["id"])[:keep]}


# ---------------------------------------------------------------- collect

def apk_info(path):
    # fdroidserver reads the manifest and the signature. It runs on untrusted
    # downloads, which is why this step has no key and no write access.
    import fdroidserver.common as common
    common.config = common.config or {}
    appid, version_code, version_name = common.get_apk_id(str(path))
    return appid, int(version_code), version_name, common.apk_signer_fingerprint(str(path))


def candidates(app, keep):
    """The newest `keep` matching assets of the app's repo, newest first."""
    tag_re, asset_re = re.compile(app["tag"]), re.compile(app["asset"])
    releases = json.loads(gh("api", f"repos/{app['repo']}/releases?per_page=50"))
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


def collect(args, cfg):
    keep = int(cfg.get("keep_versions", 3))
    ids = {a["id"] for a in cfg["apps"]}
    archive = open_archive(args)
    state = archive.load_state()
    out = args.out
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    plan = {"new": {}, "state": {}}
    errors = 0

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
                path = Path(tmp) / f"download-{asset['id']}.apk"
                download(asset["browser_download_url"], path)
                try:
                    got_id, code, name, signer = apk_info(path)
                except Exception as e:  # a broken or hostile file
                    error(f"{appid}: {rel['tag_name']}/{asset['name']} cannot be read: {e}")
                    errors += 1
                    continue
                where = f"{rel['tag_name']}/{asset['name']} ({name}, {code})"
                if got_id != appid:
                    error(f"{appid}: {where} has the package name {got_id}; skipped")
                    errors += 1
                    continue
                if signer.lower() != app["signer"].lower():
                    error(f"{appid}: {where} is signed by {signer}, expected {app['signer']}; skipped")
                    errors += 1
                    continue
                target = f"{appid}_{code}.apk"
                plan["state"][key] = target
                if target in archive.names or target in plan["new"]:
                    log(f"   {where}: already archived")
                    continue
                if before and code < before[0]:
                    log(f"::warning::{appid}: {where} is older than the archived {before[0]}")
                shutil.move(path, out / target)
                plan["new"][target] = appid
                log(f"   {where}: new, {target}")

    staying = keep_names(archive.names | set(plan["new"]), cfg["apps"], keep)
    removed = sorted(n for n in archive.names
                     if (m := APK_NAME.match(n)) and m.group(1) in ids and n not in staying)
    for n in removed:
        log(f"   {n} goes (only {keep} versions are kept)")
    (out / PLAN).write_text(json.dumps(plan, indent=1, sort_keys=True) + "\n")

    output(changed=str(bool(plan["new"] or removed)).lower(), errors=errors)
    return 0


def fetch(args, cfg):
    """Copy the APKs that stay (archived or new) to --dest for fdroid update."""
    keep = int(cfg.get("keep_versions", 3))
    plan = json.loads((args.out / PLAN).read_text())
    archive = open_archive(args)
    staying = keep_names(archive.names | set(plan["new"]), cfg["apps"], keep)
    dest = args.dest
    dest.mkdir(parents=True, exist_ok=True)
    for name in sorted(staying):
        if name in plan["new"]:
            shutil.copyfile(args.out / name, dest / name)
        elif not (dest / name).exists():
            archive.fetch(name, dest)
    log(f"{len(staying)} APKs in {dest}")
    return 0


# ---------------------------------------------------------------- publish

def apksigner():
    if tool := shutil.which("apksigner"):
        return tool
    tools = sorted(Path(os.environ.get("ANDROID_HOME", "/nonexistent")).glob("build-tools/*/apksigner"))
    if not tools:
        sys.exit("apksigner not found")
    return str(tools[-1])


def signer_of(path):
    """SHA-256 of the signer's certificate as apksigner verifies it, or None."""
    res = subprocess.run([apksigner(), "verify", "--print-certs", str(path)],
                         text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if res.returncode != 0:
        return None
    # Newer apksigner versions print "V3.0 Signer: certificate ..." instead of
    # "Signer #1 certificate ...", so take every form and require one signer.
    signers = {s.lower() for s in SIGNER_RE.findall(res.stdout)}
    return signers.pop() if len(signers) == 1 else None


def publish(args, cfg):
    keep = int(cfg.get("keep_versions", 3))
    apps = {a["id"]: a for a in cfg["apps"]}
    plan = json.loads((args.out / PLAN).read_text())
    archive = open_archive(args, create=True)
    state = archive.load_state()
    errors = 0

    for target, appid in sorted(plan["new"].items()):
        m = APK_NAME.match(target)
        if not m or m.group(1) != appid or appid not in apps:
            error(f"{target}: not a valid archive name for {appid}")
            errors += 1
            continue
        got = signer_of(args.out / target)
        if got != apps[appid]["signer"].lower():
            error(f"{target}: apksigner reports the signer {got}, expected {apps[appid]['signer']}")
            errors += 1
            continue
        archive.add(args.out / target)
        log(f"archived {target}")

    staying = keep_names(archive.names, cfg["apps"], keep)
    for name in sorted(archive.names):
        m = APK_NAME.match(name)
        if m and m.group(1) in apps and name not in staying:
            archive.remove(name)
            log(f"removed {name}")

    state.update({k: v for k, v in plan["state"].items() if isinstance(v, str) and APK_NAME.match(v)})
    # Forget sources whose archived file is gone, so state.json stays small.
    archive.save_state({k: v for k, v in state.items() if v in archive.names})
    output(errors=errors)
    return 1 if errors else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("step", choices=["collect", "fetch", "publish"])
    ap.add_argument("--config", default=ROOT / "apps.yml", type=Path)
    ap.add_argument("--archive-repo", default=os.environ.get("GITHUB_REPOSITORY", "FionaPreroll/fdroid"))
    ap.add_argument("--archive-tag", default="apk-archive")
    ap.add_argument("--local-archive", type=Path, help="use this directory instead of the release")
    ap.add_argument("--out", type=Path, default=ROOT / "work" / "new",
                    help="collect writes the new APKs and plan.json here; publish reads them")
    ap.add_argument("--dest", type=Path, default=ROOT / "fdroid" / "repo", help="fetch: copy the APKs here")
    args = ap.parse_args()
    cfg = yaml.safe_load(args.config.read_text())
    return {"collect": collect, "fetch": fetch, "publish": publish}[args.step](args, cfg)


if __name__ == "__main__":
    sys.exit(main())
