"""V0.2.8 special-character association rollback regression."""
import json, os, tempfile, unittest, sqlite3
from contextlib import closing
from unittest.mock import patch
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'source'))
import test_catalog_db as fixture
from scsp_lre.catalog_db import build
from scsp_lre.model_job import selection
from scsp_lre.import_cache import cached_import, REVISION
from scsp_lre.integration import connect, rows, references, portrait_catalog
from scsp_lre.paged_query import count
from scsp_lre.ui_layout import CATEGORIES
from scsp_lre.navigation import GROUPS

class RollbackFixture(unittest.TestCase):
    def setUp(self):
        self.f=fixture.Tests(); self.f.setUp(); self.addCleanup(self.f.tearDown)
        self.f.c['characters'].update({'91':'制作人','93':'天井 努'})
        for code in ('91','93'):
            self.f.c['profiles'].append(dict(code=code,id=int(code),name=self.f.c['characters'][code],head_models=[]))
        # Index entries that V0.2.8 used to attach to these character IDs.
        for name,seed,typ in [
            ('m_dress_0000_91pmdl_00.prefab',20,'prefab'),
            ('m_hair_91_001_00000.prefab',21,'prefab'),
            ('m_head_91.prefab',22,'prefab'),
            ('m_acce_31191_nonedr_00_91.prefab',23,'prefab'),
            ('adv_chr_president.png',24,'png'),
            ('s20_29300100_01_unit.json',25,'json'),
            ('s60_30293003_01.acb',26,'acb'),
            ('phonechricon_91.png',27,'png'),
            ('phonechricon_93.png',28,'png'),
        ]:
            e=fixture.entry('root',name,seed); e.update(type=typ,resource_type=64 if typ=='prefab' else 1,seed=seed); self.f.entries.append(e)
        # One genuine official record proves the official Master Data path remains.
        self.f.w['records'].append(fixture.record('dress',9101,'91'))
        self.f.write()
        self.folder=self.f.p/'cache'

    def test_special_catalog_schema_is_absent_and_cache_revision_is_unchanged(self):
        self.assertEqual(REVISION,'v030-semantic-3')
        path,report=cached_import(self.f.ip,self.f.master,self.folder)
        with closing(connect(path)) as db:
            names={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertNotIn('special_resource',names)
            self.assertNotIn('special_resource_counts',report)
            self.assertEqual(db.execute('PRAGMA quick_check').fetchone()[0],'ok')

    def test_id91_shows_only_official_wardrobe_and_raw_prefabs_remain(self):
        path,report=cached_import(self.f.ip,self.f.master,self.folder)
        with closing(connect(path)) as db:
            self.assertEqual(count(db,'wardrobe','91'),1)
            self.assertEqual(count(db,'dress','91'),1)
            self.assertEqual(rows(db,'dress','91')[0][0]['id'],9101)
            self.assertFalse(any(r.get('source')=='special_index_candidate' for r,_ in rows(db,'wardrobe','91')))
            raw=rows(db,'all',query='m_head_91.prefab')
            self.assertTrue(any(r['name'].endswith('m_head_91.prefab') for r,_ in raw))
            head=raw[0][0]
            ids,notes,skipped=selection(db,[dict(kind='resource',record=head,title='raw ID91 Head Prefab')])
            self.assertEqual(ids,[head['id']]); self.assertFalse(notes or skipped)
            ids,notes,skipped=selection(db,[dict(kind='character',record={'character':'91'},title='ID91')])
            self.assertEqual(ids,[]); self.assertIn('ID91',skipped)

    def test_id93_no_association_but_raw_files_remain(self):
        path,report=cached_import(self.f.ip,self.f.master,self.folder)
        with closing(connect(path)) as db:
            self.assertEqual(count(db,'wardrobe','93'),0)
            self.assertEqual(count(db,'sets','93'),0)
            raw=rows(db,'all',query='adv_chr_president.png')
            self.assertTrue(any(r['name'].endswith('adv_chr_president.png') for r,_ in raw))
            self.assertTrue(any(r['name'].endswith('s20_29300100_01_unit.json') for r,_ in rows(db,'all',query='s20_29300100_01_unit.json')))
            self.assertTrue(any(r['name'].endswith('s60_30293003_01.acb') for r,_ in rows(db,'all',query='s60_30293003_01.acb')))

    def test_generic_portrait_matching_is_preserved_for_all_characters(self):
        path,report=cached_import(self.f.ip,self.f.master,self.folder)
        with closing(connect(path)) as db:
            portraits=portrait_catalog(db,['91','93'])
            self.assertTrue(any(e['name'].endswith('phonechricon_91.png') for e in portraits['91']))
            self.assertTrue(any(e['name'].endswith('phonechricon_93.png') for e in portraits['93']))

    def test_special_category_is_removed_but_character_order_is_preserved(self):
        self.assertNotIn('人物关联资源',dict(CATEGORIES))
        self.assertEqual([x[0] for x in CATEGORIES[:3]],['all','wardrobe','角色'])
        self.assertNotIn('人物关联资源',sum((list(g[1]) for g in GROUPS),[]))

    def test_old_cache_is_not_overwritten(self):
        path,report=cached_import(self.f.ip,self.f.master,self.folder)
        old=path.with_name('old-v028-cache.sqlite'); old.write_bytes(b'old cache marker')
        # A second import is a hit for the new schema; the old database is untouched.
        path2,report2=cached_import(self.f.ip,self.f.master,self.folder)
        self.assertEqual(path,path2); self.assertTrue(report2['persistent_cache_hit']); self.assertEqual(old.read_bytes(),b'old cache marker')
    def test_clean_index_snapshot_reused_without_special_table(self):
        snapshot, first=cached_import(self.f.ip,None,self.folder)
        out, report=cached_import(self.f.ip,self.f.master,self.folder,snapshot)
        self.assertTrue(report['index_snapshot_reused'])
        with closing(connect(out)) as db:
            names={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertNotIn('special_resource',names)
            self.assertEqual(count(db,'wardrobe','91'),1)
            self.assertEqual(count(db,'wardrobe','93'),0)

    @unittest.skipUnless(os.environ.get('DISPLAY') or os.name=='nt','GUI required')
    def test_id93_character_detail_does_not_auto_open_special_category(self):
        from scsp_lre.ui import App
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,{'LOCALAPPDATA':tmp}):
            app=App(); app.geometry('1450x920'); app.update()
            def wait():
                deadline=__import__('time').monotonic()+20
                while __import__('time').monotonic()<deadline:
                    app.update()
                    if not (app._loading or app.filter_busy or app.page_busy or app.virtual_after or app.preview_pending or app.pending_filter): return
                    __import__('time').sleep(.01)
                self.fail(app.footer_var.get())
            try:
                app._start_import(self.f.ip,self.f.master); wait()
                app._set_category('角色'); wait()
                item=next(x for x in app.filtered_items if x['character']=='93')
                app._show_detail(item); wait()
                self.assertEqual(app.category,'wardrobe')
                detail=app.detail_text.get('1.0','end')
                self.assertIn('主数据资料',detail)
                self.assertNotIn('人物关联资源',detail)
            finally:
                app._on_close()

