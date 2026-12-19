"""Fix3 presentation and exact Fix2-renderer preservation checks (not Windows GUI tests)."""
import hashlib
import json
import re
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
NATIVE=ROOT/"source"/"image_viewer_native"
FIX2_HASHES={
    "source/image_viewer_native/frame_clock.hpp":"73c4e13d93ed031e5f1c2fe1f5829bb0bd0e5d29d5bf4c5cb9047a0d07ee939b",
    "source/image_viewer_native/native_math.hpp":"1424db491a7a0e044c5d2000466e3ce77a9e4633060d532d6fa1359dd996d9cb",
    "source/image_viewer_native/math_test.cpp":"a8ebedeb783da0a23c89ed8ca4c1b1deb9a91353aec7e9cc880c23b1e9d65ce2",
}

def function_text(s,name):
    m=re.search(r"^\s*(?:static )?(?:void|HRESULT|bool|int) "+name+r"\([^\n]*?\)\s*\{",s,re.M)
    if not m:raise AssertionError("missing function: "+name)
    i=m.end()
    n=1
    while n:
        n+=(s[i]=='{')-(s[i]=='}')
        i+=1
    return s[m.start():i].strip()

class Fix3Style(unittest.TestCase):
    def setUp(self):
        self.native=(NATIVE/"native_viewer.cpp").read_text(encoding="utf-8")
        self.ui=(NATIVE/"native_ui.hpp").read_text(encoding="utf-8")
    def test_fallback_transport_math_and_frame_clock_bytes(self):
        for rel,sha in FIX2_HASHES.items():
            with self.subTest(file=rel):
                self.assertEqual(hashlib.sha256((ROOT/rel).read_bytes()).hexdigest(),sha)
    def test_native_renderer_and_input_logic_preserved(self):
        hashes=json.loads((ROOT/"release-verification-v074-fix3"/"unchanged-function-hashes.json").read_text())
        self.assertEqual(set(hashes),{"metrics","measureHz","upload","ensure","paint","resize","accept","wheel","tick","nav","readExact","readLoop","key","run"})
        # V075 intentionally changes page accept/nav/readLoop and adds a paint ACK.
        for name,sha in hashes.items():
            if name in {"accept","nav","readLoop","paint"}:continue
            with self.subTest(function=name):
                self.assertEqual(hashlib.sha256(function_text(self.native,name).encode()).hexdigest(),sha)
    def test_fix1_palette_and_controls(self):
        self.assertIn("background=0x202020",self.ui)
        self.assertIn("active=0x444444",self.ui)
        self.assertIn("text=0xDDDDDD",self.ui)
        self.assertIn("arrow=0xFFFFFF",self.ui)
        self.assertIn("arrow_points=22",self.ui)
        self.assertIn("side96=44",self.ui)
        self.assertIn("bar96=24",self.ui)
        self.assertEqual(self.native.count("BS_OWNERDRAW"),2)
        self.assertIn("case WM_DRAWITEM:",self.native)
        self.assertIn("case WM_CTLCOLORSTATIC:",self.native)
        self.assertIn("ODS_DISABLED",self.native)
        self.assertIn("ODS_SELECTED",self.native)
        self.assertIn("wc.hbrBackground=a.chromeBrush",self.native)
        # Keep real native button clicks and native nonclient system frame.
        self.assertIn("BN_CLICKED",self.native)
        self.assertIn("WS_OVERLAPPEDWINDOW",self.native)
    def test_format_and_hardware_diagnostics(self):
        self.assertIn('L" × "',self.ui)
        self.assertIn('L"    "',self.ui)
        self.assertIn('L"%    "+position(index,count)',self.ui)
        self.assertIn("viewer_ui::status",function_text(self.native,"buttons"))
        self.assertNotIn('L"  |  Direct2D"',self.native)
        self.assertIn('event("READY HARDWARE")',self.native)
        self.assertIn('INFO ui_style=Fix1',self.native)
    def test_dimensional_consistency(self):
        self.assertIn("viewer_ui::layout(w,h,chrome)",function_text(self.native,"layout"))
        self.assertIn("geom.size.x+2*chrome.side",function_text(self.native,"initialSize"))
        self.assertIn("geom.size.y+chrome.bar",function_text(self.native,"initialSize"))
        self.assertIn("D2D1_RENDER_TARGET_TYPE_HARDWARE",function_text(self.native,"ensure"))
    def test_icon_is_inherited_not_fabricated(self):
        self.assertIn("GetAncestor(owner,GA_ROOT)",self.native)
        self.assertIn("SendMessageTimeoutW(root,WM_GETICON",self.native)
        self.assertIn("CopyIcon",self.native)
        self.assertIn("WM_SETICON,ICON_SMALL",self.native)
        self.assertIn("WM_SETICON,ICON_BIG",self.native)
        self.assertIn("DestroyIcon",self.native)

if __name__=="__main__":unittest.main()
