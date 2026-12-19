"""V0.7.3 read-only image family classification and original GUI filter slot."""
import hashlib, os, sqlite3, sys, tempfile, time, unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'source'))
from scsp_lre.image_categories import ALL_IMAGES, IMAGE_CATEGORIES, build_image_groups, image_choices, image_subtype
from scsp_lre.paged_query import count, QueryItems, sorted_image_ids
from scsp_lre.integration import connect
from scsp_lre.import_cache import REVISION
from scsp_lre.core import classify_type

class Categories(unittest.TestCase):
    def test_all_family_rules(self):
        pairs=[('chr_211003.png','portrait'),('pi_icon_rect_101001.png','p_card'),('sc_icon_sq_111001.png','s_card'),('cb_icon_stand_787001.png','character_icon'),('lesson_skillcutin_chara_321004.png','skill_cutin'),('producecard_picture_07001a.png','produce_card'),('t2d_adv_still_328001_col.png','story_still'),('thumb_abc.png','story_thumb'),('music_jacket_shinyrunway.png','music_jacket'),('music_background_0.png','music_background'),('folder/sd_dress_01.png','dress'),('folder\\sd_acce_01.png','accessory'),('x/03_hair_01_col.png','hair'),('x/01_eye_high.png','face_eye'),('bodyshade_00.png','skin'),('t_stage_00.png','stage'),('t2d_bgmodel_01.png','background'),('shop_product_icon_01.png','product'),('achievementicon_1.png','achievement'),('eff_ui_grd_01.png','effect'),('icon_time_1.png','ui'),('new_2027.png','other')]
        self.assertEqual(len(IMAGE_CATEGORIES),22)
        for name,key in pairs:
            with self.subTest(name=name):self.assertEqual(image_subtype(name.upper()),key)
        self.assertEqual({key for _,key in pairs},{key for key,_ in IMAGE_CATEGORIES})
    def test_negative_cases_and_path_identity(self):
        for name in ('music_type_icon_1.png','prefix_notdress_1.png','chr_unknown.png','producecard_picture_1c.png','dress_foo/unknown.png'):
            self.assertEqual(image_subtype(name),'other')
        self.assertEqual(image_subtype('dir/producecard_picture_07001b.png'),'produce_card')
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.path=Path(self.tmp.name)/'db.sqlite'
        with closing(sqlite3.connect(self.path)) as db:
            db.execute('CREATE TABLE resource(id TEXT PRIMARY KEY,name TEXT,type TEXT,file TEXT,size INTEGER,category TEXT)')
            rows=[('a/chr_1.png','a/chr_1.png','png','FILEA',1,'图片/贴图'),('b/chr_1.png','b/chr_1.png','png','FILEB',2,'图片/贴图'),('x/music_jacket_1.png','music_jacket_1.png','png','FILEC',3,'图片/贴图'),('x/unknown.png','unknown.png','png','FILED',4,'图片/贴图'),('x/chr_3.prefab','chr_3.prefab','prefab','FILEE',5,'模型/Prefab')]
            db.executemany('INSERT INTO resource VALUES(?,?,?,?,?,?)',rows);db.commit()
        self.old=self.path.read_bytes();self.db=connect(self.path);self.addCleanup(self.db.close)
    def test_readonly_counts_and_duplicate_basenames(self):
        groups=build_image_groups(self.db);self.assertEqual(groups['portrait'],('a/chr_1.png','b/chr_1.png'));self.assertEqual(sum(map(len,groups.values())),4);self.assertEqual(groups['other'],('x/unknown.png',));self.assertEqual(len(image_choices(groups)),23);self.assertIn('角色立绘 · 2',image_choices(groups));self.assertEqual(self.path.read_bytes(),self.old);self.assertEqual(REVISION,'v030-semantic-3')
    def test_query_search_order_and_pages(self):
        ids=build_image_groups(self.db)['portrait'];opts=dict(image_ids=ids)
        self.assertEqual(count(self.db,'图片/贴图',**opts),2)
        self.assertEqual(count(self.db,'图片/贴图',query='FILEB',**opts),1)
        self.assertEqual(count(self.db,'图片/贴图',query='music_jacket',**opts),0)
        ordered=sorted_image_ids(self.db,**opts);self.assertEqual(ordered,ids)
        q=QueryItems(self.db,'图片/贴图','','',2,lambda d,c,r,n:r,ordered_ids=ordered,**opts)
        self.assertEqual([r['id'] for r in q[:1]+q[1:]],list(ids));self.assertEqual(q[-1]['file'],'FILEB')
        self.assertEqual([r['id'] for r in QueryItems(self.db,'图片/贴图','','',2,lambda d,c,r,n:r,**opts)],list(ids))
    def test_empty_and_other_category_scope(self):
        self.assertEqual(count(self.db,'图片/贴图',image_ids=()),0)
        self.assertEqual(count(self.db,'图片/贴图'),4)
        self.assertEqual(count(self.db,'模型/Prefab',image_ids=()),1)
        self.assertEqual(count(self.db,'图片/贴图',image_ids=('x/chr_3.prefab',)),0)
    def test_large_group_uses_bound_json(self):
        self.assertEqual(count(self.db,'图片/贴图',image_ids=tuple(str(i) for i in range(20000))+('a/chr_1.png',)),1)

@unittest.skipUnless(os.environ.get('DISPLAY') or os.name=='nt','GUI required')
class ImageCategoryGUI(unittest.TestCase):
    def test_gui_filter_search_local_selection_reimport_and_restore(self):
        from scsp_lre.ui import App
        from tkinter import messagebox
        import test_catalog_db as fixture
        f=fixture.Tests();f.setUp();self.addCleanup(f.tearDown)
        entries=[]
        for i,name in enumerate(['a/chr_1.png','b/chr_1.png','music_jacket_1.png','unknown.png']):
            e=fixture.entry('root',name,800+i);e.update(type='png',resource_type=64,seed=11);e['file']=fixture.file_key(e);f.entries.append(e);entries.append(e)
        f.write();root=f.p/'D';root.mkdir();e=entries[0];path=root/e['file'][:2]/e['file'];path.parent.mkdir();path.write_bytes(b'x'*e['size'])
        with patch.dict(os.environ,{'LOCALAPPDATA':str(f.p/'settings')}),patch.object(messagebox,'showerror') as error:
            a=App();a.geometry('1920x1080');a.cache.set_root(root);a.update()
            def wait():
                end=time.monotonic()+15
                while time.monotonic()<end:
                    a.update()
                    if not(a._loading or a.filter_busy or a.page_busy or a.virtual_after or a.preview_pending or a.pending_filter):return
                    time.sleep(.01)
                self.fail(a.footer_var.get())
            def choose(key):
                a.image_subtype_var.set(next(k for k,v in a.image_subtype_choice.items() if v==key));a._apply_filters();wait()
            def ids():return [it['record']['id'] for it in a.filtered_items]
            try:
                a._start_import(f.ip,f.master);wait();a.character_var.set('01  A');a._set_category('图片/贴图');wait()
                self.assertEqual(len(a.character_combo['values']),23);self.assertEqual(a.character_combo.get(),ALL_IMAGES);self.assertEqual(ids(),[e['id'] for e in entries]);old=a.db_path.read_bytes()
                choose('portrait');self.assertEqual(ids(),[e['id'] for e in entries[:2]]);self.assertIsNotNone(a.filtered_items.ordered_ids)
                a._select_all_visible();self.assertEqual(len(a.selected),2)
                a.search_var.set('b/chr');a._apply_filters();wait();self.assertEqual(ids(),[entries[1]['id']]);a.search_var.set('');a.local_only_var.set(True);a._apply_filters();wait();self.assertEqual(ids(),[entries[0]['id']]);a.local_only_var.set(False)
                choose('music_jacket');self.assertEqual(ids(),[entries[2]['id']]);a._select_all_visible();self.assertEqual(len(a.selected),3)
                a._show_detail(a.filtered_items[0]);wait();self.assertIn('图片分类依据',a.detail_text.get('1.0','end'))
                choose('produce_card');self.assertEqual(ids(),[])
                a._set_category('sets');wait();self.assertEqual(a.character_combo.get(),'01  A');self.assertIn('02  B',a.character_combo['values'])
                a._set_category('all');wait();self.assertFalse(a.character_combo.winfo_ismapped());a._set_category('图片/贴图');wait();self.assertIn('producecard_picture',a.character_combo.get());self.assertEqual(a.db_path.read_bytes(),old)
                a._start_import(f.ip,f.master);wait();self.assertTrue(a.index['persistent_cache_hit']);self.assertEqual(a.character_combo.get(),ALL_IMAGES);self.assertEqual(ids(),[e['id'] for e in entries]);self.assertEqual(a.db_path.read_bytes(),old)
                # Reimport a changed catalog: dynamic counts, no stale IDs.
                f.entries.remove(entries[1]);f.write();a._start_import(f.ip,f.master);wait();self.assertIn('角色立绘 · 1',a.character_combo['values']);choose('portrait');self.assertEqual(ids(),[entries[0]['id']]);error.assert_not_called()
            finally:a._on_close()

    def test_png_confirm_exact_text(self):
        from scsp_lre.ui import App
        from tkinter import messagebox
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,{'LOCALAPPDATA':tmp}):
            a=App();a.update()
            try:
                a._set_category('图片/贴图');a.cache.set_root(Path(tmp));a.db_path=Path(tmp)/'unused';a.db=sqlite3.connect(':memory:')
                with patch('scsp_lre.image_job.image_ids',return_value=['one']),patch.object(messagebox,'askyesno',return_value=False) as ask:
                    a._export_images([{}]);ask.assert_called_once_with('PNG 导出确认','导出 1 张原分辨率 PNG？保留透明通道、原始资源及解码文件。');self.assertFalse(a.exporting)
            finally:a._on_close()
