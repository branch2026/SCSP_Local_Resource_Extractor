"""Desktop port of Downloader v0.1.8 wardrobe.js pick/chooseModel semantics.
Read-only catalog, per-character session selection; no texture conversion or assembly.
"""
import json
from collections import OrderedDict
from .integration import wardrobe_components,cover_info,item_key
from .model_job import component_candidates,selection

LABELS={'dress':'服装','hair':'发型','accessory':'饰品'}

def component(db,key):
    row=db.execute('SELECT payload FROM wardrobe WHERE grp=? AND id=? AND owner=?',key).fetchone()
    if not row:return None
    r=json.loads(row[0]);candidates,_=component_candidates(db,key)
    default=next((e for e in candidates if e['name'].endswith('_00000.prefab')),candidates[0] if candidates else None)
    return dict(key=key,record=r,subtype=r.get('subtype') or r.get('semantic_class') or key[0],title=r.get('localized_name') or r.get('name') or LABELS[key[0]]+' · '+key[1],candidates=candidates,selected=default['id'] if default else None)

def set_parts(db,r):
    keys,issues=wardrobe_components(db,'set',r)
    # Display dress first, then hair, then accessory; preserve within-group order.
    return sorted(keys,key=lambda k:('dress','hair','accessory').index(k[0])),issues

def set_cover(db,r,entry,info):
    keys,issues=set_parts(db,r);parts=[]
    for group,ident,owner in keys:
        if group=='dress':continue
        e,_=cover_info(db,'wardrobe',dict(group=group,id=ident,character=owner))
        parts.append(e)
    if not parts:return entry,info
    info=dict(info,component_count=len(keys),mini_count=min(5,len(parts)),additional_parts=max(0,len(parts)-5),component_link_issues=issues)
    if not entry and not any(parts):return None,info
    # This is a preview descriptor only, never passed to resource decoder directly.
    return {'_set_cover':True,'main':entry,'parts':parts[:5],'extra':max(0,len(parts)-5),'id':entry['id'] if entry else 'set-cover:'+r['character']+':'+str(r['id'])},info

class Outfit:
    def __init__(self):self.clear()
    def clear(self):self.owner=None;self.parts=OrderedDict();self.issues=[]
    def pick(self,db,kind,r):
        owner=r['character']
        if self.owner and self.owner!=owner:raise ValueError('当前搭配属于另一角色，请先清空搭配。')
        if kind=='set':
            keys,issues=set_parts(db,r);new=OrderedDict()
            for key in keys:
                part=component(db,key)
                if part:new[key]=part
            if not new:raise ValueError('套装没有已验证部件。')
            self.parts=new;self.issues=issues;self.owner=owner;return
        if kind!='wardrobe':raise ValueError('请选择官方服装、发型、饰品或套装。')
        key=(r['group'],str(r['id']),owner);part=component(db,key)
        if not part:raise ValueError('没有已验证的装扮记录。')
        # The upstream pick() replaces dress/hair, or accessory of same subtype.
        for k,v in list(self.parts.items()):
            if k[0]==key[0] and (key[0]!='accessory' or v['subtype']==part['subtype']):del self.parts[k]
            elif key[0]=='hair' and v['subtype']=='headwear':del self.parts[k]
        self.parts[key]=part;self.owner=owner
        if key[0]=='hair':
            self.issues=[i for i in self.issues if i.get('status')!='missing_headwear']
            for rid in dict.fromkeys(filter(None,part['record'].get('linked_resources',[]))):
                attachment=component(db,('accessory',f'headwear-{owner}-{rid}',owner))
                if attachment:self.parts[attachment['key']]=attachment
                else:self.issues.append({'status':'missing_headwear','resource_id':rid})
    def remove(self,key):
        part=self.parts.pop(key,None)
        if part and key[0]=='hair':
            self.issues=[i for i in self.issues if i.get('status')!='missing_headwear']
            for k,v in list(self.parts.items()):
                if v['subtype']=='headwear' and k[1] in {f'headwear-{self.owner}-{x}' for x in part['record'].get('linked_resources',[])}:del self.parts[k]
        if not self.parts:self.clear()
    def choose(self,key,rid):
        part=self.parts[key]
        if rid not in {e['id'] for e in part['candidates']}:raise ValueError('模型变体不属于当前装扮。')
        part['selected']=rid
    def export_items(self,db,include_head=True):
        if not self.parts:raise ValueError('当前搭配为空。')
        if self.issues:raise ValueError('套装存在未匹配部件，请清空搭配后手动选择可用部件。')
        items=[]
        for key,p in self.parts.items():
            if not p['selected']:raise ValueError(f"{p['title']} 没有可用 Prefab；本版暂不支持纯贴图搭配导出，请移除此部件。")
            items.append(dict(kind='wardrobe',record=p['record'],title=p['title'],model_variant=p['selected']))
        if include_head:
            head=dict(kind='character',record={'character':self.owner},title='Head · '+self.owner)
            ids,notes,_=selection(db,[head]);
            if len(ids)!=1 or notes or ids[0].rsplit('/',1)[-1].lower()!=f'm_head_{self.owner}.prefab':raise ValueError('没有唯一已验证的 Head，请取消包含 Head 或检查主数据。')
            items.insert(0,head)
        return items
