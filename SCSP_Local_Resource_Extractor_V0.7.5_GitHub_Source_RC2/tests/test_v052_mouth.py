"""V0.5.2 mouth adapter: real upstream Python, synthetic UnityPy fixtures."""
import hashlib,json,math,os,queue,sqlite3,sys,tempfile,types,unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch,Mock
from scsp_lre import mouth_job as m,motion_job as motion
from scsp_lre.cache_engine import PREFIX
from scsp_lre.ui import App
from generic_motion import path_hash
from scsp_mouth_export import export_mouth
from test_cache_engine import entry,fixture_bundle

def clip(path='LipA',kind='Position',value=.6,weighted=0,y=0):
    text='%YAML 1.1\n%TAG !u! tag:unity3d.com,2011:\n--- !u!74 &7400000\nAnimationClip:\n  m_Name: lip\n  m_'+kind+'Curves:\n  - curve:\n      m_Curve:\n'
    for t,v in ((0,0),(1,value)):
        text+=f'        time: {t}\n        value: {{x: {v}, y: {y}, z: 0}}\n        inSlope: {{x: 0, y: 0, z: 0}}\n        outSlope: {{x: 0, y: 0, z: 0}}\n        weightedMode: {weighted}\n'
    return (text+'    path: '+path+'\n  m_FloatCurves: []\n').encode()

def samples():return dict(frameRate=30,offsetFrame=3,datas=[dict(a=.25,i=.5,u=0,e=0,o=0),dict(a=0,i=0,u=0,e=1,o=0)])

class MouthTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.path=Path(t.name);self.cache=self.path/'D';self.cache.mkdir();self.job=self.path/'job'
        self.db=sqlite3.connect(':memory:');self.addCleanup(self.db.close)
        self.db.executescript('CREATE TABLE resource(id,name,type,payload);CREATE TABLE dependency(source,position,reference,target,status);CREATE TABLE metadata(key,value);CREATE TABLE song_family(code);INSERT INTO song_family VALUES(\'001_ambeve\');')
        self.raw=PREFIX+fixture_bundle();self.asset=self.add('ambeve_all.asset','asset',1);self.lip=self.add('story_lipsync.anim','anim',2);self.other=self.add('face_close.asset','asset',3)
    def add(self,name,typ,i):
        e=entry(self.raw,typ=typ,i=i);e.update(id='root/'+name,name=name);self.db.execute('INSERT INTO resource VALUES(?,?,?,?)',(e['id'],name,typ,json.dumps(e)));(self.cache/e['file']).write_bytes(self.raw);return e
    def item(self,e):return dict(kind='resource',record=e)
    def test_candidates(self):
        self.assertTrue(m.native_candidate(self.db,self.asset));self.assertFalse(m.native_candidate(self.db,self.other));self.assertFalse(m.native_candidate(self.db,self.lip));self.assertEqual(m.native_ids(self.db,[self.item(self.asset)]*2),[self.asset['id']])
        with self.assertRaises(ValueError):m.native_ids(self.db,[self.item(self.asset),self.item(self.other)])
    def native(self,data,extra=None):
        obj=NS(type=NS(name='MonoBehaviour'),path_id=1,read_typetree=lambda:data);objects=[obj]+(extra or []);unity=types.ModuleType('UnityPy');unity.load=lambda _:NS(objects=objects)
        with patch.dict(sys.modules,{'UnityPy':unity}),patch.object(motion.anim,'export_animations') as a:
            r=motion.run_job(self.db,self.cache,self.job,self.asset['id']);a.assert_not_called();return r
    def test_native_original_bytes(self):
        d=samples();r=self.native(d);self.assertEqual(r['status'],'PASS',r);self.assertEqual(r['mouth_count'],1);self.assertEqual(r['clip_count'],0)
        f=self.job/'motion-task/mouth/ambeve_all_mouth.json';self.assertEqual(f.read_bytes(),json.dumps(d,ensure_ascii=False,allow_nan=False).encode());self.assertEqual(m.digest(f),r['mouth_export']['files'][0]['sha256']);self.assertTrue((self.job/'motion-task/raw').exists());self.assertTrue((self.job/'motion-task/mouth-export-work/manifest.json').exists())
    def test_native_invalid_no_samples(self):
        r=self.native({'m_Name':'not_mouth'});self.assertEqual(r['status'],'FAIL');self.assertTrue((self.job/'motion-task/raw').exists());self.assertFalse((self.job/'motion-task/mouth').exists())
    def test_native_nonfinite(self):
        d=samples();d['datas'][0]['a']=float('nan');r=self.native(d);self.assertEqual(r['status'],'FAIL');self.assertFalse((self.job/'motion-task/mouth').exists())
    def test_native_bad_offset(self):
        d=samples();d['offsetFrame']='bad';r=self.native(d);self.assertEqual(r['status'],'FAIL');self.assertFalse((self.job/'motion-task/mouth').exists())
    def test_native_multiple_objects(self):
        d=samples();r=self.native(d,[NS(type=NS(name='MonoBehaviour'),path_id=2,read_typetree=lambda:d)]);self.assertEqual(r['status'],'PASS',r);self.assertEqual(r['mouth_count'],2)
    def test_native_missing_dependency(self):
        self.db.execute('INSERT INTO dependency VALUES(?,?,?,?,?)',(self.asset['id'],0,'missing',None,'missing'));r=self.native(samples());self.assertEqual(r['status'],'FAIL');self.assertTrue(r['unresolved_dependencies'])
    def test_native_real_dependency_retained(self):
        self.db.execute('INSERT INTO dependency VALUES(?,?,?,?,?)',(self.asset['id'],0,self.other['name'],self.other['id'],'exact_id'));r=self.native(samples());self.assertEqual(r['status'],'PASS',r);self.assertEqual(len(list((self.job/'motion-task/decoded').iterdir())),2)
    def run_clip(self,content):
        def fake(task,progress):
            p=json.loads((task/'manifest.json').read_text());out=task/'animations';out.mkdir();f=out/'lip.anim';f.write_bytes(content);f.with_suffix('.anim.meta').write_text('meta');r=dict(sources=[dict(name='lip',resource=self.lip['name'],bundle=p['outputs'][0]['output'])],clips=[dict(file='animations/lip.anim',bytes=len(content),sha256=m.digest(f))]);(out/'export-report.json').write_text(json.dumps(r));return r
        with patch.object(motion,'check_runtime'),patch.object(motion.anim,'export_animations',side_effect=fake):return motion.run_job(self.db,self.cache,self.job,self.lip['id'],merge_roots=False)
    def test_exact_lip_upstream_equivalence(self):
        content=clip(f'path_0x{path_hash("LipA"):08X}_x');r=self.run_clip(content);self.assertEqual(r['status'],'PASS',r);self.assertEqual(r['mouth_count'],1)
        task=self.job/'motion-task';f=task/'mouth/lip_mouth.json';d=json.loads(f.read_text());self.assertEqual(len(d['datas']),61);self.assertAlmostEqual(d['datas'][30]['a'],.3);self.assertEqual(d['datas'][30]['i'],0);self.assertEqual((task/'animations/lip.anim').read_bytes(),content)
        ref=self.path/'upstream';(ref/'animations').mkdir(parents=True);(ref/'animations/lip.anim').write_bytes(content);(ref/'manifest.json').write_text(json.dumps(dict(entries=[],outputs=[])))
        with patch.dict(sys.modules,{'UnityPy':types.ModuleType('UnityPy')}):export_mouth(ref)
        self.assertEqual((ref/'mouth/lip_mouth.json').read_bytes(),f.read_bytes())
    def test_nonlip_unchanged(self):
        r=self.run_clip(clip('UnknownBone',weighted=1));self.assertEqual(r['status'],'PASS',r);self.assertEqual(r['mouth_count'],0);self.assertEqual(r['mouth_export']['status'],'no_mouth')
    def test_lip_nonhorizontal(self):
        r=self.run_clip(clip(y=1));self.assertEqual(r['status'],'PASS',r);self.assertEqual(r['mouth_count'],0)
    def test_weighted_lip_protection(self):
        r=self.run_clip(clip(weighted=1));self.assertEqual(r['status'],'PARTIAL',r);self.assertEqual(r['mouth_count'],0);self.assertEqual(r['clip_count'],1)
    def test_output_hash_mismatch(self):
        task=self.job;out=task/'animations';out.mkdir(parents=True);(out/'lip.anim').write_bytes(clip());r=m.clip_mouth(task,dict(clips=[dict(file='animations/lip.anim',sha256='0'*64)]));self.assertEqual(r['status'],'partial');self.assertFalse((task/'mouth').exists())
    def test_validate_frames(self):
        for key,value in [('frameRate',True),('frameRate',float('inf')),('offsetFrame',None),('datas',[])]:
            d=samples();d[key]=value
            with self.assertRaises(ValueError):m.validate_data(d)

@unittest.skipUnless(os.environ.get('DISPLAY') or os.name=='nt','Requires graphical display')
class MouthGUI(unittest.TestCase):
    def test_context_controls(self):
        with tempfile.TemporaryDirectory() as temp,patch.dict(os.environ,{'LOCALAPPDATA':temp}):
            a=App();a.update();db=sqlite3.connect(':memory:');db.executescript("CREATE TABLE song_family(code);INSERT INTO song_family VALUES('001_ambeve');")
            try:
                a.category='all';a.db=db;a.current_item=dict(kind='resource',record=dict(name='ambeve_all.asset',type='asset',resource_type=1,id='x'));a._refresh_scene_controls();a.update();self.assertTrue(a.mouth_controls.winfo_ismapped());self.assertFalse(a.fbx_current_btn.winfo_ismapped());self.assertEqual(a.right.pack_slaves()[-2:],[a.detail_export_btn,a.mouth_controls]);buttons=a.mouth_controls.pack_slaves();self.assertEqual([b.cget('text') for b in buttons],['导出当前口型 JSON','导出已选口型 JSON'])
                with patch.object(a,'_export_motions') as export:
                    buttons[0].invoke();export.assert_called_once_with([a.current_item],mouth_assets=True)
                a.category='scope:motion';a._refresh_scene_controls();a.update();self.assertTrue(a.motion_controls.winfo_ismapped());self.assertFalse(a.mouth_controls.winfo_ismapped());a.category='all';a.current_item=None;a._refresh_scene_controls();a.update();self.assertTrue(a.fbx_current_btn.winfo_ismapped())
            finally:a.db=None;db.close();a._on_close()
