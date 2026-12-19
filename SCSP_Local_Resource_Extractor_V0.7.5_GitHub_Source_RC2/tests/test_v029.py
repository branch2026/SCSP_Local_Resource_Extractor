import sys,os,json,time,unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'source'))
from scsp_lre import model_job
from scsp_lre.model_adapter import models
import test_model_adapter as fixture

class Jobs(unittest.TestCase):
    def setUp(self):
        self.f=fixture.TestBridge();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.items=[dict(kind='resource',record=self.f.head,title='Head')]
    def test_selection_excludes_nonmodel_and_deduplicates(self):
        ids,notes,skipped=model_job.selection(self.f.db,self.items*2+[dict(kind='resource',record=self.f.mesh,title='Mesh')]);self.assertEqual(ids,[self.f.head['id']]);self.assertEqual(skipped,['Mesh'])
    def test_missing_cache_report_and_no_native_call(self):
        with patch.object(model_job,'check_runtime'),patch.object(models,'export_models') as native:
            r=model_job.run_job(self.f.db,self.f.cache,self.f.out,self.items);native.assert_not_called()
        self.assertEqual(r['status'],'FAIL');self.assertEqual(r['fbx_count'],0);self.assertTrue((self.f.out/'fbx-job-report.json').is_file());self.assertTrue((self.f.out/'model-task/export-manifest.json').is_file())
    def test_runtime_failure_report(self):
        with patch.object(model_job,'check_runtime',side_effect=RuntimeError('test missing runtime')),patch.object(models,'export_models') as native:
            r=model_job.run_job(self.f.db,self.f.cache,self.f.out,self.items);native.assert_not_called()
        self.assertIn('test missing runtime',r['error']);self.assertEqual(r['fbx_count'],0)
    def test_original_native_request_and_report_mocked(self):
        self.f.put(self.f.head);self.f.put(self.f.mesh)
        def run(args,**kw):
            req=json.loads(Path(args[1]).read_text());self.assertEqual(req['name'],'m_head_14');self.assertEqual(len(req['inputs']),2)
            folder=Path(req['output']);folder.mkdir();(folder/'geometry-report.json').write_text(json.dumps(dict(selection='source_prefab_root',meshes=1,animations=0)))
            (folder/'head.fbx').write_bytes(b'Kaydara FBX Binary  \x00\x1a\x00fixture-not-real-fbx');return SimpleNamespace(returncode=0)
        with patch.object(model_job,'check_runtime'),patch.object(models.subprocess,'run',side_effect=run):r=model_job.run_job(self.f.db,self.f.cache,self.f.out,self.items)
        self.assertEqual(r['status'],'PASS');self.assertEqual(r['fbx_count'],1);self.assertFalse(r['blender_import_verified']);self.assertTrue((self.f.out/'model-task/models/head_14/head.fbx').is_file())
    def test_nonmodel_never_invokes_native(self):
        with patch.object(model_job,'check_runtime') as runtime:
            r=model_job.run_job(self.f.db,self.f.cache,self.f.out,[dict(kind='resource',record=self.f.mesh,title='Mesh')]);runtime.assert_not_called()
        self.assertEqual(r['status'],'FAIL')

@unittest.skipUnless(os.environ.get('DISPLAY') or os.name=='nt','GUI required')
class Gui(unittest.TestCase):
    def test_buttons_and_checkmark(self):
        from scsp_lre.ui import App
        from tkinter import ttk
        import tempfile
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,{'LOCALAPPDATA':tmp}):
            a=App();a.update()
            try:
                self.assertIn('SCSP.Check.indicator',str(ttk.Style(a).layout('TCheckbutton')))
                self.assertNotEqual(a._check_images[0].get(6,9),a._check_images[1].get(6,9))
                a.current_item={'kind':'resource','record':{'id':'x'},'title':'x'};a.selected={'x':a.current_item}
                with patch.object(a,'_export_fbx') as f:
                    a.fbx_current_btn.invoke();f.assert_called_with([a.current_item]);f.reset_mock();a.fbx_selected_btn.invoke();f.assert_called_with([a.current_item])
                self.assertTrue(a.include_dependencies_var.get())
            finally:a._on_close()
