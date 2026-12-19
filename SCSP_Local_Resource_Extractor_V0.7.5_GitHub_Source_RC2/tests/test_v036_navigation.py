"""V0.3.6 display order only: verify real Tk pack order and navigation queries."""
import os, time, unittest
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"source"))
from unittest.mock import patch
from scsp_lre.navigation import GROUPS
from scsp_lre.ui import App
from scsp_lre.paged_query import count
import test_v031 as prior

EXPECTED = ('角色','wardrobe','dress','hair','accessory','sets')
SOURCES = '本地 D 缓存\nResource Indexer\nMaster Data 装扮映射'

class NavigationOrder(unittest.TestCase):
    def test_group_order(self):
        self.assertEqual(GROUPS[0], ('人物与装扮', EXPECTED, True))

@unittest.skipUnless(os.environ.get('DISPLAY') or os.name=='nt','GUI required')
class NavigationGUI(unittest.TestCase):
    setUp = prior.Filters.setUp

    def test_sidebar_order_and_navigation(self):
        with patch.dict(os.environ, {'LOCALAPPDATA':str(self.f.p/'nav-settings')}):
            a=App(); a.geometry('1450x920'); a.update()
            def wait():
                end=time.monotonic()+15
                while time.monotonic()<end:
                    a.update()
                    if not(a._loading or a.filter_busy or a.page_busy or a.virtual_after or a.preview_pending or a.pending_filter):return
                    time.sleep(.01)
                self.fail(a.footer_var.get())
            try:
                g=a.category_groups['人物与装扮']
                buttons=[a.category_buttons[k] for k in EXPECTED]
                self.assertEqual(g['body'].pack_slaves(),buttons)
                self.assertEqual(a.category,'wardrobe')
                self.assertEqual(a.category_buttons['wardrobe'].cget('bg'),'#34445b')
                self.assertTrue(any(w.cget('text')==SOURCES for w in a.sidebar.winfo_children() if w.winfo_class()=='Label'))
                a._start_import(self.f.ip,self.f.master); wait()
                for k in EXPECTED:
                    a.category_buttons[k].invoke(); wait()
                    self.assertEqual(a.category,k)
                    self.assertEqual(a.category_buttons[k].cget('bg'),'#34445b')
                    self.assertEqual(len(a.filtered_items),count(a.db,k))
                g['header'].invoke(); a.update(); self.assertFalse(g['expanded'])
                g['header'].invoke(); a.update(); self.assertTrue(g['expanded'])
                self.assertEqual(g['body'].pack_slaves(),buttons)
                self.assertEqual(a.category,'sets')
            finally:a._on_close()
