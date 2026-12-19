"""Session-only image name families. Never changes source resource identities or the catalog."""
import re

IMAGE_CATEGORY = '图片/贴图'
ALL_IMAGES = '全部图片/贴图'
RULES = (
    ('portrait', '角色立绘', '^chr_\\d+\\.'),
    ('p_card', 'P偶像角色图标', '^pi_icon_(?:rect|sq)_\\d+\\.'),
    ('s_card', 'S卡卡面及图标', '^sc_icon_(?:rect|sq)_\\d+\\.'),
    ('character_icon', '角色图标及角色立绘', '^cb_icon_(?:rect|sq|stand)_\\d+\\.'),
    ('skill_cutin', 'lesson_skillcutin_chara', '^lesson_skillcutin_chara_\\d+\\.'),
    ('produce_card', 'producecard_picture', '^producecard_picture_\\d+[ab]?\\.'),
    ('story_still', '剧情CG', '^t2d_adv_still_'),
    ('story_thumb', 'thumb', '^thumb_'),
    ('music_jacket', '歌曲封面', '^music_jacket_(?:\\d+|shinyrunway)\\.'),
    ('music_background', 'music_background', '^music_background_\\d+\\.'),
    ('dress', '服装贴图', '^(?:sd_)?dress_'),
    ('accessory', '饰品贴图', '^(?:sd_)?acce_'),
    ('hair', '发型贴图', '^(?:\\d{2}_)?hair_'),
    ('face_eye', '面部/眼部贴图', '^(?:\\d{2}_)?(?:face|eye|eyeparts|eyelash|mayuge|eyebrow|mouth)_'),
    ('skin', '身体/皮肤贴图', '^(?:(?:\\d{2}_)?(?:bodyskin|skin)_|bodyshade_)'),
    ('stage', '舞台相关贴图', '^(?:t_)?stage_'),
    ('background', '场景背景素材', '^(?:t2d_)?bgmodel_'),
    ('product', '商品/道具图标', '^(?:(?:shop|store|exchange)_)?product_icon_'),
    ('achievement', '成就图标', '^achievementicon_'),
    ('effect', '特效命名家族', '^eff_'),
    ('ui', '常见UI命名家族', '^(?:cmn|btn|ico|icon|frame|frm|bdg)_'),
)
IMAGE_CATEGORIES = tuple((key, label) for key, label, _ in RULES) + (('other', '其他图片/贴图'),)
_COMPILED = tuple((key, re.compile(pattern)) for key, _, pattern in RULES)


def image_subtype(name):
    basename = str(name or '').replace('\\', '/').rsplit('/', 1)[-1].casefold()
    hits = [key for key, regex in _COMPILED if regex.search(basename)]
    # A future overlapping rule must not arbitrarily assign a resource.
    return hits[0] if len(hits) == 1 else 'other'


def build_image_groups(db):
    """Compute once per imported catalog on the import worker; read-only SQL."""
    groups = {key: [] for key, _ in IMAGE_CATEGORIES}
    for rid, name in db.execute('SELECT id,name FROM resource WHERE category=? ORDER BY rowid', (IMAGE_CATEGORY,)):
        groups[image_subtype(name)].append(rid)
    return {key: tuple(ids) for key, ids in groups.items()}


def image_choices(groups):
    choices = {ALL_IMAGES: ''}
    choices.update((f'{label} · {len(groups.get(key, ())):,}', key) for key, label in IMAGE_CATEGORIES)
    return choices
