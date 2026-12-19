"""Local-only preview tests. vgmstream subprocess simulated, no Windows sound claims."""
import unittest, os, tempfile, wave, json
from pathlib import Path
from unittest.mock import patch
import test_v060_audio as fixtures
from scsp_lre import listen_job as l
from scsp_lre import audio_job as a
from scsp_lre import listen_backend as backend
from scsp_lre.ui import App

class ListenTests(unittest.TestCase):
    def setUp(self):
        self.fixture=fixtures.AudioTests('test_single_bank');self.fixture.setUp();self.addCleanup(self.fixture.doCleanups)
        self.f=self.fixture;self.calls=[]
        def decoder(args,**kw):
            if '-o' in args:self.calls.append((Path(args[-1]).suffix,int(args[args.index('-s')+1])))
            return self.f.decoder(args,**kw)
        self.addCleanup(patch.stopall);patch.object(a,'check_runtime').start();patch.object(a.audio.subprocess,'run',side_effect=decoder).start()
    def session(self,e=None):return l.ListenSession(self.f.db,self.f.cache,self.f.job,(e or self.f.acb)['id'])
    def test_first_track_only_and_switch_reuse(self):
        s=self.session();self.assertEqual(len(s.tracks),3);self.assertEqual(self.calls,[('.awb',1)])
        p=s.track_file(3);self.assertEqual(self.calls,[('.awb',1),('.acb',2)]);self.assertEqual(s.track_file(3),p);s.track_file(1);self.assertEqual(len(self.calls),2)
        self.assertEqual(len(list((self.f.job/'audio').glob('*.wav'))),2)
    def test_invalid_track(self):
        s=self.session();self.assertRaises(ValueError,s.track_file,0);self.assertEqual(len(self.calls),1)
    def test_cached_corruption(self):
        s=self.session();p=s.track_file(1);p.write_bytes(p.read_bytes()[:-4]);self.assertRaises(ValueError,s.track_file,1)
    def test_missing_cache(self):
        (self.f.cache/self.f.awb['file']).unlink();self.assertRaises(ValueError,self.session);self.assertEqual(self.calls,[])
    def test_size_limit(self):
        with patch.object(l,'MAX_BANK_BYTES',1):self.assertRaises(ValueError,self.session)
        self.assertEqual(self.calls,[])
    def test_overlap(self):
        with self.assertRaises(Exception):l.ListenSession(self.f.db,self.f.cache,self.f.cache/'listen',self.f.acb['id'])
    def test_missing_player(self):
        with patch.object(backend,'PLAYER',self.f.root/'missing.exe'):self.assertRaisesRegex(RuntimeError, 'Build_Listen_Player',backend.check_player)

@unittest.skipUnless(os.environ.get('DISPLAY') or os.name=='nt','Requires display')
class ListenGUI(unittest.TestCase):
    def test_button_scope(self):
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,{'LOCALAPPDATA':tmp}):
            app=App();app.update()
            try:
                app._set_category('scope:audio');app.update();self.assertTrue(app.listen_btn.winfo_ismapped());self.assertEqual(app.right.pack_slaves()[-3:],[app.listen_btn,app.detail_export_btn,app.audio_controls])
                app._set_category('scope:scene');app.update();self.assertFalse(app.listen_btn.winfo_ismapped())
            finally:app._on_close()
    def test_track_selector_contrast(self):
        self._window_commands_and_close(check_contrast=True)
    def test_window_commands_and_close(self):
        self._window_commands_and_close()
    def _window_commands_and_close(self,check_contrast=False):
        import time
        from types import SimpleNamespace as NS
        from scsp_lre import listen_ui as ui
        calls=[]
        class Session:
            def __init__(self,*args):
                self.tracks={i:dict(track=i,track_name=f'Cue{i}',resource='test.acb',sample_rate=48000,channels=2,duration=10) for i in (1,2)}
            def track_file(self,n):calls.append(('decode',n));return Path(f'test{n}.wav')
        class Player:
            def __init__(self):self.state='Stopped';self.pos=0
            def call(self,cmd,**kw):
                calls.append((cmd,kw))
                if cmd=='play':self.state='Playing'
                if cmd=='pause':self.state='Paused'
                if cmd=='seek':self.pos=kw['fraction']*10
                if cmd=='open':self.state='Stopped';self.pos=0
                return dict(ok=True,position=self.pos,duration=10,state=self.state,ended=False)
            def close(self):calls.append(('closed',{}))
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,{'LOCALAPPDATA':tmp}),patch.object(ui,'ListenSession',Session),patch.object(ui,'Player',Player),patch.object(ui,'connect',return_value=NS(close=lambda:None)):
            app=App();app.db_path=Path(tmp)/'db.sqlite';app.cache.root=Path(tmp)/'D';app.output_root=Path(tmp)/'out';app.update()
            w=ui.ListenWindow(app,'test','test.acb');app.listen_window=w
            def until(predicate):
                end=time.monotonic()+4
                while not predicate() and time.monotonic()<end:app.update();time.sleep(.01)
                self.assertTrue(predicate())
            try:
                if check_contrast:
                    from tkinter import ttk
                    style=ttk.Style(app); name=w.combo.cget('style')
                    self.assertEqual(name,'ListenTrack.TCombobox')
                    light=style.lookup('TCombobox','fieldbackground',('readonly',))
                    self.assertTrue(light)
                    for states in [('readonly',),('readonly','focus'),('disabled',),('disabled','focus')]:
                        self.assertEqual(style.lookup(name,'foreground',states),'#000000')
                        self.assertEqual(style.lookup(name,'selectforeground',states),'#000000')
                        self.assertEqual(style.lookup(name,'fieldbackground',states),light)
                    self.assertNotEqual(style.lookup('TCombobox','foreground',('readonly',)),'#000000')
                    self.assertEqual(style.lookup('Filter.TCombobox','foreground',('readonly',)),'#000000')
                    popup=str(w.tk.call('ttk::combobox::PopdownWindow',str(w.combo)))+'.f.l'
                    self.assertEqual(w.tk.call(popup,'cget','-foreground'),'#000000')
                    self.assertEqual(w.tk.call(popup,'cget','-selectforeground'),'#000000')
                until(lambda:bool(w.tracks));w.play.invoke();until(lambda:('play',{}) in calls and not w.pending)
                w.pause.invoke();until(lambda:('pause',{}) in calls and not w.pending)
                w.position.set(5);w.drag_end(None);until(lambda:('seek',{'fraction':.5}) in calls and not w.pending)
                w.combo.current(1);w.select();until(lambda:w.current==2)
                self.assertIn(('decode',2),calls);w.close();until(lambda:app.listen_window is None);self.assertIn(('closed',{}),calls)
            finally:
                if app.listen_window:w.close();until(lambda:app.listen_window is None)
                app._on_close()
