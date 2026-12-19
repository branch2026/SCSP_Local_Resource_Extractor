"""Production Canvas integration; test visible pixels separately from timings."""
import os, unittest
from unittest.mock import patch
from PIL import Image, ImageGrab
import test_v022 as prior

@unittest.skipUnless(os.environ.get('DISPLAY') or os.name=='nt','Requires graphical display')
class CanvasTests(unittest.TestCase):
    setUp=prior.WindowTests.setUp
    tearDown=prior.WindowTests.tearDown
    wait=prior.WindowTests.wait
    def test_no_native_card_windows_and_bounded_items(self):
        a=self.app
        for geometry in ('1450x920','2200x1080','1320x720'):
            a.geometry(geometry);self.wait()
            for f in (0,.3,.9,1,0):
                a.canvas.yview_moveto(f);self.wait()
                self.assertFalse(a.canvas.winfo_children())
                self.assertFalse(any(a.canvas.type(i)=='window' for i in a.canvas.find_all()))
                self.assertEqual(len(a.canvas.find_withtag('resource-card')),9*(len(a.card_widgets)+len(a.free_cards)))
                self.assertLessEqual(len(a.free_cards),2*a.columns)
                for k,w in a.card_widgets.items():
                    self.assertEqual(w['slot'].item['key'],k)
                    x,y,width,h=w['position'];self.assertEqual(a.canvas.coords(w['slot'].background),[x,y,x+width,y+h])
    def test_click_hitbox_select_all_clear_and_detail(self):
        a=self.app;key=a.window_keys[0];w=a.card_widgets[key];x,y,width,h=w['position'];y-=a.canvas.canvasy(0)
        a.canvas.event_generate('<Button-1>',x=int(x+15),y=int(y+15));a.update();self.assertTrue(w['slot'].checked);self.assertIn(key,a.selected)
        a.canvas.event_generate('<Button-1>',x=int(x+15),y=int(y+15));a.update();self.assertFalse(w['slot'].checked);self.assertNotIn(key,a.selected)
        with patch.object(a,'_show_detail') as show:
            a.canvas.event_generate('<Button-1>',x=int(x+width/2),y=int(y+90));a.update();show.assert_called_once_with(w['item'])
        a._select_all_visible();self.assertEqual(len(a.selected),len(a.filtered_items));self.assertTrue(all(w['slot'].checked for w in a.card_widgets.values()))
        a.canvas.yview_moveto(.9);self.wait();self.assertTrue(all(w['slot'].checked for w in a.card_widgets.values()))
        a._clear_selection();self.assertFalse(a.selected);self.assertFalse(any(w['slot'].checked for w in a.card_widgets.values()))
    def test_visible_pixels_after_reuse_resize_and_reversal(self):
        a=self.app;a.geometry('1450x920');self.wait()
        # Verify actual rendered screen pixels, not just PhotoImage references.
        # Run only where screen capture is available; on Linux this uses Xvfb.
        for geometry,frac in [('1450x920',0),('1450x920',.44),('1450x920',0),('2200x1080',.71),('2200x1080',0)]:
            a.geometry(geometry);self.wait();a.canvas.yview_moveto(frac);self.wait()
            top=a.canvas.canvasy(0);bottom=top+a.canvas.winfo_height();visible=[]
            for i,(k,w) in enumerate(a.card_widgets.items()):
                x,y,width,h=w['position'];cy=y+89
                if top+10<cy<bottom-10:
                    rgb=(50+i*23%180,60+i*41%175,70+i*53%170)
                    a._show_preview_image(Image.new('RGB',(48,48),rgb),k,'card');visible.append((x+width/2,cy-top,rgb))
            self.assertTrue(visible);a.update_idletasks();a.update()
            try:shot=ImageGrab.grab()
            except (OSError,NotImplementedError) as e:self.skipTest(f'screen capture unavailable: {e}')
            for x,y,rgb in visible:
                px=int(a.canvas.winfo_rootx()+x);py=int(a.canvas.winfo_rooty()+y)
                self.assertEqual(shot.getpixel((px,py))[:3],rgb,(geometry,frac,px,py))
    def test_empty_result_removes_old_canvas_cards(self):
        a=self.app;a.search_var.set('no_such_resource_026');a._apply_filters();self.wait()
        self.assertEqual(len(a.filtered_items),0);self.assertFalse(a.card_widgets);self.assertFalse(a.canvas.find_withtag('resource-card'));self.assertIsNotNone(a.empty_item)
        a.search_var.set('');a._apply_filters();self.wait();self.assertTrue(a.card_widgets);self.assertIsNone(a.empty_item)
