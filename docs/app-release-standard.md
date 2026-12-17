# Release standard for apps in the F-Droid repo

An app goes into this F-Droid repo only if its releases meet this standard.
It exists so that nobody can publish an update in the app's name, and so
that every app repository solves this the same way. The workflow template is
[`templates/android-release.yml`](../templates/android-release.yml).

## The rules

1. **A release build, signed with the app's own key.** No debug builds, no
   debug key, no key that is in the repository or its history. A key that was
   ever committed counts as public, even after it is deleted: replace it.
2. **The key stays secret and out of the build.** It lives only in the
   secrets of the GitHub environment `android-release`, never in repository
   or organization secrets. The job that builds the APK never sees it; a
   separate job signs the unsigned APK with `apksigner` and runs no code from
   the repository.
3. **Only the default branch reaches the key.** The environment's deployment
   rule allows only the default branch, `main` (or `master` in a fork that
   keeps upstream's name), plus the release tag pattern if the app releases
   from tags. This rule, not the `if:` in the workflow, is what protects the
   key: anyone who can push a branch can change the workflow file there, and
   GitHub then refuses that job the environment. Release tags are protected
   by a tag ruleset so that only you can create them.
4. **The release workflow does not run on pull requests.** Pull requests are
   built and tested by the CI workflow, which never uses the environment.
   Never use `pull_request_target` or `workflow_run` to reach the key from a
   pull request.
5. **The workflow checks the certificate** before publishing: the SHA-256 of
   the signing certificate must equal the variable `ANDROID_SIGNER_SHA256`
   of the environment. The F-Droid repo checks it a second time against
   `apps.yml`.
6. **One key per app, backed up offline** together with its password. A lost
   key means no more updates for anyone who installed the app.
7. **`versionCode` grows with every release**, for example the workflow's run
   number, or MAJOR·10000 + MINOR·100 + PATCH for tagged versions.
8. **The APK is attached to a GitHub release:** either a rolling release
   (such as `android-latest`, replaced with every build of `main`) or one
   release per version tag. Drafts and pre-releases are ignored by the
   F-Droid repo.

## Moving an app to a new key

Android installs an update only if it is signed with the same key as the
installed app. A new key therefore means: **everyone who has the app must
uninstall it once and install it again**, and the app's data (settings,
saves) is lost unless the app can export it. Plan for that:

- Say so in the notes of the first release with the new key.
- If the app checks for updates itself (an in-app updater), the update to the
  new key fails. Let the last build with the old key, or the updater itself,
  tell the user to reinstall instead of failing silently.
- Remove the old keystore and its passwords from the repository and the
  Gradle files. The history keeps them, which is why the key is replaced and
  not just hidden.
- A fixed debug key for debug builds may stay; it must just never sign a
  release.

## Step by step

1. **Create the key** locally (`keytool` comes with every JDK):

   ```sh
   keytool -genkeypair -keystore myapp-release.p12 -storetype PKCS12 \
     -alias myapp -keyalg RSA -keysize 4096 -validity 36500 \
     -dname "CN=FionaPreroll MyApp"
   ```

   `keytool` asks for the password; do not pass it with `-storepass` on the
   command line, where it would end up in the shell history. Back up the
   file and the password offline, then delete other copies of the file.
   Read the fingerprint:

   ```sh
   keytool -list -v -keystore myapp-release.p12 -alias myapp | grep SHA256
   ```

   `ANDROID_SIGNER_SHA256` is that value in lowercase without colons:
   `... | sed -n 's/.*SHA256: //p' | tr -d ':' | tr 'A-F' 'a-f'`.
2. **Environment, secrets, variable** in the app repository. First create
   the environment `android-release` under *Settings → Environments* and set
   *Deployment branches and tags* to *Selected branches and tags* with only
   `main` (and the release tag pattern, if any). Then, with the GitHub CLI
   (macOS and Linux alike; `gh secret set` without `--body` asks for the
   value, so it stays out of the shell history):

   ```sh
   R=FionaPreroll/myapp
   base64 < myapp-release.p12 | tr -d "\n" | gh secret set ANDROID_KEYSTORE_BASE64 -R $R --env android-release
   gh secret set ANDROID_KEYSTORE_PASSWORD -R $R --env android-release
   gh secret set ANDROID_KEY_ALIAS -R $R --env android-release --body myapp
   gh variable set ANDROID_SIGNER_SHA256 -R $R --env android-release --body <fingerprint>
   ```

   If the app releases from tags, add a tag ruleset under *Settings → Rules*
   for the pattern (for example `v*`) that restricts creation, update and
   deletion, with only you allowed to bypass. Remove any signing secrets that
   still exist as repository secrets.
3. **Gradle:** the `release` build type gets no `signingConfig`, `versionCode`
   and `versionName` come from the environment (`VERSION_CODE`,
   `VERSION_NAME`) with harmless defaults for local builds.
4. **Workflow:** copy the template, adapt the parts marked `ADAPT`, remove
   the old workflow's publishing step. Keep the template's split into an
   unsigned build job and a separate release job, and its missing
   `pull_request` trigger.
5. **Check** the first release: `apksigner verify --print-certs app.apk`
   shows the new certificate, and the app installs on a phone.
6. **Into the F-Droid repo:** an entry in `apps.yml` of FionaPreroll/fdroid
   with the fingerprint, and `fdroid/metadata/<package>.yml` (see
   [DEVELOPERS.md](../DEVELOPERS.md#adding-an-app)). Fastlane metadata in
   `fastlane/metadata/android/<locale>/` of the app repository (title, short
   and full description, icon, screenshots) is picked up automatically.
