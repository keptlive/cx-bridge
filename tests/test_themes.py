"""Data-only skin discovery, asset confinement, and retiring old preferences."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from xml.etree import ElementTree

from cx_bridge import panel


class ThemeTests(unittest.TestCase):
    def test_packaged_skins_are_complete_and_inert(self):
        catalog = panel.theme_catalog()
        self.assertEqual(catalog["unavailable"], [])
        self.assertEqual({s["id"] for s in catalog["themes"]},
                         {"expedition", "library", "botanical", "maritime"})
        self.assertIsNone(panel.theme_asset_path("theme-celestial.css"))
        for skin in catalog["themes"]:
            self.assertTrue(panel.theme_asset_path(skin["css"][1:]))
            self.assertEqual(len(skin["emblems"]), 4)
            for source in [skin["illustration"], *[e["src"] for e in skin["emblems"]]]:
                tree = ElementTree.parse(panel.theme_asset_path(source[1:]))
                for element in tree.iter():
                    self.assertNotIn(element.tag.split("}")[-1], ("script", "foreignObject", "image"))
                    self.assertFalse(any(k.lower().startswith("on") for k in element.attrib))
                    for name, value in element.attrib.items():
                        if name.endswith("href"):
                            self.assertTrue(value.startswith("#"))

    def test_discovery_needs_no_registry_change_and_rejects_invalid_manifests(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(panel, "ASSETS", Path(temp)):
            root = Path(temp)
            manifest = root / "theme-new.json"
            (root / "theme-new.css").write_text(":root {--accent: blue}")
            valid = {"id": "new", "label": "New"}
            manifest.write_text(json.dumps(valid))
            self.assertEqual(panel.theme_catalog()["themes"][0]["id"], "new")
            for invalid in ({**valid, "id": "other"}, {**valid, "template_version": 99},
                            {**valid, "illustration": "../secret.svg"},
                            {**valid, "illustration": "https://example.com/a.svg"},
                            {**valid, "illustration": "theme-new-missing.svg"},
                            {**valid, "emblems": [{"src": "theme-new-missing.svg", "label": "Missing"}]},
                            {**valid, "layout": "invented"}, {**valid, "artMotion": "continuous"},
                            {**valid, "title": ["bad"]}, []):
                with self.subTest(invalid=invalid):
                    manifest.write_text(json.dumps(invalid))
                    self.assertEqual(panel.theme_catalog()["themes"], [])
                    self.assertEqual(panel.theme_catalog()["unavailable"], ["theme-new.json"])
            for source in ("../panel.py", "theme-new.json", "theme-new.css/..", "/theme-new.css"):
                self.assertIsNone(panel.theme_asset_path(source))

    @unittest.skipUnless(shutil.which("node"), "Node is needed for the optional theme controller regression")
    def test_controller_retirement_failure_and_switch_races(self):
        result = subprocess.run(["node", str(Path(__file__).with_name("theme_controller.cjs")),
                                 str(panel.ASSETS / "themes.js")], capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
