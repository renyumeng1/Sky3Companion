"""The SteamOS release must exclude local configuration and player data."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import package_release as release


class Distribution(unittest.TestCase):
    def test_reproducible_and_strict(self):
        files = {"mod/install.sh": (b"#!/bin/sh\n", 0o755), "mod/info": (b"hello\n", 0o644)}
        raw = release.bundle(files)
        self.assertEqual(release.bundle(dict(reversed(list(files.items())))), raw)
        release.verify(raw, files)
        for bad in (
            {**files, "mod/save.sav": (b"test", 0o644)},
            {**files, "mod/info": (b"other\n", 0o644)},
            {**files, "mod/install.sh": (b"#!/bin/sh\n", 0o644)},
        ):
            with self.assertRaises(ValueError):
                release.verify(release.bundle(bad), files)

    def test_runtime_allowlist(self):
        names = set(release.FILES)
        self.assertEqual(len(names), len(release.FILES))
        self.assertTrue(release.EXECUTABLE <= names)
        self.assertIn("build/Sky3Companion.dll", names)
        for name in names:
            self.assertNotIn("..", Path(name).parts)
            self.assertFalse(Path(name).is_absolute())
            self.assertNotIn(Path(name).suffix.lower(), {".sav", ".vdf", ".jpg", ".json", ".path"})

    def test_readme_images_match_repository(self):
        raw = (release.ROOT / "README.md").read_bytes()
        tagged = release.readme(raw)
        self.assertNotIn(b"](docs/screenshots/", tagged)
        self.assertEqual(
            tagged.count(b"raw.githubusercontent.com/"),
            sum(
                p.suffix in {".jpg", ".png"} for p in (release.ROOT / "docs/screenshots").iterdir()
            ),
        )
        self.assertEqual(release.windows.VERSION, release.setup.VERSION)
        for image in ("pc-overview.png", "pc-battle-story.png", "pc-battle-skip.png", "field.jpg"):
            self.assertIn(f"/v{release.setup.VERSION}/docs/screenshots/{image}".encode(), tagged)
