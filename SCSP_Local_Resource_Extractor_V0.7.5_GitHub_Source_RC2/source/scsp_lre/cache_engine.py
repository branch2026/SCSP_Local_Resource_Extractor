"""Independent Phase 4 research prototype. No writes to source cache."""
from __future__ import annotations
import hashlib, io, json, os, re, sqlite3, stat, struct, tempfile
from collections import deque
from pathlib import Path
from .codec import real_name, decode_asset
PREFIX=b'\xba\x01\x00\x00'
MAX_RAW=128*1024*1024
MAX_PIXELS=4096*4096
class CacheError(ValueError): pass

def checked(p):
    p=Path(os.path.abspath(p))
    for a in (p,*p.parents):
        try: s=a.lstat()
        except FileNotFoundError: continue
        if stat.S_ISLNK(s.st_mode) or getattr(s,'st_file_attributes',0)&0x400: raise CacheError(f'unsafe_path: {a}')
    return p

def separate(a,b):
    a,b=checked(a),checked(b)
    if a==b or a.is_relative_to(b) or b.is_relative_to(a): raise CacheError('overlapping_source_destination')

def validate_entry(e):
    for k in ('size','checksum','seed','label_crc','resource_type'):
        if type(e.get(k)) is not int or not 0<=e[k]<2**64: raise CacheError('invalid_metadata:'+k)
    if not 0<e['size']<=MAX_RAW: raise CacheError('size_limit')
    if not isinstance(e.get('file'),str) or not re.fullmatch('[A-Z2-7]{26}',e['file']) or real_name(e)!=e['file']: raise CacheError('invalid_file_key')
    if e['resource_type'] not in (0,1,64,65,66): raise CacheError('unsupported_resource_type')
    if e.get('sha256') is not None and not re.fullmatch('[0-9a-fA-F]{64}',str(e['sha256'])): raise CacheError('invalid_sha256')

def unity_header(data):
    # Minimal UnityFS structural check, not a Unity object/parser validation.
    f=io.BytesIO(data)
    def cstr():
        v=bytearray()
        for _ in range(256):
            b=f.read(1)
            if b==b'\0': return bytes(v)
            if not b: break
            v+=b
        raise CacheError('invalid_unityfs_string')
    try:
        if cstr()!=b'UnityFS': raise CacheError('invalid_unityfs_magic')
        version,=struct.unpack('>I',f.read(4)); cstr(); cstr()
        total,compressed,uncompressed,flags=struct.unpack('>QIII',f.read(20))
    except struct.error as exc: raise CacheError('truncated_unityfs_header') from exc
    if version<6 or total!=len(data) or not compressed or not uncompressed or compressed>len(data)-f.tell() or uncompressed>256*1024*1024: raise CacheError('invalid_unityfs_bounds')
    return {'format':'UnityFS','format_version':version,'declared_size':total,'flags':flags,'validation':'header_only'}

def read_resource(root,e):
    validate_entry(e); root=checked(root)
    if not root.is_dir(): raise CacheError('cache_root_missing')
    k=e['file']; found=[]; errors=[]
    for path in (root/k[:2]/k,root/k,root/k[:2]/k[2:]):
        path=checked(path)
        if not path.exists(): continue
        try:
            s=path.stat()
            if not stat.S_ISREG(s.st_mode): raise CacheError('not_regular_file')
            # Type 1 exact size is the known CDN contract. +4 accepted only with a valid prefix/header;
            # no expected SHA present -> mark alternate layout explicitly, not authoritative validation.
            if s.st_size not in ({e['size'],e['size']+4} if e['resource_type']==1 else {e['size']}): raise CacheError('size_mismatch')
            with path.open('rb') as f:
                before=os.fstat(f.fileno()); raw=f.read(MAX_RAW+5); after=os.fstat(f.fileno())
            if len(raw)!=s.st_size or (before.st_size,before.st_mtime_ns)!=(after.st_size,after.st_mtime_ns): raise CacheError('source_changed')
            digest=hashlib.sha256(raw).hexdigest()
            if e.get('sha256') and digest!=e['sha256'].lower(): raise CacheError('sha256_mismatch')
            kind=e['resource_type']; header=None
            if kind==1 and not raw.startswith(PREFIX): raise CacheError('invalid_type1_prefix')
            try: decoded=decode_asset(e,raw)
            except Exception as exc: raise CacheError('decode_failed:'+type(exc).__name__) from exc
            if not decoded: raise CacheError('empty_decoded')
            if kind==1: header=unity_header(decoded)
            elif kind in (65,66): header={'format':'LZ4_decoded','validation':'frame_decode'}
            else:
                typ=str(e.get('type','')).lower(); sig={'acb':b'@UTF','awb':b'AFS2','png':b'\x89PNG\r\n\x1a\n','usm':b'CRID'}.get(typ)
                if sig and not decoded.startswith(sig): raise CacheError('raw_signature_mismatch')
                header={'format':typ or 'raw','validation':'signature_only' if sig else 'size_only'}
            found.append((raw,decoded,{'source':str(path),'raw_bytes':len(raw),'decoded_bytes':len(decoded),'raw_sha256':digest,'decoded_sha256':hashlib.sha256(decoded).hexdigest(),'expected_hash_verified':bool(e.get('sha256')),'size_policy':'exact' if len(raw)==e['size'] else 'prefix_plus4_candidate','header':header}))
        except (OSError,CacheError) as exc: errors.append(str(exc))
    if not found: raise CacheError('; '.join(errors) if errors else 'missing')
    if len({x[2]['raw_sha256'] for x in found})>1: raise CacheError('conflicting_cache_candidates')
    raw,decoded,meta=found[0]; meta['candidate_warnings']=errors; return raw,decoded,meta

def closure(db,roots,include_dependencies=True,max_items=10000):
    queue=deque(dict.fromkeys(roots)); seen=set(); entries=[]; issues=[]
    while queue:
        rid=queue.popleft()
        if rid in seen: continue
        if len(seen)>=max_items: issues.append({'status':'dependency_limit'}); break
        seen.add(rid); row=db.execute('SELECT payload FROM resource WHERE id=?',(rid,)).fetchone()
        if not row: issues.append({'status':'missing_root','id':rid}); continue
        entries.append(json.loads(row[0]))
        if include_dependencies:
            for ref,target,status in db.execute('SELECT reference,target,status FROM dependency WHERE source=? ORDER BY position',(rid,)):
                if target and status in ('exact_id','same_catalog','exact_name','unique_name','unique_name_or_address','content_address','exact_content_address','exact_file'): queue.append(target)
                else: issues.append({'source':rid,'reference':ref,'target':target,'status':status})
    return entries,issues

def write_new(path,data):
    # All exports must use a newly created private job directory.
    path=checked(path); fd,tmp=tempfile.mkstemp(prefix='.part-',dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as f: f.write(data); f.flush(); os.fsync(f.fileno())
        if path.exists(): raise CacheError('output_exists')
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)

def export_job(db,root,destination,roots,include_dependencies=True,max_items=10000):
    root,destination=checked(root),checked(destination); separate(root,destination)
    for row in db.execute('PRAGMA database_list'):
        if row[2]: separate(row[2],destination)
    destination.mkdir(parents=True,exist_ok=False)
    (destination/'raw').mkdir(); (destination/'decoded').mkdir()
    entries,issues=closure(db,roots,include_dependencies,max_items); results=[]; failures=[]
    for e in entries:
        rawpath=decpath=None
        try:
            raw,decoded,meta=read_resource(root,e); k=e['file']; rawpath=destination/'raw'/(k+'.cache')
            kind=e['resource_type']; ext='.unity3d' if kind==1 else '.decoded' if kind in (65,66) else '.bin'
            decpath=destination/'decoded'/(k+ext)
            for p,d in ((rawpath,raw),(decpath,decoded)):
                if p.exists():
                    if hashlib.sha256(p.read_bytes()).digest()!=hashlib.sha256(d).digest(): raise CacheError('output_collision')
                else: write_new(p,d)
            results.append({'id':e['id'],'file':k,'raw':str(rawpath.relative_to(destination)),'decoded':str(decpath.relative_to(destination)),**meta})
        except (CacheError,OSError) as exc: failures.append({'id':e['id'],'error':str(exc)})
    status='FAIL' if not results else 'PARTIAL' if issues or failures or any(r['candidate_warnings'] or r['size_policy']!='exact' for r in results) else 'PASS'
    report={'status':status,'requested_count':len(entries),'copied_count':len(results),'unique_file_count':len({r['file'] for r in results}),'failures':failures,'unresolved_dependencies':issues,'resources':results,'catalog_metadata':dict(db.execute('SELECT key,value FROM metadata'))}
    write_new(destination/'export-manifest.json',json.dumps(report,ensure_ascii=False,indent=2).encode()); return report

def image_rgba(decoded,entry,env_loader=None):
    """Decode the validated logical image at original size, including alpha."""
    from PIL import Image
    if not decoded.startswith(b'UnityFS\0'):
        expected={'png':'PNG','jpg':'JPEG','jpeg':'JPEG','webp':'WEBP','bmp':'BMP','tga':'TGA'}.get(str(entry.get('type','')).lower().lstrip('.'))
        if not expected: raise CacheError('unsupported_raw_image')
        with Image.open(io.BytesIO(decoded)) as im:
            if im.format!=expected: raise CacheError('image_format_mismatch')
            if im.width*im.height>MAX_PIXELS: raise CacheError('image_limit')
            im.load(); image=im.convert('RGBA')
    else:
        unity_header(decoded)
        if env_loader is None:
            import UnityPy
            env_loader=UnityPy.load
        env=env_loader(io.BytesIO(decoded))
        def normalized(value):
            name=str(value or '').replace('\\','/').rsplit('/',1)[-1].casefold()
            for ext in ('.png','.jpg','.jpeg','.webp','.bmp','.tga','.asset'):
                if name.endswith(ext):return name[:-len(ext)]
            return name
        wanted=normalized(entry['name']); candidates=[]; errors=[]
        # Unity container paths are stronger evidence than generic texture names.
        container_ids=set(); container_objects=[]
        try:
            for path,ptr in env.container.items():
                if normalized(path)!=wanted:continue
                obj=ptr.get_obj() if hasattr(ptr,'get_obj') else ptr
                container_objects.append(obj);container_ids.add(id(obj))
        except Exception:pass
        seen=set()
        for obj in [*container_objects,*env.objects]:
            if id(obj) in seen:continue
            seen.add(id(obj));typ=getattr(getattr(obj,'type',None),'name','')
            if typ not in ('Texture2D','Sprite'):continue
            try:asset=obj.read();name=str(getattr(asset,'m_Name','') or '')
            except Exception as exc:errors.append(f'{typ}:{type(exc).__name__}');continue
            candidates.append((obj,typ,name,asset))
        direct=[c for c in candidates if id(c[0]) in container_ids]
        exact=[c for c in candidates if wanted and normalized(c[2])==wanted]
        chosen=direct or exact or candidates
        # A Sprite is the logical icon (crop/packing), whereas its backing Texture2D
        # may be the whole atlas. Prefer a unique Sprite only with name/container evidence.
        if direct or exact:
            sprites=[c for c in chosen if c[1]=='Sprite']
            if len(sprites)==1:chosen=sprites
        elif len(chosen)>1:
            # A unique logical Sprite with only its own backing texture(s) is unambiguous
            # even when the internal names differ from the catalog basename.
            sprites=[c for c in chosen if c[1]=='Sprite'];textures=[c for c in chosen if c[1]=='Texture2D']
            if len(sprites)==1 and textures:
                rd=getattr(sprites[0][3],'m_RD',None);backing=[]
                for field in ('texture','alphaTexture','m_Texture','m_AlphaTexture'):
                    try:
                        ptr=getattr(rd,field,None)
                        if ptr is not None and hasattr(ptr,'get_obj'):backing.append(ptr.get_obj())
                    except Exception:pass
                if backing and all(any(t[0] is b for b in backing) for t in textures):chosen=sprites
        if len(chosen)!=1:
            description=', '.join(f'{c[1]}:{c[2]}' for c in candidates[:12])
            raise CacheError(f'ambiguous_or_missing_image ({len(candidates)} objects): {description or ", ".join(errors[:5]) or "none"}')
        try:image=chosen[0][3].image
        except Exception as exc:raise CacheError(f'image_decode_failed: {chosen[0][1]}:{chosen[0][2]}: {type(exc).__name__}: {exc}') from exc
        if image is None:raise CacheError('image_decode_failed: empty image')
        if image.width*image.height>MAX_PIXELS: raise CacheError('image_limit')
        image=image.convert('RGBA')
    return image

def image_bytes(decoded,entry,env_loader=None):
    # Keep the existing PNG export contract; only the viewer skips this encode.
    image=image_rgba(decoded,entry,env_loader)
    out=io.BytesIO(); image.save(out,format='PNG'); return out.getvalue()
