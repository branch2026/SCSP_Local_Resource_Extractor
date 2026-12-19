"""Same-version title display/search; no network or actual game data bundled."""
import hashlib,json,os,unittest
from contextlib import closing
from unittest.mock import patch
from scsp_lre.catalog_db import file_key,ContractError
from scsp_lre.import_cache import cached_import
from scsp_lre.integration import connect,references
from scsp_lre.music_names import associate,load_for_session
from scsp_lre.paged_query import count,QueryItems,sorted_resource_ids
import test_v027 as prior

class Fixture(prior.PortraitFixture):
    def setUp(self):
        prior.PortraitFixture.setUp(self);self.banks=[]
        for i,name in enumerate(('001_ambeve.acb','001_ambeve_bgm.acb','001_ambeve_inst.acb','001_ambeve_runway.acb','002_yumeas.acb','002_yumeas_runway.acb','900_dresso.acb','bgm_shinyrunway2025.acb','001_ambeve_01mano.acb','003_missing_runway.acb','004_wrong.acb')):
            self.banks.append(self.bank(name,400+i))
        self.jacket=self.add('music_jacket_1.png',502,(20,40,60))
        self.names={'001_ambeve':{'id':1,'title':'Ambitious\u00a0Eve'},'002_yumeas':{'id':2,'title':'夢咲きAfter\u00a0school'},'003_missing':{'id':3,'title':'Missing parent'},'004_wrong':{'id':8,'title':'Wrong ID'},'900_dresso':{'id':900,'title':'Not a song'}}
        self.namefile=self.f.master/'song-names.json';self.f.write();self.write_names()
    def bank(self,name,seed,cat='root/raw'):
        data=b'@UTF'+bytes(64);e=dict(id=cat+'/'+name,catalog=cat,name=name,type='acb',size=len(data),checksum=seed,label_crc=seed+1,seed=seed,resource_type=64,dependencies=[],content_addresses=[]);e['file']=file_key(e);self.f.entries.append(e);(self.root/e['file']).write_bytes(data);return e
    def write_names(self,version=None):
        self.namefile.write_text(json.dumps(dict(game_version=self.f.i['game_version'],resource_version=version or self.f.i['resource_version'],songs=self.names),ensure_ascii=False),encoding='utf-8')
    def load(self,master=True):
        path,report=cached_import(self.f.ip,self.f.master if master else None,self.f.p/'cache');return path,report
    def mapping(self,master=True):
        p,r=self.load(master);before=hashlib.sha256(p.read_bytes()).hexdigest()
        with closing(connect(p)) as db:m=load_for_session(db,self.f.master if master else None,r)
        self.assertEqual(before,hashlib.sha256(p.read_bytes()).hexdigest());return p,r,m
    def test_three_families_and_no_cover_required(self):
        p,r,m=self.mapping();self.assertEqual(set(m),{e['id'] for e in self.banks[:6]});self.assertEqual(m[self.banks[0]['id']]['title'],'Ambitious\u00a0Eve');self.assertEqual(m[self.banks[5]['id']]['song_code'],'002_yumeas');self.assertEqual(r['song_families'],0)
    def test_optional_missing_and_index_only(self):
        self.assertEqual(self.mapping(False)[2],{});self.namefile.unlink();self.assertEqual(self.mapping()[2],{})
    def test_version_mismatch(self):
        self.write_names('wrong@version');self.assertRaisesRegex(ContractError,'版本不匹配',self.load)
    def test_changed_after_cached_import_rejected(self):
        p,r=self.load();self.names['001_ambeve']['title']='Changed';self.write_names()
        with closing(connect(p)) as db:self.assertRaisesRegex(ContractError,'已变更',load_for_session,db,self.f.master,r)
    def test_reimport_refresh(self):
        p,r,m=self.mapping();self.names['001_ambeve']['title']='Updated';self.write_names();p2,r2,m2=self.mapping();self.assertNotEqual(p,p2);self.assertEqual(m2[self.banks[0]['id']]['title'],'Updated');self.assertTrue(self.load()[1]['persistent_cache_hit'])
    def test_duplicate_parent_and_bank(self):
        self.bank('001_ambeve.acb',900,cat='other');self.bank('002_yumeas_runway.acb',901,cat='other');self.f.write();p,r,m=self.mapping();self.assertEqual(set(m),{self.banks[4]['id']})
    def test_exact_id_type_and_code(self):
        self.names['001_ambeve']['id']=True;self.names['002_yumeas']['id']='2';self.names['004_wrong']['title']=' ';self.write_names();self.assertEqual(self.mapping()[2],{})
    def test_search_paging_and_filters(self):
        p,r,m=self.mapping()
        from scsp_lre.ui import App
        make=lambda db,cat,record,name:App._make_item(None,db,cat,record,name)
        with closing(connect(p)) as db:
            opts=dict(official_names=m);self.assertEqual(count(db,'scope:audio',query='ambitious eve',**opts),4)
            self.assertEqual(count(db,'semantic:audio_song',query='ambitious eve',**opts),1)
            self.assertEqual(count(db,'semantic:audio_runway',query='夢咲きAfter school',**opts),1)
            self.assertEqual(count(db,'scope:audio',query='001_ambeve',**opts),5)
            self.assertEqual(count(db,'wardrobe',query='ambitious eve',**opts),0)
            self.assertEqual(count(db,'scope:audio','01','ambitious eve',**opts),0)
            opts.update(sort='name',semantic_category='audio_instrumental',file_type='acb')
            ids=sorted_resource_ids(db,query='Ambitious Eve',**opts);self.assertEqual(len(ids),2)
            a=QueryItems(db,'all','','Ambitious Eve',len(ids),make,ordered_ids=ids,**opts);b=QueryItems(db,'all','','Ambitious Eve',len(ids),make,**opts)
            self.assertEqual(list(a),list(b));self.assertEqual(a[0]['subtitle'],'Ambitious\u00a0Eve');self.assertEqual(a[0]['title'],a[0]['record']['name']);self.assertEqual(references(db,'resource',a[0]['record']),([a[0]['record']['id']],[]))
    def test_missing_names_preserves_other_titles(self):
        p,r,m=self.mapping();from scsp_lre.ui import App
        with closing(connect(p)) as db:
            opts=dict(official_names=m);n=count(db,'scope:audio',**opts);items=list(QueryItems(db,'scope:audio','','',n,lambda d,c,r,n:App._make_item(None,d,c,r,n),**opts));old=list(QueryItems(db,'scope:audio','','',n,lambda d,c,r,n:App._make_item(None,d,c,r,n)))
            self.assertEqual([x for x in items if x['record']['id'] not in m],[x for x in old if x['record']['id'] not in m])

@unittest.skipUnless(os.environ.get('DISPLAY') or os.name=='nt','Requires display')
class GUI(prior.PortraitFixture):
    wait=prior.PortraitGUI.wait
    tearDown=prior.PortraitGUI.tearDown
    def setUp(self):
        Fixture.setUp(self);self.env=patch.dict(os.environ,{'LOCALAPPDATA':str(self.f.p/'settings')});self.env.start();self.addCleanup(self.env.stop)
        from scsp_lre.ui import App
        self.app=App();self.app.geometry('1450x920');self.app.cache.set_root(self.root);self.app.report_callback_exception=lambda typ,val,tb: (_ for _ in ()).throw(val);self.app.update();self.app._start_import(self.f.ip,self.f.master);self.wait();self.app._set_category('scope:audio');self.wait()
    bank=Fixture.bank
    write_names=Fixture.write_names
    def test_card_detail_search_local_and_index_reset(self):
        a=self.app;a.search_var.set('Ambitious Eve');a._apply_filters();self.wait();self.assertEqual(len(a.filtered_items),4)
        for w in a.card_widgets.values():
            it=w['item'];self.assertEqual(it['subtitle'],'Ambitious\u00a0Eve');self.assertIsNotNone(w['slot'].image);a._show_detail(it);self.wait();d=json.loads(a.detail_text.get('1.0','end'));self.assertEqual(d['官方歌曲名称'],'Ambitious\u00a0Eve');self.assertEqual(d['资源 ID'],it['record']['id']);self.assertEqual(d['封面关联']['resource_id'],self.jacket['id'])
        a.local_only_var.set(True);a._apply_filters();self.wait();self.assertEqual(len(a.filtered_items),4)
        a._start_import(self.f.ip,None);self.wait();self.assertEqual(a.official_music_names,{});self.assertEqual(len(a.filtered_items),0)
