# 7 – Projekte einfach flashen

Zwei Wege, ein fertiges Projekt auf ein Board zu bringen:

| Weg                 | Was wird gebraucht                   | Projekte                                          |
|---------------------|--------------------------------------|---------------------------------------------------|
| **Webseite**        | Chrome oder Edge, USB-Datenkabel     | alle ohne feste Zugangsdaten (OLED-Test, Matrix-Test, WLAN-Matrix, WLAN-Sonde, Blink) |
| **Menü am PC**      | dieses Repo, Python, PlatformIO      | alle, auch `webserver-ota` und `sensor-mqtt`      |

## Webseite

**<https://tripledewey-ctrl.github.io/esp/>**

1. Board per USB-**Daten**kabel anschließen.
2. Board und Projekt anklicken.
3. **Verbinden und flashen** drücken, den Anschluss auswählen und die Installation bestätigen.

Die Webseite kommt aus `.github/workflows/flasher.yml`: Jede Änderung an Projekten oder Boards auf
`main` baut alle Module neu. Passt der Chip nicht zum gewählten Board, bricht das Flashen ab.
Zwei Boards mit gleichem Chip kann die Seite nicht unterscheiden.

**Einmalige Einrichtung:** im GitHub-Repo unter **Settings → Pages → Build and deployment** die
Source auf **GitHub Actions** stellen, dann **Actions → Flasher → Run workflow** starten.

**Ohne GitHub Pages:** Am Lauf der Action hängt das Artefakt `flasher-seite`. Herunterladen,
entpacken und im entpackten Ordner starten:

```bash
python3 -m http.server 8000
```

Dann <http://localhost:8000> öffnen.

## Menü am PC

```bash
python3 scripts/flasher.py
```

Unter Windows `py scripts/flasher.py`. Das Menü fragt nach Board und Projekt, findet den Anschluss,
baut und flasht. Braucht ein Projekt WLAN- oder MQTT-Daten, fragt es danach und legt `include/secrets.h`
an. Eine vorhandene `secrets.h` bleibt unverändert; zum Ändern bearbeiten oder löschen.

`python3 scripts/flasher.py liste` zeigt alle Kombinationen aus Board und Projekt.

## Neues Projekt oder Board aufnehmen

Eintrag in `tools/flasher/katalog.json` ergänzen:

| Feld                    | Bedeutung                                                                      |
|-------------------------|--------------------------------------------------------------------------------|
| `boards[].envs`         | Gruppen von PlatformIO-Envs; aus jeder Gruppe zählt das erste, das es im Projekt gibt |
| `boards[].chip`         | Chip-Familie für ESP Web Tools: `ESP32`, `ESP32-S3`, `ESP32-C3`, `ESP8266`     |
| `projekte[].web`        | `false`, wenn Zugangsdaten einkompiliert werden (`secrets.h`)                  |
| `projekte[].hinweise`   | Verdrahtung je Env                                                             |
| `projekte[].danach`     | was nach dem Flashen passiert                                                  |

Danach prüfen (läuft auch in der CI und meldet fehlende Projekte und Envs):

```bash
python3 -m unittest discover -s tools/flasher/tests
```

Bei Problemen: [05 – Fehlerbehebung](05-fehlerbehebung.md).
