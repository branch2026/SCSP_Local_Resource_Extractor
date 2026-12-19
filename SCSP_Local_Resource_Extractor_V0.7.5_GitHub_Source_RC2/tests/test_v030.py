import sys, json, os, sqlite3, unittest, time, hashlib
from pathlib import Path
from contextlib import closing
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'source'))
from scsp_lre.catalog_db import ContractError
from scsp_lre.import_cache import cached_import
from scsp_lre.integration import connect, rows, references
from scsp_lre.paged_query import count, QueryItems
from scsp_lre import semantic as sem
import test_catalog_db as f

class Fixture(unittest.TestCase):
    def setUp(self):
        self.f=f.Tests();self.f.setUp();self.addCleanup(self.f.tearDown);x=self.f
        self.entries={}
        for i,name in enumerate(['001_test_01.anim','001_test_01_root.asset','001_test_01_exp.json','001_test_unit.json','001_test_sequence.json','001_test.unity','001_test.acb','001_test.awb','test.playable','test_a.asset','m_head_01.prefab']):
            e=f.entry('root',name,100+i);e['type']=name.rsplit('.',1)[-1];x.entries.append(e);self.entries[name]=e
        x.c['formations']={'001_test':{'source':self.entries['001_test_unit.json']['id'],'source_sha256':'1'*64,'members':[{'position':1,'character_id':1,'name':'A'}]}}
        self.names=dict(game_version=x.i['game_version'],resource_version=x.i['resource_version'],songs={'001_test':{'id':1,'title':'歌曲测试','artist':'组合'}});x.write();self.namefile=x.master/'song-names.json';self.namefile.write_text(json.dumps(self.names,ensure_ascii=False),encoding='utf-8');self.folder=x.p/'cache'
    def load(self,master=True):return cached_import(self.f.ip,self.f.master if master else None,self.folder)
    def test_full_contract_and_counts(self):
        with patch.object(sem.upstream,'get_file',side_effect=AssertionError('network forbidden')),patch('urllib.request.urlopen',side_effect=AssertionError('network forbidden')):p,m=self.load()
        self.assertEqual(sum(m['semantic_scopes'].values()),len(self.f.entries));self.assertEqual(m['song_titles'],1);self.assertEqual(m['formation_status'],{'same_version_imported_metadata':1});self.assertEqual(m['audio_pair_links'],2)
        with closing(connect(p)) as db:
            self.assertEqual(count(db,'semantic:dance'),1);self.assertEqual(count(db,'scope:scene',query='歌曲测试'),1);self.assertEqual(count(db,'scope:model','01'),1)
            self.assertEqual(count(db,'song-families','01'),1);self.assertEqual(count(db,'song-families','02'),0)
            song=rows(db,'song-families')[0][0];ids,issues=references(db,'song',song);self.assertFalse(issues);self.assertIn(self.entries['001_test_01.anim']['id'],ids)
            self.assertEqual(sem.info(db,self.entries['001_test.acb']['id'])['音频配对']['resource_ids'],[self.entries['001_test.awb']['id']]);self.assertEqual(sem.info(db,self.entries['001_test_01.anim']['id'])['歌曲文件族关联'][0]['code'],'001_test')
    def test_index_only_then_master_snapshot_and_cache(self):
        p,m=self.load(False);self.assertEqual(m['song_titles'],0);self.assertEqual(m['formation_status'],{'not_supplied':1});p2,m2=cached_import(self.f.ip,self.f.master,self.folder,p);self.assertTrue(m2['index_snapshot_reused']);self.assertTrue(self.load()[1]['persistent_cache_hit']);self.assertNotEqual(p,p2)
    def test_mismatched_optional_names_rejected_and_old_cache_kept(self):
        p,m=self.load();self.names['resource_version']='wrong@version';self.namefile.write_text(json.dumps(self.names),encoding='utf-8');self.assertRaisesRegex(ContractError,'版本不匹配',self.load);self.assertTrue(p.is_file())
    def test_names_change_invalidates_cache(self):
        p,m=self.load();self.names['songs']['001_test']['title']='New title';self.namefile.write_text(json.dumps(self.names),encoding='utf-8');p2,m2=self.load();self.assertNotEqual(p,p2);self.assertFalse(m2['persistent_cache_hit']);self.assertNotEqual(m['song_names_sha256_observed'],m2['song_names_sha256_observed'])
    def test_absent_optional_names(self):
        self.namefile.unlink();p,m=self.load();self.assertEqual(m['song_titles'],0);self.assertIsNone(m['song_names_sha256_observed'])
    def test_bad_formation_not_used_for_owner_filter(self):
        self.f.c['formations']['001_test']['members'][0]['character_id']=99;self.f.write();p,m=self.load();self.assertEqual(m['formation_status'],{'invalid_members':1})
        with closing(connect(p)) as db:self.assertEqual(count(db,'song-families','01'),0)
    def test_duplicate_song_companion_is_blocked(self):
        e=f.entry('other','001_test_sequence.json',999);e['type']='json';self.f.entries.append(e);self.f.write();p,m=self.load();self.assertEqual(m['song_plan_status'],{'ambiguous_or_invalid':1})
        with closing(connect(p)) as db:
            ids,issues=references(db,'song',rows(db,'song-families')[0][0]);self.assertFalse(ids);self.assertEqual(issues[0]['status'],'ambiguous_or_invalid')
    def test_missing_companion_is_reported(self):
        self.f.entries.remove(self.entries['001_test_01_root.asset']);self.f.write();p,m=self.load();self.assertEqual(m['song_plan_status'],{'missing_companions':1})
        with closing(connect(p)) as db:
            ids,issues=references(db,'song',rows(db,'song-families')[0][0]);self.assertTrue(ids);self.assertIn('_root.asset',issues[0]['missing'][0])
    def test_audio_ambiguity(self):
        e=f.entry('other','001_test.awb',999);e['type']='awb';self.f.entries.append(e);self.f.write();p,m=self.load();self.assertEqual(m['audio_pair_ambiguities'],1)
        with closing(connect(p)) as db:self.assertEqual(sem.info(db,self.entries['001_test.acb']['id'])['音频配对']['status'],'ambiguous')
    def test_song_not_sent_to_model_exporter(self):
        from scsp_lre.model_job import selection
        p,_=self.load();
        with closing(connect(p)) as db:self.assertEqual(selection(db,[{'kind':'song','record':rows(db,'song-families')[0][0],'title':'song'}]),([],[],['song']))

@unittest.skipUnless(os.environ.get('DISPLAY') or os.name=='nt','GUI required')
class Gui(unittest.TestCase):
    setUp=Fixture.setUp
    def test_gui_filters(self):
        from scsp_lre.ui import App
        from tkinter import messagebox
        with patch.dict(os.environ,{'LOCALAPPDATA':str(self.f.p/'settings')}),patch.object(messagebox,'showerror') as error:
            a=App();a.geometry('1450x920');a.update()
            def wait():
                stop=time.monotonic()+15
                while time.monotonic()<stop:
                    a.update()
                    if not(a._loading or a.filter_busy or a.page_busy or a.virtual_after or a.preview_pending or a.pending_filter):return
                    time.sleep(.015)
                self.fail(a.footer_var.get())
            try:
                a._start_import(self.f.ip,self.f.master);wait();a._set_category('scope:motion');wait();self.assertGreater(len(a.filtered_items),1);self.assertTrue(a.semantic_bar.winfo_ismapped())
                label=next(k for k,v in a.semantic_choice.items() if v=='semantic:dance');a.semantic_var.set(label);a.semantic_combo.event_generate('<<ComboboxSelected>>');wait();self.assertEqual(len(a.filtered_items),1);it=a.filtered_items[0];a._show_detail(it);wait();self.assertIn('歌曲文件族关联',a.detail_text.get('1.0','end'))
                a._set_category('scope:scene');wait();self.assertEqual(a.filtered_items[0]['title'],'歌曲测试');a._set_category('song-families');wait();self.assertFalse(a.semantic_bar.winfo_ismapped());self.assertEqual(len(a.filtered_items),1);a._show_detail(a.filtered_items[0]);wait();self.assertIn('歌曲动作文件族',a.detail_text.get('1.0','end'))
                a._set_category('dress');wait();self.assertEqual(len(a.filtered_items),2);self.assertTrue(a.fbx_current_btn.winfo_exists());error.assert_not_called()
            finally:a._on_close()
