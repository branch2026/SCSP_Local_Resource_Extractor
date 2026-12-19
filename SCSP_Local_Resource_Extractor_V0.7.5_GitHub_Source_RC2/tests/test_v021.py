import io, json, os, sqlite3, sys, tempfile, unittest
from pathlib import Path
from types import SimpleNamespace as NS
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'source'))
from PIL import Image
from scsp_lre.cache_engine import image_bytes, CacheError
from scsp_lre.preview_cache import PreviewCache
from scsp_lre.catalog_db import build, ContractError
from scsp_lre.integration import connect, rows
from scsp_lre.ui import App
from test_cache_engine import fixture_bundle,entry
import test_catalog_db as fixture

def obj(typ,name,color=(0,0,0),size=(3,4)):
    return NS(type=NS(name=typ),read=lambda:NS(m_Name=name,image=Image.new('RGB',size,color)))

def png(color):
    f=io.BytesIO();Image.new('RGB',(4,4),color).save(f,format='PNG',compress_level=0);return f.getvalue()

class ImageSelection(unittest.TestCase):
    def extract(self,objects,container=None):
        env=NS(objects=objects,container=container or {})
        data=image_bytes(fixture_bundle(),{'name':'product_icon_24_0001001.png','type':'png'},lambda _:env)
        with Image.open(io.BytesIO(data)) as im:return im.size,im.getpixel((0,0))
    def test_same_named_sprite_beats_texture(self):
        n='product_icon_24_0001001';self.assertEqual(self.extract([obj('Texture2D',n,size=(20,20)),obj('Sprite',n+'.png',(255,0,0))]),((3,4),(255,0,0,255)))
    def test_exact_container_path(self):
        a=obj('Texture2D','generic');b=obj('Sprite','generic',(0,255,0));self.assertEqual(self.extract([a,b],{'assets/icons/product_icon_24_0001001.png':NS(get_obj=lambda:b)}),((3,4),(0,255,0,255)))
    def test_distinct_exact_sprites_are_not_arbitrary(self):
        n='product_icon_24_0001001';self.assertRaisesRegex(CacheError,'ambiguous.*2 objects',self.extract,[obj('Sprite',n),obj('Sprite',n)])
    def test_unrelated_sprites_not_preferred(self):
        self.assertRaisesRegex(CacheError,'ambiguous',self.extract,[obj('Texture2D','a'),obj('Sprite','b')])
    def test_sprite_with_verified_backing_texture(self):
        tex=obj('Texture2D','atlas',size=(20,20));sprite=NS(type=NS(name='Sprite'),read=lambda:NS(m_Name='generic',image=Image.new('RGB',(3,4),(0,0,255)),m_RD=NS(texture=NS(get_obj=lambda:tex))))
        self.assertEqual(self.extract([tex,sprite]),((3,4),(0,0,255,255)))
        self.assertRaisesRegex(CacheError,'ambiguous',self.extract,[tex,sprite,obj('Texture2D','unrelated')])
    def test_diagnostic_includes_object_names(self):
        self.assertRaisesRegex(CacheError,'Texture2D:a.*Sprite:b',self.extract,[obj('Texture2D','a'),obj('Sprite','b')])

class Cache(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name);self.raw=png((10,20,30));self.entry=entry(self.raw,64);self.p=self.root/self.entry['file'][:2]/self.entry['file'];self.p.parent.mkdir();self.p.write_bytes(self.raw)
    def test_concurrent_card_detail_decode_once(self):
        from scsp_lre import preview_cache as pc
        c=PreviewCache()
        with patch.object(pc,'image_bytes',wraps=pc.image_bytes) as f,ThreadPoolExecutor(max_workers=4) as pool:
            data=list(pool.map(lambda _:c.get(self.root,self.entry),range(8)))
            self.assertEqual(f.call_count,1);self.assertTrue(all(x==data[0] for x in data))
    def test_invalidates_on_change(self):
        c=PreviewCache();a=c.get(self.root,self.entry);self.p.write_bytes(png((100,120,130)));os.utime(self.p,ns=(self.p.stat().st_atime_ns,self.p.stat().st_mtime_ns+10000000));b=c.get(self.root,self.entry);self.assertNotEqual(a,b);self.p.unlink();self.assertRaises(CacheError,c.get,self.root,self.entry)
    def test_failed_reads_not_cached(self):
        c=PreviewCache();self.p.unlink();self.assertRaises(CacheError,c.get,self.root,self.entry);self.p.write_bytes(self.raw);self.assertTrue(c.get(self.root,self.entry))
    def test_cache_bound_and_clear(self):
        c=PreviewCache(max_bytes=1);c.get(self.root,self.entry);self.assertEqual(len(c._data),0);c=PreviewCache();c.get(self.root,self.entry);c.clear();self.assertEqual((len(c._data),c._size),(0,0))

class Snapshot(unittest.TestCase):
    def setUp(self):self.f=fixture.Tests();self.f.setUp();self.addCleanup(self.f.tearDown);self.f.write();self.snapshot=self.f.p/'index-only.sqlite';build(self.f.ip,None,self.snapshot)
    def test_reuse_and_identical_data(self):
        actual=build(self.f.ip,self.f.master,self.f.db,index_snapshot=self.snapshot);self.assertTrue(actual['index_snapshot_reused']);full=self.f.p/'full.sqlite';expected=build(self.f.ip,self.f.master,full);self.assertEqual(actual['dependencies'],expected['dependencies']);self.assertEqual(actual['category_counts'],expected['category_counts'])
        with closing(connect(self.f.db)) as a,closing(connect(full)) as b,closing(connect(self.snapshot)) as old:
            for table in ('resource','dependency','wardrobe','outfit','outfit_link','asset_ref'):
                self.assertEqual(list(a.execute('SELECT * FROM '+table)),list(b.execute('SELECT * FROM '+table)))
            self.assertEqual(len(rows(old,'wardrobe')),0)
    def test_changed_index_cannot_reuse(self):
        self.f.ip.write_bytes(self.f.ip.read_bytes()+b' ')
        import hashlib
        self.f.m['index_sha256']=hashlib.sha256(self.f.ip.read_bytes()).hexdigest();(self.f.master/'export-manifest.json').write_text(json.dumps(self.f.m))
        report=build(self.f.ip,self.f.master,self.f.db,index_snapshot=self.snapshot);self.assertFalse(report['index_snapshot_reused'])
    def test_bad_master_keeps_snapshot_unchanged(self):
        before=self.snapshot.read_bytes();self.f.w['resource_version']='wrong';self.f.write();self.assertRaises(ContractError,build,self.f.ip,self.f.master,self.f.db,index_snapshot=self.snapshot);self.assertEqual(self.snapshot.read_bytes(),before)

@unittest.skipUnless(os.environ.get('DISPLAY') or os.name=='nt','Requires graphical display')
class Button(unittest.TestCase):
    def test_rightmost_button_opens_current_export_folder(self):
        from tkinter import messagebox
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,{'LOCALAPPDATA':tmp}),patch.object(messagebox,'showerror') as err:
            app=App()
            try:
                app.cache.set_root(Path(tmp)/'D');app.output_root=Path(tmp)/'exports with spaces';app.update()
                def walk(w):
                    for c in w.winfo_children():
                        yield c;yield from walk(c)
                b=next(w for w in walk(app) if 'button' in w.winfo_class().lower() and w.cget('text')=='打开导出目录')
                self.assertIs(b.master.pack_slaves()[-1],b)
                if os.name=='nt':
                    with patch('os.startfile') as op:b.invoke();op.assert_called_once_with(str(app.output_root.resolve()))
                else:
                    with patch('scsp_lre.ui.subprocess.Popen') as op:b.invoke();op.assert_called_once_with(['open' if sys.platform=='darwin' else 'xdg-open',str(app.output_root.resolve())])
                self.assertTrue(app.output_root.is_dir());err.assert_not_called()
                app.output_root=Path(tmp)/'D'/'unsafe';b.invoke();err.assert_called_once();self.assertFalse(app.output_root.exists())
            finally:app._on_close()
