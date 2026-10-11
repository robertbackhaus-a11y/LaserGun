# Copyright (C) 2026 Christian Holz
# SPDX-License-Identifier: GPL-3.0-or-later
"""Der Installer muss jedes Modul des Projekts mitliefern, das die Anwendung importiert (sonst startet eine Neuinstallation nicht)."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def local_imports(path, modules):
    found = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^\s*(?:import|from)\s+(\w+)", line)
        if m and m.group(1) in modules:
            found.add(m.group(1))
    return found


class InstallerFiles(unittest.TestCase):
    def test_every_imported_module_is_installed(self):
        text = (ROOT / "installer.py").read_text(encoding="utf-8")
        files = set(re.findall(r'"(\w+)\.py"', text[text.index("FILES = ["):text.index("DIRS = [")]))
        modules = {p.stem for p in ROOT.glob("*.py")} - {"installer"}
        needed = {"run"}
        for entry in ("run", "app", "desktop"):
            needed |= local_imports(ROOT / f"{entry}.py", modules)
        changed = True
        while changed:                                           # auch Module, die von Modulen importiert werden
            changed = False
            for name in list(needed):
                more = local_imports(ROOT / f"{name}.py", modules) - needed
                if more:
                    needed |= more
                    changed = True
        self.assertEqual(sorted(needed - files), [], "Module fehlen in installer.FILES")

    def test_new_modules_of_2_2_5_and_2_4_0_are_listed(self):
        text = (ROOT / "installer.py").read_text(encoding="utf-8")
        for name in ("drill.py", "audio.py", "recovery.py", "daylight.py", "framelab.py"):
            self.assertIn(f'"{name}"', text)


if __name__ == "__main__":
    unittest.main()
