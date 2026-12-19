import os,sys,time,unittest
from pathlib import Path
from contextlib import closing
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'source'))
from scsp_lre.paged_query import QueryItems,count,sorted_resource_ids
from scsp_lre.integration import connect
from scsp_lre.navigation import GROUPS
from scsp_lre.ui_layout import CATEGORIES
from scsp_lre.ui import App
from scsp_lre import semantic
import test_v030 as f

class Filters(unittest.TestCase):
    def setUp(self):
        f.Fixture.setUp(self)
        import test_catalog_db as fixture
        for i,name in enumerate(['m_head_02.prefab','m_hair_01_001_00000.prefab','m_hair_01_001_12345.prefab','m_hair_02_001_00000.prefab']):
            self.f.entries.append(fixture.entry('root',name,150+i))
        self.f.write()
    def load(self):return f.Fixture.load(self)
    def test_every_category_once(self):
        keys=['all']+[k for _,g,_ in GROUPS for k in g]
        self.assertCountEqual(keys,[k for k,_ in CATEGORIES]);self.assertEqual(len(keys),len(set(keys)))
    def test_all_filter_combinations(self):
        p,_=self.load()
        with closing(connect(p)) as db:
            opts=dict(semantic_category='hair',file_type='prefab',sort='name')
            n=count(db,'all','01','',**opts);self.assertEqual(n,2)
            a=QueryItems(db,'all','01','',n,lambda d,c,r,n:r,**opts)
            self.assertEqual([x['name'] for x in a],['m_hair_01_001_00000.prefab','m_hair_01_001_12345.prefab'])
            self.assertEqual(count(db,'all','02','',**opts),1)
            self.assertEqual(count(db,'all','01','12345',**opts),1)
            self.assertEqual(count(db,'all','01','',**{**opts,'file_type':'anim'}),0)
            self.assertEqual(count(db,'all','01','',sort='name'),3)
    def test_all_sort_across_pages(self):
        p,_=self.load()
        with closing(connect(p)) as db:
            for sort in ('name','size'):
                n=count(db,'all',sort=sort);self.assertEqual(n,len(self.f.entries))
                q=QueryItems(db,'all','','',n,lambda d,c,r,n:r,sort=sort)
                expect=sorted(self.f.entries,key=lambda x:(x['name'].lower(),x['id']) if sort=='name' else (-x['size'],x['name'].lower(),x['id']))
                self.assertEqual([x['id'] for x in q[:3]+q[3:10]+q[10:]],[x['id'] for x in expect]);self.assertEqual(list(q),q[:])
    def test_ordered_id_windows(self):
        p,_=self.load()
        with closing(connect(p)) as db:
            for sort in ('name','size'):
                ids=sorted_resource_ids(db,sort=sort);n=len(ids)
                a=QueryItems(db,'all','','',n,lambda d,c,r,n:r,sort=sort,ordered_ids=ids)
                b=QueryItems(db,'all','','',n,lambda d,c,r,n:r,sort=sort)
                self.assertEqual(a[:3]+a[3:],list(b));self.assertEqual(list(a),list(b));self.assertEqual(a[-1],b[-1])
    def test_semantic_display_name_search(self):
        p,_=self.load()
        with closing(connect(p)) as db:self.assertEqual(count(db,'all',query='歌曲测试',semantic_category='scene_mv',sort='name'),1)
    def test_all_options_do_not_affect_other_categories(self):
        p,_=self.load()
        with closing(connect(p)) as db:self.assertEqual(count(db,'dress',sort='size',file_type='nonexistent',semantic_category='audio'),count(db,'dress'))

@unittest.skipUnless(os.environ.get('DISPLAY') or os.name=='nt','GUI required')
class Gui(unittest.TestCase):
    setUp=Filters.setUp
    def test_navigation_and_four_filters(self):
        with patch.dict(os.environ,{'LOCALAPPDATA':str(self.f.p/'settings')}):
            a=App();a.geometry('1120x720');a.update()
            def wait():
                end=time.monotonic()+15
                while time.monotonic()<end:
                    a.update()
                    if not(a._loading or a.filter_busy or a.page_busy or a.virtual_after or a.preview_pending or a.pending_filter):return
                    time.sleep(.01)
                self.fail(a.footer_var.get())
            try:
                a._start_import(self.f.ip,self.f.master);wait()
                self.assertFalse(a.category_groups['原始资源']['expanded']);a.category_groups['原始资源']['header'].invoke();a.update();self.assertTrue(a.category_buttons['图片/贴图'].winfo_ismapped());a.category_groups['原始资源']['header'].invoke();a.update();self.assertFalse(a.category_buttons['图片/贴图'].winfo_ismapped())
                a.category_buttons['all'].invoke();wait();self.assertTrue(a.all_filter_row.winfo_ismapped());self.assertFalse(a.character_combo.winfo_ismapped());self.assertEqual(a.character_var.get(),'所有角色编号');self.assertEqual(len(a.all_category_choice),len(semantic.tax.CATEGORY_INFO)+1)
                self.assertIn('prefab',a.all_type_choice.values());self.assertIn('01  A',a.all_owner_combo.cget('values'))
                for w in a.all_combos:
                    self.assertGreater(w.winfo_width(),60);self.assertLessEqual(w.winfo_rootx()+w.winfo_width(),a.toolbar.winfo_rootx()+a.toolbar.winfo_width())
                for w,_ in a.toolbar_original:
                    if w!=a.character_combo:self.assertTrue(w.winfo_ismapped())
                a.all_category_var.set(next(k for k,v in a.all_category_choice.items() if v=='hair'));a.all_type_var.set(next(k for k,v in a.all_type_choice.items() if v=='prefab'));a.character_var.set('01  A');a.all_sort_var.set('体积从大到小');a._apply_filters();wait()
                self.assertEqual([x['record']['name'] for x in a.filtered_items],['m_hair_01_001_12345.prefab','m_hair_01_001_00000.prefab']);self.assertTrue(all(w['item']['record']['name'].startswith('m_hair_01_') for w in a.card_widgets.values()));self.assertIsNotNone(a.filtered_items.ordered_ids)
                a.geometry('1920x1080');a.update();a._set_category('sets');wait();self.assertFalse(a.all_filter_row.winfo_ismapped());self.assertTrue(a.character_combo.winfo_ismapped());self.assertTrue(a.include_set_head_check.winfo_ismapped());self.assertEqual(a.character_var.get(),'01  A')
                a._set_category('scope:motion');wait();self.assertTrue(a.semantic_bar.winfo_ismapped());a._set_category('all');wait();self.assertFalse(a.semantic_bar.winfo_ismapped());self.assertEqual(len(a.filtered_items),2)
            finally:a._on_close()
