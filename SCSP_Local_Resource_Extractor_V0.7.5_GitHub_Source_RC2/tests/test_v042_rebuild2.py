"""Scene-only export button order and reversible category switching."""
import os, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'source'))
from scsp_lre.ui import App
from scsp_lre.ui_layout import CATEGORIES

@unittest.skipUnless(os.environ.get('DISPLAY') or os.name=='nt','Requires graphical display')
class SceneButtonLayout(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        env=patch.dict(os.environ,{'LOCALAPPDATA':tmp.name});env.start();self.addCleanup(env.stop)
        self.app=App();self.addCleanup(self.app._on_close)
        self.app.geometry('1450x920');self.app.update()
    def scene_layout(self):
        a=self.app
        a.update()
        self.assertTrue(a.scene_controls.winfo_ismapped())
        self.assertFalse(a.fbx_current_btn.winfo_ismapped())
        self.assertFalse(a.fbx_selected_btn.winfo_ismapped())
        self.assertFalse(a.include_set_head_check.winfo_ismapped())
        self.assertFalse(a.outfit_controls.winfo_ismapped())
        self.assertEqual(a.right.pack_slaves()[-2:],[a.detail_export_btn,a.scene_controls])
        buttons=a.scene_controls.pack_slaves()
        self.assertEqual([w.cget('text') for w in buttons],['导出当前场景','导出已选场景'])
        self.assertTrue(all(w.winfo_ismapped() for w in buttons))
        self.assertEqual(a.detail_export_btn.cget('text'),'导出当前资源')
        self.assertLess(a.detail_export_btn.winfo_rooty(),buttons[0].winfo_rooty())
        self.assertLess(buttons[0].winfo_rooty(),buttons[1].winfo_rooty())
        self.assertEqual(buttons[0].cget('style'),'Accent.TButton')
        self.assertEqual(buttons[1].cget('style'),'')
    def test_scene_only_order_and_all_category_roundtrips(self):
        a=self.app
        for category,_ in CATEGORIES:
            if category=='scope:scene':continue
            a._set_category('scope:scene');self.scene_layout()
            # Re-entering scene is idempotent.
            a._set_category('scope:scene');self.scene_layout()
            a._set_category(category);a.update()
            self.assertFalse(a.scene_controls.winfo_ismapped(),category)
            if category=='scope:audio':
                self.assertTrue(a.audio_controls.winfo_ismapped())
                self.assertFalse(a.fbx_current_btn.winfo_ismapped())
                self.assertFalse(a.fbx_selected_btn.winfo_ismapped())
                continue
            if category=='song-families':
                self.assertTrue(a.song_controls.winfo_ismapped())
                self.assertFalse(a.fbx_current_btn.winfo_ismapped())
                self.assertFalse(a.fbx_selected_btn.winfo_ismapped())
                continue
            if category=='图片/贴图':
                self.assertTrue(a.image_controls.winfo_ismapped())
                self.assertFalse(a.fbx_current_btn.winfo_ismapped())
                self.assertFalse(a.fbx_selected_btn.winfo_ismapped())
                continue
            if category=='scope:motion':
                self.assertTrue(a.motion_controls.winfo_ismapped())
                self.assertFalse(a.fbx_current_btn.winfo_ismapped())
                self.assertFalse(a.fbx_selected_btn.winfo_ismapped())
                continue
            self.assertTrue(a.fbx_current_btn.winfo_ismapped(),category)
            self.assertTrue(a.fbx_selected_btn.winfo_ismapped(),category)
            packed=a.right.pack_slaves()
            expected=[a.detail_export_btn]
            if category=='sets':expected.append(a.include_set_head_check)
            expected.extend((a.fbx_current_btn,a.fbx_selected_btn))
            self.assertEqual(packed[-len(expected):],expected,category)
            self.assertEqual(a.include_set_head_check.winfo_ismapped(),category=='sets')
            self.assertEqual(a.outfit_controls.winfo_ismapped(),category in ('wardrobe','dress','hair','accessory','sets'))
    def test_scene_buttons_original_dispatch(self):
        a=self.app;a._set_category('scope:scene');self.scene_layout()
        a.current_item={'kind':'resource','record':{'id':'a.unity'}}
        second={'kind':'resource','record':{'id':'b.unity'}}
        a.selected={'a':a.current_item,'b':second}
        buttons=a.scene_controls.pack_slaves()
        with patch.object(a,'_export_scenes') as export:
            buttons[0].invoke();export.assert_called_once_with([a.current_item]);export.reset_mock()
            buttons[1].invoke();export.assert_called_once_with([a.current_item,second])
