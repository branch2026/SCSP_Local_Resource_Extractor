"""V0.5.1 root adapter tests. Native exporter and UnityPy decoding mocked."""
import hashlib,json,sqlite3,tempfile,types,sys,unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace as NS
from scsp_lre import motion_job as motion,root_motion as root
from scsp_lre.cache_engine import PREFIX
from test_cache_engine import entry,fixture_bundle

BODY=b'%YAML 1.1\n%TAG !u! tag:unity3d.com,2011:\n--- !u!74 &7400000\nAnimationClip:\n  m_Name: dance\n  m_FloatCurves:\n  - curve: {}\n    attribute: RootT.y\n    classID: 95\n  m_PPtrCurves: []\n  m_AnimationClipSettings:\n    m_StopTime: 1\n'
def key(t,v):return dict(time=t,value=v,inSlope=0,outSlope=0)
def curve():return {'m_Curve':[key(0,2),key(1,3)]}
def data():return dict(root=0,rootScaling=False,pos_x=curve(),pos_z=curve())

class RootTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup);self.path=Path(temp.name);self.cache=self.path/'D';self.cache.mkdir();self.job=self.path/'out'
        self.db=sqlite3.connect(':memory:');self.addCleanup(self.db.close)
        self.db.executescript('CREATE TABLE resource(id,name,type,payload);CREATE TABLE dependency(source,position,reference,target,status);CREATE TABLE metadata(key,value);')
        self.raw=PREFIX+fixture_bundle();self.body=self.add('dance_body.asset','asset',1);self.r=self.add('dance_root.asset','asset',2)
    def add(self,name,typ,i):
        e=entry(self.raw,typ=typ,i=i);e.update(id='root/'+name,name=name)
        self.db.execute('INSERT INTO resource VALUES(?,?,?,?)',(e['id'],name,typ,json.dumps(e)));(self.cache/e['file']).write_bytes(self.raw);return e
    def fake_export(self,task,progress):
        p=json.loads((task/'manifest.json').read_text());e=p['entries'][0];out=task/'animations';out.mkdir();f=out/'dance.anim';f.write_bytes(self.body_bytes);f.with_suffix('.anim.meta').write_text('fileFormatVersion: 2\n');(task/'animation-export-work').mkdir()
        r=dict(sources=[dict(name='dance',resource=e['name'],bundle=p['outputs'][0]['output'])],clips=[dict(file='animations/dance.anim',bytes=f.stat().st_size,sha256=root.digest(f))],unity_import_verified=False,model_playback_verified=False)
        (out/'export-report.json').write_text(json.dumps(r));return r
    def run_job(self,d=None,internal='dance_root',body=BODY):
        self.body_bytes=body
        obj=NS(type=NS(name='MonoBehaviour'),read_typetree=lambda:dict(m_Name=internal,rootCurveData=data() if d is None else d))
        unity=types.ModuleType('UnityPy');unity.load=lambda _:NS(objects=[obj])
        with patch.object(motion,'check_runtime'),patch.object(motion.anim,'export_animations',side_effect=self.fake_export),patch.dict(sys.modules,{'UnityPy':unity}):
            return motion.run_job(self.db,self.cache,self.job,self.body['id'])
    def assert_original(self,r):
        self.assertEqual((self.job/'motion-task/animations/dance.anim').read_bytes(),self.body_bytes);self.assertEqual(r['original_clip_count'],1)
    def test_success(self):
        r=self.run_job();self.assertEqual(r['status'],'PASS',r);self.assertEqual(r['merged_clip_count'],1);self.assertEqual(r['clip_count'],2);self.assert_original(r)
        task=self.job/'motion-task';out=task/'animations/dance_with_root.anim';self.assertTrue(out.is_file());self.assertFalse(out.with_suffix('.anim.meta').exists())
        text=out.read_text();self.assertIn('m_Name: dance_with_root',text);self.assertIn('attribute: RootT.x',text);self.assertIn('attribute: MotionT.z',text)
        self.assertEqual(root.digest(out),r['root_merge']['merged_clips'][0]['sha256']);self.assertEqual(r['root_merge'],json.loads((task/'root-merge-report.json').read_text()))
        self.assertTrue((task/'root-motion-input/raw').is_dir());self.assertTrue((task/'root-motion-input/decoded').is_dir());self.assertEqual(len(json.loads((task/'animations/export-report.json').read_text())['clips']),1)
    def test_no_root(self):
        self.db.execute('DELETE FROM resource WHERE id=?',(self.r['id'],));r=self.run_job();self.assertEqual(r['status'],'PASS',r);self.assertEqual(r['root_merge']['status'],'no_root');self.assert_original(r)
    def test_ambiguous_body(self):
        self.add('dance.anim','anim',3);r=self.run_job();self.assertEqual(r['status'],'PARTIAL');self.assertEqual(r['root_merge']['status'],'ambiguous');self.assert_original(r)
    def test_multiple_roots(self):
        self.add('dance_1_root.asset','asset',3);r=self.run_job();self.assertEqual(r['root_merge']['status'],'ambiguous');self.assertEqual(r['merged_clip_count'],0);self.assert_original(r)
    def test_slot(self):
        self.db.execute('DELETE FROM resource WHERE id=?',(self.r['id'],));self.add('dance_2_root.asset','asset',3);r=self.run_job(internal='dance_2_root');self.assertEqual(r['status'],'PASS',r);self.assertTrue((self.job/'motion-task/animations/dance_slot2_with_root.anim').is_file())
    def test_root_missing(self):
        (self.cache/self.r['file']).unlink();r=self.run_job();self.assertEqual(r['status'],'PARTIAL',r);self.assertEqual(r['merged_clip_count'],0);self.assert_original(r)
    def test_dependency_missing(self):
        self.db.execute('INSERT INTO dependency VALUES(?,?,?,?,?)',(self.r['id'],0,'missing',None,'missing'));r=self.run_job();self.assertEqual(r['status'],'PARTIAL',r);self.assert_original(r)
    def test_wrong_internal_identity(self):
        r=self.run_job(internal='wrong_root');self.assertEqual(r['status'],'PARTIAL',r);self.assertIn('内部名称',r['root_merge']['reason']);self.assert_original(r)
    def test_existing_root(self):
        r=self.run_job(body=BODY.replace(b'RootT.y',b'RootT.x'));self.assertEqual(r['status'],'PARTIAL',r);self.assertIn('重复叠加',r['root_merge']['reason']);self.assert_original(r)
    def test_height(self):
        d=data();d['pos_y']=curve();r=self.run_job(d);self.assertEqual(r['status'],'PARTIAL',r);self.assertIn('高度或旋转',r['root_merge']['reason']);self.assert_original(r)
    def test_duration(self):
        d=data();d['pos_x']['m_Curve'][-1]['time']=2;r=self.run_job(d);self.assertEqual(r['status'],'PARTIAL',r);self.assertIn('时长不一致',r['root_merge']['reason']);self.assert_original(r)
    def test_generic(self):
        r=self.run_job(body=BODY.replace(b'classID: 95',b'classID: 4'));self.assertEqual(r['status'],'PARTIAL',r);self.assertIn('Humanoid',r['root_merge']['reason']);self.assert_original(r)
    def test_root_anim_not_body(self):
        e=self.add('dance_root.anim','anim',3);self.assertEqual(root.association(self.db,e['id'])['status'],'not_applicable')
    def test_reference(self):
        self.assertEqual(root.REFERENCE['humanScale'],0.900912880897522);self.assertEqual(len(root.REFERENCE['model_json_sha256']),64)
