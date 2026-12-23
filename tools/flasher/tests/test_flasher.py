"""python3 -m unittest discover -s tools/flasher/tests"""
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location("flasher", ROOT / "scripts" / "flasher.py")
flasher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(flasher)


class Katalog(unittest.TestCase):
    def setUp(self):
        self.kat = flasher.katalog()

    def test_alle_projekte_und_envs_enthalten(self):
        ordner = {p.parent.name for p in flasher.PROJEKTE.glob("[!_]*/platformio.ini")}
        self.assertEqual(ordner, {p["id"] for p in self.kat["projekte"]})
        vorhanden = {(p, e) for p in ordner for e in flasher.projekt_envs(p)}
        self.assertEqual(vorhanden, {(p["id"], e) for _, p, e in flasher.module(self.kat)})

    def test_hinweise_fotos_und_zugangsdaten(self):
        for p in self.kat["projekte"]:
            self.assertLessEqual(set(p.get("hinweise", {})), set(flasher.projekt_envs(p["id"])))
            vorlage = flasher.PROJEKTE / p["id"] / "include" / "secrets.example.h"
            # Projekte mit fest einkompilierten Zugangsdaten gehören nicht auf die Webseite
            self.assertEqual(p["web"], not vorlage.exists(), p["id"])
            if not p["web"]:
                flasher.secrets_text(vorlage.read_text(encoding="utf-8"), dict.fromkeys(p["zugangsdaten"], "x"))
        for b in self.kat["boards"]:
            if "foto" in b:
                self.assertTrue((flasher.FOTOS / b["foto"]).is_file())


class Funktionen(unittest.TestCase):
    def test_secrets_werden_maskiert(self):
        text = flasher.secrets_text('#define WIFI_SSID     "a"\n#define X 1\n', {"WIFI_SSID": 'b"\\1'})
        self.assertEqual(text, '#define WIFI_SSID     "b\\"\\\\1"\n#define X 1\n')

    def test_flash_teile(self):
        meta = {"prog_path": "/b/firmware.elf", "extra": {"application_offset": "0x10000", "flash_images": [
            {"offset": "0x1000", "path": "/b/bootloader.bin"}, {"offset": "0x8000", "path": "/b/partitions.bin"},
            {"offset": "0xe000", "path": "/p/boot_app0.bin"}]}}
        self.assertEqual([a for a, _ in flasher.flash_teile(meta, "ESP32")], [0x1000, 0x8000, 0xe000, 0x10000])
        self.assertEqual(flasher.flash_teile(meta, "ESP8266"), [(0, Path("/b/firmware.bin"))])
        meta["extra"]["flash_images"].pop()
        with self.assertRaises(ValueError):
            flasher.flash_teile(meta, "ESP32")

    def test_menue_flasht_gewaehltes_modul(self):
        ports = mock.Mock(stdout=json.dumps([{"port": "/dev/ttyACM0", "hwid": "USB"}]), returncode=0)
        with mock.patch.object(flasher, "pio", return_value=["pio"]), \
                mock.patch.object(flasher.subprocess, "run", return_value=ports) as run, \
                mock.patch("builtins.input", side_effect=["1", "1", "n"]), mock.patch("builtins.print"):
            flasher.menue()
        befehl = run.call_args_list[-1].args[0]
        self.assertEqual(befehl[-6:], ["-e", "esp32c3_oled", "-t", "upload", "--upload-port", "/dev/ttyACM0"])

    def test_zugangsdaten_ueberschreiben_nichts(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(flasher, "PROJEKTE", Path(tmp)), \
                mock.patch.object(flasher, "ROOT", Path(tmp)), mock.patch("builtins.print"), \
                mock.patch("builtins.input", return_value="Heim"), mock.patch("getpass.getpass", return_value="pw"):
            inc = Path(tmp) / "p" / "include"
            inc.mkdir(parents=True)
            (inc / "secrets.example.h").write_text('#define WIFI_SSID "a"\n#define WIFI_PASSWORD "b"\n')
            projekt = {"id": "p", "zugangsdaten": {"WIFI_SSID": "", "WIFI_PASSWORD": ""}}
            flasher.zugangsdaten(projekt)
            erwartet = '#define WIFI_SSID "Heim"\n#define WIFI_PASSWORD "pw"\n'
            self.assertEqual((inc / "secrets.h").read_text(), erwartet)
            (inc / "secrets.h").write_text("eigene")
            flasher.zugangsdaten(projekt)
            self.assertEqual((inc / "secrets.h").read_text(), "eigene")


if __name__ == "__main__":
    unittest.main()
