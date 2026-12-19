import hashlib, json, os, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'source'))
from scsp_lre import scene_job as sj
from scsp_lre.ui import App
from scsp_lre.scene_ui import SceneDialog

class RuntimeTests(unittest.TestCase):
    def test_bundled_files_and_resolver(self):
        root=Path(__file__).resolve().parents[1]/'source/upstream/tools/AssetRipper'
        self.assertEqual(sj.unity.RIPPER.resolve(),(root/'2.0.0/AssetRipper.GUI.Free.exe').resolve())
        manifest=json.loads((root/'PROVENANCE.json').read_text('utf-8'))
        self.assertEqual(set(manifest['files']),{'AssetRipper.GUI.Free.exe','capstone.dll','compile_time.txt'})
        self.assertEqual(manifest['files']['AssetRipper.GUI.Free.exe']['file_version'],'2.0.0.0')
        for name,meta in manifest['files'].items():
            p=root/'2.0.0'/name
            self.assertEqual(p.stat().st_size,meta['bytes'])
            self.assertEqual(hashlib.sha256(p.read_bytes()).hexdigest(),meta['sha256'])
        self.assertTrue((root/'LICENSE').is_file())
        with patch.object(sj.sys,'platform','win32'),patch.object(sj.sys,'maxsize',2**63-1):
            sj.check_runtime('unity')
    def test_missing_exe_or_dll(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe=Path(tmp)/'AssetRipper.GUI.Free.exe'
            with patch.object(sj.unity,'RIPPER',exe),patch.object(sj.sys,'platform','win32'),patch.object(sj.sys,'maxsize',2**63-1):
                with self.assertRaisesRegex(RuntimeError,'V041'):sj.check_runtime('unity')
                exe.touch()
                with self.assertRaisesRegex(RuntimeError,'V041'):sj.check_runtime('unity')
                exe.with_name('capstone.dll').touch();sj.check_runtime('unity')

@unittest.skipUnless(os.environ.get('DISPLAY') or os.name=='nt','Requires graphical display')
class DialogTests(unittest.TestCase):
    def test_local_colors_and_original_controls(self):
        from tkinter import ttk
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,{'LOCALAPPDATA':tmp}):
            app=App();app.update();style=ttk.Style(app)
            original={s:{opt:style.lookup(s,opt) for opt in ('background','foreground')} for s in ('TLabel','TFrame','TRadiobutton','TCheckbutton','TButton')}
            original_layout=style.layout("TCheckbutton")
            failures=[]
            class TestedDialog(SceneDialog):
                def body(self,master):
                    first=super().body(master)
                    def inspect():
                        try:
                            bg=master.cget('background')
                            controls=master.winfo_children()
                            self_test.assertEqual([w.winfo_class() for w in controls],['TLabel','TLabel','TRadiobutton','TRadiobutton','TCheckbutton','TLabel'])
                            for w in controls:
                                for state in ((),('active',),('selected',)):
                                    self_test.assertEqual(style.lookup(w.cget('style'),'background',state),style.lookup('TButton','background') if w==controls[0] else bg)
                                    self_test.assertEqual(style.lookup(w.cget('style'),'foreground',state),'#000000')
                            self_test.assertEqual(self.fmt.get(),'unity');self_test.assertFalse(self.allow.get())
                            self_test.assertEqual(controls[0].cget('text'),'场景：1个\n003_hikari.unity')
                            self_test.assertEqual(controls[2].cget('text'),'Unity 工程（场景及资源）')
                            self_test.assertEqual(controls[3].cget('text'),'单个 FBX（模型与贴图）')
                            self_test.assertEqual(controls[4].cget('text'),'允许带依赖缺项导出（不允许缺失场景根资源）')
                            buttons=[w for w in self.winfo_children() if w.winfo_class()=='TFrame'][0]
                            self_test.assertEqual(style.lookup(buttons.cget('style'),'background'),bg)
                            self_test.assertEqual([w.cget('text') for w in buttons.winfo_children()],['开始导出','取消'])
                            for s,opts in original.items():
                                for opt,v in opts.items():self_test.assertEqual(style.lookup(s,opt),v)
                            self_test.assertEqual(style.layout('TCheckbutton'),original_layout)
                            self_test.assertIn('SCSP.SceneDialog.Check.indicator',str(style.layout('SceneDialog.TCheckbutton')))
                            self_test.assertNotIn('SCSP.Check.indicator',str(style.layout('SceneDialog.TCheckbutton')))
                            self_test.assertFalse(hasattr(self,'keep'))
                            unchecked,checked=app._scene_dialog_check_images[style.theme_use()]
                            scale=unchecked.width()//16
                            self_test.assertEqual(unchecked.get(3*scale,8*scale),(255,255,255))
                            self_test.assertEqual(checked.get(3*scale,8*scale),(0,0,0))
                            self_test.assertEqual(checked.get(4*scale,3*scale),(255,255,255))
                            self_test.assertEqual(app._check_images[0].get(3*scale,8*scale),(22,26,34))
                            from PIL import ImageGrab
                            w=controls[4]; self.update_idletasks()
                            def rendered_indicator():
                                pixels=[(x,y) for y in range(w.winfo_height()) for x in range(min(40,w.winfo_width())) if w.identify(x,y)=='SCSP.SceneDialog.Check.indicator']
                                self_test.assertTrue(pixels)
                                x0,y0=min(x for x,y in pixels),min(y for x,y in pixels)
                                x1,y1=max(x for x,y in pixels)+1,max(y for x,y in pixels)+1
                                x,y=w.winfo_rootx(),w.winfo_rooty()
                                return ImageGrab.grab(bbox=(x+x0,y+y0,x+x1,y+y1)).convert('RGB')
                            before=rendered_indicator()
                            self_test.assertIn((255,255,255),set(before.getdata()))
                            self_test.assertNotIn((0,0,0),set(before.getdata()))
                            w.invoke();self.update_idletasks()
                            after=rendered_indicator()
                            self_test.assertIn((255,255,255),set(after.getdata()))
                            self_test.assertIn((0,0,0),set(after.getdata()))
                            w.invoke();self.update_idletasks()
                            self_test.assertEqual(rendered_indicator().tobytes(),before.tobytes())
                            controls[3].invoke();w.invoke();self.ok()
                        except BaseException as exc:
                            failures.append(exc);self.cancel()
                    self.after(100,inspect)
                    return first
            self_test=self
            try:
                dialog=TestedDialog(app,'场景：1个\n003_hikari.unity')
                if failures:raise failures[0]
                self.assertEqual(dialog.result,('fbx',True))
                images=app._scene_dialog_check_images[style.theme_use()]
                second=TestedDialog(app,'场景：1个\n003_hikari.unity')
                if failures:raise failures[0]
                self.assertEqual(second.result,('fbx',True))
                self.assertIs(app._scene_dialog_check_images[style.theme_use()],images)
            finally:app._on_close()
