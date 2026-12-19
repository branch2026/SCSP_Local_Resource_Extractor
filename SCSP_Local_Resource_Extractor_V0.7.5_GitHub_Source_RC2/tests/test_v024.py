import io, os, threading, unittest, time
from unittest.mock import patch
from PIL import Image
import test_v022 as prior
from scsp_lre.paged_query import QueryItems
from scsp_lre.ui import App

@unittest.skipUnless(os.environ.get('DISPLAY') or os.name=='nt','Requires graphical display')
class SchedulingTests(unittest.TestCase):
    setUp=prior.WindowTests.setUp
    tearDown=prior.WindowTests.tearDown
    wait=prior.WindowTests.wait
    def test_page_and_icon_query_off_gui_thread(self):
        a=self.app;tid=threading.get_ident();seen=[];original=QueryItems.page
        def check(obj,start,end):
            seen.append(threading.get_ident());return original(obj,start,end)
        with patch.object(QueryItems,'page',check):
            a.canvas.yview_moveto(.9);self.wait()
        self.assertTrue(seen);self.assertNotIn(tid,seen);self.assertGreater(a.window_range[0],0)
    def test_cached_window_no_repeat_query(self):
        a=self.app
        with patch.object(QueryItems,'page',side_effect=AssertionError('page already in cache')):
            a.canvas.yview_moveto(.02);self.wait()
        self.assertFalse(a.page_busy)
    def test_latest_window_after_rapid_jump(self):
        a=self.app
        for f in (.2,.6,.4,.9,1):a.canvas.yview_moveto(f);a.update()
        self.wait();self.assertEqual(a.window_range[1],len(a.filtered_items));self.assertEqual(set(a.window_keys),set(a.card_widgets))
    def test_preview_priority_prunes_and_limits_submissions(self):
        a=self.app;keys=a.window_keys;g,s=a.generation,a.filter_seq
        a.visible_card_keys={keys[-1]};a.current_item=a.card_widgets[keys[0]]['item']
        def k(x,target='card'):return (g,s,x,target)
        pending=[k(keys[1]),k(keys[-1]),k(keys[0],'detail'),k('expired')]
        a.preview_waiting=dict.fromkeys(pending,(a.cache.root,{}));a.preview_pending.update(pending)
        with patch.object(a.preview_executor,'submit') as submit:
            a._pump_preview();self.assertEqual(submit.call_count,2);self.assertEqual(a.preview_running,{k(keys[0],'detail'),k(keys[-1])});self.assertNotIn(k('expired'),a.preview_pending)
        a.preview_waiting.clear();a.preview_pending.clear();a.preview_running.clear()
    def test_photo_survives_filter_but_not_manual_refresh(self):
        a=self.app;key=a.window_keys[0];out=io.BytesIO();Image.new('RGB',(50,50),'red').save(out,format='PNG');a._show_preview_image(io.BytesIO(out.getvalue()),key,'card');photo=a.photo_cache[key]
        a._set_category('模型/Prefab');self.wait();self.assertIs(a.photo_cache[key],photo)
        a._refresh_local_status();self.wait();self.assertNotIn(key,a.photo_cache)
    def test_status_reuse_and_refresh(self):
        a=self.app;key=a.window_keys[0];it=a.card_widgets[key]['item'];a._finish_status(a.generation,a.filter_seq,{key:'大小匹配'})
        with patch.object(a,'_pump_status'):
            a._request_status_batch([it]);self.assertEqual(a.card_widgets[key]['slot'].status_text,'大小匹配');self.assertNotIn(key,a.status_waiting)
        a._refresh_local_status();self.wait();self.assertNotEqual(a.status_cache.get(key,(0,''))[1],'大小匹配')
    def test_worker_resizes_before_gui(self):
        a=self.app;key=a.window_keys[0];a.current_item=a.card_widgets[key]['item'];out=io.BytesIO();Image.new('RGB',(512,384),'blue').save(out,format='PNG');tid=threading.get_ident();seen=[];real=a._show_preview_image
        def show(im,k,target):
            seen.append((threading.get_ident(),im.size,isinstance(im,Image.Image)));return real(im,k,target)
        with patch.object(a.image_cache,'get',return_value=out.getvalue()),patch.object(a,'_show_preview_image',side_effect=show):
            a._request_preview({'id':'synthetic'},key,'detail');self.wait()
        self.assertEqual(seen,[(tid,(260,195),True)])
