"""Selected formal track export: real adapter; simulated vgmstream and player."""
import unittest, json, tempfile, os, time
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace as NS
import test_v060_audio as fixtures
from scsp_lre import audio_job as a, listen_job as l, listen_ui as ui
from scsp_lre.ui import App

class TrackTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.AudioTests('test_single_bank');self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.calls=[]
        def decoder(args,**kw):
            if '-o' in args:self.calls.append((Path(args[-1]).suffix,int(args[args.index('-s')+1])))
            return self.f.decoder(args,**kw)
        for p in (patch.object(a,'check_runtime'),patch.object(a.audio.subprocess,'run',side_effect=decoder)):
            p.start();self.addCleanup(p.stop)
        self.s=l.ListenSession(self.f.db,self.f.cache,self.f.root/'preview',self.f.acb['id'])
        self.calls.clear()
    def run_selected(self,n,*,job=None,track=None,plan=None):
        return a.run_job(self.f.db,self.f.cache,job or self.f.job,self.f.acb['id'],selected_track=track or self.s.tracks[n],audition_plan=self.s.p if plan is None else plan)
    def test_nonfirst_paired_track(self):
        r=self.run_selected(3);self.assertEqual(r['status'],'PASS',r);self.assertEqual(self.calls,[('.acb',2)])
        t=r['converter_report']['files'][0];self.assertEqual((t['track'],t['source_track'],t['resource']),(3,2,'folder/bank.acb'))
        self.assertEqual(t['file'],'audio/bank_acb_track02.wav');self.assertEqual(r['wav_count'],1)
        self.assertEqual(r['export_mode'],'selected_track');self.assertEqual(r['requested_track'],self.s.tracks[3])
        task=self.f.job/'audio-task';self.assertTrue(all((task/x).exists() for x in ('raw','decoded','audio-export-work/source/folder/bank.acb','audio-export-work/source/folder/bank.awb','manifest.json','export-manifest.json','audio/export-report.json')))
        self.assertEqual(list((task/'audio').glob('*.wav')),[task/t['file']])
        self.assertEqual(json.loads((self.f.job/'audio-job-report.json').read_text('utf-8')),r)
    def test_awb_track(self):
        r=self.run_selected(1);self.assertEqual(r['status'],'PASS',r);self.assertEqual(self.calls,[('.awb',1)])
    def test_full_bank_unchanged(self):
        r=self.run_selected(3);self.assertEqual(r['status'],'PASS',r)
        full=a.run_job(self.f.db,self.f.cache,self.f.root/'full',self.f.acb['id']);self.assertEqual(full['status'],'PASS',full);self.assertEqual(full['wav_count'],3);self.assertNotIn('export_mode',full)
        self.assertEqual(r['converter_report']['files'][0],full['converter_report']['files'][2])
    def test_repeated_export_isolated(self):
        r=self.run_selected(3);other=self.f.root/'second';s=self.run_selected(3,job=other)
        self.assertEqual(r['status'],'PASS');self.assertEqual(s['status'],'PASS');self.assertEqual(r['converter_report'],s['converter_report'])
        with self.assertRaises(FileExistsError):self.run_selected(3)
    def test_invalid_index(self):
        for n in (0,99,True):
            self.calls.clear();track=dict(self.s.tracks[3],track=n);r=self.run_selected(3,job=self.f.root/f'bad{n}',track=track);self.assertEqual(r['status'],'FAIL',r);self.assertEqual(self.calls,[])
    def test_mismatched_identity(self):
        r=self.run_selected(3,track=dict(self.s.tracks[3],source_track=1));self.assertEqual(r['status'],'FAIL',r)
    def test_changed_source_snapshot(self):
        p=dict(self.s.p,outputs=[dict(o,sha256='0'*64) for o in self.s.p['outputs']]);r=self.run_selected(3,plan=p);self.assertEqual(r['status'],'FAIL',r);self.assertIn('已变化',r['error']);self.assertEqual(self.calls,[])
    def test_missing_companion(self):
        (self.f.cache/self.f.awb['file']).unlink();r=self.run_selected(3);self.assertEqual(r['status'],'FAIL',r);self.assertEqual(self.calls,[])
    def test_unreported_extra_wav(self):
        original=a.audio.export_audio
        def extra(t,**kw):
            result=original(t,**kw);(t/'audio'/'extra.wav').write_bytes(b'bad');return result
        with patch.object(a.audio,'export_audio',side_effect=extra):r=self.run_selected(3)
        self.assertEqual(r['status'],'FAIL',r);self.assertIn('清单',r['error'])
    def test_extra_tracks_rejected(self):
        original=a.audio.export_audio
        def full(t,**kw):return original(t)
        with patch.object(a.audio,'export_audio',side_effect=full):r=self.run_selected(3)
        self.assertEqual(r['status'],'FAIL',r);self.assertIn('一个音轨',r['error'])
    def test_corrupt_pcm_rejected(self):
        original=a.audio.export_audio
        def corrupt(t,**kw):
            result=original(t,**kw);f=t/result['files'][0]['file'];f.write_bytes(f.read_bytes()[:-4]);result['files'][0].update(bytes=f.stat().st_size,sha256=a._digest(f));return result
        with patch.object(a.audio,'export_audio',side_effect=corrupt):r=self.run_selected(3)
        self.assertEqual(r['status'],'FAIL',r);self.assertIn('PCM 数据长度',r['error'])
    def test_destination_isolation(self):
        with self.assertRaises(ValueError):self.run_selected(3,job=self.f.cache/'out')

@unittest.skipUnless(os.environ.get('DISPLAY') or os.name=='nt','Requires display')
class TrackGUI(unittest.TestCase):
    def test_selected_export_button_and_close(self):
        calls=[]
        class Session:
            def __init__(self,*args):
                self.tracks={i:dict(track=i,track_name=f'Cue{i}',resource='test.acb',sample_rate=48000,channels=2,duration=10) for i in (1,2)};self.p={'snapshot':True}
            def track_file(self,n):calls.append(('decode',n));return Path(f'test{n}.wav')
        class Player:
            def call(self,cmd,**kw):calls.append((cmd,kw));return dict(ok=True,position=0,duration=10,state='Stopped',ended=False)
            def close(self):calls.append(('closed',{}))
        def run(db,cache,job,rid,**kw):
            calls.append(('export',rid,job,kw));return dict(status='PASS',wav_count=1)
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,{'LOCALAPPDATA':tmp}),patch.object(ui,'ListenSession',Session),patch.object(ui,'Player',Player),patch.object(ui,'connect',return_value=NS(close=lambda:None)),patch.object(a,'run_job',side_effect=run),patch.object(ui.messagebox,'askyesno',return_value=True),patch.object(ui.messagebox,'showinfo'),patch.object(ui.messagebox,'showwarning'):
            app=App();app.db_path=Path(tmp)/'db.sqlite';app.cache.root=Path(tmp)/'D';app.output_root=Path(tmp)/'out';app.update();w=ui.ListenWindow(app,'test','test.acb');app.listen_window=w
            def until(predicate):
                end=time.monotonic()+4
                while not predicate() and time.monotonic()<end:app.update();time.sleep(.01)
                self.assertTrue(predicate())
            try:
                until(lambda:bool(w.tracks));w.combo.current(1);w.select();until(lambda:w.current==2 and not w.pending)
                w.export_btn.invoke();self.assertTrue(app.exporting);self.assertEqual(str(w.combo.cget('state')),'disabled');until(lambda:not app.exporting)
                result=[c for c in calls if c[0]=='export'];self.assertEqual(len(result),1);self.assertEqual(result[0][3]['selected_track']['track'],2);self.assertEqual(result[0][3]['audition_plan'],{'snapshot':True});self.assertEqual(result[0][2].parent,app.output_root);self.assertEqual(str(w.combo.cget('state')),'readonly');self.assertEqual(w.current,2)
                w.close();until(lambda:app.listen_window is None)
            finally:
                if app.listen_window:w.close();until(lambda:app.listen_window is None)
                app._on_close()
