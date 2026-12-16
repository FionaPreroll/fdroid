# F-Droid repo: how it works and how to run it

Users find everything they need in the [README](README.md). This file covers
how the repo is built, how to add apps and how to set it up.

Each app is built and signed in its own GitHub repository. This repository
only collects the finished APKs, builds the signed F-Droid index from them and
publishes everything on GitHub Pages.

## How it works

```
app repository: release with a signed APK
        │  repository_dispatch (at once) or the hourly cron
        ▼
this repository: .github/workflows/sync.yml
  collect  no key  sync_apks.py collect    download new APKs, check package name and signer
                   fetch_metadata.py       fetch the apps' Fastlane metadata
                   fdroid update --nosign  build the index, unsigned
  sign     key     verify_repo.py          check every APK and the index again
                   sync_apks.py publish    keep the APKs in the release apk-archive (3 per app)
                   fdroid signindex        sign the index with the index key
  site     no key  build_site.py           web page, QR code, generated part of the README
  deploy           actions/deploy-pages    publish it all on GitHub Pages
```

- **Why four jobs:** reading APKs from other repositories means parsing
  files that are not under this repository's control. That happens in
  `collect`, which has no key and only a read-only token. The index key lives
  in the environment `fdroid-release`, and only `sign` uses it. `sign` trusts
  nothing that `collect` hands over: it runs the scripts from this commit and
  checks every APK's hash, signer (apksigner), package name and versionCode
  (aapt2) against `apps.yml` and the index. Unknown files stop the run. It
  also drops the legacy XML index and the index diffs, which current F-Droid
  clients do not need. `collect` builds the index with a throwaway
  certificate, because `fdroid update` wants one even with `--nosign`. That
  certificate only ends up in the dropped XML index.
- **Which apps:** [`apps.yml`](apps.yml). For each app it names the source
  repository, which release tags and which file to take, and the expected
  SHA-256 of the signing certificate. An APK with another package name or
  another signer is rejected and the run is marked red; the other apps are
  published all the same.
- **License, categories, links:** `fdroid/metadata/<package>.yml`.
  Descriptions, changelogs and screenshots come from the app repository's
  `fastlane/metadata/android` folder where there is one, otherwise from the
  `.yml`. Whatever an app repository lacks (such as an icon) goes into
  `extra-metadata/<package>/`.
- **APK archive:** Many apps replace their APK with every build. So that
  older versions do not vanish, the sync keeps every version in the release
  [`apk-archive`](../../releases/tag/apk-archive) of this repository, the
  newest three per app. Its `state.json` records which files were already
  checked; `apkcache.json` keeps the date each version was added.
- **Signatures:** The APKs are never re-signed. Only the index carries this
  repository's signature.
- **When it runs:** on every push to `main`, when an app repository reports a
  release, by hand, and every hour. The hourly run rebuilds the site only when
  an APK was added or removed.

### Apps in the repo

| App | Source | Releases |
| --- | --- | --- |
| Infrasonic | [infrasonic](https://github.com/FionaPreroll/infrasonic) | store build from tags `android-vX.Y.Z` (none published yet) |
| rueder | [rueder](https://github.com/FionaPreroll/rueder) | `android-latest` |
| Flexwormhole | [flexwormhole](https://github.com/FionaPreroll/flexwormhole) | tags `vX.Y.Z` |
| Spark Hunt | [p2pgamelib](https://github.com/FionaPreroll/p2pgamelib) | tags `vX.Y.Z` (game versions only) |
| Spielekiste | [spielekiste](https://github.com/FionaPreroll/spielekiste) | `android-latest` |
| Wormhole Surfing | [wormholesurfing](https://github.com/FionaPreroll/wormholesurfing) | tags `vX.Y.Z` |
| openScale Fiona | [openScale](https://github.com/FionaPreroll/openScale) (fork, branch `master`) | tags `fiona-vX.Y.Z` |

## Adding an app

An app must first meet the [release standard](docs/app-release-standard.md):
a release build signed with its own secret key, checked before publishing.
The workflow template for app repositories is
[`templates/android-release.yml`](templates/android-release.yml).

1. Add an entry to `apps.yml`. `apksigner verify --print-certs app.apk`
   prints the certificate's fingerprint (line "SHA-256 digest").
2. Create `fdroid/metadata/<package>.yml` with license, category and links;
   without Fastlane metadata in the app repository also `Name`, `Summary` and
   `Description`.
3. Add the notification step to the app repository (next section).

### Connecting an app repository

Even without it, the hourly run picks up new releases. To publish at once,
the app repository sends a signal at the end of its release job:

```yaml
- name: Notify the F-Droid repo
  if: success()
  env:
    GH_TOKEN: ${{ secrets.FDROID_DISPATCH_TOKEN }}
  run: |
    gh api repos/FionaPreroll/fdroid/dispatches -f event_type=app-released \
      -f "client_payload[repo]=$GITHUB_REPOSITORY" \
      || echo "::warning::F-Droid repo not notified"
```

`FDROID_DISPATCH_TOKEN` is a fine-grained personal access token for
`FionaPreroll/fdroid` only, with the permission "Contents: Read and write",
which the dispatch API requires. It goes into each app repository as a
secret.

## Setup (once)

1. **Create the index key**, locally and outside this repository (`keytool`
   comes with every JDK, on macOS for example via `brew install openjdk`):

   ```sh
   keytool -genkeypair -keystore fdroid-index.p12 -storetype PKCS12 \
     -alias repokey -keyalg RSA -keysize 4096 -validity 36500 \
     -dname "CN=FionaPreroll F-Droid Repo"
   ```

   **Back up the file and the password offline.** If the key is lost, the
   fingerprint changes and everyone has to add the repo again.
2. **Environment and secrets:** under *Settings → Environments* create the
   environment `fdroid-release`, set *Deployment branches and tags* to
   *Selected branches and tags* with only `main` (required: this rule keeps
   the key away from workflows on other branches), and set the secrets in
   it, never as repository secrets. With the GitHub CLI (`gh secret set`
   without `--body` asks for the value):

   ```sh
   base64 < fdroid-index.p12 | tr -d "\n" | gh secret set FDROID_KEYSTORE_BASE64 -R FionaPreroll/fdroid --env fdroid-release
   gh secret set FDROID_KEYSTORE_PASSWORD -R FionaPreroll/fdroid --env fdroid-release
   ```
3. **Pages:** *Settings → Pages → Build and deployment → Source:*
   "GitHub Actions".
4. **First run:** *Actions → Sync F-Droid repo → Run workflow*.

## Updating the Python packages

`requirements.txt` pins every package with its hash, because all of them run
in the `sign` job, which holds the index key. To update, change `requirements.in` and
regenerate it with [uv](https://docs.astral.sh/uv/):

```sh
uv pip compile requirements.in --python-version 3.12 \
  --python-platform x86_64-unknown-linux-gnu --generate-hashes --no-header -o requirements.txt
```

Look at what changed before merging.

## Trying it locally

With `--local-archive`, the sync writes nothing to GitHub; a test key is
enough. You need Python 3.12, `gh`, `keytool` and `apksigner`. The aapt2
check is skipped here; on the runner it comes with the Android SDK.

```sh
pip install --require-hashes -r requirements.txt
mkdir -p /tmp/archive
python scripts/sync_apks.py collect --local-archive /tmp/archive
python scripts/sync_apks.py fetch --local-archive /tmp/archive
python scripts/fetch_metadata.py
keytool -genkeypair -keystore fdroid/keystore.p12 -storetype PKCS12 -alias repokey \
  -keyalg RSA -keysize 2048 -dname CN=test -storepass testtest -keypass testtest
export FDROID_KEYSTORE_PASSWORD=testtest
(cd fdroid && chmod 600 config.yml && fdroid update --nosign)
python scripts/verify_repo.py --no-aapt2 fdroid/repo
python scripts/sync_apks.py publish --local-archive /tmp/archive
(cd fdroid && fdroid signindex)
python scripts/build_site.py
python -m http.server -d _site
```
