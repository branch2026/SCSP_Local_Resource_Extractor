import io,json,os,sys,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
from contextlib import closing
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'source'))
from PIL import Image
from scsp_lre.import_cache import cached_import
from scsp_lre.catalog_db import ContractError,build
from scsp_lre.integration import connect,rows
from scsp_lre.paged_query import QueryItems,count
from scsp_lre.preview_cache import PreviewCache
from scsp_lre.cache_engine import CacheError
from scsp_lre.ui import App
import test_catalog_db as fixture
import test_v021 as oldtests

class Persistence(unittest.TestCase):
    def setUp(self):
        self.f=fixture.Tests();self.f.setUp();self.addCleanup(self.f.tearDown);self.f.write();self.folder=self.f.p/'persistent'
    def test_explicit_repeat_reuses_database_without_build(self):
        p,r=cached_import(self.f.ip,None,self.folder);self.assertFalse(r['persistent_cache_hit'])
        with patch('scsp_lre.import_cache.build',side_effect=AssertionError('must not rebuild')):
            p2,r2=cached_import(self.f.ip,None,self.folder)
        self.assertEqual(p,p2);self.assertTrue(r2['persistent_cache_hit'])
    def test_master_reuse_and_source_change(self):
        p,_=cached_import(self.f.ip,None,self.folder);m,r=cached_import(self.f.ip,self.f.master,self.folder,p);self.assertTrue(r['index_snapshot_reused'])
        m2,r=cached_import(self.f.ip,self.f.master,self.folder,p);self.assertEqual(m,m2);self.assertTrue(r['persistent_cache_hit'])
        self.f.w['records'][0]['localized_name']='changed';self.f.write();m3,r=cached_import(self.f.ip,self.f.master,self.folder,p);self.assertNotEqual(m3,m);self.assertFalse(r['persistent_cache_hit'])
        self.f.w['resource_version']='bad';self.f.write();self.assertRaises(ContractError,cached_import,self.f.ip,self.f.master,self.folder,p)
        self.assertTrue(m.is_file());self.assertTrue(m3.is_file())
    def test_corrupt_database_rebuild(self):
        p,_=cached_import(self.f.ip,None,self.folder);p.write_bytes(b'broken');p2,r=cached_import(self.f.ip,None,self.folder);self.assertEqual(p,p2);self.assertFalse(r['persistent_cache_hit']);self.assertEqual(r['resources'],7)
    def test_changed_index_bytes_revalidated(self):
        p,_=cached_import(self.f.ip,None,self.folder);self.f.ip.write_bytes(self.f.ip.read_bytes()+b' ');p2,r=cached_import(self.f.ip,None,self.folder);self.assertNotEqual(p,p2);self.assertFalse(r['persistent_cache_hit']);self.assertRaisesRegex(ContractError,'SHA-256',cached_import,self.f.ip,self.f.master,self.folder,p2)
    def test_snapshot_master_does_not_reparse_index(self):
        p,_=cached_import(self.f.ip,None,self.folder)
        from scsp_lre import catalog_db
        real=catalog_db.load
        def guard(path):
            if Path(path)==self.f.ip:raise AssertionError('index JSON parsed')
            return real(path)
        with patch.object(catalog_db,'load',side_effect=guard):r=build(self.f.ip,self.f.master,self.f.db,index_snapshot=p)
        self.assertTrue(r['index_snapshot_reused'])
    def test_no_cache_inside_source(self):
        self.assertRaises(CacheError,cached_import,self.f.ip,self.f.master,self.f.master/'cache')
    def test_paged_queries_match_expected_and_are_stable(self):
        p,_=cached_import(self.f.ip,self.f.master,self.folder)
        with closing(connect(p)) as db:
            for cat,owner,q in [('all','',''),('模型/Prefab','',''),('wardrobe','',''),('dress','01',''),('sets','',''),('角色','02',''),('all','','hair')]:
                want=rows(db,cat,owner,q);n=count(db,cat,owner,q);actual=QueryItems(db,cat,owner,q,n,lambda db,cat,r,name:(r,name));self.assertEqual(n,len(want));self.assertEqual(actual[:2]+actual[2:],list(actual));self.assertCountEqual([json.dumps(x,sort_keys=True) for x in actual],[json.dumps(x,sort_keys=True) for x in want])

class DiskThumb(unittest.TestCase):
    setUp=oldtests.Cache.setUp
    def test_persistent_thumbnail_reuse_after_restart(self):
        folder=self.root.parent/(self.root.name+'-thumbs');self.addCleanup(lambda:__import__('shutil').rmtree(folder,ignore_errors=True));c=PreviewCache(disk_folder=folder);first=c.get(self.root,self.entry)
        with patch('scsp_lre.preview_cache.read_resource',side_effect=AssertionError('decoded twice')):self.assertEqual(PreviewCache(disk_folder=folder).get(self.root,self.entry),first)
    def test_disk_invalidated_when_source_changes(self):
        folder=self.root.parent/(self.root.name+'-thumbs');self.addCleanup(lambda:__import__('shutil').rmtree(folder,ignore_errors=True));a=PreviewCache(disk_folder=folder).get(self.root,self.entry);self.p.write_bytes(oldtests.png((110,20,30)));os.utime(self.p,ns=(self.p.stat().st_atime_ns,self.p.stat().st_mtime_ns+100000000));b=PreviewCache(disk_folder=folder).get(self.root,self.entry);self.assertNotEqual(a,b);self.p.unlink();self.assertRaises(CacheError,PreviewCache(disk_folder=folder).get,self.root,self.entry)
    def test_corrupt_thumbnail_regenerated(self):
        folder=self.root.parent/(self.root.name+'-thumbs');self.addCleanup(lambda:__import__('shutil').rmtree(folder,ignore_errors=True));a=PreviewCache(disk_folder=folder).get(self.root,self.entry);next(folder.glob('*.png')).write_bytes(b'corrupt');self.assertEqual(PreviewCache(disk_folder=folder).get(self.root,self.entry),a)

@unittest.skipUnless(os.environ.get('DISPLAY') or os.name=='nt','Requires graphical display')
class WindowTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.Tests();self.f.setUp();self.addCleanup(self.f.tearDown)
        self.f.entries.extend(fixture.entry('x',f'image-{i:04d}.prefab',i+100) for i in range(650));self.f.write()
        self.env=patch.dict(os.environ,{'LOCALAPPDATA':str(self.f.p/'settings')});self.env.start();self.addCleanup(self.env.stop)
        self.app=App();self.app.geometry('1320x720');self.app.cache.set_root(self.f.p/'D');self.app.report_callback_exception=lambda t,v,b: (_ for _ in ()).throw(v);self.app.update();self.app._load_index_async(str(self.f.ip));self.wait()
    def wait(self):
        until=time.monotonic()+15
        while time.monotonic()<until:
            a=self.app;a.update()
            if not(a._loading or a.filter_busy or a.page_busy or a.virtual_after or a.preview_pending or a.virtual_after or a.wheel_after or a.pending_filter):return
            time.sleep(.01)
        self.fail('GUI timed out')
    def tearDown(self):
        if getattr(self,'app',None):self.wait();self.app._on_close()
    def test_real_image_geometry_portrait_landscape(self):
        a=self.app;it=a.filtered_items[0];a._show_detail(it);w=a.card_widgets[it['key']]['slot'];d=a.detail_preview
        a.update();cover=a.canvas.coords(w.cover);before=(cover[3]-cover[1],d.winfo_height());self.assertGreaterEqual(before[0],110);self.assertGreaterEqual(before[1],200)
        for size in [(160,320),(320,160)]:
            out=io.BytesIO();Image.new('RGB',size,'red').save(out,format='PNG');data=out.getvalue()
            for target in ('card','detail'):
                a._show_preview_image(io.BytesIO(data),it['key'],target);a.update();photo=w.image if target=='card' else d.image
                width,height=(cover[2]-cover[0],cover[3]-cover[1]) if target=='card' else (d.winfo_width(),d.winfo_height())
                self.assertLessEqual(photo.height(),height);self.assertLessEqual(photo.width(),width);self.assertAlmostEqual(photo.width()/photo.height(),size[0]/size[1],delta=.03)
        self.assertEqual(a.canvas.coords(w.cover),cover);self.assertEqual(d.winfo_height(),before[1])
    def test_independent_wheel_even_when_focus_elsewhere(self):
        a=self.app;a.detail_text.configure(state='normal');a.detail_text.insert('1.0','line\n'*300);a.detail_text.configure(state='disabled');a.update()
        a.canvas.yview_moveto(.2);a.sidebar_canvas.yview_moveto(0);a.detail_text.yview_moveto(0);self.wait()
        def positions():return tuple(w.yview()[0] for w in (a.sidebar_canvas,a.canvas,a.detail_text))
        def wheel(widget,delta=-120):
            # Event delivered to a different widget; actual pointer target is via root coordinates.
            a.search_entry.event_generate('<MouseWheel>',delta=delta,rootx=widget.winfo_rootx()+5,rooty=widget.winfo_rooty()+5);self.wait()
        for index,widget in enumerate((a.sidebar_canvas,a.canvas,a.detail_text)):
            before=positions();wheel(widget);after=positions();self.assertGreater(after[index],before[index],(index,before,after));self.assertEqual([before[i] for i in range(3) if i!=index],[after[i] for i in range(3) if i!=index])
        self.assertFalse(a.bind_all('<MouseWheel>'))
    def test_virtual_scroll_retains_selection_and_bounds_widgets(self):
        a=self.app;it=a.filtered_items[0];a._toggle_selected(it['key'],True,it);n=len(a.filtered_items)
        for f in [.2,.6,1]:
            a.canvas.yview_moveto(f);self.wait();self.assertLess(len(a.card_widgets),60);self.assertFalse(a.canvas.winfo_children());self.assertLessEqual(len(a.canvas.find_withtag('resource-card')),9*(len(a.card_widgets)+2*a.columns))
        self.assertEqual(a.window_range[1],n);a.canvas.yview_moveto(0);self.wait();self.assertIn(it['key'],a.selected);self.assertTrue(a.card_widgets[it['key']]['slot'].checked);self.assertEqual(a.window_range[0],0)
    def test_restart_requires_manual_import_then_hits_cache(self):
        a=self.app;self.assertFalse(a.index['persistent_cache_hit']);a._on_close();self.app=App();self.app.cache.set_root(self.f.p/'D');self.app.update();self.assertIsNone(self.app.db);self.app._load_index_async(str(self.f.ip));self.wait();self.assertTrue(self.app.index['persistent_cache_hit'])
