#!/usr/bin/env python3
"""Check the unsigned F-Droid repo before the index key signs it.

The repo comes from the job that read untrusted downloads, so this script,
which runs in the job with the key, trusts none of it. It reads the index
files as plain JSON and checks every APK with apksigner and aapt2 from the
Android SDK, never with the parser that read the downloads:

- the repo's address is the one in fdroid/config.yml, with no mirrors;
- index-v2 and index-v1 list the same APKs, only apps from apps.yml, and
  each APK exists with the size and SHA-256 the index gives;
- apksigner verifies each APK and finds exactly the signer from apps.yml;
- aapt2 finds the package name and versionCode the index claims;
- entry.json points to index-v2.json with its SHA-256;
- the directory holds nothing but APKs, the index files and images.

It also removes what it does not check and so must not be signed or
published: the old XML index (index.xml, index_unsigned.jar), the diff
files (and their list in entry.json), and the web page fdroid writes.
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
APK_FILE = re.compile(r"^/([A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)+)_(\d+)\.apk$")
DROP = ["index.xml", "index_unsigned.jar", "index.html", "index.css", "index.png", "diff", "status"]
ALLOWED = {".apk", ".json", ".png", ".jpg", ".jpeg", ".webp"}

problems = []


SIGNER_RE = re.compile(r"^(?:V\d+(?:\.\d+)? )?Signer[^:\n]*?:? *certificate SHA-256 digest: *([0-9a-fA-F]{64})\s*$", re.M)

def problem(msg):
    problems.append(msg)
    print(f"::error::{msg}", flush=True)


def sdk_tool(name):
    if tool := shutil.which(name):
        return tool
    tools = sorted(Path(os.environ.get("ANDROID_HOME", "/nonexistent")).glob(f"build-tools/*/{name}"))
    return str(tools[-1]) if tools else None


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def signer_of(path):
    res = subprocess.run([sdk_tool("apksigner"), "verify", "--print-certs", str(path)],
                         text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if res.returncode != 0:
        return None
    # Newer apksigner versions print "V3.0 Signer: certificate ..." instead of
    # "Signer #1 certificate ...", so take every form and require one signer.
    signers = {s.lower() for s in SIGNER_RE.findall(res.stdout)}
    return signers.pop() if len(signers) == 1 else None


def package_of(path):
    """(package name, versionCode) as aapt2 reads them."""
    res = subprocess.run([sdk_tool("aapt2"), "dump", "badging", str(path)],
                         text=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    m = re.search(r"^package: name='([^']+)' versionCode='(\d+)'", res.stdout, re.M)
    return (m.group(1), int(m.group(2))) if m else (None, None)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("repo", type=Path, help="the repo directory, such as fdroid/repo")
    ap.add_argument("--no-aapt2", action="store_true", help="skip the aapt2 check (local trials only)")
    args = ap.parse_args()
    repo = args.repo

    url = yaml.safe_load((ROOT / "fdroid" / "config.yml").read_text())["repo_url"]
    expected = {a["id"]: a["signer"].lower() for a in yaml.safe_load((ROOT / "apps.yml").read_text())["apps"]}
    if not sdk_tool("apksigner") or (not args.no_aapt2 and not sdk_tool("aapt2")):
        sys.exit("apksigner and aapt2 from the Android SDK are needed")

    for name in DROP:
        p = repo / name
        if p.is_dir():
            shutil.rmtree(p)
        elif p.exists():
            p.unlink()

    v2 = json.loads((repo / "index-v2.json").read_text())
    v1 = json.loads((repo / "index-v1.json").read_text())
    for label, r in (("index-v2", v2["repo"]), ("index-v1", v1["repo"])):
        if r.get("address") != url:
            problem(f"{label}: address {r.get('address')!r}, expected {url}")
        if r.get("mirrors"):
            problem(f"{label}: lists mirrors {r['mirrors']}")

    # Every APK, as index-v2 describes it
    listed = {}
    for appid, pkg in v2["packages"].items():
        if appid not in expected:
            problem(f"index-v2: unknown app {appid}")
            continue
        if pkg["metadata"].get("preferredSigner", expected[appid]) != expected[appid]:
            problem(f"index-v2: {appid} prefers another signer")
        for ver in pkg["versions"].values():
            f, man = ver["file"], ver["manifest"]
            m = APK_FILE.match(f["name"])
            if not m or m.group(1) != appid or int(m.group(2)) != man["versionCode"]:
                problem(f"index-v2: {appid} lists the file {f['name']}")
                continue
            if man.get("signer", {}).get("sha256") != [expected[appid]]:
                problem(f"index-v2: {f['name']} claims the signer {man.get('signer')}")
            listed[f["name"][1:]] = (appid, man["versionCode"], f["sha256"], f["size"])

    # index-v1 must describe the same APKs the same way
    seen_v1 = set()
    for appid, versions in v1["packages"].items():
        for ver in versions:
            name = ver["apkName"]
            seen_v1.add(name)
            want = listed.get(name)
            if not want or ver["packageName"] != appid or (appid, ver["versionCode"], ver["hash"], ver["size"]) != want \
                    or ver.get("signer") != expected.get(appid):
                problem(f"index-v1: {name} differs from index-v2")
    if seen_v1 != set(listed):
        problem(f"index-v1 and index-v2 list different APKs: {sorted(seen_v1 ^ set(listed))}")
    if {a["packageName"] for a in v1["apps"]} - set(expected):
        problem("index-v1: unknown apps")

    # The files themselves
    on_disk = {p.name for p in repo.glob("*.apk")}
    for name in sorted(on_disk - set(listed)):
        problem(f"{name} is not in the index")
    for name, (appid, code, digest, size) in sorted(listed.items()):
        path = repo / name
        if not path.is_file():
            problem(f"{name} is missing")
            continue
        if path.stat().st_size != size or sha256(path) != digest:
            problem(f"{name}: size or SHA-256 differ from the index")
        if signer_of(path) != expected[appid]:
            problem(f"{name}: apksigner does not find the signer from apps.yml")
            continue  # read nothing more from an APK that is not ours
        if not args.no_aapt2 and package_of(path) != (appid, code):
            problem(f"{name}: aapt2 reads {package_of(path)}")
        print(f"ok {name}", flush=True)

    # entry.json points to index-v2.json; drop the diffs
    entry_path = repo / "entry.json"
    entry = json.loads(entry_path.read_text())
    idx = entry.get("index", {})
    if idx.get("name") != "/index-v2.json" or idx.get("sha256") != sha256(repo / "index-v2.json") \
            or idx.get("size") != (repo / "index-v2.json").stat().st_size:
        problem("entry.json does not match index-v2.json")
    entry["diffs"] = {}
    entry_path.write_text(json.dumps(entry, indent=2, ensure_ascii=False) + "\n")

    for p in repo.rglob("*"):
        if p.is_symlink() or (p.is_file() and p.suffix.lower() not in ALLOWED):
            problem(f"unexpected file {p.relative_to(repo)}")

    if problems:
        sys.exit(f"{len(problems)} problem(s); nothing is signed")
    print(f"Repo checked: {len(listed)} APKs of {len(v2['packages'])} apps")


if __name__ == "__main__":
    main()
