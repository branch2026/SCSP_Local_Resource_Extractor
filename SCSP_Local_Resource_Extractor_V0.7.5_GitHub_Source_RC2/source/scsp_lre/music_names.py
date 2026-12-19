"""Official song titles from explicitly imported same-version master data.
Music Player V0.4.2.10 matches parent song code + integer ID. No titles are
bundled, guessed, downloaded, or written into the resource catalog.
"""
from collections import defaultdict
from .catalog_db import require
from .semantic import source_names
from .music_cover import request

CATEGORIES = ('audio_song', 'audio_instrumental', 'audio_runway')


def search_key(text):
    # Preserve the official title for display; allow ordinary spaces to find NBSP.
    return ' '.join(str(text or '').casefold().split())


def associate(db, names):
    """Small per-import map keyed by exact audio resource ID, not by jacket.
    Require a unique ACB and unique main ACB identity. The image may be absent.
    """
    if not names:
        return {}
    by_name = defaultdict(list)
    for rid, name, kind in db.execute("SELECT id,name,type FROM resource WHERE type IN ('acb','awb')"):
        by_name[name.casefold()].append((rid, kind))
    result = {}
    for rid, name, kind, category in db.execute(
        "SELECT r.id,r.name,r.type,s.category FROM resource r JOIN semantic_resource s ON s.resource_id=r.id WHERE s.category IN (?,?,?)", CATEGORIES):
        spec = request(dict(id=rid, name=name, type=kind, semantic_category=category))
        if not spec:
            continue
        bank, parent, _, _ = spec
        if by_name[bank] != [(rid, 'acb')] or len(by_name[parent]) != 1 or by_name[parent][0][1] != 'acb':
            continue
        code = parent[:-4]
        meta = names.get(code)
        if not isinstance(meta, dict) or type(meta.get('id')) is not int or meta['id'] != int(code[:3]):
            continue
        title = meta.get('title')
        if not isinstance(title, str) or not title.strip():
            continue
        result[rid] = dict(title=title, song_id=meta['id'], song_code=code,
                           source='song-names.json', parent_resource_id=by_name[parent][0][0])
    return result


def load_for_session(db, master, report):
    names, observed = source_names(master, report)
    require(observed == report.get('song_names_sha256_observed'),
            '歌曲名称表在导入期间已变更，请重新导入主数据。')
    return associate(db, names)
