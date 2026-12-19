"""Static MSVC macro regression and release identity checks."""
import hashlib
import re
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
VERSION="V0.7.5-dev_GUI_Preview"

class Rebuild1(unittest.TestCase):
    def test_owner_icon_macro_collision_fixed(self):
        data=(ROOT/"source/image_viewer_native/native_viewer.cpp").read_bytes()
        self.assertNotRegex(data,rb"\bsmall\b")
        self.assertEqual(data.count(b"requestSmallIcon"),4)
        self.assertIn(b"static HICON ownerIcon(HWND owner,bool requestSmallIcon)",data)
        # V075 changes page handling while retaining the exact fixed ownerIcon function.
        owner=data[data.index(b"static HICON ownerIcon"):data.index(b"struct App {")]
        self.assertEqual(hashlib.sha256(owner).hexdigest(),"1bd9f4b1205735061102c56b8f29573ed0b6f184661e52855a7abf22ab627842")
    def test_current_version_all_entry_points(self):
        self.assertEqual((ROOT/"source/scsp_lre/__init__.py").read_text().strip(),f'__version__ = "{VERSION}"')
        for name in ("Run.bat","Run_Tests.bat","Diagnose.bat","Setup_Optional_Dependencies.bat","Build_Listen_Player.bat"):
            b=(ROOT/name).read_bytes()
            self.assertIn(VERSION.encode(),b)
            self.assertNotRegex(b,rb"V0\.7\.4-dev_GUI_Preview_Fix3(?!_Rebuild1)")
