"""Read-only GUI-facing catalog adapter; only validated catalog rows are used."""
import json, sqlite3, re
from pathlib import Path
from .core import classify_type, CacheResult
from .cache_engine import checked, validate_entry, CacheError
META_CATEGORIES={'wardrobe','dress','hair','accessory','sets','角色'}
def connect(path):
    db=sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True)
    db.execute('PRAGMA query_only=ON');return db

def payload(db,rid):
    row=db.execute('SELECT payload FROM resource WHERE id=?',(rid,)).fetchone()
    return json.loads(row[0]) if row else None

def metadata(db): return {k:json.loads(v) for k,v in db.execute('SELECT key,value FROM metadata')}

def item_key(kind,*parts): return json.dumps([kind,*map(str,parts)],ensure_ascii=False,separators=(',',':'))

def rows(db,category,owner='',query=''):
    if category.startswith(('scope:','semantic:')) or category=='song-families':
        from .paged_query import plan
        select,tail,order,args,decode=plan(db,category,owner,query)
        return [decode(r) for r in db.execute('SELECT '+select+tail+' ORDER BY '+order,args)]
    q=query.casefold(); db.create_function('fold',1,lambda s:str(s or '').casefold());db.create_function('category',2,lambda t,n:classify_type({'type':t,'name':n}))
    if category in ('wardrobe','dress','hair','accessory'):
        sql='SELECT w.payload,c.name FROM wardrobe w JOIN character c ON w.owner=c.code WHERE 1=1';args=[]
        if category!='wardrobe':sql+=' AND w.grp=?';args.append(category)
        if owner:sql+=' AND w.owner=?';args.append(owner)
        if q:sql+=' AND instr(fold(w.payload || coalesce(c.name,\'\')),?)>0';args.append(q)
        return [(json.loads(p),n) for p,n in db.execute(sql,args)]
    if category=='sets':
        sql='SELECT o.payload,c.name FROM outfit o JOIN character c ON o.owner=c.code WHERE 1=1';args=[]
        if owner:sql+=' AND o.owner=?';args.append(owner)
        if q:sql+=' AND instr(fold(o.payload || coalesce(c.name,\'\')),?)>0';args.append(q)
        return [(json.loads(p),n) for p,n in db.execute(sql,args)]
    if category=='角色':
        return [(dict(character=c,name=n),n) for c,n in db.execute('SELECT code,name FROM character ORDER BY code') if (not owner or owner==c) and (not q or q in (c+' '+str(n)).casefold())]
    sql='SELECT id,name,type,file,size FROM resource WHERE 1=1';args=[]
    if category!='all':
        # Older audit databases lack the materialized category column.
        column='category' if any(r[1]=='category' for r in db.execute('PRAGMA table_info(resource)')) else 'category(type,name)'
        sql+=f' AND {column}=?';args.append(category)
    if q:sql+=' AND instr(fold(id||\' \'||name||\' \'||type||\' \'||file),?)>0';args.append(q)
    return [(dict(zip(('id','name','type','file','size'),r)),None) for r in db.execute(sql,args)]

def wardrobe_components(db,kind,r):
    """Resolve same-character component identities without flattening their resources."""
    owners=[];issues=[];owner=r['character']
    if kind=='wardrobe':owners=[(r['group'],str(r['id']),owner)]
    elif kind=='set':
        for grp,requested,tid,status,role,pos in db.execute('SELECT grp,requested_id,target_id,status,role,position FROM outfit_link WHERE set_id=? AND owner=? ORDER BY role,position',(str(r['id']),owner)):
            if status=='matched_same_character':owners.append((grp,tid,owner))
            elif status!='empty':issues.append(dict(status=status,group=grp,requested_id=requested,role=role,position=pos))
    return list(dict.fromkeys(owners)),issues

def references(db,kind,r):
    if kind=='resource': return [r['id']],[]
    if kind=='song':
        row=db.execute('SELECT payload FROM song_family WHERE code=?',(r['code'],)).fetchone()
        if not row:return [],[{'status':'unknown_song_family'}]
        plan=json.loads(row[0])['plan'];ids=plan['resource_ids'];issues=[]
        if plan['status']!='ready':issues.append({'status':plan['status'],'error':plan.get('error'),'missing':plan.get('detail',{}).get('missing_companions',[])})
        return ids,issues
    if kind=='character':return [],[]
    owners,issues=wardrobe_components(db,kind,r)
    ids=[]
    for k in dict.fromkeys(owners):
        for rid,status,role in db.execute('SELECT resource_id,status,role FROM asset_ref WHERE grp=? AND id=? AND owner=?',k):
            if rid and status=='index_candidate':ids.append(rid)
            else:issues.append(dict(status=status,identity=k,role=role))
    return list(dict.fromkeys(ids)),issues

# Exact filename families from the imported index; not runtime-verified portraits.
PORTRAIT_FAMILIES=('phonechricon','ourstreamchricon','twestachricon','shinyrunway_filter_face')

def portrait_catalog(db,owners):
    wanted={}
    for owner in dict.fromkeys(str(x) for x in owners):
        if not re.fullmatch(r'[0-9]{2,3}',owner):continue
        for family in PORTRAIT_FAMILIES:wanted[f'{family}_{owner}.png']=owner
    found={};result={owner:[] for owner in wanted.values()};names=list(wanted)
    for start in range(0,len(names),400):
        chunk=names[start:start+400]
        for name,rid in db.execute('SELECT name,id FROM resource WHERE name IN ('+','.join('?' for _ in chunk)+') AND type=?',(*chunk,'png')):
            found.setdefault(name,[]).append(rid)
    for name,owner in wanted.items():
        matches=found.get(name,[])
        if len(matches)==1:result[owner].append(payload(db,matches[0]))
    # Square icon fallback: exact two-digit owner, only if all original families have no candidate.
    # This is filename evidence, not a Master Data outfit link or a runtime default portrait.
    fallback={f'cb_icon_sq_7{owner}001.png':owner for owner,candidates in result.items()
              if not candidates and re.fullmatch(r'[0-9]{2}',owner)}
    if fallback:
        found={};names=list(fallback)
        for start in range(0,len(names),400):
            chunk=names[start:start+400]
            for name,rid in db.execute('SELECT name,id FROM resource WHERE name IN ('+','.join('?' for _ in chunk)+') AND type=?',(*chunk,'png')):
                found.setdefault(name,[]).append(rid)
        for name,owner in fallback.items():
            matches=found.get(name,[])
            if len(matches)==1:result[owner].append(payload(db,matches[0]))
    return result

def cover_info(db,kind,r,portraits=None,music_candidates=None):
    if kind=='song':
        from .music_cover import resolve_song
        return resolve_song(db,r,music_candidates)
    if kind=='resource':
        from .music_cover import resolve
        music=resolve(db,r,music_candidates)
        if music is not None:return music
        e=payload(db,r['id']) if r['type'].lower() in ('png','jpg','jpeg','webp','tga','bmp') else None
        return e,{'source':'resource_self' if e else 'not_image'}
    if kind=='character':
        owner=r['character'];candidates=(portraits if portraits is not None else portrait_catalog(db,[owner])).get(owner,[])
        return (dict(candidates[0],_portrait_alternatives=candidates) if candidates else None),{'source':'same_character_filename_candidate' if candidates else 'no_unique_portrait_candidate','candidate_ids':[e['id'] for e in candidates],'runtime_verified':False}
    if kind=='wardrobe':key=(r['group'],str(r['id']),r['character']);source='master_icon'
    elif kind=='set':
        row=db.execute("SELECT grp,target_id,owner FROM outfit_link WHERE set_id=? AND owner=? AND role='dress' AND status='matched_same_character'",(str(r['id']),r['character'])).fetchone()
        if not row:return None,{'source':'no_matched_dress','set_preview_is_dress_proxy':True}
        key=row;source='matched_dress_icon'
    else:return None,{'source':'not_image'}
    refs=db.execute("SELECT resource_id,status FROM asset_ref WHERE grp=? AND id=? AND owner=? AND role='icon'",key).fetchall()
    ids=list(dict.fromkeys(rid for rid,status in refs if rid and status=='index_candidate'))
    e=payload(db,ids[0]) if len(ids)==1 else None
    info={'source':source if e else 'ambiguous_icon_mapping' if len(ids)>1 else 'no_icon_mapping','identity':list(key),'resource_id':e['id'] if e else None}
    if kind=='set':info['set_preview_is_dress_proxy']=True
    return e,info

def icon(db,kind,r):
    e,_=cover_info(db,kind,r)
    return e['id'] if e else None

def cache_status(root,e):
    """Fast existence/size indication only. Export and preview do full read_resource."""
    try:
        validate_entry(e);root=checked(root);k=e['file'];expected=e['size'];bad=None
        for p in (root/k[:2]/k,root/k,root/k[:2]/k[2:]):
            p=checked(p)
            if not p.is_file():continue
            size=p.stat().st_size
            if size==expected:return CacheResult(p,'cached',size,expected)
            if e['resource_type']==1 and size==expected+4:
                with p.open('rb') as f:
                    if f.read(4)==b'\xba\x01\x00\x00':return CacheResult(p,'candidate',size,expected,True)
            bad=CacheResult(p,'size_mismatch',size,expected)
        return bad or CacheResult(None,'missing',None,expected)
    except (OSError,ValueError,KeyError,TypeError):return CacheResult(None,'invalid')
