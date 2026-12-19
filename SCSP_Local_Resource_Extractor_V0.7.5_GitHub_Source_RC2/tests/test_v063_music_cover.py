"""Music preview association, real SQLite/Tk and synthetic image bytes."""
import io,json,os,sqlite3,tempfile,unittest
from pathlib import Path
from contextlib import closing
from unittest.mock import patch
from PIL import Image
from scsp_lre.catalog_db import file_key
from scsp_lre.integration import cover_info,connect,references
from scsp_lre.music_cover import candidates,request
from scsp_lre.preview_cache import PreviewCache
from scsp_lre.cache_engine import CacheError
import test_v027 as prior

class Association(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.p=Path(self.tmp.name);self.db=sqlite3.connect(self.p/'catalog.db');self.addCleanup(self.db.close)
        self.db.execute('CREATE TABLE resource(id TEXT PRIMARY KEY,name TEXT,type TEXT,file TEXT,size INTEGER,payload TEXT)')
        self.main=self.add('002_yumeas.acb');self.bgm=self.add('002_yumeas_bgm.acb');self.inst=self.add('002_yumeas_inst.acb');self.runway=self.add('002_yumeas_runway.acb');self.cover=self.add('music_jacket_2.png')
    def add(self,name,kind=None,cat='root',**kw):
        e=dict(id=cat+'/'+name,name=name,type=kind or name.rsplit('.',1)[1],size=128,resource_type=64,seed=1,checksum=2,label_crc=3,**kw);e['file']=file_key(e)
        self.db.execute('INSERT INTO resource VALUES(?,?,?,?,?,?)',(e['id'],name,e['type'],e['file'],e['size'],json.dumps(e)));return e
    def resolve(self,r,m=None):return cover_info(self.db,'resource',r,music_candidates=m)
    def test_three_families_and_inst(self):
        for r in (self.main,self.bgm,self.inst,self.runway):
            c,i=self.resolve(r);self.assertEqual(c,self.cover);self.assertEqual(i['parent_resource_id'],self.main['id']);self.assertFalse(i['runtime_verified']);self.assertEqual(references(self.db,'resource',r),([r['id']],[]))
    def test_padded_number_not_used(self):
        self.db.execute('DELETE FROM resource WHERE id=?',(self.cover['id'],));self.add('music_jacket_002.png');self.assertIsNone(self.resolve(self.main)[0])
    def test_duplicate_cover(self):
        self.add('MUSIC_JACKET_2.PNG','png','other');self.assertEqual(self.resolve(self.main)[1]['source'],'music_cover_ambiguous')
    def test_duplicate_audio_or_parent(self):
        self.add('002_yumeas.acb',cat='other');self.assertIsNone(self.resolve(self.main)[0]);self.assertIsNone(self.resolve(self.runway)[0])
    def test_missing_parent(self):
        self.db.execute('DELETE FROM resource WHERE id=?',(self.main['id'],));self.assertIsNone(self.resolve(self.bgm)[0]);self.assertIsNone(self.resolve(self.runway)[0])
    def test_invalid_key(self):
        self.db.execute('UPDATE resource SET payload=? WHERE id=?',(json.dumps(dict(self.cover,file='A'*26)),self.cover['id']));self.assertEqual(self.resolve(self.main)[1]['source'],'music_cover_invalid_candidate')
    def test_mismatch_audio_identity(self):
        self.assertIsNone(self.resolve(dict(self.main,id='fake'))[0]);self.assertIsNone(self.resolve(dict(self.main,size=999))[0])
    def test_other_families_unchanged(self):
        for name in ('900_dresso.acb','bgm_shinyrunway2025.acb','002_yumeas_01mano.acb','s01_01010000_00.acb','mv_002_yumeas.acb','002_yumeas.awb','002_yumeas_addcs.acb','000_test.acb'):
            self.assertIsNone(self.resolve(self.add(name))[0]);self.assertIsNone(request(self.add(name,cat='other')))
        self.assertEqual(self.resolve(self.cover)[0],self.cover)
    def test_batch_same_result_and_no_nonmusic_sql(self):
        records=[self.main,self.bgm,self.inst,self.runway];m=candidates(self.db,records);self.assertEqual([self.resolve(r,m) for r in records],[self.resolve(r) for r in records]);calls=[];self.db.set_trace_callback(calls.append);self.assertEqual(candidates(self.db,[self.cover]),{});self.assertEqual(calls,[])
    def test_read_only_and_fresh_mapping(self):
        self.db.commit();p=self.p/'catalog.db';before=p.read_bytes()
        with closing(connect(p)) as ro:self.assertEqual(cover_info(ro,'resource',self.runway)[0],self.cover)
        self.assertEqual(before,p.read_bytes());self.db.execute('DELETE FROM resource WHERE id=?',(self.cover['id'],));self.assertIsNone(self.resolve(self.runway)[0])
    def test_missing_local_cover_retry_and_shared_cache(self):
        buf=io.BytesIO();Image.new('RGB',(64,64),(17,33,61)).save(buf,format='PNG');data=buf.getvalue();e=dict(self.cover,size=len(data));e['file']=file_key(e);self.db.execute('UPDATE resource SET payload=?,file=?,size=? WHERE id=?',(json.dumps(e),e['file'],e['size'],e['id']));root=self.p/'D';root.mkdir();cache=PreviewCache(disk_folder=self.p/'thumbs');c=self.resolve(self.main)[0]
        with self.assertRaises(CacheError):cache.get(root,c)
        path=root/c['file'];path.write_bytes(data)
        with patch('scsp_lre.preview_cache.image_bytes',wraps=__import__('scsp_lre.cache_engine',fromlist=['image_bytes']).image_bytes) as dec:
            for r in (self.main,self.bgm,self.runway):self.assertEqual(Image.open(io.BytesIO(cache.get(root,self.resolve(r)[0]))).getpixel((0,0)),(17,33,61,255))
            self.assertEqual(dec.call_count,1)
        self.assertEqual(len(list((self.p/'thumbs').glob('*.png'))),1)

@unittest.skipUnless(os.environ.get('DISPLAY') or os.name=='nt','Requires display')
class MusicGUI(prior.PortraitFixture):
    wait=prior.PortraitGUI.wait
    tearDown=prior.PortraitGUI.tearDown
    def setUp(self):
        super().setUp();self.jacket=self.add('music_jacket_2.png',200,(17,33,61));self.banks=[]
        for i,name in enumerate(('002_yumeas.acb','002_yumeas_bgm.acb','002_yumeas_runway.acb','900_dresso.acb','bgm_shinyrunway2025.acb')):
            data=b'@UTF'+bytes(64);e=dict(id='root/raw/'+name,catalog='root/raw',name=name,type='acb',size=len(data),checksum=210+i,label_crc=211+i,seed=210+i,resource_type=64,dependencies=[],content_addresses=[]);e['file']=file_key(e);self.f.entries.append(e);self.banks.append(e);(self.root/e['file']).write_bytes(data)
        self.f.write();self.env=patch.dict(os.environ,{'LOCALAPPDATA':str(self.f.p/'settings')});self.env.start();self.addCleanup(self.env.stop)
        from scsp_lre.ui import App
        self.app=App();self.app.geometry('1450x920');self.app.cache.set_root(self.root);self.app.report_callback_exception=lambda typ,val,tb: (_ for _ in ()).throw(val);self.app.update();self.app._start_import(self.f.ip,self.f.master);self.wait();self.app._set_category('scope:audio');self.wait()
    def card_for(self,e):return next(w for w in self.app.card_widgets.values() if w['item']['record']['id']==e['id'])
    def test_card_detail_and_audio_identity(self):
        a=self.app
        for bank in self.banks[:3]:
            w=self.card_for(bank);self.assertIsNotNone(w['slot'].image);self.assertEqual(tuple(a.tk.call(str(w['slot'].image),'get',20,20)),(17,33,61));a._show_detail(w['item']);self.wait();self.assertIsNotNone(a.detail_preview.image);d=json.loads(a.detail_text.get('1.0','end'));self.assertEqual(d['资源 ID'],bank['id']);self.assertEqual(d['封面关联']['resource_id'],self.jacket['id']);self.assertEqual(a.current_item['record']['id'],bank['id'])
        for bank in self.banks[3:]:self.assertIsNone(self.card_for(bank)['slot'].image)
    def test_missing_cover_and_refresh(self):
        a=self.app;(self.root/self.jacket['file'][:2]/self.jacket['file']).unlink();a._refresh_local_status();self.wait();w=self.card_for(self.banks[0]);self.assertIsNone(w['slot'].image);self.assertEqual(a.canvas.itemcget(w['slot'].placeholder,'text'),'本地图片未缓存');a.local_only_var.set(True);a._apply_filters();self.wait();self.assertIn(self.banks[0]['id'],[it['record']['id'] for it in a.filtered_items])
