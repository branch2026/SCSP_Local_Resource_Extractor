import sys, json, os, sqlite3, tempfile, unittest, hashlib, queue
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'source'))
from scsp_lre import scene_job as sj
from scsp_lre.cache_engine import PREFIX
from scsp_lre.ui import App
from test_cache_engine import fixture_bundle,entry

class SceneJobTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.cache=self.root/'D';self.cache.mkdir()
        self.db=sqlite3.connect(':memory:');self.addCleanup(self.db.close)
        self.db.executescript('CREATE TABLE resource(id,payload);CREATE TABLE dependency(source,position,reference,target,status);CREATE TABLE metadata(key,value);')
        self.raw=PREFIX+fixture_bundle();self.scene=entry(self.raw,typ='unity',i=1);self.scene.update(id='root/a.unity',name='a.unity')
        self.dep=entry(self.raw,typ='prefab',i=2);self.dep.update(id='root/b.prefab',name='b.prefab')
        self.db.executemany('INSERT INTO resource VALUES(?,?)',[(e['id'],json.dumps(e)) for e in (self.scene,self.dep)])
        self.db.execute('INSERT INTO dependency VALUES(?,?,?,?,?)',(self.scene['id'],0,'b.prefab',self.dep['id'],'exact_id'))
        self.put(self.scene);self.put(self.dep)
        self.job=self.root/'out'
    def put(self,e): (self.cache/e['file']).write_bytes(self.raw)
    def item(self,e):return dict(kind='resource',record={'id':e['id']})
    def test_plan_and_manifest(self):
        p=sj.plan(self.db,self.scene['id']);self.assertEqual(p['unique_files'],2);self.assertTrue(p['dependency_complete'])
        p=sj.prepare(self.db,self.cache,self.job,self.scene['id']);self.assertEqual(len(p['outputs']),2);self.assertEqual(p['local_export_status'],'PASS')
        self.assertEqual(len(sj.unity.verified_bundles(self.job,p)),2)
        self.assertEqual(json.loads((self.job/'manifest.json').read_text()),p)
    def test_mixed_selection_rejected(self):
        with self.assertRaises(ValueError):sj.scene_ids(self.db,[self.item(self.scene),self.item(self.dep)])
        self.assertEqual(sj.scene_ids(self.db,[self.item(self.scene)]*2),[self.scene['id']])
    def test_missing_root_rejected_even_opt_in(self):
        (self.cache/self.scene['file']).unlink()
        with self.assertRaisesRegex(ValueError,'根资源'):sj.prepare(self.db,self.cache,self.job,self.scene['id'],True)
    def test_missing_dependency_strict(self):
        (self.cache/self.dep['file']).unlink()
        with self.assertRaisesRegex(ValueError,'缺项'):sj.prepare(self.db,self.cache,self.job,self.scene['id'])
        self.assertTrue((self.job/'export-manifest.json').exists())
    def test_opt_in_verified_only(self):
        (self.cache/self.dep['file']).write_bytes(b'corrupt')
        p=sj.prepare(self.db,self.cache,self.job,self.scene['id'],True)
        self.assertFalse(p['dependency_complete']);self.assertEqual(len(p['outputs']),1);self.assertEqual(len(p['local_failures']),1)
    def test_unresolved_index(self):
        self.db.execute('INSERT INTO dependency VALUES(?,?,?,?,?)',(self.scene['id'],1,'missing.shader',None,'missing'))
        p=sj.prepare(self.db,self.cache,self.job,self.scene['id'],True)
        self.assertFalse(p['dependency_complete']);self.assertEqual(len(p['unresolved_dependencies']),1)
    def fake_fbx(self,task,progress,missing=False):
        path=task/'scene-fbx/a/a.fbx';path.parent.mkdir(parents=True);path.write_bytes(b'Kaydara FBX Binary  \x00\x1a\x00'+b'x'*20)
        return {'scenes':[path.relative_to(task).as_posix()],'geometry':[dict(resource=self.scene['id'],meshes=1,mesh_count_matches_renderers=not missing,unresolved_mesh_references=['missing'] if missing else [])],'warnings':[]}
    def test_fbx_result(self):
        with patch.object(sj,'check_runtime'),patch.object(sj.fbx,'export_scene_fbx',side_effect=self.fake_fbx):
            r=sj.run_job(self.db,self.cache,self.job,self.scene['id'],'fbx')
        self.assertEqual(r['status'],'PASS');self.assertFalse(r['blender_import_verified']);self.assertEqual(r['scene_count'],1)
    def test_mesh_missing_partial(self):
        with patch.object(sj,'check_runtime'),patch.object(sj.fbx,'export_scene_fbx',side_effect=lambda t,p:self.fake_fbx(t,p,True)):
            r=sj.run_job(self.db,self.cache,self.job,self.scene['id'],'fbx')
        self.assertEqual(r['status'],'PARTIAL')
    def test_strict_never_runs_converter(self):
        (self.cache/self.dep['file']).unlink()
        with patch.object(sj,'check_runtime'),patch.object(sj.fbx,'export_scene_fbx') as fn:
            r=sj.run_job(self.db,self.cache,self.job,self.scene['id'],'fbx');fn.assert_not_called()
        self.assertEqual(r['status'],'FAIL');self.assertEqual(len(r['local_failures']),1)
    def test_unity_finalize_original(self):
        def recover(task,progress):
            e=task/'mock-ripper';a=e/'ExportedProject/Assets';a.mkdir(parents=True);(a/'a.unity').write_text('scene');(a/'a.unity.meta').write_text('meta');(a/'Game.cs').write_text('not game code')
            return sj.unity.finalize_project(task,e)
        with patch.object(sj,'check_runtime'),patch.object(sj.unity,'export_scenes',side_effect=recover):
            r=sj.run_job(self.db,self.cache,self.job,self.scene['id'],'unity')
        self.assertEqual(r['status'],'PASS');self.assertFalse(r['unity_import_verified']);self.assertTrue((self.job/'scene-task/scene-project/RecoveryEvidence/Game.cs').exists())
    def test_rebuild1_fbx_retains_intermediate_files(self):
        def convert(task,progress):
            work=task/'scene-fbx-work';work.mkdir();(work/'evidence.txt').write_text('keep')
            return self.fake_fbx(task,progress)
        with patch.object(sj,'check_runtime'),patch.object(sj.fbx,'export_scene_fbx',side_effect=convert):
            r=sj.run_job(self.db,self.cache,self.job,self.scene['id'],'fbx')
        self.assertEqual(r['status'],'PASS')
        self.assert_retained_inputs('scene-fbx-work')
        self.assertTrue((self.job/'scene-task/scene-fbx/a/a.fbx').is_file())

    def test_rebuild1_unity_retains_intermediate_files(self):
        def convert(task,progress):
            work=task/'scene-export-work';work.mkdir();(work/'evidence.txt').write_text('keep')
            e=work/'mock-ripper';a=e/'ExportedProject/Assets';a.mkdir(parents=True)
            (a/'a.unity').write_text('scene');(a/'a.unity.meta').write_text('meta')
            return sj.unity.finalize_project(task,e)
        with patch.object(sj,'check_runtime'),patch.object(sj.unity,'export_scenes',side_effect=convert):
            r=sj.run_job(self.db,self.cache,self.job,self.scene['id'],'unity')
        self.assertEqual(r['status'],'PASS')
        self.assert_retained_inputs('scene-export-work')
        self.assertTrue((self.job/'scene-task/scene-project/Assets/a.unity').is_file())

    def assert_retained_inputs(self,work):
        task=self.job/'scene-task'
        self.assertEqual((task/work/'evidence.txt').read_text(),'keep')
        for directory in ('raw','decoded'):
            self.assertTrue((task/directory).is_dir())
            self.assertTrue(any(p.is_file() for p in (task/directory).rglob('*')))
        manifest=json.loads((task/'manifest.json').read_text('utf-8'))
        for output in manifest['outputs']:
            self.assertEqual(hashlib.sha256((task/output['output']).read_bytes()).hexdigest(),output['sha256'])
        report=json.loads((self.job/'scene-job-report.json').read_text('utf-8'))
        self.assertEqual(report['status'],'PASS')
        self.assertNotIn('keep_intermediate',report)
        self.assertNotIn('cleanup',report)

    def test_empty_converter_output_fail(self):
        with patch.object(sj,'check_runtime'),patch.object(sj.unity,'export_scenes',return_value={'scenes':[]}):
            r=sj.run_job(self.db,self.cache,self.job,self.scene['id'],'unity')
        self.assertEqual(r['status'],'FAIL')
    def test_invalid_binary_fail(self):
        def fake(task,progress):
            p=task/'a.fbx';p.write_bytes(b'wrong');return {'scenes':['a.fbx']}
        with patch.object(sj,'check_runtime'),patch.object(sj.fbx,'export_scene_fbx',side_effect=fake):
            self.assertEqual(sj.run_job(self.db,self.cache,self.job,self.scene['id'],'fbx')['status'],'FAIL')
    def test_disjoint_output(self):
        with self.assertRaises(ValueError):sj.run_job(self.db,self.cache,self.cache/'out',self.scene['id'],'fbx')
    def test_runtime_failure_report(self):
        with patch.object(sj,'check_runtime',side_effect=RuntimeError('missing runtime')):
            r=sj.run_job(self.db,self.cache,self.job,self.scene['id'],'unity')
        self.assertEqual(r['status'],'FAIL');self.assertIn('missing runtime',r['error']);self.assertTrue((self.job/'scene-job-report.json').exists())
    def test_independent_batch_and_failure_isolation(self):
        app=App.__new__(App);app.exporting=False;app._loading=False;app.db=self.db;app.db_path=self.root/'db';app.index_path=self.root/'index';app.master_dir=None;app.cache=SimpleNamespace(root=self.cache);app.output_root=self.root/'exports';app.events=queue.Queue();app.footer_var=SimpleNamespace(set=lambda x:None)
        second=dict(self.scene,id='root/c.unity',name='c.unity');self.db.execute('INSERT INTO resource VALUES(?,?)',(second['id'],json.dumps(second)))
        calls=[]
        def run(db,root,job,rid,*args):
            calls.append((job,rid))
            if len(calls)==1:raise RuntimeError('first failed')
            return dict(status='PASS',scene_count=1)
        class Inline:
            def __init__(self,target,daemon):self.target=target
            def start(self):self.target()
        with patch('scsp_lre.scene_ui.SceneDialog',return_value=SimpleNamespace(result=('fbx',False))),patch.object(sj,'check_runtime'),patch.object(sj,'run_job',side_effect=run),patch('scsp_lre.ui.connect',return_value=SimpleNamespace(close=lambda:None)),patch('scsp_lre.ui.threading.Thread',Inline):
            app._export_scenes([self.item(self.scene),self.item(second)])
        self.assertEqual(len(calls),2);self.assertNotEqual(calls[0][0],calls[1][0]);self.assertEqual(calls[0][0].parent,app.output_root)
        kind,results=app.events.get_nowait();self.assertEqual(kind,'scene_jobs');self.assertEqual([r['status'] for r in results],['FAIL','PASS'])

@unittest.skipUnless(os.environ.get('DISPLAY') or os.name=='nt','Requires graphical display')
class SceneGUI(unittest.TestCase):
    def test_scene_buttons_only_in_scene_scope(self):
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,{'LOCALAPPDATA':tmp}):
            app=App();app.update()
            try:
                self.assertFalse(app.scene_controls.winfo_ismapped());app._set_category('scope:scene');app.update();self.assertTrue(app.scene_controls.winfo_ismapped())
                app._set_category('scope:model');app.update();self.assertFalse(app.scene_controls.winfo_ismapped())
            finally:app._on_close()
