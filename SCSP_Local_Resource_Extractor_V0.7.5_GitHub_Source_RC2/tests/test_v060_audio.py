"""V0.6.0 offline audio tests. Real upstream Python, simulated decoder subprocess."""
import hashlib,json,os,queue,sqlite3,sys,tempfile,unittest,wave
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch,Mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'source'))
from scsp_lre import audio_job as a
from scsp_lre.ui import App
from scsp_lre.ui_layout import CATEGORIES
from test_cache_engine import entry

class AudioTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.root=Path(tmp.name)
        self.cache=self.root/'D';self.cache.mkdir();self.job=self.root/'out'
        self.db=sqlite3.connect(':memory:');self.addCleanup(self.db.close)
        self.db.executescript('CREATE TABLE resource(id,payload);CREATE TABLE dependency(source,position,reference,target,status);CREATE TABLE metadata(key,value);CREATE TABLE semantic_audio_pair(resource_id,payload);')
        self.acb=self.add('folder/bank.acb','acb',1);self.awb=self.add('folder/bank.awb','awb',2);self.single=self.add('single.acb','acb',3);self.other=self.add('other.json','json',4)
        for e,c in ((self.acb,self.awb),(self.awb,self.acb)):
            self.db.execute('INSERT INTO semantic_audio_pair VALUES(?,?)',(e['id'],json.dumps(dict(status='exact_name',resource_ids=[c['id']]))))
    def add(self,name,typ,i):
        raw=(b'@UTF' if typ=='acb' else b'AFS2' if typ=='awb' else b'raw')+b'fixture'
        e=entry(raw,64,typ,i,True);e.update(id='root/'+name,name=name)
        self.db.execute('INSERT INTO resource VALUES(?,?)',(e['id'],json.dumps(e)));(self.cache/e['file']).write_bytes(raw);return e
    def item(self,e):return dict(kind='resource',record={'id':e['id']})
    def decoder(self,args,**kwargs):
        path=Path(args[-1]);self.assertTrue(path.is_file())
        if path.stem=='bank':self.assertTrue(path.with_suffix('.acb').is_file());self.assertTrue(path.with_suffix('.awb').is_file())
        count=2 if path.suffix=='.acb' else 1
        number=int(args[args.index('-s')+1]) if '-s' in args else 1
        if '-o' in args:
            with wave.open(args[args.index('-o')+1],'wb') as w:
                w.setparams((2,2,48000,0,'NONE',''));w.writeframes(b'\x01\x00\x02\x00'*16)
            return NS(returncode=0,stderr=b'',stdout=b'')
        return NS(returncode=0,stderr=b'',stdout=json.dumps(dict(streamInfo=dict(total=count,name=f'{path.stem}_{number}'),sampleRate=48000,channels=2,numberOfSamples=16)).encode())
    def run_mock(self,e=None,fn=None):
        with patch.object(a,'check_runtime'),patch.object(a.audio.subprocess,'run',side_effect=self.decoder):
            if fn is None:return a.run_job(self.db,self.cache,self.job,(e or self.acb)['id'])
            original=a.audio.export_audio
            def modified(t,progress):return fn(t,original(t,progress=progress))
            with patch.object(a.audio,'export_audio',side_effect=modified):return a.run_job(self.db,self.cache,self.job,(e or self.acb)['id'])
    def test_pair_dedup_both_directions(self):
        self.assertEqual(a.roots_for(self.db,self.awb['id']),[self.acb['id'],self.awb['id']]);self.assertEqual(a.audio_ids(self.db,[self.item(self.awb),self.item(self.acb),self.item(self.single)]),[self.acb['id'],self.single['id']])
    def test_single_and_mixed_selection(self):
        self.assertEqual(a.roots_for(self.db,self.single['id']),[self.single['id']])
        for items in ([],[self.item(self.other)],[self.item(self.acb),self.item(self.other)],[dict(kind='song')]):
            with self.assertRaises(ValueError):a.audio_ids(self.db,items)
    def test_ambiguous_pair(self):
        self.db.execute('UPDATE semantic_audio_pair SET payload=? WHERE resource_id=?',(json.dumps(dict(status='ambiguous')),self.acb['id']))
        with self.assertRaisesRegex(ValueError,'歧义'):a.plan(self.db,self.acb['id'])
    def test_asymmetric_pair(self):
        self.db.execute('DELETE FROM semantic_audio_pair WHERE resource_id=?',(self.awb['id'],))
        with self.assertRaisesRegex(ValueError,'双向'):a.plan(self.db,self.acb['id'])
    def test_wrong_path_pair(self):
        e=dict(self.awb,name='different/bank.awb');self.db.execute('UPDATE resource SET payload=? WHERE id=?',(json.dumps(e),e['id']))
        with self.assertRaisesRegex(ValueError,'名称'):a.plan(self.db,self.acb['id'])
    def test_manifest_and_hashes(self):
        p=a.prepare(self.db,self.cache,self.job,self.awb['id']);self.assertEqual(p['roots'],[self.acb['id'],self.awb['id']]);self.assertEqual(p['unique_files'],2)
        for o in p['outputs']:self.assertEqual(hashlib.sha256((self.job/o['output']).read_bytes()).hexdigest(),o['sha256'])
    def test_upstream_all_tracks_and_retention(self):
        r=self.run_mock();self.assertEqual(r['status'],'PASS',r);self.assertEqual(r['wav_count'],3);self.assertFalse(r['listening_verified'])
        t=self.job/'audio-task';self.assertTrue(all((t/x).exists() for x in ('raw','decoded','audio-export-work/source/folder/bank.acb','audio-export-work/source/folder/bank.awb','audio/export-report.json','manifest.json','export-manifest.json')))
        self.assertEqual(json.loads((self.job/'audio-job-report.json').read_text()),r)
        self.assertEqual([x['resource'] for x in r['converter_report']['files']],['folder/bank.awb','folder/bank.acb','folder/bank.acb'])
    def test_single_bank(self):
        r=self.run_mock(self.single);self.assertEqual(r['status'],'PASS',r);self.assertEqual(r['wav_count'],2)
    def test_missing_sidecar(self):
        (self.cache/self.awb['file']).unlink()
        with patch.object(a,'check_runtime'),patch.object(a.audio,'export_audio') as fn:r=a.run_job(self.db,self.cache,self.job,self.acb['id']);fn.assert_not_called()
        self.assertEqual(r['status'],'FAIL');self.assertTrue(r['local_failures']);self.assertTrue((self.job/'audio-task/raw').is_dir())
    def test_missing_index_dependency(self):
        self.db.execute('INSERT INTO dependency VALUES(?,?,?,?,?)',(self.acb['id'],0,'missing',None,'missing'))
        with patch.object(a,'check_runtime'),patch.object(a.audio,'export_audio') as fn:r=a.run_job(self.db,self.cache,self.job,self.acb['id']);fn.assert_not_called()
        self.assertEqual(r['status'],'FAIL');self.assertTrue(r['unresolved_dependencies'])
    def test_hash_rejection(self):
        def bad(t,r):
            f=t/r['files'][0]['file'];f.write_bytes(f.read_bytes()+b'X');return r
        r=self.run_mock(fn=bad);self.assertEqual(r['status'],'FAIL');self.assertIn('SHA-256',r['error']);self.assertEqual(r['unverified_wav_count'],3)
    def test_channel_rejection(self):
        def bad(t,r):
            r['files'][0]['channels']=1;r['tracks'][0]['channels']=1;return r
        r=self.run_mock(fn=bad);self.assertEqual(r['status'],'FAIL');self.assertIn('声道',r['error'])
    def test_unreported_wav_rejection(self):
        def bad(t,r):
            (t/'audio/extra.wav').write_bytes(b'bad');return r
        r=self.run_mock(fn=bad);self.assertEqual(r['status'],'FAIL');self.assertIn('清单',r['error'])
    def test_truncated_pcm(self):
        def bad(t,r):
            f=t/r['files'][0]['file'];data=f.read_bytes()[:-4];f.write_bytes(data);r['files'][0].update(bytes=len(data),sha256=hashlib.sha256(data).hexdigest());return r
        r=self.run_mock(fn=bad);self.assertEqual(r['status'],'FAIL');self.assertIn('PCM 数据长度',r['error'])
    def test_no_overwrite(self):
        r=self.run_mock();self.assertEqual(r['status'],'PASS')
        with self.assertRaises(FileExistsError):self.run_mock()
    def test_runtime_preflight(self):
        with patch.object(a.sys,'platform','linux'):
            with self.assertRaises(RuntimeError):a.check_runtime()
        with patch.object(a.sys,'platform','win32'):a.check_runtime()
    def test_batch_isolation(self):
        app=NS(exporting=False,_loading=False,db=self.db,db_path=self.root/'db.sqlite',index_path=self.root/'index.json',master_dir=None,cache=NS(root=self.cache),output_root=self.root/'exports',footer_var=Mock(),events=queue.Queue())
        class Inline:
            def __init__(self,target,daemon):self.target=target
            def start(self):self.target()
        jobs=[]
        def run(db,cache,job,rid,progress):
            jobs.append((job,rid))
            if len(jobs)==1:raise RuntimeError('first failure')
            return dict(status='PASS',wav_count=2)
        with patch.object(a,'check_runtime'),patch.object(a,'run_job',side_effect=run),patch('scsp_lre.ui.messagebox.askyesno',return_value=True),patch('scsp_lre.ui.connect',return_value=NS(close=lambda:None)),patch('scsp_lre.ui.threading.Thread',Inline):
            App._export_audio(app,[self.item(self.awb),self.item(self.acb),self.item(self.single)])
        self.assertEqual(len(jobs),2);self.assertNotEqual(jobs[0][0],jobs[1][0]);kind,r=app.events.get_nowait();self.assertEqual(kind,'audio_jobs');self.assertEqual([i['status'] for i in r],['FAIL','PASS'])

@unittest.skipUnless(os.environ.get('DISPLAY') or os.name=='nt','Requires graphical display')
class AudioGUI(unittest.TestCase):
    def test_layout_and_callbacks(self):
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,{'LOCALAPPDATA':tmp}):
            app=App();app.geometry('1450x920');app.update()
            try:
                for category,_ in CATEGORIES:
                    app._set_category('scope:audio');app.update();self.assertEqual(app.right.pack_slaves()[-2:],[app.detail_export_btn,app.audio_controls]);self.assertFalse(app.fbx_current_btn.winfo_ismapped());self.assertFalse(app.motion_controls.winfo_ismapped());self.assertFalse(app.scene_controls.winfo_ismapped())
                    app._set_category(category);app.update();self.assertEqual(bool(app.audio_controls.winfo_ismapped()),category=='scope:audio')
                app._set_category('scope:audio');app.update();buttons=app.audio_controls.pack_slaves();self.assertEqual([b.cget('text') for b in buttons],['导出当前音频 WAV','导出已选音频 WAV']);self.assertTrue(all(b.winfo_ismapped() for b in buttons))
                app.current_item=dict(kind='resource',record=dict(id='a'));second=dict(kind='resource',record=dict(id='b'));app.selected={'a':app.current_item,'b':second}
                with patch.object(app,'_export_audio') as fn:
                    buttons[0].invoke();fn.assert_called_once_with([app.current_item]);fn.reset_mock();buttons[1].invoke();fn.assert_called_once_with([app.current_item,second])
            finally:app._on_close()
