"""Song-only publication contract: synthetic file fixtures, no native conversion."""
import hashlib,json,tempfile,unittest
from pathlib import Path
from scsp_lre.song_mmd_layout import publish

class MmdLayout(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.job=Path(tmp.name)/'song-job-test';self.task=self.job/'song-task';self.code='002_test';self.roles={};self.entries=[];self.outputs=[]
        self.report=dict(code=self.code,status='PASS',children=[],companions=[],warnings=[],clip_count=0,merged_clip_count=0,mouth_count=0)
    def put(self,p,b):
        p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(b);return hashlib.sha256(b).hexdigest()
    def write(self,p,obj):self.put(p,json.dumps(obj).encode())
    def read(self,p):return json.loads(p.read_text())
    def add(self,name,role,data):
        rid='root/'+name;self.roles[rid]=role;self.entries.append(dict(id=rid,name=name,file=name));rel='decoded/'+name;sha=self.put(self.task/rel,data);self.outputs.append(dict(id=rid,file=name,output=rel,sha256=sha));return rid,sha
    def fixture(self):
        for slot in [2,4]:
            base=f'{self.code}_{slot:02d}';rid,sha=self.add(base+'.anim','body',b'UnityFSbody');self.add(base+'_root.asset','root',b'UnityFSroot'+bytes([slot]));sub=self.task/'conversions'/f'{slot:03d}-body';old=sub/'motion-task';self.put(old/'decoded/body.unity3d',b'UnityFSbody');clips=[]
            for suffix in ['','_with_root']:
                name=base+suffix+'.anim';data=b'actual-body'+bytes([slot])+suffix.encode();h=self.put(old/'animations'/name,data);clips.append(dict(file='animations/'+name,bytes=len(data),sha256=h))
            self.put(old/'animations'/(base+'.anim.meta'),b'original guid');self.write(sub/'motion-job-report.json',dict(converter_report=dict(sources=[dict(name=base,bundle='decoded/body.unity3d',resource=base+'.anim',humanoid_bindings=100,sample_rate=60,stop_time=10)],clips=clips[:1]),root_merge=dict(merged_clips=clips[1:]),mouth_export=dict(files=[])))
            self.report['children'].append(dict(resource_id=rid,status='PASS',report=(sub/'motion-job-report.json').relative_to(self.job).as_posix()));self.report['clip_count']+=2;self.report['merged_clip_count']+=1
            self.companion(base+'_exp.json','expression',b'{}')
        self.companion(self.code+'_unit.json','unit',b'{"unitIdolData":[{"chara_id":1},{"chara_id":2},{"chara_id":3},{"chara_id":4}]}');self.companion('test.playable.unity3d','timeline',b'UnityFS');rid,_=self.add('test_all.asset','mouth_samples',b'UnityFSmouth');sub=self.task/'conversions/005-mouth_samples';data=b'{"datas":[]}';sha=self.put(sub/'motion-task/mouth/test_all_mouth.json',data);self.write(sub/'motion-job-report.json',dict(mouth_export=dict(files=[dict(file='mouth/test_all_mouth.json',sha256=sha,bytes=len(data))])));self.report['children'].append(dict(resource_id=rid,status='PASS',report=(sub/'motion-job-report.json').relative_to(self.job).as_posix()));self.report['mouth_count']=1
        self.write(self.task/'manifest.json',dict(song_selection=dict(code=self.code,slots=[2,4],roles=self.roles),entries=self.entries,outputs=self.outputs,selected_ids=list(self.roles),dependency_complete=True,unresolved_dependencies=[],local_failures=[]))
    def companion(self,name,role,data):
        rid,sha=self.add(name,role,data);p=self.task/'companions'/role/name;self.put(p,data);self.report['companions'].append(dict(resource_id=rid,role=role,file=p.relative_to(self.job).as_posix(),kind='original_decoded_resource',sha256=sha))
    def test_outer_root_reports_and_metadata(self):
        self.fixture();publish(self.job,self.report);j=self.read(self.job/'job.json');self.assertEqual(j['status'],'completed');self.assertEqual(j['mouth_files'],['mouth/test_all_mouth.json']);self.assertEqual(self.read(self.job/'manifest.json')['song_selection']['slots'],[2,4]);a=self.read(self.job/'animations/export-report.json');self.assertEqual(len(a['sources']),2);self.assertEqual(len(a['clips']),4);self.assertEqual(a['sources'][0]['humanoid_bindings'],100);self.assertEqual(sum(c.get('kind')=='body_with_root' for c in a['clips']),2);self.assertTrue(all((self.job/c['file']).is_file() for c in a['clips']));self.assertEqual(len(list((self.job/'animations').glob('*.anim'))),4)
    def test_root_and_unit_unchanged(self):
        self.fixture();publish(self.job,self.report);self.assertEqual((self.job/'root-data/002_test_02_root.unity3d').read_bytes(),b'UnityFSroot\x02');self.assertTrue((self.task/'decoded/002_test_02_root.asset').is_file());self.assertEqual((self.job/'data/002_test_unit.json').read_bytes(),(self.task/'decoded/002_test_unit.json').read_bytes());self.assertTrue((self.job/'timeline/test.unity3d').is_file());self.assertEqual((self.job/'animations/002_test_02.anim.meta').read_bytes(),b'original guid');self.assertEqual(self.report['mmd_task_dir'],'.')
    def test_collision_no_move(self):
        self.fixture();target=self.job/'animations/002_TEST_02.anim';self.put(target,b'existing');self.assertRaises(ValueError,publish,self.job,self.report);self.assertEqual(target.read_bytes(),b'existing');self.assertTrue((self.task/'conversions/002-body/motion-task/animations/002_test_02.anim').is_file());self.assertFalse((self.job/'job.json').exists())
    def test_partial_not_completed(self):
        self.fixture();self.report['status']='PARTIAL';publish(self.job,self.report);self.assertEqual(self.read(self.job/'job.json')['status'],'incomplete')
    def test_tamper_no_publication(self):
        self.fixture();self.put(self.task/'conversions/004-body/motion-task/animations/002_test_04.anim',b'bad');self.assertRaises(ValueError,publish,self.job,self.report);self.assertFalse((self.job/'job.json').exists());self.assertTrue((self.task/'conversions/002-body/motion-task/animations/002_test_02.anim').is_file())
    def test_path_escape_rejected(self):
        self.fixture();p=self.task/'conversions/002-body/motion-job-report.json';r=self.read(p);r['converter_report']['clips'][0]['file']='../escape.anim';self.write(p,r);self.assertRaises(ValueError,publish,self.job,self.report);self.assertFalse((self.job/'job.json').exists())
