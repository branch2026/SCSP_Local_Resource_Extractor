import sys, tempfile, unittest, json, io, os, time, hashlib
from pathlib import Path
from contextlib import closing
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'source'))
from scsp_lre.catalog_db import build,file_key
from scsp_lre.integration import connect,rows,references,icon,item_key,cache_status
from scsp_lre.cache_engine import closure
import test_catalog_db as fixture

class Integration(unittest.TestCase):
    def setUp(self):
        self.f=fixture.Tests();self.f.setUp();self.addCleanup(self.f.tearDown)
        from PIL import Image
        out=io.BytesIO();Image.new('RGB',(4,4),(64,128,200)).save(out,format='PNG');self.png=out.getvalue()
        e=dict(id='b/icon.png',catalog='b',name='icon.png',type='png',size=len(self.png),checksum=100,label_crc=101,seed=11,resource_type=64,dependencies=[],content_addresses=[]);e['file']=file_key(e);self.icon=e;self.f.entries.append(e)
        self.f.w['records'][0].update(localized_name='Test official dress',icon=e['id'],icon_hash=e['file']);self.f.w['records'][1].update(name='Other owner');self.f.write()
        self.root=self.f.p/'D';self.root.mkdir();self.cache=self.root/e['file'][:2]/e['file'];self.cache.parent.mkdir();self.cache.write_bytes(self.png)
    def test_index_only(self):
        r=build(self.f.ip,None,self.f.db);self.assertEqual(r['mode'],'INDEX_ONLY');self.assertEqual(r['wardrobe'],0)
        with closing(connect(self.f.db)) as db:self.assertEqual(len(rows(db,'all')),8);self.assertEqual(rows(db,'wardrobe'),[])
    def test_owner_queries_and_identity(self):
        self.f.run_build()
        with closing(connect(self.f.db)) as db:
            a=rows(db,'dress','01');b=rows(db,'dress','02');self.assertEqual(len(a),1);self.assertEqual(len(b),1);self.assertNotEqual(item_key('wardrobe','dress',1,'01'),item_key('wardrobe','dress',1,'02'));self.assertEqual(len(rows(db,'dress',query='official dress')),1);self.assertEqual(icon(db,'wardrobe',a[0][0]),self.icon['id']);self.assertIsNone(icon(db,'wardrobe',b[0][0]));ids,issues=references(db,'set',rows(db,'sets')[0][0]);self.assertIn(self.icon['id'],ids);self.assertEqual({x['status'] for x in issues},{'owner_mismatch','missing_record'})
    def test_unique_name_or_address_dependency(self):
        self.f.run_build()
        with closing(connect(self.f.db)) as db:
            es,issues=closure(db,[self.f.e['id']]);self.assertIn('b/addr.prefab',[e['id'] for e in es]);self.assertTrue(any(x['status']=='basename_candidate' for x in issues));self.assertFalse(any(x['status']=='unique_name_or_address' for x in issues))
    def test_cache_status_changes_without_restart(self):
        self.assertEqual(cache_status(self.root,self.icon).status,'cached');self.cache.unlink();self.assertEqual(cache_status(self.root,self.icon).status,'missing');self.cache.write_bytes(b'x');self.assertEqual(cache_status(self.root,self.icon).status,'size_mismatch')

@unittest.skipUnless(os.environ.get('DISPLAY') or os.name=='nt','Requires graphical display')
class GUI(unittest.TestCase):
    setUp=Integration.setUp
    def test_gui_flow(self):
        from scsp_lre.ui import App
        from tkinter import messagebox
        # Isolated settings: never affect existing user configuration.
        with patch.dict(os.environ,{'LOCALAPPDATA':str(self.f.p/'settings')}),patch.object(messagebox,'showerror') as err,patch.object(messagebox,'showwarning') as warn,patch.object(messagebox,'showinfo') as info:
            app=App();app.report_callback_exception=lambda typ,val,tb: (_ for _ in ()).throw(val)
            def wait(pred,seconds=15):
                end=time.monotonic()+seconds
                while time.monotonic()<end:
                    app.update()
                    if pred():return
                    time.sleep(.02)
                self.fail('timeout: '+app.footer_var.get())
            def idle():return not(app._loading or app.filter_busy or app.page_busy or app.virtual_after or app.pending_filter or app.preview_pending or app.exporting)
            try:
                app.cache.set_root(self.root);app.output_root=self.f.p/'out';app.update();self.assertIsNone(app.db)
                self.assertIn('V0.7.5-dev_GUI_Preview',app.title());self.assertEqual(app.config_path.parent.name,'SCSP_Local_Resource_Extractor_V0_3_0')
                app._load_index_async(str(self.f.ip));wait(idle);self.assertEqual(app.index['mode'],'INDEX_ONLY');self.assertEqual(len(app.filtered_items),8)
                app._set_category('wardrobe');wait(idle);self.assertEqual(len(app.filtered_items),0)
                app._start_import(self.f.ip,self.f.master);wait(idle);self.assertEqual(app.index['mode'],'STRICT_CONTRACT');self.assertTrue(app.index['index_snapshot_reused']);self.assertEqual(len(app.filtered_items),6)
                app._set_category('dress');wait(idle);self.assertEqual(len(app.filtered_items),2)
                app.character_var.set('01  A');app._apply_filters();wait(idle);self.assertEqual(len(app.filtered_items),1)
                it=app.filtered_items[0];self.assertEqual(it['title'],'Test official dress');wait(lambda:app.card_widgets[it['key']]['slot'].status_text=='大小匹配');app._show_detail(it);wait(idle);self.assertIsNotNone(app.detail_preview.image)
                app._set_category('sets');wait(idle);it=app.filtered_items[0];app._show_detail(it);wait(idle);self.assertIn('owner_mismatch',app.detail_text.get('1.0','end'))
                app._export_items([it]);wait(idle);self.assertIn('PARTIAL',app.footer_var.get())
                app._set_category('图片/贴图');wait(idle);app._export_items([app.filtered_items[0]]);wait(idle);self.assertIn('PASS',app.footer_var.get())
                old=app.db_path;self.f.w['resource_version']='20006600@wrong';self.f.write();app._start_import(self.f.ip,self.f.master);wait(idle);self.assertEqual(app.db_path,old);err.assert_called_once()
                app._load_index_async(str(self.f.ip));wait(idle);self.assertFalse(app.master_dir);self.assertEqual(app.characters,{})
                app._set_category('all');wait(idle);self.cache.unlink();app.local_only_var.set(True);app._apply_filters();wait(idle);self.assertEqual(app.filtered_items,[])
                app.local_only_var.set(False);app._apply_filters();wait(idle)
            finally:app._on_close()
