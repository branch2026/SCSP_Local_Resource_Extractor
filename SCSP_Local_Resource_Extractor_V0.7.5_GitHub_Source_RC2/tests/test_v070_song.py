"""Song plans and actual local extraction with synthetic UnityFS and mocked native conversion."""
import os, tempfile, sqlite3, json, hashlib, unittest
from pathlib import Path
from unittest.mock import patch
from contextlib import closing
from scsp_lre import song_job as s, motion_job as m, semantic, mouth_job
from scsp_lre.cache_engine import PREFIX, export_job
from scsp_lre.integration import cover_info, references
from test_cache_engine import entry, fixture_bundle
from test_v050_motion import YAML

class Songs(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.p=Path(tmp.name);self.cache=self.p/'D';self.cache.mkdir();self.db=sqlite3.connect(':memory:');self.addCleanup(self.db.close)
        self.db.executescript('CREATE TABLE resource(id PRIMARY KEY,name,type,payload);CREATE TABLE dependency(source,position,reference,target,status);CREATE TABLE metadata(key,value);CREATE TABLE song_family(code PRIMARY KEY,payload);')
        self.es={};self.i=0
        for n in ('01','02','04'):
            self.add('002_test_'+n+'.anim');self.add('002_test_'+n+'_root.asset');self.add('002_test_'+n+'_exp.json')
        for n in ('002_test_camera.json','002_test_cameraanime.fbx','002_test_unit.json','002_test_sequence.json','test.playable','test_all.asset','test_lmv.asset','002_test.acb','music_jacket_2.png','001_shared.anim','001_shared_01_exp.json','001_shared_02_exp.json','019_single_body.asset','019_single_root.asset','019_single_exp.json'):
            self.add(n)
        self.refresh()
    def add(self,name,cat='root'):
        self.i+=1;typ=name.rsplit('.',1)[-1];kind=1 if typ in ('anim','asset') else 64 if typ=='acb' else 0
        raw=PREFIX+fixture_bundle() if kind==1 else b'@UTF'+bytes(16) if kind==64 else b'{}' if typ=='json' else b'example'
        e=entry(raw,kind,typ,self.i);e.update(name=name,id=cat+'/'+name,catalog=cat,dependencies=[],contents=[])
        self.db.execute('INSERT INTO resource VALUES(?,?,?,?)',(e['id'],name,typ,json.dumps(e)));self.es[name]=e;(self.cache/e['file']).write_bytes(raw);return e
    def refresh(self):
        entries=[json.loads(x) for x, in self.db.execute('SELECT payload FROM resource')];idx=semantic.FamilyIndex(entries);self.db.execute('DELETE FROM song_family')
        for f in semantic.upstream.discover_songs(entries):
            record=dict(f,plan=semantic.family_plan(idx,f['code']),title='Test '+f['code'],formation={'status':'not_supplied'})
            self.db.execute('INSERT INTO song_family VALUES(?,?)',(f['code'],json.dumps(record)))
    def names(self,p,role):return {x['name'] for x in p['entries'] if p['song_selection']['roles'].get(x['id'])==role}
    def test_numbered_selection(self):
        p=s.plan(self.db,'002_test',slots=[2,4]);self.assertEqual(self.names(p,'body'),{'002_test_02.anim','002_test_04.anim'});self.assertEqual(len(self.names(p,'root')),2);self.assertEqual(len(self.names(p,'expression')),2)
    def test_shared_and_single(self):
        p=s.plan(self.db,'001_shared',slots=[2]);self.assertEqual(self.names(p,'body'),{'001_shared.anim'});self.assertEqual(len(self.names(p,'expression')),1);self.assertTrue(p['song_selection']['missing_companions']);self.assertEqual(len(self.names(s.plan(self.db,'019_single'),'body')),1)
        for code,slots in [('019_single',[1]),('002_test',[99]),('002_test',[]),('002_test',[True])]:
            with self.assertRaises(Exception):s.plan(self.db,code,slots=slots)
    def test_companion_options_dependency_retained(self):
        a=self.es['002_test_01.anim']['id'];b=self.es['002_test_camera.json']['id'];self.db.execute('INSERT INTO dependency VALUES(?,?,?,?,?)',(a,0,b,b,'exact_id'))
        p=s.plan(self.db,'002_test',slots=[1],expression=False,camera=False,timeline=False,mouth_ids=[]);self.assertEqual(set(p['song_selection']['roles'].values()),{'body','root'});self.assertIn(b,{e['id'] for e in p['entries']});self.assertNotIn(b,p['selected_ids'])
    def test_mouth_selection(self):
        p=s.plan(self.db,'002_test');self.assertEqual(self.names(p,'mouth_samples'),{'test_all.asset'});
        with self.assertRaises(ValueError):s.plan(self.db,'002_test',mouth_ids=[self.es['test_lmv.asset']['id']])
    def test_duplicate_companion_rejected(self):
        self.add('002_test_sequence.json','other');self.refresh();self.assertRaises(semantic.upstream.DownloadError,s.plan,self.db,'002_test')
        r=s.run_job(self.db,self.cache,self.p/'fail','002_test');self.assertEqual(r['status'],'FAIL');self.assertTrue((self.p/'fail/song-job-report.json').is_file())
    def test_song_cover_and_reference_unchanged(self):
        record=s.song_record(self.db,'002_test');before=references(self.db,'song',record);cover,evidence=cover_info(self.db,'song',record);self.assertEqual(cover['id'],self.es['music_jacket_2.png']['id']);self.assertEqual(evidence['song_code'],'002_test');self.assertEqual(before,references(self.db,'song',record));self.add('002_test.acb','other');self.assertIsNone(cover_info(self.db,'song',record)[0])
    def fake_anim(self,task,progress):
        p=json.loads((task/'manifest.json').read_text());e=p['entries'][0];out=task/'animations';out.mkdir();f=out/(Path(e['name']).stem+'.anim');f.write_bytes(YAML);f.with_suffix('.anim.meta').write_text('fileFormatVersion: 2\n');r=dict(sources=[dict(bundle=p['outputs'][0]['output'],resource=e['name'])],clips=[dict(file=f.relative_to(task).as_posix(),bytes=len(YAML),sha256=hashlib.sha256(YAML).hexdigest())]);(out/'export-report.json').write_text(json.dumps(r));return r
    def runmock(self,code='002_test',job='out',**opts):
        with patch.object(m,'check_runtime'),patch.object(m.anim,'export_animations',side_effect=self.fake_anim),patch.object(semantic.upstream,'get_file',side_effect=AssertionError('CDN prohibited')):
            return s.run_job(self.db,self.cache,self.p/job,code,**opts)
    def test_real_extraction_and_conversion_subtasks(self):
        r=self.runmock(slots=[2,4],merge_roots=False,mouth_ids=[]);self.assertEqual(r['status'],'PASS',r);self.assertEqual(r['clip_count'],2);self.assertEqual(len(r['children']),2);self.assertEqual(r['merged_clip_count'],0);self.assertTrue((self.p/'out/song-task/manifest.json').is_file());self.assertTrue((self.p/'out/song-task/raw').is_dir());self.assertEqual(len(list((self.p/'out').rglob('*.anim'))),2);self.assertEqual((self.p/'out/data/002_test_02_exp.json').read_bytes(),b'{}');self.assertEqual(len(r['companions']),7)
    def test_real_root_merge_and_native_mouth_adapters(self):
        import types,sys
        from types import SimpleNamespace as NS
        from test_v051_root import BODY,data
        from test_v052_mouth import samples
        def fake(task,progress):
            p=json.loads((task/'manifest.json').read_text());e=p['entries'][0];out=task/'animations';out.mkdir();f=out/'dance.anim';f.write_bytes(BODY);f.with_suffix('.anim.meta').write_text('fileFormatVersion: 2\n');r=dict(sources=[dict(name='dance',bundle=p['outputs'][0]['output'],resource=e['name'])],clips=[dict(file='animations/dance.anim',bytes=len(BODY),sha256=hashlib.sha256(BODY).hexdigest())]);(out/'export-report.json').write_text(json.dumps(r));return r
        unity=types.ModuleType('UnityPy');unity.load=lambda _:NS(objects=[NS(type=NS(name='MonoBehaviour'),path_id=1,read_typetree=lambda: samples())])
        with patch.object(m,'check_runtime'),patch.object(m.anim,'export_animations',side_effect=fake),patch.object(s.root_motion,'root_data',return_value=(data(),'002_test_02_root')),patch.dict(sys.modules,{'UnityPy':unity}):
            r=s.run_job(self.db,self.cache,self.p/'both','002_test',slots=[2])
        self.assertEqual(r['status'],'PASS',r);self.assertEqual((r['clip_count'],r['merged_clip_count'],r['mouth_count']),(2,1,1));out=self.p/'both';self.assertEqual(next(out.rglob('dance.anim')).read_bytes(),BODY);self.assertIn('attribute: RootT.x',next(out.rglob('*_with_root.anim')).read_text());self.assertEqual(json.loads(next(out.rglob('*_mouth.json')).read_text()),samples())
    def test_invalid_mouth_not_hidden(self):
        import types,sys
        from types import SimpleNamespace as NS
        unity=types.ModuleType('UnityPy');unity.load=lambda _:NS(objects=[NS(type=NS(name='MonoBehaviour'),path_id=1,read_typetree=lambda: {'m_Name':'not_mouth'})])
        with patch.dict(sys.modules,{'UnityPy':unity}):r=self.runmock(slots=[2],merge_roots=False)
        self.assertEqual(r['status'],'PARTIAL',r);self.assertEqual(r['clip_count'],1);self.assertEqual(r['mouth_count'],0);self.assertEqual(r['children'][-1]['status'],'FAIL')
    def test_missing_body_isolated(self):
        (self.cache/self.es['002_test_02.anim']['file']).unlink();r=self.runmock(slots=[2,4],merge_roots=False,mouth_ids=[]);self.assertEqual(r['status'],'PARTIAL',r);self.assertEqual([x['status'] for x in r['children']],['FAIL','PASS']);self.assertEqual(r['clip_count'],1)
    def test_no_body_fail_even_with_raw(self):
        (self.cache/self.es['002_test_02.anim']['file']).unlink();r=self.runmock(slots=[2],merge_roots=False,mouth_ids=[]);self.assertEqual(r['status'],'FAIL');self.assertEqual(r['clip_count'],0)
    def test_shared_no_root_partial(self):
        r=self.runmock('001_shared',mouth_ids=[]);self.assertEqual(r['status'],'PARTIAL',r);self.assertEqual(r['clip_count'],1);self.assertEqual(r['merged_clip_count'],0)
    def test_root_selection_guard(self):
        # A competing shared body makes the numbered root non-unique; keep original body.
        self.add('002_test.anim');self.refresh()
        with patch.object(s.root_motion,'merge_task',side_effect=AssertionError('must not merge')) as merge:
            r=self.runmock(slots=[2],mouth_ids=[])
        self.assertEqual(r['status'],'PARTIAL',r);self.assertEqual(r['clip_count'],1);merge.assert_not_called()
    def test_batch_failure_and_no_overwrite(self):
        self.add('002_test_sequence.json','other');self.refresh()
        with patch.object(m,'check_runtime'),patch.object(m.anim,'export_animations',side_effect=self.fake_anim):
            r=s.run_batch(self.db,self.cache,self.p/'batch',[('002_test',{}),('019_single',{'merge_roots':False,'mouth_ids':[]})])
        self.assertEqual([x['status'] for x in r],['FAIL','PASS']);self.assertNotEqual(r[0]['path'],r[1]['path']);self.assertTrue(all((Path(x['path'])/'song-job-report.json').is_file() for x in r));self.assertRaises(FileExistsError,s.run_job,self.db,self.cache,Path(r[0]['path']),'002_test')
    def test_mixed_and_overlapping_selection(self):
        record=s.song_record(self.db,'002_test');it=dict(kind='song',record=record);self.assertEqual(s.selection(self.db,[it,it]),['002_test']);self.assertRaises(ValueError,s.selection,self.db,[it,dict(kind='resource')]);self.assertRaises(Exception,s.run_job,self.db,self.cache,self.cache/'oops','002_test')
    def test_snapshot_changed_child_rejected(self):
        original=m.run_job
        def changed(db,cache,job,rid,progress,**kw):
            f=cache/self.es['002_test_02.anim']['file'];f.write_bytes(f.read_bytes()[:-1]+b'z');return original(db,cache,job,rid,progress,**kw)
        with patch.object(m,'run_job',side_effect=changed):r=self.runmock(slots=[2],merge_roots=False,mouth_ids=[])
        self.assertEqual(r['status'],'FAIL',r);self.assertIn('快照不一致',r['children'][0]['error'])

@unittest.skipUnless(os.environ.get('DISPLAY') or os.name=='nt','GUI required')
class Gui(unittest.TestCase):
    def test_song_buttons_and_dialog(self):
        from scsp_lre.ui import App
        from scsp_lre.song_ui import SongDialog
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,{'LOCALAPPDATA':tmp}):
            a=App();a.geometry('1450x920');a.update()
            try:
                a._set_category('song-families');a.update();self.assertEqual(a.right.pack_slaves()[-2:],[a.detail_export_btn,a.song_controls]);self.assertFalse(a.fbx_current_btn.winfo_ismapped())
                it=dict(kind='song',record={'code':'002_test'});a.current_item=it;a.selected={'x':it}
                with patch.object(a,'_export_songs') as call:
                    for b in a.song_controls.pack_slaves():b.invoke();call.assert_called_with([it])
                a._set_category('scope:audio');a.update();self.assertFalse(a.song_controls.winfo_ismapped());self.assertTrue(a.audio_controls.winfo_ismapped())
                record=dict(code='002_test',mode='numbered',slots=[1,2,4],plan={'detail':{'mouth_candidates':[dict(id='x',name='test_all.asset')]}})
                # Exercise real dialog widgets without blocking the test's event loop.
                def accept():
                    d=next(w for w in a.winfo_children() if isinstance(w,SongDialog));d.slot_vars[1].set(False);d.vars['camera'].set(False);d.ok()
                a.after(150,accept);d=SongDialog(a,record);self.assertEqual(d.result['slots'],[2,4]);self.assertFalse(d.result['camera']);self.assertEqual(d.result['mouth_ids'],['x'])
            finally:a._on_close()

import test_v027 as portraits
@unittest.skipUnless(os.environ.get('DISPLAY') or os.name=='nt','GUI required')
class SongCoverGUI(portraits.PortraitFixture):
    wait=portraits.PortraitGUI.wait
    tearDown=portraits.PortraitGUI.tearDown
    def test_song_card_and_detail_cover(self):
        from scsp_lre.ui import App
        from scsp_lre.catalog_db import file_key
        cover=self.add('music_jacket_2.png',200,(17,33,61))
        for i,name in enumerate(('002_test.acb','002_test_01.anim','002_test_01_root.asset','002_test_01_exp.json')):
            e=dict(id='root/'+name,catalog='root',name=name,type=name.rsplit('.',1)[-1],size=100,checksum=220+i,label_crc=221+i,seed=220+i,resource_type=64 if name.endswith('acb') else 1 if name.endswith(('anim','asset')) else 0,dependencies=[],content_addresses=[]);e['file']=file_key(e);self.f.entries.append(e)
        self.f.write();env=patch.dict(os.environ,{'LOCALAPPDATA':str(self.f.p/'settings')});env.start();self.addCleanup(env.stop)
        a=self.app=App();a.geometry('1450x920');a.cache.set_root(self.root);a.report_callback_exception=lambda typ,val,tb: (_ for _ in ()).throw(val);a.update();a._start_import(self.f.ip,self.f.master);self.wait();a._set_category('song-families');self.wait()
        card=next(w for w in a.card_widgets.values() if w['item']['record']['code']=='002_test');self.assertIsNotNone(card['slot'].image);self.assertEqual(tuple(a.tk.call(str(card['slot'].image),'get',20,20)),(17,33,61));a._show_detail(card['item']);self.wait();self.assertIsNotNone(a.detail_preview.image);detail=json.loads(a.detail_text.get('1.0','end'));self.assertEqual(detail['封面关联']['resource_id'],cover['id']);self.assertEqual(a.current_item['kind'],'song')
