"""Fix1 labels only: stable IDs, order and exact user-confirmed strings."""
import sys, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'source'))
from scsp_lre.image_categories import IMAGE_CATEGORIES, image_choices
class Fix1Labels(unittest.TestCase):
    def test_exact_labels_and_choices(self):
        expected = (('portrait', '角色立绘'), ('p_card', 'P偶像角色图标'), ('s_card', 'S卡卡面及图标'), ('character_icon', '角色图标及角色立绘'), ('skill_cutin', 'lesson_skillcutin_chara'), ('produce_card', 'producecard_picture'), ('story_still', '剧情CG'), ('story_thumb', 'thumb'), ('music_jacket', '歌曲封面'), ('music_background', 'music_background'), ('dress', '服装贴图'), ('accessory', '饰品贴图'), ('hair', '发型贴图'), ('face_eye', '面部/眼部贴图'), ('skin', '身体/皮肤贴图'), ('stage', '舞台相关贴图'), ('background', '场景背景素材'), ('product', '商品/道具图标'), ('achievement', '成就图标'), ('effect', '特效命名家族'), ('ui', '常见UI命名家族'), ('other', '其他图片/贴图'))
        self.assertEqual(IMAGE_CATEGORIES, expected)
        groups = {key: tuple(range(i)) for i,(key,label) in enumerate(expected)}
        self.assertEqual(list(image_choices(groups).items()), [('全部图片/贴图','')]+[(f'{label} · {i:,}',key) for i,(key,label) in enumerate(expected)])
