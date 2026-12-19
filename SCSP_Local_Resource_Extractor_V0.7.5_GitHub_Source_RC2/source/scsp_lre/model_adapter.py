"""Offline local-cache to v0.1.8 model exporter research bridge (no CDN calls)."""
import argparse, hashlib, json, sqlite3, sys
from pathlib import Path, PurePosixPath
from collections import Counter
from contextlib import closing
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'upstream'))
import scsp_model_export as models
import null_mesh_geometry as geometry
import scsp_download as upstream
from scsp_lre.cache_engine import closure, export_job, checked, write_new, separate, unity_header

class BridgeError(ValueError): pass

def plan(db, ids):
    entries=[json.loads(p) for p, in db.execute('SELECT payload FROM resource')]
    by_id={e['id']:e for e in entries}; ids=list(dict.fromkeys(ids))
    if not ids or len(ids)>100 or any(i not in by_id or not models.is_model(by_id[i]) for i in ids):
        raise BridgeError('Select 1-100 exact model prefab IDs')
    selected=[by_id[i] for i in ids]
    # Reject ambiguous root names before invoking the original name-based helpers.
    names=Counter(PurePosixPath(e['name']).name.lower() for e in entries if e['type']=='prefab')
    if any(names[PurePosixPath(e['name']).name.lower()]!=1 for e in selected): raise BridgeError('模型 Prefab 文件名不唯一，不能安全导出')
    folders=[models.model_folder(e['name']).casefold() for e in selected]
    if len(set(folders))!=len(folders):raise BridgeError('模型输出目录名称冲突')
    carriers=models.accessory_carriers(entries,selected)
    roots={**{e['id']:e for e in selected},**{e['id']:e for e in carriers.values()}}
    # Explicit upstream mapping, no implicit workstation audit state.
    nulls=geometry.load_null_mesh_prefabs(state_path=Path(__file__).parent/'no-audit-state.json',entries=entries)
    extras,records=geometry.attach_null_mesh_geometry(entries,list(roots.values()),nulls,by_id=by_id)
    roots.update({e['id']:e for e in extras})
    issues=[]
    for rec in records:
        missing=set(rec['matches'].values())-set(rec['geometry_entry_ids'])
        issues.extend({'status':'missing_geometry','source':rec['prefab_id'],'id':i} for i in sorted(missing))
    local,local_issues=closure(db,list(roots)); issues.extend(local_issues)
    original,original_issues=upstream.resolve_dependencies(entries,list(roots.values()))
    issues.extend({'status':'upstream_unresolved','reference':x} for x in original_issues)
    local_ids={e['id'] for e in local}; orig_ids={e['id'] for e in original}
    if local_ids!=orig_ids:issues.append({'status':'resolver_disagreement','local_only':sorted(local_ids-orig_ids),'upstream_only':sorted(orig_ids-local_ids)})
    meta={k:json.loads(v) for k,v in db.execute('SELECT key,value FROM metadata')}
    unique={e['file']:e for e in local}
    return dict(game_version=meta['game_version'],resource_version=meta['resource_version'],index_sha256=meta.get('index_sha256'),selected_ids=ids,roots=list(roots),entries=local,total_bytes=sum(e['size'] for e in unique.values()),unique_files=len(unique),dependency_complete=not issues,unresolved_dependencies=issues,null_mesh_geometry=records,carrier_ids={k:v['id'] for k,v in carriers.items()},source_kind='local_cache',catalog_mode=meta.get('mode'),upstream_entry_count=len(original))

def prepare(db,cache,dest,ids):
    p=plan(db,ids)
    if not p['dependency_complete']:raise BridgeError('模型依赖不完整：'+json.dumps(p['unresolved_dependencies'],ensure_ascii=False))
    dest=checked(dest); separate(cache,dest)
    report=export_job(db,cache,dest,p['roots'])
    # Exact file and entry coverage, never pass partial source jobs to native exporter.
    by_id={r['id']:r for r in report['resources']}
    if report['failures'] or report['unresolved_dependencies'] or set(by_id)!={e['id'] for e in p['entries']}:
        raise BridgeError('本地缓存缺失或校验失败，请检查任务内 export-manifest.json；不会联网补下载')
    outputs={}
    for e in p['entries']:
        r=by_id[e['id']]; rel=Path(r['decoded']).as_posix(); path=checked(upstream.safe_output(dest,rel)); data=path.read_bytes()
        digest=hashlib.sha256(data).hexdigest()
        if digest!=r['decoded_sha256']:raise BridgeError('Decoded hash mismatch')
        if e['resource_type']==1 or e['id'] in p['selected_ids']:
            unity_header(data)
        item=dict(file=e['file'],output=rel,sha256=digest)
        if e['file'] in outputs and outputs[e['file']]!=item:raise BridgeError('Output collision')
        outputs[e['file']]=item
    p['outputs']=list(outputs.values());p['local_export_status']=report['status'];p['native_export_verified']=False
    write_new(dest/'manifest.json',json.dumps(p,ensure_ascii=False,indent=2).encode())
    return p

def main():
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('--db',type=Path,required=True);a.add_argument('--id',action='append',required=True);a.add_argument('--cache',type=Path);a.add_argument('--out',type=Path);a.add_argument('--export-fbx',action='store_true');a=a.parse_args()
    with closing(sqlite3.connect(a.db.resolve().as_uri()+'?mode=ro',uri=True)) as db:
        if bool(a.cache)!=bool(a.out) or (a.export_fbx and not a.out):raise BridgeError('Use --cache and --out together; --export-fbx requires prepared output')
        p=prepare(db,a.cache,a.out,a.id) if a.out else plan(db,a.id)
        print(json.dumps({k:v for k,v in p.items() if k not in ('entries','outputs')},ensure_ascii=False,indent=2))
        if a.export_fbx:print(json.dumps(models.export_models(a.out),ensure_ascii=False,indent=2))
if __name__=='__main__':main()
