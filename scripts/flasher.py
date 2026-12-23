#!/usr/bin/env python3
"""Projekte einfach auf ein ESP-Board flashen.

    python3 scripts/flasher.py                     Menü: Board und Projekt wählen, bauen, flashen
    python3 scripts/flasher.py liste               alle Boards und Projekte anzeigen
    python3 scripts/flasher.py bauen <ordner> [projekt …]   Firmware-Module für die Webseite bauen
    python3 scripts/flasher.py seite <ordner>      Flash-Webseite aus den gebauten Modulen erzeugen

Boards und Projekte stehen in tools/flasher/katalog.json. „bauen“ und „seite“ nutzt
.github/workflows/flasher.yml. Anleitung: docs/07-flashen.md
"""
import argparse
import base64
import datetime
import getpass
import hashlib
import io
import json
import re
import shutil
import subprocess
import sys
import tarfile
import urllib.request
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent.parent
PROJEKTE = ROOT / "projects"
FLASHER = ROOT / "tools" / "flasher"
FOTOS = ROOT / "docs" / "boards" / "fotos"

# ESP Web Tools (Apache-2.0), wird beim Erzeugen der Seite von npm geladen und geprüft
EWT_VERSION = "10.5.2"
EWT_SHA512 = "i5qsHv1bnrb/9gmKEN7qIaDTMOMy6OctrgFVXStrU2s79erY2Z7IKydveNk0eDhQTarfwyR4eXspOUIF6kYawg=="


# ---------------------------------------------------------------- Katalog

def katalog():
    return json.loads((FLASHER / "katalog.json").read_text(encoding="utf-8"))


def projekt_envs(projekt):
    """Alle USB-Umgebungen eines Projekts (OTA-Umgebungen sind dieselbe Firmware)."""
    text = (PROJEKTE / projekt / "platformio.ini").read_text(encoding="utf-8")
    return [e for e in re.findall(r"^\[env:([^\]]+)\]", text, flags=re.M) if not e.endswith("_ota")]


def module(kat):
    """Alle Kombinationen (Board, Projekt, Env), Reihenfolge wie im Katalog.

    Ein Board nennt Gruppen von Envs; aus jeder Gruppe zählt das erste, das es im Projekt gibt.
    """
    ergebnis = []
    for board in kat["boards"]:
        for projekt in kat["projekte"]:
            vorhanden = projekt_envs(projekt["id"])
            for gruppe in board["envs"]:
                env = next((e for e in gruppe if e in vorhanden), None)
                if env:
                    ergebnis.append((board, projekt, env))
    return ergebnis


def hinweis(projekt, env):
    return projekt.get("hinweise", {}).get(env, "")


# ---------------------------------------------------------------- Menü

def pio():
    if shutil.which("pio"):
        return ["pio"]
    if subprocess.run([sys.executable, "-m", "platformio", "--version"], capture_output=True).returncode == 0:
        return [sys.executable, "-m", "platformio"]
    sys.exit("PlatformIO fehlt. Einmalig installieren mit:\n  python3 -m pip install --user platformio")


def waehle(frage, texte):
    print(f"\n{frage}")
    for i, text in enumerate(texte, 1):
        print(f"  {i:2}  {text}")
    while True:
        eingabe = input(f"Nummer (1-{len(texte)}, q = Ende): ").strip().lower()
        if eingabe == "q":
            sys.exit(0)
        if eingabe.isdecimal() and 1 <= int(eingabe) <= len(texte):
            return int(eingabe) - 1


def c_text(wert):
    return '"' + wert.replace("\\", "\\\\").replace('"', '\\"') + '"'


def secrets_text(vorlage, werte):
    """Setzt Werte in die #define-Zeilen von secrets.example.h ein."""
    for name, wert in werte.items():
        neu = c_text(wert)
        vorlage, anzahl = re.subn(rf'^(#define\s+{name}\s+).*$', lambda m: m.group(1) + neu, vorlage, flags=re.M)
        if anzahl != 1:
            raise ValueError(f"{name} fehlt in secrets.example.h")
    return vorlage


def zugangsdaten(projekt):
    felder = projekt.get("zugangsdaten")
    if not felder:
        return
    include = PROJEKTE / projekt["id"] / "include"
    ziel = include / "secrets.h"
    if ziel.exists():
        print(f"\nZugangsdaten aus {ziel.relative_to(ROOT)} werden verwendet.")
        return
    print("\nDieses Projekt braucht Zugangsdaten. Sie bleiben auf diesem Rechner (secrets.h, nicht im Git).")
    werte = {}
    for name, text in felder.items():
        werte[name] = getpass.getpass(f"  {text}: ") if name.endswith("PASSWORD") else input(f"  {text}: ").strip()
    vorlage = (include / "secrets.example.h").read_text(encoding="utf-8")
    ziel.write_text(secrets_text(vorlage, werte), encoding="utf-8")
    ziel.chmod(0o600)


def waehle_port(befehl):
    r = subprocess.run(befehl + ["device", "list", "--serial", "--json-output"], capture_output=True, text=True)
    try:
        ports = [p for p in json.loads(r.stdout) if p.get("hwid", "n/a") != "n/a"]
    except ValueError:
        ports = []
    if not ports:
        sys.exit("\nKein Board gefunden. USB-Datenkabel und Treiber prüfen (docs/01-einrichtung.md).")
    if len(ports) == 1:
        return ports[0]["port"]
    return ports[waehle("An welchem Anschluss hängt das Board?",
                        [f"{p['port']}  {p.get('description', '')}" for p in ports])]["port"]


def menue():
    befehl = pio()
    kat = katalog()
    alle = module(kat)
    boards = kat["boards"]
    board = boards[waehle("Welches Board?",
                          [f"{b['name']}  ({b['erkennen']})" for b in boards])]
    auswahl = [(p, e) for b, p, e in alle if b is board]
    projekt, env = auswahl[waehle("Welches Projekt?", [
        f"{p['titel']}: {p['text']}" + (f"\n      {hinweis(p, e)}" if hinweis(p, e) else "") for p, e in auswahl])]
    port = waehle_port(befehl)
    zugangsdaten(projekt)

    print(f"\nBaue und flashe {projekt['titel']} ({env}) über {port} …")
    print("Der erste Lauf lädt Compiler und Bibliotheken und dauert deshalb länger.\n")
    ordner = str(PROJEKTE / projekt["id"])
    if subprocess.run(befehl + ["run", "-d", ordner, "-e", env, "-t", "upload", "--upload-port", port]).returncode:
        sys.exit("\nFlashen fehlgeschlagen. BOOT (bzw. FLASH) halten, RESET kurz drücken, BOOT loslassen "
                 "und noch einmal versuchen. Mehr: docs/05-fehlerbehebung.md")
    print(f"\nFertig. {projekt['danach']}")
    if input("Seriellen Monitor öffnen? (j/N): ").strip().lower() == "j":
        subprocess.run(befehl + ["device", "monitor", "-d", ordner, "-e", env])


def liste():
    letztes = None
    for board, projekt, env in module(katalog()):
        if board is not letztes:
            print(f"\n{board['name']} ({board['chip']})")
            letztes = board
        print(f"  {projekt['titel']:<20} projects/{projekt['id']} -e {env}"
              + ("" if projekt["web"] else "   [nur Menü, braucht Zugangsdaten]"))


# ---------------------------------------------------------------- Webseite

def offset(wert):
    return int(str(wert), 0)


def flash_teile(meta, chip):
    """[(Adresse, Datei)] aus den PlatformIO-Metadaten."""
    app = Path(meta["prog_path"]).with_suffix(".bin")
    if chip == "ESP8266":
        return [(0, app)]
    extra = meta["extra"]
    teile = [(offset(i["offset"]), Path(i["path"])) for i in extra["flash_images"]]
    if len(teile) < 3:
        raise ValueError(f"Bootloader, Partitionstabelle oder boot_app0 fehlt: {teile}")
    return sorted(teile + [(offset(extra.get("application_offset", "0x10000")), app)])


def bauen(ziel, nur):
    befehl = pio()
    kat = katalog()
    unbekannt = set(nur) - {p["id"] for p in kat["projekte"] if p["web"]}
    if unbekannt:
        sys.exit(f"Nicht für die Webseite vorgesehen: {', '.join(sorted(unbekannt))}")
    fertig = set()
    for board, projekt, env in module(kat):
        name = f"{projekt['id']}-{env}"
        if not projekt["web"] or (nur and projekt["id"] not in nur) or name in fertig:
            continue
        fertig.add(name)
        ordner = PROJEKTE / projekt["id"]
        print(f"=== {name}", flush=True)
        subprocess.run(befehl + ["run", "-d", str(ordner), "-e", env, "-s"], check=True)
        r = subprocess.run(befehl + ["project", "metadata", "-d", str(ordner), "-e", env, "--json-output"],
                           check=True, capture_output=True, text=True)
        meta = json.loads(r.stdout[r.stdout.index("{"):])[env]
        aus = ziel / name
        aus.mkdir(parents=True, exist_ok=True)
        teile = []
        for adresse, datei in flash_teile(meta, board["chip"]):
            shutil.copyfile(datei, aus / datei.name)
            teile.append({"path": datei.name, "offset": adresse})
            print(f"    0x{adresse:06x}  {datei.name}  {datei.stat().st_size} Bytes")
        manifest = {
            "name": f"{projekt['titel']} ({env})",
            "version": version(),
            "new_install_prompt_erase": True,
            "new_install_improv_wait_time": 0,
            "builds": [{"chipFamily": board["chip"], "parts": teile}],
        }
        (aus / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")


def version():
    r = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--short=7", "HEAD"], capture_output=True, text=True)
    return r.stdout.strip() or "lokal"


def lade_web_tools(ziel):
    url = f"https://registry.npmjs.org/esp-web-tools/-/esp-web-tools-{EWT_VERSION}.tgz"
    with urllib.request.urlopen(url, timeout=60) as antwort:
        paket = antwort.read()
    if base64.b64encode(hashlib.sha512(paket).digest()).decode() != EWT_SHA512:
        sys.exit("Prüfsumme von ESP Web Tools stimmt nicht.")
    ziel.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(paket)) as tar:
        for eintrag in tar:
            pfad = PurePosixPath(eintrag.name)
            if eintrag.isfile() and (str(pfad.parent) == "package/dist/web" or str(pfad) == "package/LICENSE"):
                (ziel / pfad.name).write_bytes(tar.extractfile(eintrag).read())


def seite(ziel):
    kat = katalog()
    boards = []
    (ziel / "fotos").mkdir(parents=True, exist_ok=True)
    fehlend = []
    alle = module(kat)
    for board in kat["boards"]:
        eintraege = []
        for b, projekt, env in alle:
            if b is not board or not projekt["web"]:
                continue
            manifest = f"firmware/{projekt['id']}-{env}/manifest.json"
            if not (ziel / manifest).is_file():
                fehlend.append(manifest)
            eintraege.append({"titel": projekt["titel"], "text": projekt["text"], "danach": projekt["danach"],
                              "hinweis": hinweis(projekt, env), "manifest": manifest})
        foto = board.get("foto", "")
        if foto:
            shutil.copyfile(FOTOS / foto, ziel / "fotos" / foto)
        boards.append({**{k: board[k] for k in ("id", "name", "erkennen", "display", "chip")},
                       "foto": foto, "module": eintraege})
    if fehlend:
        sys.exit("Module fehlen, zuerst „bauen“ ausführen:\n  " + "\n  ".join(fehlend))
    lade_web_tools(ziel / "esp-web-tools")
    daten = json.dumps(boards, ensure_ascii=False).replace("<", "\\u003c")
    html = (FLASHER / "seite.html").read_text(encoding="utf-8")
    html = html.replace("__DATEN__", daten).replace(
        "__STAND__", f"{datetime.date.today():%d.%m.%Y}, Version {version()}")
    (ziel / "index.html").write_text(html, encoding="utf-8")
    print(f"Seite erzeugt: {ziel / 'index.html'}")


def main():
    ap = argparse.ArgumentParser(description="Projekte einfach auf ein ESP-Board flashen (ohne Befehl: Menü)")
    sub = ap.add_subparsers(dest="befehl")
    li = sub.add_parser("liste", help="Boards und Projekte anzeigen")
    li.add_argument("--json", action="store_true", help="nur die Web-Projekte als JSON (für die CI)")
    ba = sub.add_parser("bauen", help="Firmware-Module für die Webseite bauen")
    ba.add_argument("ordner", type=Path)
    ba.add_argument("projekt", nargs="*")
    se = sub.add_parser("seite", help="Flash-Webseite erzeugen")
    se.add_argument("ordner", type=Path)
    a = ap.parse_args()
    if a.befehl == "liste" and a.json:
        print(json.dumps([p["id"] for p in katalog()["projekte"] if p["web"]]))
    elif a.befehl == "liste":
        liste()
    elif a.befehl == "bauen":
        bauen(a.ordner / "firmware", a.projekt)
    elif a.befehl == "seite":
        seite(a.ordner)
    else:
        menue()


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        sys.exit("\nAbgebrochen.")
