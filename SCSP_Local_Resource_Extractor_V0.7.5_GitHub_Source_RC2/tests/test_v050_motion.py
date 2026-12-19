"""Local motion integration tests; native AssetRipper and UnityPy are mocked."""
import hashlib,json,os,queue,sqlite3,sys,tempfile,types,unittest
from pathlib import Path
from unittest.mock import patch,Mock
from types import SimpleNamespace as NS
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'source'))
from scsp_lre import motion_job as m
from scsp_lre.cache_engine import PREFIX
from scsp_lre.ui import App
from scsp_lre.ui_layout import CATEGORIES
from test_cache_engine import entry,fixture_bundle
YAML=b'%YAML 1.1\n%TAG !u! tag:unity3d.com,2011:\n--- !u!74 &7400000\nAnimationClip:\n  m_Name: dance\n'
class MotionTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.root=Path(tmp.name)
        self.cache=self.root/'D';self.cache.mkdir();self.job=self.root/'out'
        self.db=sqlite3.connect(':memory:');self.addCleanup(self.db.close)
        self.db.executescript('CREATE TABLE resource(id,payload);CREATE TABLE dependency(source,position,reference,target,status);CREATE TABLE metadata(key,value);')
        self.raw=PREFIX+fixture_bundle()
        self.clip=self.add('dance.anim','anim',1);self.body=self.add('dance_body.asset','asset',2);self.other=self.add('dance_root.asset','asset',3)
    def add(self,name,typ,i):
        e=entry(self.raw,typ=typ,i=i);e.update(id='root/'+name,name=name)
        self.db.execute('INSERT INTO resource VALUES(?,?)',(e['id'],json.dumps(e)));(self.cache/e['file']).write_bytes(self.raw);return e
    def item(self,e):return dict(kind='resource',record={'id':e['id']})
    def fake(self,task,progress):
        manifest=json.loads((task/'manifest.json').read_text());root=manifest['entries'][0]
        out=task/'animations';out.mkdir();f=out/'dance.anim';f.write_bytes(YAML);f.with_suffix('.anim.meta').write_text('fileFormatVersion: 2\n')
        work=task/'animation-export-work';work.mkdir();(work/'log.txt').write_text('keep')
        r=dict(sources=[dict(resource=root['name'],bundle=manifest['outputs'][0]['output'])],clips=[dict(file='animations/dance.anim',bytes=len(YAML),sha256=hashlib.sha256(YAML).hexdigest())],unity_import_verified=False,model_playback_verified=False)
        (out/'export-report.json').write_text(json.dumps(r));return r
    def run_mock(self,root=None,fn=None):
        with patch.object(m,'check_runtime'),patch.object(m.anim,'export_animations',side_effect=(lambda task,progress: (fn or self.fake)(task,progress))):
            return m.run_job(self.db,self.cache,self.job,(root or self.clip)['id'],merge_roots=False)
    def test_supported_and_mixed(self):
        self.assertEqual(m.motion_ids(self.db,[self.item(self.clip),self.item(self.clip),self.item(self.body)]),[self.clip['id'],self.body['id']])
        for items in ([],[self.item(self.other)],[self.item(self.clip),self.item(self.other)],[dict(kind='set')]):
            with self.assertRaises(ValueError):m.motion_ids(self.db,items)
    def test_plan_manifest(self):
        self.db.execute('INSERT INTO dependency VALUES(?,?,?,?,?)',(self.clip['id'],0,self.other['name'],self.other['id'],'exact_id'))
        p=m.prepare(self.db,self.cache,self.job,self.clip['id']);self.assertEqual(len(p['outputs']),2);self.assertEqual(p['selected_ids'],[self.clip['id']]);self.assertFalse(p['convert_generic_humanoid']);self.assertFalse(p['root_merge_requested'])
        for row in p['outputs']:self.assertEqual(hashlib.sha256((self.job/row['output']).read_bytes()).hexdigest(),row['sha256'])
    def test_pass_and_retention(self):
        r=self.run_mock();self.assertEqual(r['status'],'PASS',r);self.assertEqual(r['clip_count'],1);self.assertFalse(r['unity_import_verified'])
        task=self.job/'motion-task';self.assertTrue(all((task/p).exists() for p in ('raw','decoded','animation-export-work','manifest.json','animations/dance.anim','animations/dance.anim.meta','export-manifest.json')))
        self.assertEqual(json.loads((self.job/'motion-job-report.json').read_text()),r)
    def test_body_wrapper(self):self.assertEqual(self.run_mock(self.body)['status'],'PASS')
    def test_missing_root(self):
        (self.cache/self.clip['file']).unlink()
        with patch.object(m,'check_runtime'),patch.object(m.anim,'export_animations') as fn:
            r=m.run_job(self.db,self.cache,self.job,self.clip['id']);fn.assert_not_called()
        self.assertEqual(r['status'],'FAIL');self.assertTrue(r['local_failures'])
    def test_missing_dependency(self):
        self.db.execute('INSERT INTO dependency VALUES(?,?,?,?,?)',(self.clip['id'],0,'missing',None,'missing'))
        with patch.object(m,'check_runtime'),patch.object(m.anim,'export_animations') as fn:
            r=m.run_job(self.db,self.cache,self.job,self.clip['id']);fn.assert_not_called()
        self.assertEqual(r['status'],'FAIL');self.assertTrue(r['unresolved_dependencies'])
    def test_missing_clip_or_wrong_source(self):
        self.assertEqual(self.run_mock(fn=lambda t,p:dict(clips=[],sources=[]))['status'],'FAIL')
    def test_invalid_output(self):
        def bad(t,p):
            r=self.fake(t,p);f=t/r['clips'][0]['file'];f.write_bytes(fixture_bundle());r['clips'][0].update(bytes=f.stat().st_size,sha256=hashlib.sha256(f.read_bytes()).hexdigest());return r
        self.assertEqual(self.run_mock(fn=bad)['status'],'FAIL')
    def test_missing_meta_partial(self):
        def no_meta(t,p):
            r=self.fake(t,p);(t/'animations/dance.anim.meta').unlink();return r
        self.assertEqual(self.run_mock(fn=no_meta)['status'],'PARTIAL')
    def test_tampered_hash(self):
        def bad(t,p):
            r=self.fake(t,p);(t/'animations/dance.anim').write_bytes(YAML+b'changed');return r
        self.assertEqual(self.run_mock(fn=bad)['status'],'FAIL')
    def test_converter_exception_retains_inputs(self):
        def fail(t,p):raise RuntimeError('native failure')
        r=self.run_mock(fn=fail);self.assertEqual(r['status'],'FAIL');self.assertTrue((self.job/'motion-task/decoded').is_dir())
    def test_upstream_actual_python_path(self):
        task=self.job/'motion-task'
        obj=NS(type=NS(name='AnimationClip'),path_id=1,read_typetree=lambda:dict(m_Name='dance',m_SampleRate=30,m_MuscleClip={'m_StopTime':1},m_ClipBindingConstant={'genericBindings':[{'typeID':95}]}))
        unitypy=types.ModuleType('UnityPy');unitypy.load=lambda data:NS(objects=[obj])
        rip=Mock();rip.poll.return_value=None
        def url(req,timeout):
            if not isinstance(req,str) and '/Export/UnityProject' in req.full_url:
                out=task/'animation-export-work/export/ExportedProject/Assets';out.mkdir(parents=True);(out/'dance.anim').write_bytes(YAML);(out/'dance.anim.meta').write_text('fileFormatVersion: 2\n')
            return NS(close=lambda:None)
        with patch.object(m,'check_runtime'),patch.dict(sys.modules,{'UnityPy':unitypy}),patch.object(m.anim.subprocess,'Popen',return_value=rip),patch.object(m.anim.urllib.request,'urlopen',side_effect=url):
            r=m.run_job(self.db,self.cache,self.job,self.clip['id'],merge_roots=False)
        self.assertEqual(r['status'],'PASS',r);rip.terminate.assert_called_once();self.assertFalse(r['root_merge_requested']);self.assertTrue((task/'animation-export-work/process.log').is_file())
    def test_batch_separate_and_continue(self):
        app=NS(exporting=False,_loading=False,db=self.db,db_path=self.root/'db.sqlite',index_path=self.root/'index.json',master_dir=None,cache=NS(root=self.cache),output_root=self.root/'exports',footer_var=Mock(),events=queue.Queue())
        class Inline:
            def __init__(self,target,daemon):self.target=target
            def start(self):self.target()
        jobs=[]
        def run(db,cache,job,rid,progress):
            jobs.append(job)
            if len(jobs)==1:raise RuntimeError('first failure')
            return dict(status='PASS',clip_count=1)
        with patch.object(m,'check_runtime'),patch.object(m,'run_job',side_effect=run),patch('scsp_lre.ui.messagebox.askyesno',return_value=True),patch('scsp_lre.ui.connect',return_value=NS(close=lambda:None)),patch('scsp_lre.ui.threading.Thread',Inline):
            App._export_motions(app,[self.item(self.clip),self.item(self.body)])
        self.assertEqual(len(set(jobs)),2);self.assertTrue(all(j.parent==app.output_root for j in jobs));kind,r=app.events.get_nowait();self.assertEqual(kind,'motion_jobs');self.assertEqual([i['status'] for i in r],['FAIL','PASS'])
    def test_missing_runtime(self):
        with patch.object(m.sys,'platform','linux'):
            with self.assertRaises(RuntimeError):m.check_runtime()
@unittest.skipUnless(os.environ.get('DISPLAY') or os.name=='nt','Requires graphical display')
class MotionGUI(unittest.TestCase):
    def test_layout_and_callbacks(self):
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,{'LOCALAPPDATA':tmp}):
            a=App();a.geometry('1450x920');a.update()
            try:
                for category,_ in CATEGORIES:
                    a._set_category('scope:motion');a.update();self.assertEqual(a.right.pack_slaves()[-2:],[a.detail_export_btn,a.motion_controls]);self.assertFalse(a.fbx_current_btn.winfo_ismapped());self.assertFalse(a.scene_controls.winfo_ismapped())
                    a._set_category(category);a.update();self.assertEqual(bool(a.motion_controls.winfo_ismapped()),category=='scope:motion');self.assertEqual(bool(a.scene_controls.winfo_ismapped()),category=='scope:scene');self.assertEqual(bool(a.fbx_current_btn.winfo_ismapped()),category not in ('scope:scene','scope:motion','scope:audio','song-families','图片/贴图'));self.assertEqual(bool(a.include_set_head_check.winfo_ismapped()),category=='sets')
                a._set_category('scope:motion');a.update();buttons=a.motion_controls.pack_slaves();self.assertEqual([b.cget('text') for b in buttons],['导出当前动作 anim','导出已选动作 anim']);self.assertTrue(all(b.winfo_ismapped() for b in buttons))
                a.current_item={'kind':'resource','record':{'id':'a.anim'}};second={'kind':'resource','record':{'id':'b_body.asset'}};a.selected={'a':a.current_item,'b':second}
                with patch.object(a,'_export_motions') as export:
                    buttons[0].invoke();export.assert_called_once_with([a.current_item]);export.reset_mock();buttons[1].invoke();export.assert_called_once_with([a.current_item,second])
            finally:a._on_close()
