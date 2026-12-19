"""Portrait candidates and production Canvas/preview integration. Generated images only."""
import io, json, os, time, unittest
from contextlib import closing
from unittest.mock import patch
from PIL import Image
import test_catalog_db as fixture
from scsp_lre.catalog_db import file_key
from scsp_lre.integration import connect, portrait_catalog, cover_info, references, rows

class PortraitFixture(unittest.TestCase):
    def setUp(self):
        self.f=fixture.Tests();self.f.setUp();self.addCleanup(self.f.tearDown)
        self.root=self.f.p/'D';self.root.mkdir();self.images={}
        self.first=self.add('phonechricon_01.png',100,(240,0,0),cache=False)
        self.second=self.add('ourstreamchricon_01.png',101,(0,240,0))
        self.other=self.add('phonechricon_02.png',102,(0,0,240))
        self.add('phonechricon_101.png',103,(200,200,0))
        self.add('chain_profile_bg_01.png',104,(200,0,200))
        self.f.w['records'][0].update(icon=self.first['id'],icon_hash=self.first['file'])
    def add(self,name,seed,rgb,cache=True,catalog='root/assetbundles'):
        stream=io.BytesIO();Image.new('RGB',(64,64),rgb).save(stream,format='PNG');data=stream.getvalue()
        e=dict(id=catalog+'/'+name,catalog=catalog,name=name,type='png',size=len(data),checksum=seed,label_crc=seed+1,seed=seed,resource_type=64,dependencies=[],content_addresses=[]);e['file']=file_key(e);self.f.entries.append(e);self.images[e['id']]=data
        if cache:
            p=self.root/e['file'][:2]/e['file'];p.parent.mkdir(exist_ok=True);p.write_bytes(data)
        return e

class PortraitTests(PortraitFixture):
    def test_exact_owner_order_and_no_background(self):
        self.f.run_build()
        with closing(connect(self.f.db)) as db:
            p=portrait_catalog(db,['01','02','10','101','../01','90']);self.assertEqual([e['id'] for e in p['01']],[self.first['id'],self.second['id']]);self.assertEqual([e['id'] for e in p['02']],[self.other['id']]);self.assertEqual(p['10'],[]);self.assertNotIn('../01',p);self.assertEqual(len(p['101']),1)
    def test_ambiguous_family_is_skipped_not_first_row(self):
        self.add('phonechricon_01.png',106,(0,0,0),catalog='other');self.f.run_build()
        with closing(connect(self.f.db)) as db:
            e,info=cover_info(db,'character',{'character':'01'});self.assertEqual(e['id'],self.second['id']);self.assertEqual(info['candidate_ids'],[self.second['id']]);self.assertFalse(info['runtime_verified'])
    def test_set_proxy_and_missing_wardrobe_evidence(self):
        self.f.run_build()
        with closing(connect(self.f.db)) as db:
            dress=rows(db,'dress','01')[0][0];e,info=cover_info(db,'wardrobe',dress);self.assertEqual(e['id'],self.first['id']);self.assertEqual(info['source'],'master_icon')
            e,info=cover_info(db,'wardrobe',rows(db,'dress','02')[0][0]);self.assertIsNone(e);self.assertEqual(info['source'],'no_icon_mapping')
            e,info=cover_info(db,'set',rows(db,'sets')[0][0]);self.assertEqual(e['id'],self.first['id']);self.assertTrue(info['set_preview_is_dress_proxy'])
            self.assertEqual(references(db,'character',{'character':'01'}),([],[]))

@unittest.skipUnless(os.environ.get('DISPLAY') or os.name=='nt','Requires display')
class PortraitGUI(PortraitFixture):
    def setUp(self):
        super().setUp();self.f.write();self.env=patch.dict(os.environ,{'LOCALAPPDATA':str(self.f.p/'settings')});self.env.start();self.addCleanup(self.env.stop)
        from scsp_lre.ui import App
        self.app=App();self.app.geometry('1450x920');self.app.cache.set_root(self.root);self.app.report_callback_exception=lambda typ,val,tb: (_ for _ in ()).throw(val);self.app.update();self.app._start_import(self.f.ip,self.f.master);self.wait();self.app._set_category('角色');self.wait()
    def wait(self):
        a=self.app;end=time.monotonic()+15
        while time.monotonic()<end:
            a.update()
            if not(a._loading or a.filter_busy or a.page_busy or a.virtual_after or a.preview_pending or a.pending_filter or a.wheel_after):return
            time.sleep(.01)
        self.fail('GUI timeout')
    def tearDown(self):
        if getattr(self,'app',None):self.wait();self.app._on_close()
    def card(self,owner):return next(w for w in self.app.card_widgets.values() if w['item']['character']==owner)
    def test_missing_first_candidate_and_owner_filter_detail(self):
        a=self.app;w=self.card('01');self.assertIsNotNone(w['slot'].image);self.assertEqual(tuple(a.tk.call(str(w['slot'].image),'get',20,20)),(0,240,0));self.assertEqual(tuple(a.tk.call(str(self.card('02')['slot'].image),'get',20,20)),(0,0,240));a._show_detail(w['item']);self.wait();self.assertEqual(a.category,'wardrobe');self.assertTrue(all(it['character']=='01' for it in a.filtered_items));self.assertIsNotNone(a.detail_preview.image);data=json.loads(a.detail_text.get('1.0','end'));self.assertEqual(data['实际显示头像'],self.second['id']);self.assertIn('head_models',data['主数据资料'])
    def test_corrupt_first_candidate_and_local_filter(self):
        a=self.app;p=self.root/self.first['file'][:2]/self.first['file'];p.parent.mkdir(exist_ok=True);p.write_bytes(b'x'*self.first['size']);a._refresh_local_status();self.wait();self.assertEqual(tuple(a.tk.call(str(self.card('01')['slot'].image),'get',20,20)),(0,240,0));(self.root/self.other['file'][:2]/self.other['file']).unlink();a.local_only_var.set(True);a._apply_filters();self.wait();self.assertEqual([it['character'] for it in a.filtered_items],['01'])
    def test_all_missing_distinct_placeholder(self):
        a=self.app;(self.root/self.second['file'][:2]/self.second['file']).unlink();a._refresh_local_status();self.wait();slot=self.card('01')['slot'];self.assertIsNone(slot.image);self.assertEqual(a.canvas.itemcget(slot.placeholder,'text'),'本地图片未缓存');self.assertIsNotNone(self.card('02')['slot'].image)
