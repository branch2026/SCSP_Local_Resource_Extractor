import io, os, time, unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
import test_v022 as prior
from scsp_lre.ui import App,cache_storage_path

@unittest.skipUnless(os.environ.get('DISPLAY') or os.name=='nt','Requires graphical display')
class AdaptiveTests(unittest.TestCase):
    setUp=prior.WindowTests.setUp
    tearDown=prior.WindowTests.tearDown
    wait=prior.WindowTests.wait
    def test_wide_window_columns_gaps_and_shrink(self):
        a=self.app
        if a.winfo_screenwidth()<1600:self.skipTest('requires desktop >=1600 px')
        for width in (min(2200,a.winfo_screenwidth()-20),1320):
            a.geometry(f'{width}x720');self.wait();a.update()
            self.assertEqual(a.columns,max(1,a.canvas.winfo_width()//190))
            if width>=2000:self.assertGreater(a.columns,4)
            cards=[a.card_widgets[k]['position'] for k in a.window_keys[:a.columns]]
            self.assertTrue(all(0<=x and x+w<=a.canvas.winfo_width() for x,y,w,h in cards))
            self.assertTrue(all(b[0]-x[0]-x[2]==12 for x,b in zip(cards,cards[1:])))
            self.assertLessEqual(max(c[2] for c in cards)-min(c[2] for c in cards),1)
    def test_resize_anchor(self):
        a=self.app;a.canvas.yview_moveto(.45);self.wait();anchor=int(a.canvas.canvasy(0)//a.ROW_HEIGHT)*a.columns
        a.geometry('2200x720');self.wait();actual=int(a.canvas.canvasy(0)//a.ROW_HEIGHT)*a.columns
        self.assertLessEqual(abs(anchor-actual),a.columns)
    def test_recycled_checkbox_and_detail_bind_to_new_item(self):
        a=self.app;a.canvas.yview_moveto(.2);self.wait();old={str(w['slot']):key for key,w in a.card_widgets.items()};created=a.card_created
        a.canvas.yview_moveto(.5);self.wait();self.assertEqual(a.card_created,created);self.assertGreater(a.card_reused,0)
        visible=[(k,w) for k,w in a.card_widgets.items() if a.canvas.canvasy(0)<=w['position'][1] and w['position'][1]+100<=a.canvas.canvasy(a.canvas.winfo_height())]
        key,w=next((k,w) for k,w in visible if str(w['slot']) in old and old[str(w['slot'])]!=k)
        x,y,_,_=w['position'];y-=a.canvas.canvasy(0)
        a.canvas.event_generate('<Button-1>',x=int(x+15),y=int(y+15));a.update();self.assertIn(key,a.selected);self.assertNotIn(old[str(w['slot'])],a.selected)
        with patch.object(a,'_show_detail') as show:a.canvas.event_generate('<Button-1>',x=int(x+60),y=int(y+90));a.update();show.assert_called_once_with(w['item'])
    def test_scroll_within_row_no_reassignment(self):
        a=self.app;old={k:str(w['slot']) for k,w in a.card_widgets.items()};a._smooth_wheel(32);self.wait();self.assertEqual(old,{k:str(w['slot']) for k,w in a.card_widgets.items()})
    def test_smooth_wheel_accumulate_reverse_and_interrupt(self):
        a=self.app;a._smooth_wheel(84);y=a.canvas.canvasy(0);self.assertGreater(y,0);self.assertLess(y,84)
        a._smooth_wheel(84);self.wait();self.assertAlmostEqual(a.canvas.canvasy(0),168,delta=2)
        a._smooth_wheel(-84);self.wait();self.assertAlmostEqual(a.canvas.canvasy(0),84,delta=2)
        a._smooth_wheel(84);a._scrollbar_move('moveto',.5);self.wait();self.assertAlmostEqual(a.canvas.yview()[0],.5,delta=.001);self.assertIsNone(a.wheel_after)
    def test_photo_reuse_and_clear(self):
        a=self.app;it=a.filtered_items[0];key=it['key'];out=io.BytesIO();Image.new('RGB',(100,100),'red').save(out,format='PNG');a._show_preview_image(io.BytesIO(out.getvalue()),key,'card');photo=a.photo_cache[key]
        a.canvas.yview_moveto(.5);self.wait();a.canvas.yview_moveto(0);self.wait();self.assertIn(key,a.card_widgets)
        with patch.object(a.preview_executor,'submit',side_effect=AssertionError('must reuse photo')):a._request_preview({},key,'card')
        self.assertIs(a.card_widgets[key]['slot'].image,photo)
        a._refresh_local_status();self.wait();self.assertNotIn(key,a.photo_cache)
    def test_v022_cache_storage_shared_without_auto_import(self):
        a=self.app;self.assertEqual(cache_storage_path().name,'SCSP_Local_Resource_Extractor_V0_2_2');self.assertEqual(a.config_path.parent.name,'SCSP_Local_Resource_Extractor_V0_3_0');self.assertEqual(a.db_path.parent,cache_storage_path()/'catalog-cache')
        a._on_close();self.app=App();self.assertIsNone(self.app.db);self.app.update();self.app._load_index_async(str(self.f.ip));self.wait();self.assertTrue(self.app.index['persistent_cache_hit'])
    def test_late_preview_cannot_paint_recycled_card(self):
        a=self.app;a.canvas.yview_moveto(.2);self.wait();old={str(w['slot']):key for key,w in a.card_widgets.items()}
        a.canvas.yview_moveto(.6);self.wait();key,w=next((k,w) for k,w in a.card_widgets.items() if str(w['slot']) in old and old[str(w['slot'])]!=k)
        before=w['slot'].image;out=io.BytesIO();Image.new('RGB',(50,60),'blue').save(out,format='PNG');data=out.getvalue()
        a._finish_preview((a.generation,a.filter_seq,old[str(w['slot'])],'card'),data,None)
        self.assertIs(w['slot'].image,before)
        a._finish_preview((a.generation,a.filter_seq,key,'card'),data,None)
        self.assertIsNotNone(w['slot'].image);self.assertEqual(w['slot'].image.height(),60)
