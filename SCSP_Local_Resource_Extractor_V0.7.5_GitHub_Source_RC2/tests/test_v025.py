import os, unittest, io
from unittest.mock import patch
from PIL import Image
import test_v022 as prior
from scsp_lre.paged_query import QueryItems

@unittest.skipUnless(os.environ.get('DISPLAY') or os.name=='nt','Requires graphical display')
class BidirectionalTests(unittest.TestCase):
    setUp=prior.WindowTests.setUp
    tearDown=prior.WindowTests.tearDown
    wait=prior.WindowTests.wait
    def test_immediate_reverse_before_animation_finishes(self):
        a=self.app;a.canvas.yview_moveto(.3);self.wait()
        for _ in range(8):a._smooth_wheel(84)
        before=a.canvas.canvasy(0);self.assertGreater(a.wheel_target,before)
        a._smooth_wheel(-84);self.assertLess(a.canvas.canvasy(0),before);self.assertLess(a.wheel_target,before)
        self.wait()
        for _ in range(8):a._smooth_wheel(-84)
        before=a.canvas.canvasy(0);a._smooth_wheel(84);self.assertGreater(a.canvas.canvasy(0),before);self.wait()
    def test_animation_backlog_bounded(self):
        a=self.app;a.canvas.yview_moveto(.3);self.wait()
        for _ in range(30):a._smooth_wheel(84)
        self.assertLessEqual(a.wheel_target-a.canvas.canvasy(0),3*a.ROW_HEIGHT+1);a._stop_wheel()
    def test_return_to_older_page_without_query(self):
        a=self.app;initial=a.window_range
        a.canvas.yview_moveto(.9);self.wait();self.assertGreater(len(a.page_cache),1)
        with patch.object(QueryItems,'page',side_effect=AssertionError('cached page should not be queried again')):
            a.canvas.yview_moveto(0);self.wait();self.assertEqual(a.window_range,initial)
        self.assertIsNone(a.page_failed)
    def test_page_cache_bound_and_epoch(self):
        a=self.app;epoch=(a.generation,a.filter_seq)
        with patch.object(a,'_queue_virtual'):
            for n in range(12):a._finish_page((epoch,1000+n,1001+n),1000+n,[],None)
            self.assertEqual(len(a.page_cache),8)
            before=list(a.page_cache);a._finish_page(((epoch[0]-1,epoch[1]),0,1),0,[],None);self.assertEqual(list(a.page_cache),before)
        a._set_category('模型/Prefab');self.wait();self.assertTrue(all(k[0]==(a.generation,a.filter_seq) for k in a.page_cache))
    def test_preview_runs_during_page_query(self):
        a=self.app;k=(a.generation,a.filter_seq,a.window_keys[0],'card');a.preview_waiting[k]=(a.cache.root,{}) ;a.preview_pending.add(k);a.page_busy=True
        try:
            with patch.object(a.preview_executor,'submit') as submit:a._pump_preview();submit.assert_called_once();self.assertIn(k,a.preview_running)
        finally:a.page_busy=False;a.preview_pending.clear();a.preview_waiting.clear();a.preview_running.clear()
    def test_late_scaled_image_reused_on_return(self):
        a=self.app;key=a.window_keys[0];a.canvas.yview_moveto(.9);self.wait();self.assertNotIn(key,a.card_widgets)
        a._finish_preview((a.generation,a.filter_seq,key,'card'),Image.new('RGBA',(50,60),'red'),None);self.assertIn(key,a.scaled_cache)
        a.canvas.yview_moveto(0);self.wait();a._request_preview({},key,'card');self.assertNotIn(key,a.scaled_cache);self.assertEqual(a.card_widgets[key]['slot'].image.height(),60)
        a._refresh_local_status();self.wait();self.assertNotIn(key,a.photo_cache);self.assertFalse(a.scaled_cache)
    def test_adaptive_worker_limit_and_photo_accounting(self):
        a=self.app;self.assertEqual(a._preview_limit(),2)
        with patch('scsp_lre.ui.os.cpu_count',return_value=8):
            a.geometry('2200x920');self.wait();self.assertGreater(a.columns,4);self.assertGreater(a._preview_limit(),2);self.assertLessEqual(a._preview_limit(),4)
        key=a.window_keys[0];im=Image.new('RGBA',(100,100),'red');a._show_preview_image(im,key,'card');a._show_preview_image(im,key,'card');self.assertEqual(a.photo_bytes,sum(a.photo_sizes.values()));self.assertEqual(a.photo_sizes[key],40000)
        a._refresh_local_status();self.wait();self.assertEqual(a.photo_bytes,0);self.assertFalse(a.photo_sizes)
    def test_stable_absolute_canvas_card_positions(self):
        a=self.app;a.canvas.yview_moveto(0);self.wait();old={k:w['position'] for k,w in a.card_widgets.items()};a.canvas.yview_moveto(4*a.ROW_HEIGHT/a._scroll_extent());self.wait();overlap=set(old)&set(a.card_widgets);self.assertTrue(overlap);self.assertTrue(all(old[k]==a.card_widgets[k]['position'] for k in overlap))
        for f in (.5,.99,0):
            a.canvas.yview_moveto(f);self.wait();origin=0
            for i,key in enumerate(a.window_keys):
                self.assertEqual(origin+a.card_widgets[key]['position'][1],((a.window_range[0]+i)//a.columns)*a.ROW_HEIGHT+6)
            self.assertFalse(any(a.canvas.type(i)=='window' for i in a.canvas.find_all()))
