"""Local, read-only numeric music jackets. Rules adapted from our Music Player
V0.4.2.10 engine/music_index.py and engine/music_extensions.py.
No downloads, schema changes, or replacement of the selected audio resource.
"""
import json
import re
from .cache_engine import validate_entry, CacheError

_BANK = re.compile(r'([0-9]{3})_([a-z0-9]+)(?:_(bgm|inst|runway))?\.acb')


def request(record):
    """Only the three approved ACB families; 900_dresso is explicitly excluded."""
    if str(record.get('type', '')).lower() != 'acb':
        return None
    name = str(record.get('name', '')).lower()
    match = _BANK.fullmatch(name)
    if not match:
        return None
    number, slug, suffix = match.groups()
    parent = f'{number}_{slug}.acb'
    if int(number) == 0 or parent == '900_dresso.acb':
        return None
    category = {'bgm': 'audio_instrumental', 'inst': 'audio_instrumental',
                'runway': 'audio_runway', None: 'audio_song'}[suffix]
    if record.get('semantic_category') not in (None, '', category):
        return None
    return name, parent, f'music_jacket_{int(number)}.png', category


def candidates(db, records):
    """One bounded batch per visible page, not one catalog scan per card.
    Fresh mapping from the same read-only connection; no global stale cache.
    """
    names = sorted({name for r in records if (spec := request(r)) for name in spec[:3]})
    out = {}
    for start in range(0, len(names), 400):
        chunk = names[start:start+400]
        sql = ('SELECT lower(name),id,type,payload FROM resource '
               "WHERE type IN ('acb','awb','png') AND lower(name) IN ("
               + ','.join('?' for _ in chunk) + ')')
        for name, rid, kind, data in db.execute(sql, chunk):
            out.setdefault(name, []).append((rid, kind, data))
    return out


def resolve(db, record, mapping=None):
    """Return (preview entry, evidence), or None for a non-target resource."""
    spec = request(record)
    if not spec:
        if str(record.get('type', '')).lower() == 'acb' and str(record.get('name', '')).lower() == '900_dresso.acb':
            return None, {'source': 'music_cover_no_confirmed_rule', 'runtime_verified': False}
        return None
    name, parent, jacket, category = spec
    if mapping is None:
        mapping = candidates(db, [record])
    info = {'source': 'music_cover_filename_candidate', 'category': category,
            'audio_resource_id': record.get('id'), 'parent_name': parent,
            'cover_name': jacket, 'runtime_verified': False}
    resolved = {}
    for key, kind in ((name, 'acb'), (parent, 'acb'), (jacket, 'png')):
        if key in resolved:
            continue
        matches = mapping.get(key, [])
        if len(matches) != 1:
            return None, dict(info, source='music_cover_ambiguous' if matches else 'music_cover_missing_candidate',
                              failed_name=key, candidate_ids=[m[0] for m in matches])
        rid, typ, data = matches[0]
        try:
            entry = json.loads(data)
            if typ != kind or entry['type'] != kind or entry['id'] != rid or entry['name'].lower() != key:
                raise ValueError('identity mismatch')
            validate_entry(entry)
        except (CacheError, ValueError, KeyError, TypeError, AttributeError):
            return None, dict(info, source='music_cover_invalid_candidate', failed_name=key)
        resolved[key] = entry
    audio = resolved[name]
    if audio['id'] != record.get('id') or any(k in record and record[k] != audio[k] for k in ('file','size')):
        return None, dict(info, source='music_cover_audio_identity_mismatch')
    cover = resolved[jacket]
    return cover, dict(info, resource_id=cover['id'], parent_resource_id=resolved[parent]['id'],
                       cover_file=cover['file'])


def song_request(record):
    code=record.get('code','')
    if not isinstance(code,str) or not re.fullmatch(r'[0-9]{3}_[a-z0-9]+',code):return None
    return dict(name=code+'.acb',type='acb',semantic_category='audio_song')


def resolve_song(db,record,mapping=None):
    spec=song_request(record)
    info=dict(source='song_cover_no_confirmed_rule',song_code=record.get('code'),runtime_verified=False)
    if not spec or not request(spec):return None,info
    if mapping is None:mapping=candidates(db,[spec])
    matches=mapping.get(spec['name'],[])
    if len(matches)!=1:return None,dict(info,source='song_cover_ambiguous' if matches else 'song_cover_missing_candidate',candidate_ids=[m[0] for m in matches])
    cover,evidence=resolve(db,dict(spec,id=matches[0][0]),mapping)
    return cover,dict(evidence,song_code=record['code'],source='song_'+evidence['source'])
