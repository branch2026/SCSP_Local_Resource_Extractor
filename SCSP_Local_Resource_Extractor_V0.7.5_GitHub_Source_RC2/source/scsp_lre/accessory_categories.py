"""Official SCSP accessory subtype labels used by the wardrobe browser.

The IDs and ordering mirror SCSP-Resource-Downloader 0.1.8's wardrobe
CATEGORY_LABELS. Unknown/missing subtypes remain visible in "其他饰品".
"""

ACCESSORY_CATEGORIES = (
    ('headwear', '头饰'),
    ('glasses', '眼镜'),
    ('earring', '耳饰'),
    ('makeup', '妆容'),
    ('eye_l', '左眼 / 瞳孔'),
    ('eye_r', '右眼 / 瞳孔'),
    ('teeth', '牙饰'),
    ('other', '其他饰品'),
)

ACCESSORY_CATEGORY_LABELS = dict(ACCESSORY_CATEGORIES)
KNOWN_ACCESSORY_SUBTYPES = tuple(key for key, _ in ACCESSORY_CATEGORIES if key != 'other')


def accessory_category_label(record):
    """Return a user-facing label without rewriting the source classification."""
    if record.get('semantic_class') == 'contact_lens_item':
        return '隐形眼镜'
    if record.get('derived_from') == 'hairstyle_headwear':
        return ACCESSORY_CATEGORY_LABELS['headwear']
    return ACCESSORY_CATEGORY_LABELS.get(record.get('subtype'), ACCESSORY_CATEGORY_LABELS['other'])
