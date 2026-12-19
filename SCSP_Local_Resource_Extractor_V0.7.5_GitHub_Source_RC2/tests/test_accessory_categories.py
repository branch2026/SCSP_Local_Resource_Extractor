"""Accessory subtype filtering mirrors the upstream wardrobe taxonomy."""
import json
import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'source'))

from scsp_lre.accessory_categories import ACCESSORY_CATEGORIES, accessory_category_label
from scsp_lre.paged_query import QueryItems, count


class AccessoryCategoryTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.db.execute('CREATE TABLE character(code TEXT PRIMARY KEY,name TEXT)')
        self.db.execute('CREATE TABLE wardrobe(grp TEXT,id TEXT,owner TEXT,semantic_class TEXT,payload TEXT,PRIMARY KEY(grp,id,owner))')
        self.db.execute("INSERT INTO character VALUES('01','櫻木 真乃')")
        self.db.execute("INSERT INTO character VALUES('02','七草 にちか')")
        rows = [
            ('1', 'headwear', None),
            ('2', 'glasses', None),
            ('3', 'glasses', 'contact_lens_item'),
            ('4', 'earring', None),
            ('5', 'makeup', None),
            ('6', 'eye_l', None),
            ('7', 'eye_r', None),
            ('8', 'teeth', None),
            ('9', 'other', None),
            ('10', 'future_subtype', None),
            ('11', None, None),
        ]
        for ident, subtype, semantic in rows:
            payload = dict(group='accessory', id=ident, character='01', subtype=subtype)
            if semantic:
                payload['semantic_class'] = semantic
            self.db.execute('INSERT INTO wardrobe VALUES(?,?,?,?,?)',
                            ('accessory', ident, '01', semantic or subtype or 'accessory', json.dumps(payload, ensure_ascii=False)))
        self.db.execute('INSERT INTO wardrobe VALUES(?,?,?,?,?)',
                        ('dress', '1', '01', 'dress', json.dumps(dict(group='dress', id='1', character='01'))))
        self.db.execute('INSERT INTO wardrobe VALUES(?,?,?,?,?)',
                        ('accessory', '12', '02', 'future_subtype',
                         json.dumps(dict(group='accessory', id='12', character='02', subtype='future_subtype'))))
        self.db.commit()

    def tearDown(self):
        self.db.close()

    def test_original_category_ids_and_order(self):
        self.assertEqual(ACCESSORY_CATEGORIES, (
            ('headwear', '头饰'), ('glasses', '眼镜'), ('earring', '耳饰'),
            ('makeup', '妆容'), ('eye_l', '左眼 / 瞳孔'), ('eye_r', '右眼 / 瞳孔'),
            ('teeth', '牙饰'), ('other', '其他饰品'),
        ))

    def test_each_official_subtype_filters_exactly(self):
        expected = {'headwear': 1, 'glasses': 2, 'earring': 1, 'makeup': 1,
                    'eye_l': 1, 'eye_r': 1, 'teeth': 1}
        for subtype, n in expected.items():
            with self.subTest(subtype=subtype):
                self.assertEqual(count(self.db, 'accessory', accessory_subtype=subtype), n)

    def test_other_collects_other_missing_and_future_subtypes(self):
        self.assertEqual(count(self.db, 'accessory', accessory_subtype='other'), 4)
        self.assertEqual(count(self.db, 'accessory', '02', accessory_subtype='other'), 1)
        self.assertEqual(count(self.db, 'accessory'), 12)

    def test_paged_results_and_count_stay_in_sync(self):
        n = count(self.db, 'accessory', accessory_subtype='glasses')
        rows = QueryItems(self.db, 'accessory', '', '', n,
                          lambda db, category, record, owner: record,
                          accessory_subtype='glasses')
        self.assertEqual(len(rows), 2)
        self.assertEqual({r['id'] for r in rows[:1] + rows[1:]}, {'2', '3'})
        self.assertEqual(count(self.db, 'accessory', '01', accessory_subtype='eye_l'), 1)

    def test_filter_does_not_change_other_wardrobe_groups(self):
        self.assertEqual(count(self.db, 'dress', accessory_subtype='eye_l'), 1)
        self.assertEqual(count(self.db, 'wardrobe', accessory_subtype='eye_l'), 13)

    def test_contact_lens_semantics_are_preserved(self):
        self.assertEqual(accessory_category_label({'subtype': 'glasses', 'semantic_class': 'contact_lens_item'}), '隐形眼镜')
        self.assertEqual(accessory_category_label({'subtype': 'glasses'}), '眼镜')
        self.assertEqual(accessory_category_label({'subtype': 'headwear'}), '头饰')
        self.assertEqual(accessory_category_label({'subtype': 'unknown'}), '其他饰品')


@unittest.skipUnless(__import__('os').environ.get('DISPLAY') or __import__('os').name == 'nt', 'GUI required')
class AccessoryGuiTests(unittest.TestCase):
    def test_accessory_dropdown_visibility_and_live_filtering(self):
        import os
        import time
        import tempfile
        from unittest.mock import patch
        import test_catalog_db as fixture
        from scsp_lre.ui import App

        f = fixture.Tests()
        f.setUp()
        self.addCleanup(f.tearDown)
        # Mirror the current official data convention: the contact-lens item
        # has a separate semantic flag but remains in the glasses subtype.
        for record in f.w['records']:
            if record.get('semantic_class') == 'contact_lens_item':
                record['subtype'] = 'glasses'
        additions = [
            ('101', 'headwear'), ('102', 'glasses'), ('103', 'earring'),
            ('104', 'makeup'), ('105', 'eye_l'), ('106', 'eye_r'),
            ('107', 'teeth'), ('108', 'future_subtype'),
        ]
        for ident, subtype in additions:
            record = fixture.record('accessory', int(ident), '01', subtype=subtype,
                                    localized_name=f'{subtype} test')
            f.w['records'].append(record)
        f.write()

        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {'LOCALAPPDATA': tmp}):
            app = App()
            app.geometry('1450x920')
            app.update()

            def wait():
                stop = time.monotonic() + 20
                while time.monotonic() < stop:
                    app.update()
                    if not (app._loading or app.filter_busy or app.page_busy or app.virtual_after or app.preview_pending or app.pending_filter):
                        return
                    time.sleep(.01)
                self.fail(app.footer_var.get())

            try:
                app._start_import(f.ip, f.master)
                wait()
                app._set_category('accessory')
                wait()
                self.assertTrue(app.accessory_bar.winfo_ismapped())
                self.assertFalse(app.semantic_bar.winfo_ismapped())
                self.assertEqual(list(app.accessory_subtype_choice), [
                    '所有饰品种类', '头饰', '眼镜', '耳饰', '妆容',
                    '左眼 / 瞳孔', '右眼 / 瞳孔', '牙饰', '其他饰品'])

                app.accessory_subtype_var.set('妆容')
                app._apply_filters()
                wait()
                self.assertTrue(app.filtered_items)
                self.assertTrue(all(x['record'].get('subtype') == 'makeup' for x in app.filtered_items))
                self.assertIn('妆容', app.filtered_items[0]['subtitle'])
                app._show_detail(app.filtered_items[0])
                app._add_outfit_current()
                self.assertIsNotNone(app.outfit_window)
                first = app.outfit_window.tree.get_children()[0]
                self.assertEqual(app.outfit_window.tree.item(first, 'values')[0], '妆容')

                app.accessory_subtype_var.set('其他饰品')
                app._apply_filters()
                wait()
                self.assertTrue(app.filtered_items)
                self.assertTrue(all(x['record'].get('subtype') not in {
                    'headwear', 'glasses', 'earring', 'makeup', 'eye_l', 'eye_r', 'teeth'
                } for x in app.filtered_items))

                app._set_category('sets')
                wait()
                self.assertFalse(app.accessory_bar.winfo_ismapped())
                app._set_category('accessory')
                wait()
                self.assertTrue(app.accessory_bar.winfo_ismapped())
                self.assertEqual(app.accessory_subtype_var.get(), '其他饰品')
            finally:
                app._on_close()


if __name__ == '__main__':
    unittest.main(verbosity=2)
