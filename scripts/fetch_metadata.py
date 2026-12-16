#!/usr/bin/env python3
"""Copy the Fastlane metadata of each app (title, descriptions, changelogs,
icon, screenshots) from its repository into fdroid/metadata/<id>/<locale>/,
where `fdroid update` reads it.

Only apps with a `metadata` folder in apps.yml are fetched; for the others,
fdroid/metadata/<id>.yml carries name, summary and description. Afterwards
extra-metadata/<id>/ of this repository is copied over it, for what an app
repository does not have (such as rueder's icon).
"""

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def main():
    cfg = yaml.safe_load((ROOT / "apps.yml").read_text())
    dest_root = ROOT / "fdroid" / "metadata"
    for app in cfg["apps"]:
        src = app.get("metadata")
        dest = dest_root / app["id"]
        if not src:
            shutil.rmtree(dest, ignore_errors=True)
            continue
        with tempfile.TemporaryDirectory() as tmp:
            # Only the metadata folder, not the whole repository.
            subprocess.run(["git", "clone", "-q", "--depth", "1", "--filter=blob:none", "--sparse",
                            f"https://github.com/{app['repo']}.git", tmp], check=True)
            subprocess.run(["git", "-C", tmp, "sparse-checkout", "set", "--no-cone", f"/{src}/"], check=True)
            folder = Path(tmp) / src
            if not folder.is_dir():
                print(f"::warning::{app['id']}: {app['repo']} has no folder {src}", flush=True)
                continue
            shutil.rmtree(dest, ignore_errors=True)
            shutil.copytree(folder, dest)
            locales = sorted(p.name for p in dest.iterdir() if p.is_dir())
            print(f"{app['id']}: metadata for {', '.join(locales)}", flush=True)

    for extra in sorted((ROOT / "extra-metadata").glob("*/")):
        shutil.copytree(extra, dest_root / extra.name, dirs_exist_ok=True)
        print(f"{extra.name}: extra metadata from this repository", flush=True)


if __name__ == "__main__":
    sys.exit(main())
