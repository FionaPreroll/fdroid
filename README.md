# FionaPreroll Apps: F-Droid Repo

Ein F-Droid Repo mit meinen Android-Apps. Jede App wird in ihrem eigenen
GitHub-Repo gebaut und signiert; dieses Repo sammelt die fertigen APKs nur ein,
baut daraus den signierten F-Droid-Index und veröffentlicht alles auf
GitHub Pages: **https://fionapreroll.github.io/fdroid/**

## Repo in F-Droid hinzufügen

1. [F-Droid](https://f-droid.org/) installieren, oder einen anderen Client wie
   Droid-ify oder Neo Store.
2. Auf dem Handy die [Landingpage](https://fionapreroll.github.io/fdroid/)
   öffnen und auf **Repo zu F-Droid hinzufügen** tippen. Vom Computer aus den
   QR-Code unten in F-Droid unter *Einstellungen → Paketquellen → +* scannen.
3. Die Apps in F-Droid suchen und installieren. Updates kommen automatisch.

Von Hand geht es auch: Adresse und Fingerprint stehen hier.

<!-- generated:start -->
Dieser Teil wird vom Workflow geschrieben, sobald das Repo zum ersten Mal
gebaut wurde: Adresse, Fingerprint, QR-Code und die Liste der Apps.
<!-- generated:end -->

Wer eine App schon als APK aus den GitHub Releases installiert hat, bekommt
die Updates direkt über F-Droid: Die APKs sind dieselben, mit demselben
Schlüssel signiert.

## Wie es funktioniert

```
App-Repo: Release mit signiertem APK
        │  repository_dispatch (sofort) oder stündlicher Cron
        ▼
dieses Repo: .github/workflows/sync.yml
  1. scripts/sync_apks.py      neue APKs holen, Paket-ID und Signatur prüfen,
                               im Release apk-archive ablegen (3 Versionen je App)
  2. scripts/fetch_metadata.py Fastlane-Metadaten der Apps holen
  3. fdroid update             Index bauen und mit dem Index-Key signieren
  4. scripts/build_site.py     Landingpage, QR-Code, README-Abschnitt
  5. actions/deploy-pages      alles auf GitHub Pages
```

- **Welche Apps:** [`apps.yml`](apps.yml). Dort stehen je App das Quell-Repo,
  welche Release-Tags und welche Datei genommen werden, und der erwartete
  SHA-256 des Signier-Zertifikats. Ein APK mit anderer Paket-ID oder anderer
  Signatur wird abgelehnt und der Lauf rot markiert; die anderen Apps werden
  trotzdem veröffentlicht.
- **Lizenz, Kategorien, Links:** `fdroid/metadata/<paket-id>.yml`.
  Beschreibungen, Changelogs und Screenshots kommen aus dem Ordner
  `fastlane/metadata/android` des App-Repos, wo vorhanden, sonst aus der
  `.yml`. Was einem App-Repo fehlt (etwa ein Icon), liegt unter
  `extra-metadata/<paket-id>/`.
- **APK-Archiv:** Viele Apps ersetzen ihr APK bei jedem Build. Damit ältere
  Versionen nicht verschwinden, legt der Sync jede Version im Release
  [`apk-archive`](../../releases/tag/apk-archive) dieses Repos ab und behält
  pro App die drei neuesten. `state.json` dort merkt sich, welche Dateien
  schon geprüft wurden.
- **Signaturen:** Die APKs werden nicht neu signiert. Nur der Index trägt die
  Signatur dieses Repos.

### Apps im Repo

| App | Quelle | Releases |
| --- | --- | --- |
| Infrasonic | [infrasonic](https://github.com/FionaPreroll/infrasonic) | Store-Build aus Tags `android-vX.Y.Z` (noch keiner veröffentlicht) |
| rueder | [rueder](https://github.com/FionaPreroll/rueder) | `android-latest` |
| Flexwormhole | [flexwormhole](https://github.com/FionaPreroll/flexwormhole) | Tags `vX.Y.Z` |

Spark Hunt, Spielekiste, Wormhole Surfing und der openScale-Fork kommen dazu,
sobald sie mit einem eigenen, geheimen Schlüssel signiert werden.

## Neue App aufnehmen

1. Eintrag in `apps.yml`. Den Fingerprint des Signier-Zertifikats liefert
   `apksigner verify --print-certs app.apk` (Zeile „SHA-256 digest“).
2. `fdroid/metadata/<paket-id>.yml` mit Lizenz, Kategorie und Links anlegen;
   ohne Fastlane-Metadaten im App-Repo auch `Name`, `Summary` und
   `Description`.
3. Im App-Repo den Benachrichtigungs-Schritt einbauen (nächster Abschnitt).

### App-Repo anbinden

Ohne weiteres Zutun holt der stündliche Lauf neue Releases ab. Damit es
sofort geht, schickt das App-Repo am Ende seines Release-Jobs ein Signal:

```yaml
- name: F-Droid Repo benachrichtigen
  if: success()
  env:
    GH_TOKEN: ${{ secrets.FDROID_DISPATCH_TOKEN }}
  run: |
    gh api repos/FionaPreroll/fdroid/dispatches -f event_type=app-released \
      -f "client_payload[repo]=$GITHUB_REPOSITORY" \
      || echo "::warning::F-Droid Repo nicht benachrichtigt"
```

`FDROID_DISPATCH_TOKEN` ist ein Fine-grained Personal Access Token nur für
`FionaPreroll/fdroid` mit der Berechtigung „Contents: Read and write“; die
Dispatch-API verlangt das. Er gehört als Secret in jedes App-Repo.

## Einrichtung (einmalig)

1. **Index-Schlüssel erzeugen**, lokal und nicht in diesem Repo:

   ```sh
   keytool -genkeypair -keystore fdroid-index.p12 -storetype PKCS12 \
     -alias repokey -keyalg RSA -keysize 4096 -validity 36500 \
     -dname "CN=FionaPreroll F-Droid Repo"
   ```

   Die Datei und das Passwort **offline sichern**. Geht der Schlüssel
   verloren, ändert sich der Fingerprint und alle müssen das Repo neu
   hinzufügen.
2. **Umgebung und Secrets:** Unter *Settings → Environments* die Umgebung
   `fdroid-release` anlegen (am besten nur für den Branch `main`) und darin
   die Secrets setzen, zum Beispiel mit der GitHub CLI:

   ```sh
   base64 -w0 fdroid-index.p12 | gh secret set FDROID_KEYSTORE_BASE64 -R FionaPreroll/fdroid --env fdroid-release
   gh secret set FDROID_KEYSTORE_PASSWORD -R FionaPreroll/fdroid --env fdroid-release
   ```
3. **Pages:** *Settings → Pages → Build and deployment → Source:*
   „GitHub Actions“.
4. **Erster Lauf:** *Actions → Sync F-Droid repo → Run workflow*.

## Lokal ausprobieren

Mit `--local-archive` schreibt der Sync nichts auf GitHub; ein Test-Schlüssel
genügt. Nötig sind Python 3, `gh`, `keytool` und `apksigner`.

```sh
pip install -r requirements.txt
python scripts/sync_apks.py --local-archive /tmp/archive --fetch fdroid/repo
python scripts/fetch_metadata.py
keytool -genkeypair -keystore fdroid/keystore.p12 -storetype PKCS12 -alias repokey \
  -keyalg RSA -keysize 2048 -dname CN=test -storepass testtest -keypass testtest
cd fdroid && chmod 600 config.yml && FDROID_KEYSTORE_PASSWORD=testtest fdroid update && cd ..
FDROID_KEYSTORE_PASSWORD=testtest python scripts/build_site.py
python -m http.server -d _site
```
