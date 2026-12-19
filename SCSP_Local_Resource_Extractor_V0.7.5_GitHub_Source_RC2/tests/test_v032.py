"""Current outfit/variant/thumbnail regression, no native FBX or CDN."""
import io,json,os,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
from contextlib import closing
from PIL import Image
from scsp_lre.outfit import Outfit,set_cover
from scsp_lre.set_preview import compose
from scsp_lre.integration import cover_info,rows,connect,references
from scsp_lre import model_job
from scsp_lre.import_cache import cached_import
import test_fix3 as fix3
import test_catalog_db as f

class OutfitTests(unittest.TestCase):
    # The base setup uses super(), so delegate through real fixture object instead.
    def setUp(self):
        self.fixture=fix3.Variants();self.fixture.setUp();self.addCleanup(self.fixture.doCleanups)
        self.db=self.fixture.db;self.one=self.fixture.one;self.other=self.fixture.other;self.state=Outfit()
    def pick(self,group,id,owner='01'):
        self.state.pick(self.db,'wardrobe',dict(group=group,id=id,character=owner))
    def add_record(self,g,i,owner='01',**extra):
        r=dict(group=g,id=i,character=owner,**extra);self.db.execute('INSERT OR REPLACE INTO wardrobe VALUES(?,?,?,?,?)',(g,str(i),owner,r.get('subtype',g),json.dumps(r)));return r
    def test_set_defaults_and_explicit_variant(self):
        self.state.pick(self.db,'set',self.one['record']);k=('hair','99','01');self.assertEqual(self.state.parts[k]['selected'],self.fixture.base)
        self.state.choose(k,self.fixture.alt2);items=self.state.export_items(self.db);decisions=[];ids,notes,skipped=model_job.selection(self.db,items,decisions=decisions)
        self.assertCountEqual(ids,[self.fixture.heads['01'],self.fixture.dresses['01'],self.fixture.alt2]);self.assertFalse(notes or skipped);self.assertEqual(next(x for x in decisions if x['identity'][0]=='hair')['rule'],'manual_variant')
        self.assertNotIn(self.fixture.alt2,model_job.selection(self.db,[self.one])[0]);self.assertIn(self.fixture.alt2,references(self.db,'set',self.one['record'])[0])
    def test_cross_owner_variant_rejected(self):
        self.state.pick(self.db,'set',self.one['record']);self.assertRaises(ValueError,self.state.pick,self.db,'set',self.other['record']);self.assertRaises(ValueError,self.state.choose,('hair','99','01'),self.fixture.heads['02']);self.assertEqual(self.state.owner,'01')
        forged=dict(kind='wardrobe',record=dict(group='hair',id=99,character='01'),title='hair',model_variant=self.fixture.dresses['02']);self.assertRaises(ValueError,model_job.selection,self.db,[forged])
    def test_replaces_dress_and_subtype_but_not_other_accessories(self):
        self.pick('dress',1);self.add_record('dress',2);self.pick('dress',2);self.assertNotIn(('dress','1','01'),self.state.parts)
        for i,sub in [(101,'glasses'),(102,'earring'),(103,'glasses')]:self.add_record('accessory',i,subtype=sub);self.pick('accessory',i)
        self.assertCountEqual(self.state.parts,[('dress','2','01'),('accessory','102','01'),('accessory','103','01')])
    def test_hair_attachments_and_remove(self):
        self.add_record('hair',99,linked_resources=[0,12800,12800]);self.add_record('accessory','headwear-01-12800',subtype='headwear');self.add_record('hair',100,linked_resources=[])
        self.pick('hair',99);self.assertIn(('accessory','headwear-01-12800','01'),self.state.parts);self.pick('hair',100);self.assertNotIn(('accessory','headwear-01-12800','01'),self.state.parts);self.pick('hair',99);self.state.remove(('hair','99','01'));self.assertFalse(self.state.parts);self.assertIsNone(self.state.owner)
    def test_no_model_not_silent(self):
        self.add_record('accessory',100,subtype='eye_l');self.pick('accessory',100);self.assertRaisesRegex(ValueError,'没有可用 Prefab',self.state.export_items,self.db);self.state.clear();self.assertRaises(ValueError,self.state.export_items,self.db)
    def test_head_toggle(self):
        self.state.pick(self.db,'set',self.one['record']);self.assertEqual(len(self.state.export_items(self.db,False)),2);self.assertEqual(len(self.state.export_items(self.db,True)),3)
    def test_missing_head(self):
        self.state.pick(self.db,'set',self.one['record']);self.db.execute("DELETE FROM asset_ref WHERE owner='01' AND role='head_models'");self.assertRaisesRegex(ValueError,'Head',self.state.export_items,self.db);self.assertEqual(len(self.state.export_items(self.db,False)),2)
    def test_set_cover_components(self):
        def icon(key,name):
            rid='root/'+name;entry=dict(id=rid,name=name,type='png')
            self.db.execute('INSERT INTO resource(id,catalog,name,type,file,size,payload,category) VALUES(?,?,?,?,?,?,?,?)',(rid,'root',name,'png','test',1,json.dumps(entry),'test'))
            self.db.execute('INSERT INTO asset_ref VALUES(?,?,?,?,?,?,?,?)',(*key,'icon',0,rid,'index_candidate','{}'));return rid
        a=icon(('dress','1','01'),'dress.png');b=icon(('hair','99','01'),'hair.png');e,info=cover_info(self.db,'set',self.one['record']);e,info=set_cover(self.db,self.one['record'],e,info)
        self.assertEqual(e['main']['id'],a);self.assertEqual([x['id'] for x in e['parts']],[b]);self.assertEqual(info['component_count'],2)
    def test_composite_actual_pixels_and_missing(self):
        class Cache:
            def get(self,root,e):
                if e['id']=='missing':raise FileNotFoundError()
                im=Image.new('RGB',(80,80),e['id']);buf=io.BytesIO();im.save(buf,'PNG');return buf.getvalue()
        entry={'main':{'id':'red'},'parts':[{'id':'green'},{'id':'blue'},{'id':'missing'}],'extra':1}
        im=compose(None,entry,Cache());self.assertEqual(im.size,(156,114));colors=set(im.getdata());self.assertTrue({(255,0,0,255),(0,128,0,255),(0,0,255,255)}<=colors);self.assertIn((135,145,158,255),colors)
        self.assertEqual(compose(None,entry,Cache(),True).size,(260,216));self.assertRaisesRegex(ValueError,'stale',compose,None,entry,Cache(),False,lambda:False)

@unittest.skipUnless(os.environ.get('DISPLAY') or os.name=='nt','GUI required')
class Gui(unittest.TestCase):
    def test_current_outfit_window_and_variant_export(self):
        from scsp_lre.ui import App
        fixture=fix3.Variants();fixture.setUp();self.addCleanup(fixture.doCleanups)
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,{'LOCALAPPDATA':tmp}):
            app=App();app.geometry("1120x720");app.update()
            try:
                # Use validated fixture DB only, without invoking native process.
                app.db=fixture.db;app.characters={'01':'A','02':'B'};app.current_item=fixture.one;app.category='sets';app._refresh_set_head_option();app._refresh_outfit_controls();app.update();self.assertTrue(app.outfit_add.winfo_ismapped());self.assertTrue(app.fbx_current_btn.winfo_ismapped());self.assertTrue(app.fbx_selected_btn.winfo_ismapped());app.outfit_add.invoke();app.update()
                w=app.outfit_window;self.assertIsNotNone(w);self.assertEqual(len(w.tree.get_children()),2)
                idx=next(i for i,k in w.keys.items() if k[0]=='hair');w.tree.selection_set(idx);w.show_variant();w.variant.current(w.variant_ids.index(fixture.alt));w.change_variant()
                with patch.object(app,'_export_fbx') as export:
                    w.export.invoke();items=export.call_args.args[0];self.assertIn(fixture.alt,[i.get('model_variant') for i in items]);self.assertEqual(items[0]['kind'],'character')
                w.close();self.assertEqual(len(app.outfit.parts),2);app._open_outfit();app.outfit_window.clear();self.assertFalse(app.outfit.parts);app.outfit_window.close()
            finally:app.db=None;app._on_close()
