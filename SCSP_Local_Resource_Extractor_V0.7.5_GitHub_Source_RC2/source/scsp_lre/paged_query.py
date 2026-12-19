"""Stable database queries; all-resource sorting can retain only ordered IDs for fast windows."""
from collections.abc import Sequence
import json
from .integration import META_CATEGORIES
from .accessory_categories import KNOWN_ACCESSORY_SUBTYPES
from .music_names import search_key

def plan(db,category,owner='',query='',*,semantic_category='',file_type='',sort='',accessory_subtype='',official_names=None,image_ids=None):
    db.create_function('fold',1,lambda s:str(s or '').casefold());q=query.casefold();args=[]
    title_query=search_key(query)
    matched_ids=sorted(rid for rid,meta in (official_names or {}).items() if title_query and title_query in search_key(meta['title']))
    def resource_search(expr,id_col):
        args.append(q)
        clause='instr(fold('+expr+'),?)>0'
        if matched_ids:
            # JSON1 is already used by the existing accessory filters. One bound
            # JSON value avoids SQLite parameter count limits on future catalogs.
            clause+=' OR '+id_col+' IN (SELECT value FROM json_each(?))'
            args.append(json.dumps(matched_ids,ensure_ascii=False))
        return ' AND ('+clause+')'
    if category=='all' and (semantic_category or file_type or sort):
        select='r.id,r.name,r.type,r.file,r.size';tail=' FROM resource r JOIN semantic_resource s ON s.resource_id=r.id WHERE 1=1'
        order={'name':'r.name COLLATE NOCASE,r.id','size':'r.size DESC,r.name COLLATE NOCASE,r.id','':'r.rowid'}[sort]
        decode=lambda r:(dict(zip(('id','name','type','file','size'),r)),None)
        if semantic_category:tail+=' AND s.category=?';args.append(semantic_category)
        if owner:tail+=' AND s.character_hint=?';args.append(owner)
        if file_type:tail+=' AND r.type=?';args.append(file_type)
        if q:tail+=resource_search("r.id||' '||r.name||' '||r.type||' '||r.file||' '||s.display_name||' '||s.labels||' '||s.character_hint||' '||coalesce((SELECT name FROM character WHERE code=s.character_hint),'')","r.id")
    elif category.startswith(('scope:','semantic:')):
        field,value=category.split(':',1);column='scope' if field=='scope' else 'category'
        select='r.id,r.name,r.type,r.file,r.size,s.category,s.display_name,s.character_hint';tail=f' FROM semantic_resource s JOIN resource r ON r.id=s.resource_id WHERE s.{column}=?';args.append(value);order='r.rowid'
        decode=lambda r:(dict(zip(('id','name','type','file','size','semantic_category','display_name','character_hint'),r)),None)
        if owner:tail+=' AND s.character_hint=?';args.append(owner)
        if q:tail+=resource_search("r.id||' '||r.name||' '||r.type||' '||r.file||' '||s.display_name||' '||s.labels","r.id")
    elif category=='song-families':
        select='f.payload';tail=' FROM song_family f WHERE 1=1';order='f.code';decode=lambda r:(json.loads(r[0]),None)
        if owner:tail+=' AND EXISTS (SELECT 1 FROM song_member m WHERE m.code=f.code AND m.owner=?)';args.append(owner)
        if q:tail+=" AND instr(fold(f.code||' '||f.title||' '||f.artist||' '||f.payload),?)>0";args.append(q)
    elif category in ('wardrobe','dress','hair','accessory'):
        select='w.payload,c.name';tail=' FROM wardrobe w JOIN character c ON w.owner=c.code WHERE 1=1';order='w.rowid';decode=lambda r:(json.loads(r[0]),r[1])
        if category!='wardrobe':tail+=' AND w.grp=?';args.append(category)
        if category=='accessory' and accessory_subtype:
            if accessory_subtype=='other':
                known=','.join('?' for _ in KNOWN_ACCESSORY_SUBTYPES)
                tail+=f" AND coalesce(json_extract(w.payload,'$.subtype'),'other') NOT IN ({known})"
                args.extend(KNOWN_ACCESSORY_SUBTYPES)
            else:
                tail+=" AND json_extract(w.payload,'$.subtype')=?";args.append(accessory_subtype)
        if owner:tail+=' AND w.owner=?';args.append(owner)
        if q:tail+=" AND instr(fold(w.payload || coalesce(c.name,'')),?)>0";args.append(q)
    elif category=='sets':
        select='o.payload,c.name';tail=' FROM outfit o JOIN character c ON o.owner=c.code WHERE 1=1';order='o.rowid';decode=lambda r:(json.loads(r[0]),r[1])
        if owner:tail+=' AND o.owner=?';args.append(owner)
        if q:tail+=" AND instr(fold(o.payload || coalesce(c.name,'')),?)>0";args.append(q)
    elif category=='角色':
        select='code,name';tail=' FROM character WHERE 1=1';order='code';decode=lambda r:({'character':r[0],'name':r[1]},r[1])
        if owner:tail+=' AND code=?';args.append(owner)
        if q:tail+=" AND instr(fold(code||' '||coalesce(name,'')),?)>0";args.append(q)
    else:
        select='id,name,type,file,size';tail=' FROM resource WHERE 1=1';order='rowid';decode=lambda r:(dict(zip(('id','name','type','file','size'),r)),None)
        if category!='all':tail+=' AND category=?';args.append(category)
        if category=='图片/贴图' and image_ids is not None:
            tail+=' AND id IN (SELECT value FROM json_each(?))';args.append(json.dumps(image_ids,ensure_ascii=False))
        if q:tail+=resource_search("id||' '||name||' '||type||' '||file","id")
    return select,tail,order,args,decode

def count(db,category,owner='',query='',**options):
    _,tail,_,args,_=plan(db,category,owner,query,**options);return db.execute('SELECT count(*)'+tail,args).fetchone()[0]

def sorted_resource_ids(db,owner='',query='',**options):
    """One SQL sort per all-resource filter; keep identities, not full cards or payloads."""
    _,tail,order,args,_=plan(db,'all',owner,query,**options)
    return tuple(r[0] for r in db.execute('SELECT r.id'+tail+' ORDER BY '+order,args))

def sorted_image_ids(db,query='',**options):
    """One ordered identity query for a filtered image family, then existing page windows."""
    _,tail,order,args,_=plan(db,'图片/贴图','',query,**options)
    return tuple(r[0] for r in db.execute('SELECT id'+tail+' ORDER BY '+order,args))

class QueryItems(Sequence):
    def __init__(self,db,category,owner,query,n,make_item,*,ordered_ids=None,**options):
        self.db=db;self.category=category;self.owner=owner;self.query=query;self.n=n;self.make_item=make_item;self.options=dict(options);self.ordered_ids=ordered_ids;self.sql,self.tail,self.order,self.args,self.decode=plan(db,category,owner,query,**options)
    def _item(self,row):
        item=self.make_item(self.db,self.category,*self.decode(row))
        if self.options.get('official_names') and isinstance(item,dict) and item.get('kind')=='resource':
            meta=(self.options.get('official_names') or {}).get(item['record']['id'])
            if meta:
                item['official_song_name']=dict(meta)
                item['title']=item['record']['name']
                item['subtitle']=meta['title']
        return item
    def __len__(self):return self.n
    def page(self,start,end):
        if self.ordered_ids is not None:
            ids=self.ordered_ids[start:end];result=[]
            for i in range(0,len(ids),400):
                chunk=ids[i:i+400]
                rows=self.db.execute('SELECT id,name,type,file,size FROM resource WHERE id IN ('+','.join('?' for _ in chunk)+')',chunk)
                byid={r[0]:r for r in rows}
                result.extend(self._item(byid[rid]) for rid in chunk)
            return result
        rows=self.db.execute('SELECT '+self.sql+self.tail+' ORDER BY '+self.order+' LIMIT ? OFFSET ?',(*self.args,end-start,start))
        return [self._item(r) for r in rows]
    def __getitem__(self,i):
        if isinstance(i,slice):
            start,end,step=i.indices(self.n)
            if step!=1:return [self[j] for j in range(start,end,step)]
            return self.page(start,max(start,end))
        if i<0:i+=self.n
        if not 0<=i<self.n:raise IndexError(i)
        return self.page(i,i+1)[0]
    def __iter__(self):
        if self.ordered_ids is not None:
            for start in range(0,self.n,400):yield from self.page(start,min(self.n,start+400))
            return
        for r in self.db.execute('SELECT '+self.sql+self.tail+' ORDER BY '+self.order,self.args):yield self._item(r)
