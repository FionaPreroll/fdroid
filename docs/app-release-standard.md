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
   secrets of the GitHub environment `android-release`. The job that builds
   the APK never sees it; a separate job signs the unsigned APK with
   `apksigner` and runs no code from the repository.
3. **The workflow checks the certificate** before publishing: the SHA-256 of
   the signing certificate must equal the repository variable
   `ANDROID_SIGNER_SHA256`. The F-Droid repo checks it a second time against
   `apps.yml`.
4. **One key per app, backed up offline** together with its password. A lost
   key means no more updates for anyone who installed the app.
5. **`versionCode` grows with every release**, for example the workflow's run
   number, or MAJOR·10000 + MINOR·100 + PATCH for tagged versions.
6. **The APK is attached to a GitHub release:** either a rolling release
   (such as `android-latest`, replaced with every build of `main`) or one
   release per version tag. Drafts and pre-releases are ignored by the
   F-Droid repo.

## Moving an app to a new key

Android installs an update only if it is signed with the same key as the
installed app. A new key therefore means: **everyone who has the app must
uninstall it once and install it again**, and the app's data (settings,
saves) is lost unless the app can export it. Plan for that:

- Say so in the notes of the first release with the new key, and in the
  README.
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

   Back up the file and the password offline. Read the fingerprint:

   ```sh
   keytool -list -v -keystore myapp-release.p12 -alias myapp | grep SHA256
   ```

   `ANDROID_SIGNER_SHA256` is that value in lowercase without colons:
   `... | sed -n 's/.*SHA256: //p' | tr -d ':' | tr 'A-F' 'a-f'`.
2. **Environment, secrets, variable** in the app repository (GitHub CLI; on
   macOS and Linux alike):

   ```sh
   R=FionaPreroll/myapp
   base64 < myapp-release.p12 | tr -d "\n" | gh secret set ANDROID_KEYSTORE_BASE64 -R $R --env android-release
   gh secret set ANDROID_KEYSTORE_PASSWORD -R $R --env android-release
   gh secret set ANDROID_KEY_ALIAS -R $R --env android-release --body myapp
   gh variable set ANDROID_SIGNER_SHA256 -R $R --body <fingerprint>
   ```

   Create the environment `android-release` first under *Settings →
   Environments* and limit it to `main` (and the release tags, if any).
3. **Gradle:** the `release` build type gets no `signingConfig`, `versionCode`
   and `versionName` come from the environment (`VERSION_CODE`,
   `VERSION_NAME`) with harmless defaults for local builds.
4. **Workflow:** copy the template, adapt the parts marked `ADAPT`, remove
   the old workflow's publishing step.
5. **Check** the first release: `apksigner verify --print-certs app.apk`
   shows the new certificate, and the app installs on a phone.
6. **Into the F-Droid repo:** an entry in `apps.yml` of FionaPreroll/fdroid
   with the fingerprint, and `fdroid/metadata/<package>.yml` (see
   [DEVELOPERS.md](../DEVELOPERS.md#adding-an-app)). Fastlane metadata in
   `fastlane/metadata/android/<locale>/` of the app repository (title, short
   and full description, icon, screenshots) is picked up automatically.
