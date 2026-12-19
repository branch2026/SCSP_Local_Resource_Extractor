"""Read-only square portrait fallback; no real game pixels in fixtures."""
import json, os, sqlite3, unittest
from contextlib import closing
from unittest.mock import patch
import test_v027 as prior
from scsp_lre.integration import portrait_catalog, cover_info, connect, references
from scsp_lre.import_cache import cached_import

class SquareRules(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:');self.addCleanup(self.db.close)
        self.db.execute('CREATE TABLE resource(id TEXT PRIMARY KEY,name TEXT,type TEXT,payload TEXT)')
    def add(self,rid,name,typ='png'):
        self.db.execute('INSERT INTO resource VALUES(?,?,?,?)',(rid,name,typ,json.dumps(dict(id=rid,name=name,type=typ))))
    def test_all_eleven_and_no_special_owner_list(self):
        owners='78 79 80 81 83 84 85 86 87 88 89 42'.split()
        for o in owners:self.add(o,f'cb_icon_sq_7{o}001.png')
        self.db.commit();self.db.execute('PRAGMA query_only=ON')
        for o,c in portrait_catalog(self.db,owners).items():self.assertEqual([e['id'] for e in c],[o])
        e,info=cover_info(self.db,'character',{'character':'78'});self.assertEqual(e['id'],'78');self.assertFalse(info['runtime_verified']);self.assertEqual(references(self.db,'character',{'character':'78'}),([],[]))
    def test_original_candidates_take_precedence(self):
        for rid,name in [('a','phonechricon_01.png'),('b','ourstreamchricon_01.png'),('c','cb_icon_sq_701001.png'),('d','phonechricon_93.png'),('e','cb_icon_sq_793001.png')]:self.add(rid,name)
        p=portrait_catalog(self.db,['01','93','91']);self.assertEqual([x['id'] for x in p['01']],['a','b']);self.assertEqual([x['id'] for x in p['93']],['d']);self.assertEqual(p['91'],[])
    def test_reject_ambiguous_non_png_stand_wrong_suffix_and_invalid_owner(self):
        for rid,name,typ in [('a','cb_icon_sq_778001.png','png'),('b','cb_icon_sq_778001.png','png'),('c','cb_icon_sq_779001.png','jpg'),('d','cb_icon_stand_780001.png','png'),('e','cb_icon_sq_781002.png','png'),('f','cb_icon_sq_7101001.png','png'),('g','cb_icon_sq_783001.png.extra','png')]:self.add(rid,name,typ)
        p=portrait_catalog(self.db,['78','79','80','81','83','101','../78','７８']);self.assertEqual(p,{o:[] for o in ['78','79','80','81','83','101']})
    def test_empty_and_duplicate_owner(self):
        self.assertEqual(portrait_catalog(self.db,[]),{});self.add('a','cb_icon_sq_778001.png');self.assertEqual(len(portrait_catalog(self.db,['78','78'])['78']),1)

class CacheReuse(prior.PortraitFixture):
    def test_existing_cache_is_read_only_and_reused(self):
        self.f.c['characters']['78']='Example';self.f.c['profiles'].append(dict(code='78',name='Example',id=78,head_models=[]))
        sq=self.add('cb_icon_sq_778001.png',110,(120,180,220));self.f.write()
        path,report=cached_import(self.f.ip,self.f.master,self.f.p/'cache');self.assertFalse(report['persistent_cache_hit']);old=path.read_bytes()
        path2,report=cached_import(self.f.ip,self.f.master,self.f.p/'cache');self.assertEqual(path,path2);self.assertTrue(report['persistent_cache_hit'])
        with closing(connect(path2)) as db:self.assertEqual(portrait_catalog(db,['78'])['78'][0]['id'],sq['id'])
        self.assertEqual(path.read_bytes(),old)

@unittest.skipUnless(os.environ.get('DISPLAY') or os.name=='nt','Requires display')
class SquareGUI(prior.PortraitFixture):
    wait=prior.PortraitGUI.wait
    tearDown=prior.PortraitGUI.tearDown
    card=prior.PortraitGUI.card
    def setUp(self):
        super().setUp()
        for owner in ('78','91','93'):
            self.f.c['characters'][owner]='Example '+owner
            self.f.c['profiles'].append(dict(code=owner,name='Example '+owner,id=int(owner),head_models=[]))
        self.square=self.add('cb_icon_sq_778001.png',110,(120,180,220))
        self.add('cb_icon_sq_701001.png',111,(200,40,40));self.add('phonechricon_93.png',112,(10,20,30));self.add('cb_icon_sq_793001.png',113,(200,220,10))
        self.f.write();self.env=patch.dict(os.environ,{'LOCALAPPDATA':str(self.f.p/'settings')});self.env.start();self.addCleanup(self.env.stop)
        from scsp_lre.ui import App
        self.app=App();self.app.geometry('1450x920');self.app.cache.set_root(self.root);self.app.report_callback_exception=lambda typ,val,tb: (_ for _ in ()).throw(val);self.app.update();self.app._start_import(self.f.ip,self.f.master);self.wait();self.app._set_category('角色');self.wait()
    def test_card_detail_and_original_priority(self):
        a=self.app
        for owner,rgb in [('78',(120,180,220)),('01',(0,240,0)),('93',(10,20,30))]:
            im=self.card(owner)['slot'].image;self.assertIsNotNone(im);self.assertEqual(tuple(a.tk.call(str(im),'get',20,20)),rgb)
        self.assertIsNone(self.card('91')['slot'].image)
        a._show_detail(self.card('78')['item']);self.wait();self.assertEqual(a.category,'wardrobe');self.assertIsNotNone(a.detail_preview.image);self.assertEqual(json.loads(a.detail_text.get('1.0','end'))['实际显示头像'],self.square['id'])
    def test_local_filter_and_missing_image(self):
        a=self.app;a.local_only_var.set(True);a._apply_filters();self.wait();self.assertIn('78',[it['character'] for it in a.filtered_items]);self.assertNotIn('91',[it['character'] for it in a.filtered_items]);a.local_only_var.set(False);a._apply_filters();self.wait()
        (self.root/self.square['file'][:2]/self.square['file']).unlink();a._refresh_local_status();self.wait();slot=self.card('78')['slot'];self.assertIsNone(slot.image);self.assertEqual(a.canvas.itemcget(slot.placeholder,'text'),'本地图片未缓存')
