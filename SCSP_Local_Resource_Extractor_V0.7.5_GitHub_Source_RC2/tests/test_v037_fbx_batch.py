"""V0.3.7: each selected outfit set exports as its own independent FBX job."""
import json
import queue
import re
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'source'))

from scsp_lre.ui import App  # noqa: E402


class _Value:
    def __init__(self):
        self.value = ''
    def set(self, value):
        self.value = value


class _Db:
    def close(self):
        pass


class _InlineThread:
    def __init__(self, target, daemon=True):
        self.target = target
    def start(self):
        self.target()


class SelectedSetBatchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.cache = self.root / 'D'
        self.cache.mkdir()
        self.output = self.root / 'Exports'
        self.output.mkdir()
        self.app = App.__new__(App)
        self.app.exporting = False
        self.app._loading = False
        self.app.db_path = self.root / 'catalog.sqlite'
        self.app.index_path = self.root / 'index.json'
        self.app.master_dir = None
        self.app.cache = SimpleNamespace(root=self.cache)
        self.app.output_root = self.output
        self.app.include_set_head_var = SimpleNamespace(get=lambda: True)
        self.app.footer_var = _Value()
        self.app.events = queue.Queue()

    @staticmethod
    def item(kind, title, record_id):
        return {'kind': kind, 'title': title, 'record': {'id': record_id, 'character': '11'}, 'key': f'{kind}:{record_id}'}

    def run_export(self, items, fake_run_job):
        with patch('scsp_lre.ui.threading.Thread', _InlineThread), \
             patch('scsp_lre.ui.separate'), \
             patch('scsp_lre.ui.connect', return_value=_Db()), \
             patch('scsp_lre.model_job.run_job', side_effect=fake_run_job):
            self.app._export_fbx(items)

    def test_two_selected_sets_make_two_standalone_timestamped_jobs(self):
        items = [self.item('set', 'Outfit A', 1001), self.item('set', 'Outfit B', 1002)]
        calls = []
        def fake(db, cache, job, selected, progress, include_set_head=True):
            calls.append((Path(job), list(selected)))
            self.assertEqual(len(selected), 1)
            Path(job).mkdir(parents=True, exist_ok=False)
            (Path(job) / 'model-task' / 'models').mkdir(parents=True)
            (Path(job) / 'fbx-job-report.json').write_text(json.dumps({'status': 'PASS'}), encoding='utf-8')
            progress('fake model export')
            return {'status': 'PASS', 'fbx_count': 3, 'selected_ids': [f'root/{selected[0]["record"]["id"]}']}
        self.run_export(items, fake)

        self.assertEqual(len(calls), 2)
        self.assertEqual([c[1][0]['title'] for c in calls], ['Outfit A', 'Outfit B'])
        paths = [c[0] for c in calls]
        self.assertEqual(len(set(paths)), 2)
        for path in paths:
            self.assertEqual(path.parent, self.output)
            self.assertRegex(path.name, r'^fbx-batch-\d{8}_\d{6}_\d{6}(?:_\d+)?$')
            self.assertTrue((path / 'model-task' / 'models').is_dir())
            self.assertTrue((path / 'fbx-job-report.json').is_file())
        self.assertEqual({p.name for p in self.output.iterdir()}, {p.name for p in paths})
        events = list(self.app.events.queue)
        self.assertEqual(events[-1][0], 'fbx_batch')
        self.assertEqual([r['title'] for r in events[-1][1]], ['Outfit A', 'Outfit B'])
        self.assertTrue(all(r['status'] == 'PASS' for r in events[-1][1]))

    def test_single_set_keeps_legacy_fbx_job_directory(self):
        item = self.item('set', 'One Outfit', 1001)
        paths = []
        def fake(db, cache, job, selected, progress, include_set_head=True):
            paths.append(Path(job))
            Path(job).mkdir(parents=True, exist_ok=False)
            return {'status': 'PASS', 'fbx_count': 1}
        self.run_export([item], fake)
        self.assertEqual(len(paths), 1)
        self.assertRegex(paths[0].name, r'^fbx-job-[0-9a-f]{12}$')
        self.assertEqual(list(self.app.events.queue)[-1][0], 'fbx')

    def test_non_set_multi_selection_keeps_legacy_combined_job(self):
        items = [self.item('wardrobe', 'Dress', 1), self.item('wardrobe', 'Hair', 2)]
        calls = []
        def fake(db, cache, job, selected, progress, include_set_head=True):
            calls.append((Path(job), list(selected)))
            Path(job).mkdir(parents=True, exist_ok=False)
            return {'status': 'PASS', 'fbx_count': 2}
        self.run_export(items, fake)
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(calls[0][1]), 2)
        self.assertRegex(calls[0][0].name, r'^fbx-job-[0-9a-f]{12}$')
        self.assertEqual(list(self.app.events.queue)[-1][0], 'fbx')

    def test_failed_first_outfit_does_not_block_second_outfit(self):
        items = [self.item('set', 'Broken Outfit', 1001), self.item('set', 'Good Outfit', 1002)]
        calls = []
        def fake(db, cache, job, selected, progress, include_set_head=True):
            calls.append(selected[0]['title'])
            if selected[0]['title'] == 'Broken Outfit':
                raise RuntimeError('simulated first outfit failure')
            Path(job).mkdir(parents=True, exist_ok=False)
            (Path(job) / 'model-task' / 'models').mkdir(parents=True)
            (Path(job) / 'fbx-job-report.json').write_text('{"status":"PASS"}', encoding='utf-8')
            return {'status': 'PASS', 'fbx_count': 2}
        self.run_export(items, fake)
        self.assertEqual(calls, ['Broken Outfit', 'Good Outfit'])
        batch = list(self.app.events.queue)[-1]
        self.assertEqual(batch[0], 'fbx_batch')
        self.assertEqual([r['status'] for r in batch[1]], ['FAIL', 'PASS'])
        broken = Path(batch[1][0]['path'])
        self.assertTrue((broken / 'fbx-job-report.json').is_file())
        self.assertIn('simulated first outfit failure', (broken / 'fbx-job-report.json').read_text(encoding='utf-8'))
        self.assertTrue((Path(batch[1][1]['path']) / 'model-task' / 'models').is_dir())

    def test_batch_completion_reports_per_outfit_statuses(self):
        from tkinter import messagebox
        self.app.exporting = True
        with patch.object(messagebox, 'showwarning') as warning, patch.object(messagebox, 'showinfo') as info:
            self.app._finish_fbx_batch([
                {'title': 'Outfit A', 'status': 'PASS', 'fbx_count': 3, 'path': 'A'},
                {'title': 'Outfit B', 'status': 'FAIL', 'fbx_count': 0, 'path': 'B', 'error': 'failed'},
            ])
        self.assertFalse(self.app.exporting)
        self.assertIn('独立套装导出任务：2 个', self.app.footer_var.value)
        self.assertIn('Outfit A', self.app.footer_var.value)
        self.assertIn('Outfit B', self.app.footer_var.value)
        warning.assert_called_once()
        info.assert_not_called()


if __name__ == '__main__':
    unittest.main(verbosity=2)
