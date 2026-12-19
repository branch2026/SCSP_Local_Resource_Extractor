"""Offline semantic layer. Source rows, identity links and export contracts are immutable.
The upstream rules remain byte-identical. No downloader network functions are called.
"""
import collections, hashlib, json, re, sys, time
from bisect import bisect_left
from pathlib import Path, PurePosixPath
from .catalog_db import require
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'upstream'))
import resource_taxonomy as tax
import scsp_download as upstream
from scsp_scene_names import scene_names
from audio_companions import with_audio_pairs
from song_delivery import select_companions

LIBRARIES={'motion':'动作库','scene':'场景库','audio':'音频库','model':'人物模型库','other':'其他语义资源'}
SONGS='song-families'

def pack(x):return json.dumps(x,ensure_ascii=False,separators=(',',':'))

def source_names(master,meta):
    if not master or not (Path(master)/'song-names.json').is_file():return {},None
    raw=(Path(master)/'song-names.json').read_bytes();doc=json.loads(raw.decode('utf-8-sig'))
    require(isinstance(doc,dict) and all(doc.get(k)==meta[k] for k in ('game_version','resource_version')),'song-names.json 版本不匹配')
    songs=doc.get('songs');require(isinstance(songs,dict),'song-names.json 缺少 songs')
    for code,v in songs.items():
        require(isinstance(code,str) and isinstance(v,dict) and isinstance(v.get('title'),str) and bool(v['title']),'song-names.json 无效歌曲记录')
    return songs,hashlib.sha256(raw).hexdigest()

def formation(code,forms,characters,byid):
    if code not in forms:return {'status':'not_supplied'}
    f=forms[code];e=byid.get(f['source']) if isinstance(f,dict) and isinstance(f.get('source'),str) else None
    members=f.get('members') if isinstance(f,dict) else None
    if not e or e['name'].rsplit('/',1)[-1]!=code+'_unit.json' or not isinstance(members,list) or not members:
        return {'status':'invalid_source'}
    if f.get('index_file',e['file'])!=e['file'] or f.get('raw_size',e['size'])!=e['size']:
        return {'status':'invalid_source'}
    for i,m in enumerate(members,1):
        if not isinstance(m,dict) or m.get('position')!=i or type(m.get('character_id')) is not int or f"{m['character_id']:02d}" not in characters:
            return {'status':'invalid_members'}
    return {'status':'same_version_imported_metadata','runtime_verified':False,'source':f['source'],'source_sha256':f.get('source_sha256'),'position_basis':f.get('position_basis'),'members':members}

class FamilyIndex:
    def __init__(self,entries):
        self.names=collections.defaultdict(list)
        for e in entries:self.names[PurePosixPath(e['name']).name.lower()].append(e)
        self.keys=sorted(self.names)
    def family(self,code):
        stem=code.split('_',1)[1];keys=set()
        for prefix in (code+'_',code+'.',stem+'_'):
            start=bisect_left(self.keys,prefix)
            for i in range(start,len(self.keys)):
                n=self.keys[i]
                if not n.startswith(prefix):break
                keys.add(n)
        if stem+'.playable' in self.names:keys.add(stem+'.playable')
        return [e for n in sorted(keys) for e in self.names[n]]

def family_plan(entries, code):
    """Narrow by exact basename families; still call original selector for its rules."""
    chosen=entries.family(code)
    try:
        selected,detail=upstream.select_song(chosen,code)
        selected,detail=select_companions(selected,detail,{'expression':True,'camera':True,'timeline':True})
        return dict(status='missing_companions' if detail['missing_companions'] else 'ready',resource_ids=[e['id'] for e in selected],detail=detail)
    except (upstream.DownloadError,ValueError) as e:return dict(status='ambiguous_or_invalid',resource_ids=[],error=str(e))

def populate(db,meta,master=None,*,names_override=None,characters_override=None):
    """Populate only private build DB. Overrides are for explicit research audits, never GUI imports."""
    t=time.perf_counter();entries=[json.loads(p) for p, in db.execute('SELECT payload FROM resource')];byid={e['id']:e for e in entries}
    names,nh=source_names(master,meta) if names_override is None else (names_override,None)
    cdoc=characters_override if characters_override is not None else (json.loads((Path(master)/'character-data.json').read_bytes().decode('utf-8-sig')) if master else {})
    chars=cdoc.get('characters',{});forms=cdoc.get('formations',{}) or {};require(isinstance(forms,dict),'formations 应为对象')
    families=upstream.discover_songs(entries);codes={f['code'] for f in families};classes={e['id']:tax.classify_resource(e,codes) for e in entries}
    labels=scene_names(entries,classes,names)
    db.execute('DROP TABLE IF EXISTS song_resource');db.execute('DROP TABLE IF EXISTS song_member');db.execute('DROP TABLE IF EXISTS semantic_resource');db.execute('DROP TABLE IF EXISTS song_family');db.execute('DROP TABLE IF EXISTS semantic_audio_pair')
    db.execute('CREATE TABLE semantic_resource(resource_id TEXT PRIMARY KEY REFERENCES resource(id),category TEXT NOT NULL,scope TEXT NOT NULL,basis TEXT NOT NULL,character_hint TEXT NOT NULL,display_name TEXT NOT NULL,labels TEXT NOT NULL)')
    db.execute('CREATE TABLE song_family(code TEXT PRIMARY KEY,title TEXT NOT NULL,artist TEXT NOT NULL,payload TEXT NOT NULL)')
    db.execute('CREATE TABLE song_member(code TEXT REFERENCES song_family(code),owner TEXT,PRIMARY KEY(code,owner))')
    db.execute('CREATE TABLE song_resource(code TEXT REFERENCES song_family(code),resource_id TEXT REFERENCES resource(id),role TEXT,PRIMARY KEY(code,resource_id))')
    db.execute('CREATE INDEX song_resource_reverse ON song_resource(resource_id,code)')
    db.execute('CREATE TABLE semantic_audio_pair(resource_id TEXT PRIMARY KEY REFERENCES resource(id),payload TEXT NOT NULL)')
    db.executemany('INSERT INTO semantic_resource VALUES(?,?,?,?,?,?,?)',((e['id'],classes[e['id']]['category'],classes[e['id']]['scope'],classes[e['id']]['category_basis'],tax.character_hint(e),labels.get(e['id'],{}).get('display_name',''),pack(labels.get(e['id'],{}))) for e in entries))
    db.execute('CREATE INDEX semantic_scope ON semantic_resource(scope,category,resource_id)');db.execute('CREATE INDEX semantic_category ON semantic_resource(category,resource_id)');db.execute('CREATE INDEX semantic_owner ON semantic_resource(character_hint,scope,category)')
    # Group by exact audio basename with upstream function, including ambiguous sidecars.
    groups=collections.defaultdict(list)
    for e in entries:
        if e['type'] in ('acb','awb'):groups[e['name'][:-4].casefold()].append(e)
    paired=ambiguous=0
    for group in groups.values():
        for e in group:
            try:
                ids=[v['id'] for v in with_audio_pairs(group,[e]) if v['id']!=e['id']]
                if ids:paired+=1;db.execute('INSERT INTO semantic_audio_pair VALUES(?,?)',(e['id'],pack({'status':'exact_name','resource_ids':ids})))
            except ValueError as exc:
                ambiguous+=1;db.execute('INSERT INTO semantic_audio_pair VALUES(?,?)',(e['id'],pack({'status':'ambiguous','error':str(exc)})))
    basename=FamilyIndex(entries)
    stats=collections.Counter();formations=collections.Counter()
    for f in families:
        code=f['code'];song=names.get(code,{});p=family_plan(basename,code);form=formation(code,forms,chars,byid)
        stats[p['status']]+=1;formations[form['status']]+=1
        record={**f,'title':song.get('title',''),'artist':song.get('artist',''),'song_metadata':song,'formation':form,'plan':p,'source':'upstream v0.1.8 index rules; no decoded animation validation'}
        db.execute('INSERT INTO song_family VALUES(?,?,?,?)',(code,record['title'],record['artist'],pack(record)))
        db.executemany('INSERT INTO song_resource VALUES(?,?,?)',((code,rid,role) for rid,role in p.get('detail',{}).get('roles',{}).items()))
        db.executemany('INSERT INTO song_member VALUES(?,?)',((code,owner) for owner in sorted({f"{m['character_id']:02d}" for m in form.get('members',[])})))
    count=db.execute('SELECT count(*) FROM semantic_resource').fetchone()[0];require(count==len(entries),'语义分类覆盖不一致')
    return dict(semantic_counts=dict(db.execute('SELECT category,count(*) FROM semantic_resource GROUP BY category')),semantic_scopes=dict(db.execute('SELECT scope,count(*) FROM semantic_resource GROUP BY scope')),song_families=len(families),song_titles=sum(bool(names.get(f['code'],{}).get('title')) for f in families),song_plan_status=dict(stats),formation_status=dict(formations),audio_pair_links=paired,audio_pair_ambiguities=ambiguous,song_names_sha256_observed=nh,semantic_seconds=round(time.perf_counter()-t,3))

def info(db,rid):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='semantic_resource'").fetchone():return {}
    row=db.execute('SELECT category,scope,basis,character_hint,display_name,labels FROM semantic_resource WHERE resource_id=?',(rid,)).fetchone()
    if not row:return {}
    c,s,b,h,d,l=row
    result={'分类':tax.CATEGORY_INFO[c][0],'范围':s,'分类依据':b,'人物编号候选':h,'名称关联':json.loads(l)}
    pair=db.execute('SELECT payload FROM semantic_audio_pair WHERE resource_id=?',(rid,)).fetchone()
    if pair:result['音频配对']=json.loads(pair[0])
    related=[{'code':c,'title':t,'role':role} for c,t,role in db.execute('SELECT f.code,f.title,s.role FROM song_resource s JOIN song_family f ON f.code=s.code WHERE s.resource_id=? ORDER BY f.code',(rid,))]
    if related:result['歌曲文件族关联']=related
    return result
