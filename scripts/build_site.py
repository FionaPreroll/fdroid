#!/usr/bin/env python3
"""Build the GitHub Pages site from the repo that `fdroid update` made:
_site/index.html (setup instructions and the list of apps), _site/qr.svg,
_site/icon.png and _site/repo/ (the F-Droid repo itself).

With --readme, also rewrite the part of README.md between the markers
<!-- generated:start --> and <!-- generated:end --> (fingerprint and apps).

The fingerprint is the SHA-256 of the index signing certificate, read from
fdroid/keystore.p12 with keytool; the password comes from
$FDROID_KEYSTORE_PASSWORD. --fingerprint skips that.
"""

import argparse
import datetime
import hashlib
import html
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import segno
import yaml

ROOT = Path(__file__).resolve().parent.parent
FDROID = ROOT / "fdroid"
PAGES = "https://fionapreroll.github.io/fdroid/"
LOCALES = ("de-DE", "de", "en-US", "en")


def fingerprint_from_keystore():
    cfg = yaml.safe_load((FDROID / "config.yml").read_text())
    der = subprocess.run(
        ["keytool", "-exportcert", "-keystore", str(FDROID / cfg["keystore"]),
         "-alias", cfg["repo_keyalias"], "-storepass:env", "FDROID_KEYSTORE_PASSWORD"],
        check=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout
    return hashlib.sha256(der).hexdigest().upper()


def loc(value):
    """The German text if there is one, else English, else any."""
    if not isinstance(value, dict):
        return value
    for lang in LOCALES:
        if value.get(lang):
            return value[lang]
    return next(iter(value.values()), None)


def apps_from_index(index):
    apps = []
    for appid, pkg in index["packages"].items():
        meta = pkg["metadata"]
        newest = max(pkg["versions"].values(), key=lambda v: v["manifest"]["versionCode"])
        icon = loc(meta.get("icon"))
        apps.append({
            "id": appid,
            "name": loc(meta.get("name")) or appid,
            "summary": loc(meta.get("summary")) or "",
            "icon": "repo" + icon["name"] if icon else None,
            "version": newest["manifest"]["versionName"],
            "date": datetime.datetime.fromtimestamp(newest["added"] / 1000, datetime.UTC).date(),
            "apk": "repo" + newest["file"]["name"],
            "size": newest["file"]["size"],
            "source": meta.get("sourceCode"),
            "website": meta.get("webSite"),
            "license": meta.get("license"),
            "min_sdk": newest["manifest"].get("usesSdk", {}).get("minSdkVersion"),
        })
    return sorted(apps, key=lambda a: a["name"].lower())


ANDROID = {21: "5.0", 23: "6.0", 24: "7.0", 26: "8.0", 28: "9", 29: "10", 30: "11", 31: "12", 33: "13", 34: "14"}


def app_card(a):
    e = html.escape
    icon = f'<img src="{e(a["icon"])}" alt="" width="64" height="64">' if a["icon"] else '<div class="noicon"></div>'
    links = [f'<a href="{e(a["apk"])}">APK ({a["size"] / 1e6:.0f} MB)</a>']
    if a["source"]:
        links.append(f'<a href="{e(a["source"])}">Quellcode</a>')
    if a["website"]:
        links.append(f'<a href="{e(a["website"])}">Website</a>')
    facts = [f'Version {e(a["version"])}', f'vom {a["date"]:%d.%m.%Y}']
    if a["min_sdk"]:
        facts.append(f'ab Android {ANDROID.get(a["min_sdk"], "API " + str(a["min_sdk"]))}')
    if a["license"]:
        facts.append(e(a["license"]))
    return f"""
    <li class="app">
      {icon}
      <div>
        <h3>{e(a["name"])}</h3>
        <p>{e(a["summary"])}</p>
        <p class="facts">{" · ".join(facts)}</p>
        <p class="links">{" · ".join(links)}</p>
      </div>
    </li>"""


def page(repo_url, fp, apps, built):
    e = html.escape
    add_url = f"{repo_url}?fingerprint={fp}"
    deep = "fdroidrepos://" + add_url.split("://", 1)[1]
    fp_pretty = " ".join(re.findall("..", fp))
    cards = "".join(app_card(a) for a in apps)
    return f"""<!DOCTYPE html>
<html lang="de">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>FionaPreroll Apps · F-Droid Repo</title>
<meta name="description" content="F-Droid Repo mit den Android-Apps von FionaPreroll">
<link rel="icon" href="icon.png">
<style>
  :root {{ color-scheme: light dark; --fg: #1d1b20; --muted: #5f5b66; --bg: #fcfbff; --card: #ffffff;
          --line: #e3e0ea; --accent: #5b3fbf; --accent-fg: #ffffff; }}
  @media (prefers-color-scheme: dark) {{
    :root {{ --fg: #ece9f1; --muted: #a9a4b3; --bg: #141218; --card: #1d1b22; --line: #34303c;
            --accent: #b8a4ff; --accent-fg: #1d1340; }} }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; font: 16px/1.55 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
         color: var(--fg); background: var(--bg); }}
  main {{ max-width: 860px; margin: 0 auto; padding: 32px 20px 48px; }}
  header {{ display: flex; gap: 16px; align-items: center; text-align: left; }}
  header div {{ min-width: 0; }}
  header img {{ width: 56px; height: 56px; }}
  h1 {{ font-size: 1.7rem; margin: 0; }}
  h2 {{ font-size: 1.25rem; margin: 40px 0 12px; }}
  h3 {{ font-size: 1.05rem; margin: 0; }}
  p {{ margin: 6px 0; }}
  a {{ color: var(--accent); }}
  .lead {{ color: var(--muted); margin-top: 4px; }}
  .setup {{ display: grid; grid-template-columns: 1fr auto; gap: 24px; align-items: start;
           background: var(--card); border: 1px solid var(--line); border-radius: 12px; padding: 20px; }}
  .setup img {{ width: 180px; height: 180px; background: #fff; border-radius: 8px; padding: 6px; }}
  .button {{ display: inline-block; background: var(--accent); color: var(--accent-fg); text-decoration: none;
            font-weight: 600; padding: 10px 18px; border-radius: 999px; margin: 8px 0; }}
  ol {{ padding-left: 1.3em; }}
  li {{ margin: 4px 0; }}
  code, .fp {{ font-family: ui-monospace, "SF Mono", Menlo, monospace; font-size: .85em; overflow-wrap: anywhere; }}
  .fp {{ color: var(--muted); }}
  ul.apps {{ list-style: none; padding: 0; display: grid; gap: 12px; }}
  li.app {{ display: flex; gap: 16px; background: var(--card); border: 1px solid var(--line);
           border-radius: 12px; padding: 16px; margin: 0; }}
  li.app img, .noicon {{ flex: none; width: 64px; height: 64px; border-radius: 14px; }}
  .noicon {{ background: var(--line); }}
  .facts {{ color: var(--muted); font-size: .9em; }}
  .links {{ font-size: .95em; }}
  footer {{ color: var(--muted); font-size: .85em; margin-top: 40px; }}
  @media (max-width: 600px) {{ .setup {{ grid-template-columns: 1fr; }} .setup img {{ display: none; }} }}
</style>
</head>
<body>
<main>
  <header>
    <img src="icon.png" alt="">
    <div>
      <h1>FionaPreroll Apps</h1>
      <p class="lead">F-Droid Repo mit meinen Android-Apps. Jede App wird im eigenen GitHub-Repo gebaut und signiert und hier nur eingesammelt.</p>
    </div>
  </header>

  <h2>Einrichten</h2>
  <div class="setup">
    <div>
      <ol>
        <li><a href="https://f-droid.org/">F-Droid</a> installieren, oder einen anderen Client wie Droid-ify oder Neo Store.</li>
        <li>Auf dem Handy hier tippen:<br><a class="button" href="{e(deep)}">Repo zu F-Droid hinzufügen</a><br>
            Vom Computer aus: den QR-Code in F-Droid unter <em>Einstellungen → Paketquellen → +</em> scannen.</li>
        <li>Die Apps unten in F-Droid suchen und installieren. Updates kommen dann automatisch.</li>
      </ol>
      <p>Von Hand hinzufügen: Adresse <code>{e(repo_url)}</code><br>
         Fingerprint (SHA-256): <span class="fp">{e(fp_pretty)}</span></p>
      <p>Schon per APK installiert? Kein Problem: Die Apps im Repo sind mit demselben Schlüssel signiert, F-Droid bietet Updates direkt an.</p>
    </div>
    <img src="qr.svg" alt="QR-Code mit der Repo-Adresse">
  </div>

  <h2>Apps</h2>
  <ul class="apps">{cards}
  </ul>

  <h2 lang="en">In English</h2>
  <p lang="en">Install <a href="https://f-droid.org/">F-Droid</a>, then open
     <a href="{e(deep)}">this link</a> on your phone or scan the QR code above in
     <em>Settings → Repositories → +</em>. Repository address: <code>{e(repo_url)}</code>,
     fingerprint as shown above.</p>

  <footer>
    Stand: {built:%d.%m.%Y %H:%M} UTC · <a href="https://github.com/FionaPreroll/fdroid">Quellcode und Anleitung auf GitHub</a>
  </footer>
</main>
</body>
</html>
"""


def readme_block(repo_url, fp, apps):
    rows = "\n".join(
        f"| {a['name']} | {a['summary']} | [Quellcode]({a['source']}) |" for a in apps)
    return f"""<!-- generated:start -->
**Repo-Adresse:** `{repo_url}`

**Fingerprint (SHA-256):** `{fp}`

**Direkt hinzufügen:** [{repo_url}?fingerprint=…]({repo_url}?fingerprint={fp})

![QR-Code mit der Repo-Adresse]({PAGES}qr.svg)

| App | Beschreibung | |
| --- | --- | --- |
{rows}
<!-- generated:end -->"""


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", type=Path, default=ROOT / "_site")
    ap.add_argument("--fingerprint", help="skip the keystore and use this")
    ap.add_argument("--readme", action="store_true", help="also update README.md")
    args = ap.parse_args()

    cfg = yaml.safe_load((FDROID / "config.yml").read_text())
    repo_url = cfg["repo_url"]
    fp = (args.fingerprint or fingerprint_from_keystore()).replace(":", "").replace(" ", "").upper()
    index = json.loads((FDROID / "repo" / "index-v2.json").read_text())
    apps = apps_from_index(index)
    built = datetime.datetime.now(datetime.UTC)

    out = args.out
    shutil.rmtree(out, ignore_errors=True)
    shutil.copytree(FDROID / "repo", out / "repo")
    shutil.copyfile(FDROID / "icon.png", out / "icon.png")
    segno.make(f"{repo_url}?fingerprint={fp}", error="m").save(out / "qr.svg", scale=6, border=2)
    (out / "index.html").write_text(page(repo_url, fp, apps, built))
    (out / ".nojekyll").write_text("")
    print(f"Built {out} with {len(apps)} apps, fingerprint {fp}")

    if args.readme:
        readme = ROOT / "README.md"
        text = readme.read_text()
        new = re.sub(r"<!-- generated:start -->.*?<!-- generated:end -->",
                     lambda _: readme_block(repo_url, fp, apps), text, flags=re.S)
        if new != text:
            readme.write_text(new)
            print("README.md updated")


if __name__ == "__main__":
    sys.exit(main())
