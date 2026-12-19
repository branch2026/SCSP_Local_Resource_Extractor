"""Phase 3 research prototype. No GUI, cache access, bundled game data or network.
Strict v030-1 import; explicit legacy audit mode is not production import.
"""
from collections import Counter, defaultdict
from pathlib import Path
import argparse, base64, hashlib, json, os, re, sqlite3, tempfile, time
from contextlib import closing
from functools import lru_cache

from .core import classify_type

class ContractError(ValueError): pass

def require(ok, msg):
    if not ok: raise ContractError(msg)

def load(path):
    raw=Path(path).read_bytes()
    obj=json.loads(raw.decode('utf-8-sig'))
    require(isinstance(obj,dict),f'{path}: expected object')
    return obj,hashlib.sha256(raw).hexdigest()

def text(value): return json.dumps(value,ensure_ascii=False,separators=(',',':'))
def arr(obj,key):
    val=obj.get(key); require(isinstance(val,list),f'{key}: expected list'); return val

def file_key(e):
    # Same catalog naming algorithm (checksum + varuint(size) + label_crc, MD5/Base32).
    n=e['size']; require(type(n) is int and n>=0,'invalid size')
    v=bytearray()
    while n>=128: v.append((n&127)|128); n>>=7
    v.append(n)
    b=int(e['checksum']).to_bytes(8,'big')+v+int(e['label_crc']).to_bytes(8,'big')
    return base64.b32encode(hashlib.md5(b).digest()).decode().rstrip('=')

def identity(group,ident,owner):
    require(isinstance(group,str) and isinstance(owner,str) and bool(owner) and type(ident) in (int,str) and str(ident)!='','invalid identity')
    return group,str(ident),owner

def identity_obj(r): return identity(r['group'],r['id'],r['character'])

class Catalog:
    def __init__(self,index):
        require(type(index.get('schema')) is int and index['schema']==1,'unsupported index schema')
        self.by_id={}; self.names=defaultdict(set); self.addresses=defaultdict(set); self.bases=defaultdict(set)
        for e in arr(index,'entries'):
            rid=e['id']; name=e['name']; cat=e['catalog']
            require(all(isinstance(s,str) and s for s in (rid,name,cat)), 'invalid resource identity')
            require(rid not in self.by_id,f'duplicate resource id: {rid}')
            require(e['file']==file_key(e),f'file key mismatch: {rid}')
            self.by_id[rid]=e; self.names[name].add(rid); self.bases[name.rsplit('/',1)[-1]].add(rid)
            for a in arr(e,'content_addresses'):
                if isinstance(a,str) and a:self.addresses[a].add(rid)
            require(all(isinstance(d,str) for d in arr(e,'dependencies')),f'invalid dependencies: {rid}')
        require(bool(self.by_id),'empty resource index')
    def resolve(self,ref,source):
        if not ref:return None,'empty',[]
        if ref in self.by_id:return ref,'exact_id',[]
        q=source['catalog']+'/'+ref
        if q in self.by_id:return q,'same_catalog',[]
        for status,matches in [('unique_name_or_address',self.names.get(ref,set())|self.addresses.get(ref,set())),('basename_candidate',self.bases.get(ref.rsplit('/',1)[-1],set()))]:
            if len(matches)==1:return next(iter(matches)),status,[]
            if len(matches)>1:return None,'ambiguous_'+status,sorted(matches)
        return None,'not_found',[]

DDL='''
CREATE TABLE metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE TABLE resource(id TEXT PRIMARY KEY,catalog TEXT,name TEXT,type TEXT,file TEXT,size INTEGER,payload TEXT,category TEXT);
CREATE INDEX resource_file ON resource(file);
CREATE INDEX resource_type ON resource(type);
CREATE INDEX resource_category ON resource(category);
CREATE TABLE dependency(source TEXT REFERENCES resource(id),position INTEGER,reference TEXT,target TEXT REFERENCES resource(id),status TEXT,candidates TEXT,PRIMARY KEY(source,position));
CREATE INDEX dependency_target ON dependency(target);
CREATE TABLE character(code TEXT PRIMARY KEY,name TEXT,payload TEXT);
CREATE TABLE wardrobe(grp TEXT,id TEXT,owner TEXT REFERENCES character(code),semantic_class TEXT,payload TEXT,PRIMARY KEY(grp,id,owner));
CREATE INDEX wardrobe_owner ON wardrobe(owner,grp);
CREATE TABLE outfit(id TEXT,owner TEXT REFERENCES character(code),name TEXT,payload TEXT,PRIMARY KEY(id,owner));
CREATE TABLE outfit_link(set_id TEXT,owner TEXT,role TEXT,position INTEGER,grp TEXT,requested_id TEXT,target_id TEXT,status TEXT,payload TEXT,PRIMARY KEY(set_id,owner,role,position),FOREIGN KEY(set_id,owner) REFERENCES outfit(id,owner),FOREIGN KEY(grp,target_id,owner) REFERENCES wardrobe(grp,id,owner));
CREATE TABLE asset_ref(grp TEXT,id TEXT,owner TEXT,role TEXT,position INTEGER,resource_id TEXT REFERENCES resource(id),status TEXT,payload TEXT,PRIMARY KEY(grp,id,owner,role,position));
'''
# Build secondary indexes once, after bulk rows have been inserted. Primary
# keys and foreign keys remain active throughout the transaction.
TABLE_DDL='\n'.join(line for line in DDL.splitlines() if not line.startswith('CREATE INDEX '))
SECONDARY_DDL=[line for line in DDL.splitlines() if line.startswith('CREATE INDEX ')]
def add_secondary_indexes(db):
    for ddl in SECONDARY_DDL:db.execute(ddl)

def build(index_path, master_dir, output, *, legacy_audit=False, index_snapshot=None):
    t=time.perf_counter(); master=Path(master_dir) if master_dir is not None else None; output=Path(output)
    snapshot_meta=None
    if master is not None and index_snapshot is not None and not legacy_audit:
        # Source bytes are hashed, not parsed; the private, validated index-only
        # snapshot supplies the exact metadata for asset evidence checks.
        h=hashlib.sha256()
        with Path(index_path).open('rb') as f:
            for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
        ih=h.hexdigest()
        try:
            with closing(sqlite3.connect(Path(index_snapshot).resolve().as_uri()+'?mode=ro',uri=True)) as src:
                old={k:json.loads(v) for k,v in src.execute('SELECT key,value FROM metadata')}
                if old.get('mode')=='INDEX_ONLY' and old.get('index_sha256')==ih and 'category_counts' in old and old.get('resources')==src.execute('SELECT count(*) FROM resource').fetchone()[0]:snapshot_meta=old
        except (OSError,sqlite3.Error,ValueError):pass
    if snapshot_meta is None:index,ih=load(index_path)
    else:index={'resource_version':snapshot_meta['resource_version'],'game_version':snapshot_meta['game_version']}
    if master is None:
        require(not legacy_audit, 'index-only is not legacy audit')
        return build_index_only(index, ih, index_path, output, t)
    chars,ch=load(master/'character-data.json'); wardrobe,wh=load(master/'wardrobe-data.json')
    version=index.get('resource_version'); game=index.get('game_version')
    require(isinstance(version,str) and bool(re.fullmatch(r'\d+@[^\s]+',version)),'missing full resource version')
    require(isinstance(game,str) and game,'missing game version')
    for obj in (chars,wardrobe):
        require(obj.get('resource_version')==version,'resource version mismatch')
        require(obj.get('game_version')==game,'game version mismatch')
    if legacy_audit:
        manifest_hash=None; mode='LEGACY_AUDIT_ONLY'
    else:
        manifest,manifest_hash=load(master/'export-manifest.json'); mode='STRICT_CONTRACT'
        require(manifest.get('schemaVersion')==chars.get('schemaVersion')==wardrobe.get('schemaVersion')=='v030-1','unsupported master schema')
        require(manifest.get('resourceVersion')==version and manifest.get('gameVersion')==game,'manifest version mismatch')
        require(manifest.get('index_sha256')==ih,'index SHA-256 mismatch')
        require(manifest.get('schema_compatibility',{}).get('result')=='PASS','schema compatibility not PASS')
        schema=wardrobe.get('association_schema',{})
        require(schema==manifest.get('wardrobe_association_schema') and schema.get('version')==1 and schema.get('record_key')==['group','id','character'] and schema.get('hair_candidate_scope')=='same_version_catalog','association schema mismatch')
    cat=Catalog(index) if snapshot_meta is None else None; names=chars['characters']; require(isinstance(names,dict) and names,'invalid character map')
    profiles={}
    if not legacy_audit:
        for p in arr(chars,'profiles'):
            code=p['code']; require(code in names and code not in profiles and p.get('name')==names[code],f'profile mismatch: {code}'); profiles[code]=p
        require(set(names)==set(profiles),'profile coverage mismatch')
    records={}; owners=defaultdict(set)
    for r in arr(wardrobe,'records'):
        k=identity_obj(r); require(k[0] in ('dress','hair','accessory') and k[2] in names,'invalid wardrobe owner/group')
        require(k not in records,f'duplicate wardrobe identity: {k}')
        if not legacy_audit:require(identity_obj(r['identity'])==k,f'identity mismatch: {k}')
        records[k]=r; owners[k[:2]].add(k[2])
    require(records,'empty wardrobe')
    report={'mode':mode,'resource_version':version,'game_version':game,'index_sha256':ih,'character_sha256_observed':ch,'wardrobe_sha256_observed':wh,'manifest_sha256_observed':manifest_hash,'output_hash_authentication':False,'runtime_verified':False,'resources':len(cat.by_id) if cat is not None else snapshot_meta['resources'],'characters':len(names),'wardrobe':len(records),'dependencies':{},'outfit_links':{},'asset_refs':{},'index_snapshot_reused':False}
    dep_counts=Counter(); link_counts=Counter(); asset_counts=Counter()
    def target(group,ident,owner):
        k=identity(group,ident,owner)
        if k in records:return k[1],'matched_same_character'
        return None,'owner_mismatch' if owners[k[:2]] else 'missing_record'
    def link(set_id,owner,role,pos,group,ident,evidence=None,empty=False):
        tid,status=(None,'empty') if empty else target(group,ident,owner)
        if evidence is not None:
            require(evidence.get('status')==status,f'link status mismatch: {set_id}/{role}/{pos}')
            if tid is not None:require(identity_obj(evidence['identity'])==(group,tid,owner),f'link target mismatch: {set_id}/{role}/{pos}')
        link_counts[status]+=1
        return (set_id,owner,role,pos,group,str(ident),tid,status,text(evidence or {}))
    @lru_cache(maxsize=32768)
    def get_resource(rid):
        if cat is not None:return cat.by_id.get(rid)
        result=db.execute('SELECT name,size,type,file FROM resource WHERE id=?',(rid,)).fetchone()
        return dict(zip(('name','size','type','file'),result)) if result else None
    def asset_rows(k,r,role,items):
        for pos,m in enumerate(items):
            rid=m['id']; e=get_resource(rid); status='index_candidate' if e else 'missing_index'
            fields=('name','size','type','file')
            if e and any(f in m and m[f]!=e.get(f) for f in fields):status='index_conflict'
            elif e and any(f not in m for f in fields):status='legacy_incomplete_evidence' if legacy_audit else 'index_conflict'
            elif e:status='index_candidate'
            if not legacy_audit:require(status=='index_candidate',f'asset evidence mismatch: {k}/{role}/{rid}')
            asset_counts[status]+=1; yield (*k,role,pos,rid if status in ('index_candidate','legacy_incomplete_evidence') else None,status,text(m))
    require(output.resolve() not in {Path(index_path).resolve(),*(p.resolve() for p in master.glob('*.json'))},'output must not overwrite source data')
    output.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(prefix='.catalog-',suffix='.sqlite',dir=output.parent);os.close(fd)
    db=None
    try:
        db=sqlite3.connect(tmp); db.execute('PRAGMA foreign_keys=ON')
        # Only the private index-only database created by this running GUI may be passed here.
        if snapshot_meta is not None:
            with closing(sqlite3.connect(Path(index_snapshot).resolve().as_uri()+'?mode=ro',uri=True)) as src:
                old={k:json.loads(v) for k,v in src.execute('SELECT key,value FROM metadata')}
                if (old.get('mode')=='INDEX_ONLY' and old.get('index_sha256')==ih and old.get('resource_version')==version and old.get('game_version')==game and old.get('resources')==report['resources'] and 'category_counts' in old):
                    src.backup(db);report['index_snapshot_reused']=True;dep_counts.update(old['dependencies'])
        if not report['index_snapshot_reused']:
            require(cat is not None,'validated snapshot changed during import');db.executescript(TABLE_DDL)
        with db:
            if report['index_snapshot_reused']:db.execute('DELETE FROM metadata')
            else:
                db.executemany('INSERT INTO resource VALUES(?,?,?,?,?,?,?,?)',((r['id'],r['catalog'],r['name'],r['type'],r['file'],r['size'],text(r),classify_type(r)) for r in cat.by_id.values()))
                def dependencies():
                    for e in cat.by_id.values():
                        for pos,ref in enumerate(e['dependencies']):
                            rid,status,candidates=cat.resolve(ref,e);dep_counts[status]+=1
                            yield e['id'],pos,ref,rid,status,text(candidates)
                db.executemany('INSERT INTO dependency VALUES(?,?,?,?,?,?)',dependencies())
            db.executemany('INSERT INTO character VALUES(?,?,?)',((c,n,text(profiles.get(c,{}))) for c,n in names.items()))
            db.executemany('INSERT INTO wardrobe VALUES(?,?,?,?,?)',((*k,r.get('semantic_class') or r.get('subtype') or k[0],text(r)) for k,r in records.items()))
            for k,r in records.items():
                icon=r.get('icon')
                if icon:
                    e=get_resource(icon); status='index_candidate' if e and r.get('icon_hash')==e['file'] else 'index_conflict'
                    if not legacy_audit:require(status=='index_candidate',f'icon mismatch: {k}')
                    asset_counts[status]+=1;db.execute('INSERT INTO asset_ref VALUES(?,?,?,?,?,?,?,?)',(*k,'icon',0,icon if status=='index_candidate' else None,status,text({'id':icon,'file':r.get('icon_hash')})))
                for role in ('models','preferred_models','alternative_models','textures','materials','appearance_prefabs'):
                    db.executemany('INSERT INTO asset_ref VALUES(?,?,?,?,?,?,?,?)',asset_rows(k,r,role,r.get(role,[])))
                if 'hair_models' in r:
                    require(r['hair_models'].get('official_default') is None,'unsupported official default claim')
                    db.executemany('INSERT INTO asset_ref VALUES(?,?,?,?,?,?,?,?)',asset_rows(k,r,'hair_candidates',r['hair_models']['candidates']))
            for c,p in profiles.items():
                db.executemany('INSERT INTO asset_ref VALUES(?,?,?,?,?,?,?,?)',asset_rows(('head',str(p['id']),c),p,'head_models',p.get('head_models',[])))
            for s in arr(wardrobe,'sets'):
                sid,owner=str(s['id']),s['character'];require(owner in names,'unknown outfit owner')
                db.execute('INSERT INTO outfit VALUES(?,?,?,?)',(sid,owner,s.get('name'),text(s)))
                if legacy_audit:
                    links=[link(sid,owner,'legacy_part',pos,p['group'],p['id']) for pos,p in enumerate(s['parts'])]
                else:
                    require(identity_obj(s['identity'])==('costume_set',sid,owner),'outfit identity mismatch')
                    a=s['associations'];links=[link(sid,owner,g,0,g,s[g+'_id'],a[g]) for g in ('dress','hair')]
                    slots=arr(a,'explicit_accessory_slots'); ids=arr(s,'accessory_ids'); require(len(slots)==len(ids),'slot count mismatch')
                    for pos,(slot,ident) in enumerate(zip(slots,ids)):
                        require(slot.get('slot_index')==pos and slot.get('id')==ident,'slot order/id mismatch')
                        links.append(link(sid,owner,'explicit_accessory',pos,'accessory',ident,slot,empty=ident==0))
                    hair=records.get(('hair',str(s['hair_id']),owner)); expected=list(dict.fromkeys(filter(None,hair['linked_resources']))) if hair else []
                    derived=arr(a,'hairstyle_derived_headwear');require([d['resource_id'] for d in derived]==expected,'derived headwear mismatch')
                    for pos,d in enumerate(derived):
                        rid=d['resource_id'];ident=f'headwear-{owner}-{rid}'; r=records.get(('accessory',ident,owner))
                        if r:require(r.get('derived_from')=='hairstyle_headwear' and r.get('resource')==rid and hair['id'] in r.get('source_hair_ids',[]),'headwear provenance mismatch')
                        links.append(link(sid,owner,'derived_headwear',pos,'accessory',ident,d))
                db.executemany('INSERT INTO outfit_link VALUES(?,?,?,?,?,?,?,?,?)',links)
            if not report['index_snapshot_reused']:add_secondary_indexes(db)
            report.update(category_counts=dict(db.execute('SELECT category,count(*) FROM resource GROUP BY category')),dependencies=dict(dep_counts),outfit_links=dict(link_counts),asset_refs=dict(asset_counts),outfits=db.execute('SELECT count(*) FROM outfit').fetchone()[0],elapsed_seconds=round(time.perf_counter()-t,3))
            db.executemany('INSERT INTO metadata VALUES(?,?)',((k,text(v)) for k,v in report.items()))
        require(db.execute('PRAGMA foreign_key_check').fetchone() is None,'foreign key check failed')
        require(db.execute('PRAGMA quick_check').fetchone()[0]=='ok','SQLite integrity check failed')
        db.close();db=None;os.replace(tmp,output)
        return report
    finally:
        if db is not None:db.close()
        if os.path.exists(tmp):os.unlink(tmp)


def build_index_only(index, ih, index_path, output, t):
    version=index.get('resource_version'); game=index.get('game_version')
    require(isinstance(version,str) and bool(re.fullmatch(r'\d+@[^\s]+',version)), 'missing full resource version')
    require(isinstance(game,str) and game,'missing game version')
    cat=Catalog(index); require(output.resolve()!=Path(index_path).resolve(),'output must not overwrite source data')
    output.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(prefix='.catalog-',suffix='.sqlite',dir=output.parent);os.close(fd)
    db=None; counts=Counter()
    try:
        db=sqlite3.connect(tmp);db.execute('PRAGMA foreign_keys=ON');db.executescript(TABLE_DDL)
        with db:
            db.executemany('INSERT INTO resource VALUES(?,?,?,?,?,?,?,?)',((r['id'],r['catalog'],r['name'],r['type'],r['file'],r['size'],text(r),classify_type(r)) for r in cat.by_id.values()))
            def dependencies():
                for e in cat.by_id.values():
                    for pos,ref in enumerate(e['dependencies']):
                        rid,status,candidates=cat.resolve(ref,e);counts[status]+=1
                        yield e['id'],pos,ref,rid,status,text(candidates)
            db.executemany('INSERT INTO dependency VALUES(?,?,?,?,?,?)',dependencies())
            add_secondary_indexes(db)
            report=dict(mode='INDEX_ONLY',resource_version=version,game_version=game,index_sha256=ih,resources=len(cat.by_id),characters=0,wardrobe=0,outfits=0,dependencies=dict(counts),category_counts=dict(db.execute('SELECT category,count(*) FROM resource GROUP BY category')),runtime_verified=False,elapsed_seconds=round(time.perf_counter()-t,3))
            db.executemany('INSERT INTO metadata VALUES(?,?)',((k,text(v)) for k,v in report.items()))
        require(db.execute('PRAGMA foreign_key_check').fetchone() is None,'foreign key check failed')
        require(db.execute('PRAGMA quick_check').fetchone()[0]=='ok','SQLite integrity check failed')
        db.close();db=None;os.replace(tmp,output);return report
    finally:
        if db is not None:db.close()
        if os.path.exists(tmp):os.unlink(tmp)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('index');p.add_argument('master_dir');p.add_argument('output');p.add_argument('--legacy-audit',action='store_true');a=p.parse_args()
    print(json.dumps(build(a.index,a.master_dir,a.output,legacy_audit=a.legacy_audit),ensure_ascii=False,indent=2))
