"""Local, explicitly selected source cache. Never auto-imports data at startup."""
import hashlib, json, os, tempfile, time
from pathlib import Path
from contextlib import closing
from .catalog_db import build, require
from .integration import connect, metadata
from .cache_engine import separate

REVISION='v030-semantic-3'
MASTER_FILES=('character-data.json','wardrobe-data.json','export-manifest.json')

def digest(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for chunk in iter(lambda:f.read(1024*1024),b''):h.update(chunk)
    return h.hexdigest()

def source_hashes(index,master):
    out={'index_sha256':digest(index)}
    if master:
        for name,key in zip(MASTER_FILES,('character_sha256_observed','wardrobe_sha256_observed','manifest_sha256_observed')):
            out[key]=digest(Path(master)/name)
        optional=Path(master)/'song-names.json'
        out['song_names_sha256_observed']=digest(optional) if optional.is_file() else None
    else:out['song_names_sha256_observed']=None
    return out

def cached_import(index,master,folder,snapshot=None):
    start=time.perf_counter();folder=Path(folder); index=Path(index);master=Path(master) if master else None
    separate(index,folder)
    if master:separate(master,folder)
    expected=source_hashes(index,master);mode='STRICT_CONTRACT' if master else 'INDEX_ONLY'
    key=hashlib.sha256(json.dumps([REVISION,mode,expected],sort_keys=True).encode()).hexdigest()
    folder.mkdir(parents=True,exist_ok=True);dest=folder/(key+'.sqlite')
    def valid():
        try:
            with closing(connect(dest)) as db:
                m=metadata(db)
                if m.get('mode')==mode and m.get('catalog_cache_revision')==REVISION and all(m.get(k)==v for k,v in expected.items()) and db.execute('PRAGMA quick_check').fetchone()[0]=='ok':return m
        except Exception:pass
        return None
    report=valid() if dest.is_file() else None
    if report is not None:
        report.update(persistent_cache_hit=True,import_seconds=round(time.perf_counter()-start,3));return dest,report
    fd,tmp=tempfile.mkstemp(prefix='.import-',suffix='.sqlite',dir=folder);os.close(fd);tmp=Path(tmp)
    try:
        report=build(index,master,tmp,index_snapshot=snapshot)
        import sqlite3
        from .semantic import populate
        with closing(sqlite3.connect(tmp)) as db:
            with db:
                db.execute('PRAGMA foreign_keys=ON')
                semantic=populate(db,report,master)
                report.update(semantic)
                db.executemany('INSERT INTO metadata VALUES(?,?)',((k,json.dumps(v,ensure_ascii=False)) for k,v in semantic.items()))
                db.execute('INSERT INTO metadata VALUES(?,?)',('catalog_cache_revision',json.dumps(REVISION)))
                require(db.execute('PRAGMA foreign_key_check').fetchone() is None,'语义层外键检查失败')
                require(db.execute('PRAGMA quick_check').fetchone()[0]=='ok','语义层完整性检查失败')
        require(all(report.get(k)==v for k,v in expected.items()),'导入期间源文件已变更，请重试')
        require(source_hashes(index,master)==expected,'导入期间源文件已变更，请重试')
        try:os.replace(tmp,dest)
        except OSError:
            other=valid()
            if other is None:raise
            report=other
        report.update(persistent_cache_hit=False,import_seconds=round(time.perf_counter()-start,3));return dest,report
    finally:tmp.unlink(missing_ok=True)
