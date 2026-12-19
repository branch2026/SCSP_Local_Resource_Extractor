"""Formal full-resolution PNG export from local cache, independent of preview cache."""
from __future__ import annotations
import hashlib, io, json, re, uuid
from datetime import datetime
from pathlib import Path
from .cache_engine import CacheError, checked, export_job, image_bytes, write_new, MAX_PIXELS
from .core import classify_type, safe_name
from .integration import payload

def image_ids(db, items):
    ids=[];seen=set()
    for item in items:
        rid=(item.get('record') or {}).get('id')
        entry=payload(db,rid) if item.get('kind')=='resource' and isinstance(rid,str) else None
        if not entry or classify_type(entry)!='图片/贴图':
            raise CacheError('请选择图片/贴图资源；不支持混合其他类别。')
        if rid not in seen: ids.append(rid);seen.add(rid)
    if not ids: raise CacheError('请先选择图片/贴图资源。')
    if len(ids)>10000: raise CacheError('单次最多导出10000张图片，请分批操作。')
    return ids

def new_job_path(destination):
    return Path(destination)/('image-job-'+datetime.now().strftime('%Y%m%d_%H%M%S_%f')+'-'+uuid.uuid4().hex[:8])

def _png_name(entry,used):
    original=str(entry['name']).replace('\\','/').rsplit('/',1)[-1]
    stem=safe_name(Path(original).stem, max_len=100)
    if re.fullmatch(r'(?i:con|prn|aux|nul|com[1-9]|lpt[1-9])',stem.split('.')[0]): stem='_'+stem
    name=stem+'.png'
    if name.casefold() in used:
        key=hashlib.sha256(entry['id'].encode('utf-8')).hexdigest()[:12]
        name=f'{stem}__{key}.png'
        n=2
        while name.casefold() in used:
            name=f'{stem}__{key}_{n}.png'; n+=1
    used.add(name.casefold())
    return name

def _inspect_png(data):
    from PIL import Image
    with Image.open(io.BytesIO(data)) as im:
        if im.format!='PNG': raise CacheError('not_png')
        if im.width*im.height>MAX_PIXELS: raise CacheError('image_limit')
        im.verify()
    with Image.open(io.BytesIO(data)) as im:
        im.load()
        return {'width':im.width,'height':im.height,'mode':im.mode,
                'has_alpha':'A' in im.getbands() or 'transparency' in im.info}

def run_job(db,root,job,ids,include_dependencies=True,progress=lambda text:None,*,env_loader=None):
    # Validate against the authoritative catalog, not stale GUI cards.
    ids=image_ids(db,[{'kind':'resource','record':{'id':rid}} for rid in ids])
    job=checked(job)
    entries={rid:payload(db,rid) for rid in ids}
    progress('正在校验并提取图片原始资源……')
    extracted=export_job(db,root,job,ids,include_dependencies)
    (job/'images').mkdir()
    available={r['id']:r for r in extracted['resources']}
    errors={r['id']:r['error'] for r in extracted['failures']}
    files=[];failures=[];used=set()
    for i,rid in enumerate(ids,1):
        e=entries[rid]
        progress(f'图片 {i}/{len(ids)} · {e["name"]}')
        try:
            r=available.get(rid)
            if not r: raise CacheError(errors.get(rid,'resource_not_extracted'))
            path=checked(job/r['decoded'])
            if not path.is_relative_to(job): raise CacheError('unsafe_decoded_path')
            decoded=path.read_bytes()
            if hashlib.sha256(decoded).hexdigest()!=r['decoded_sha256']: raise CacheError('decoded_hash_mismatch')
            if decoded.startswith(b'\\x89PNG\\r\\n\\x1a\\n') and str(e.get('type','')).lower().lstrip('.')=='png':
                png=decoded; method='original_png'
            else:
                png=image_bytes(decoded,e,env_loader);method='full_resolution_decode'
            info=_inspect_png(png)
            target=job/'images'/_png_name(e,used)
            write_new(target,png)
            files.append({'id':rid,'source_name':e['name'],'file':target.relative_to(job).as_posix(),
                'bytes':len(png),'sha256':hashlib.sha256(png).hexdigest(),'method':method,**info})
        except Exception as exc:
            failures.append({'id':rid,'source_name':e['name'],'error':f'{type(exc).__name__}: {exc}'})
    status='FAIL' if not files else 'PARTIAL' if failures or extracted['status']!='PASS' else 'PASS'
    report={'status':status,'requested_count':len(ids),'png_count':len(files),'files':files,'failures':failures,
        'extraction_status':extracted['status'],'unresolved_dependencies':extracted['unresolved_dependencies'],
        'extraction_failures':extracted['failures'],'source_manifest':'export-manifest.json',
        'include_dependencies':bool(include_dependencies),'pixel_limit':MAX_PIXELS}
    write_new(job/'image-job-report.json',json.dumps(report,ensure_ascii=False,indent=2).encode('utf-8'))
    return report
