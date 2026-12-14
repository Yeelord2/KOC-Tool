"""KOC II's wrestler-editor captions, read from the game's own caption textures in KC2FIRE.000.

The captions are pictures (white glyphs with a dark edge). ``read`` cuts every caption out of its texture
and reads it with ``koctool.codecs.label_ocr``. Each caption slot also knows the original game's text: when
the texture's glyphs support that text about as well as the best free reading, the exact original is used;
a texture that has been edited (e.g. translated) is shown as read. Results are cached per texture content.

    groups = read(iso, edits, files)     # {group: [Caption(text, original, verified, score)]}
"""
import hashlib
import json
import os
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path

from koctool.model.editor_labels import DEFENCE, OFFENCE, SKILLS

VERSION = 9
PREVIOUS_VERSION = 8
MARGIN = 0.17           # the original's glyphs may score this much (mean) below the best glyph in each cell
MINIMUM = 0.50          # ... and must reach this mean glyph similarity
UNCHANGED = 0.25        # a caption whose glyph ink differs less than this from the disc's original is unchanged
LATIN_MARGIN = 0.03     # a Latin reading of vocabulary words wins unless the Japanese one reads this much better
LATIN_LEAD = 0.08       # ... one of unknown words must read this much better than the Japanese one
TEXTURE_SHARE = 40      # percent of a reading's progress for the textures; the rest is the Latin reading


@dataclass
class Caption:
    text: str           # what the app shows
    original: str       # the original game's caption for this slot
    verified: bool      # the texture still shows the original
    score: float


# group: (texture, region (x0, y0, x1, y1), slot keys, the original game's captions)
GROUPS = {
    'profile': (0x0680, (0, 0, 256, 358), (
        'Promotion', 'Name', 'Nickname', 'Weight Class', 'Nationality', 'Build', 'Height / Weight',
        'Date of Birth', 'Fighting Style', 'Reversal Type (Rate)', 'Reversal Type (Moves)', 'Voice 1', 'Voice 2',
        'Favourite Colour', 'Popularity'), (
        '所属団体', '名前', 'ニックネーム', '階級', '国籍', '体格', '身長・体重', '生年月日', 'ファイトスタイル',
        '返しタイプ（確率）', '返しタイプ（技）', '声１', '声２', '好きな色', '人気')),
    'match_parts': (0x0684, (0, 0, 256, 358), (0, 1, 2, 3, 4, 'glasses.MATCH', 6, 7, 8, 9, 10, 11, 12, 13, 14), (
        '顔', '構え', '体型', 'ボディサイズ', '特殊衣装', 'サングラス', '胸', '右肘', '左肘', '右手', '左手', '腰',
        '右膝', '左膝', '足')),
    'entrance_parts': (0x0684, (256, 0, 512, 240), (
        15, 16, 17, 'glasses.ENTRANCE', 'entrance.19', 'entrance.20', 'entrance.21', 'entrance.22', 'entrance.23',
        'entrance.24'), (
        '顔', '入場衣装', '衣装タイプ', 'サングラス', 'ベルト', 'オプション', '前口上', 'テーマ曲', '入場実況',
        'コール')),
    'base_colours': (0x0684, (0, 355, 118, 480), ('Skin', 'Hair', 'Eyes', 'Pattern 1', 'Pattern 2'), (
        '肌', '髪', '目', '模様１', '模様２')),
    'part_colours': (0x0684, (120, 355, 256, 480), ('Lenses', 'Frame', 'Opacity', 'Colour 1', 'Colour 2'), (
        'レンズ', 'フレーム', '透明度', '色１', '色２')),
    'attire': (0x0683, (34, 294, 102, 346), ('Match', 'Entrance'), ('試合用', '入場用')),
    'skills': (0x0687, (0, 0, 256, 340), SKILLS[:14], (
        '魂ボタン数', 'クリティカル', '体力回復', '体力回復（流血）', '呼吸法', '呼吸法（流血）', '精神力',
        '精神力（流血）', '首耐久度', '腕耐久度', '腰耐久度', '脚耐久度', '移動速度', 'ポスト登り')),
    'special_skills': (0x0687, (256, 0, 512, 120), SKILLS[14:19], (
        'モード用特殊スキル', '試合用特殊スキル', '→設定１', '→設定２', '→設定３')),
    'offence': (0x068D, (0, 0, 256, 268), OFFENCE, (
        '打撃技', '蹴り技', '投げ技', '関節技', '絞め技', '馬力', '瞬発力', '腕力', 'テクニック', 'ラフ',
        'バーリトゥード')),
    'defence': (0x068D, (256, 0, 512, 268), DEFENCE, (
        '打撃技', '蹴り技', '投げ技', '関節技', '絞め技', '飛び技', '叩きつけ技', 'ラリアット', 'テクニック', 'ラフ',
        'バーリトゥード')),
    # The Parameter screen's two headings, gold letters under each list's dial (one box each).
    'offence_heading': (0x068C, ((0, 467, 128, 493),), ('OFFENSE',), ('OFFENSE',)),
    'defence_heading': (0x068B, ((0, 467, 128, 493),), ('DEFENSE',), ('DEFENSE',)),
    'categories': (0x0692, (0, 0, 256, 432), tuple(range(18)), (
        '打撃技', 'ダッシュ技', 'カウンター技', 'コーナー技', 'クラッチ設定', *('正面クラッチ技',) * 6,
        *('背面クラッチ技',) * 6, 'ジャーマンクラッチ返し')),
    'categories_2': (0x0692, (256, 0, 512, 410), tuple(range(18, 35)), (
        '仰向け技', 'うつ伏せ技', 'クラッチ引起こし', '半ダウン技', '片膝ダウン技', '四つん這い技',
        'トップロープ飛び技', '場外飛び技', 'エプロン飛び技', 'ロープ越し掴み技', '隠し装備', '寝技クラッチの返し',
        'キャッチ', 'ツープラトン', 'アピール', '入場', '試合後アピール')),
    # The edit menu (the Wrestlers page's tabs), Yes / No, and the skill settings' values.
    'tabs': (0x067C, (0, 26, 256, 167), ('Profile', 'Appearance', 'Skills', 'Parameters', 'Moves', 'COM Logic'), (
        'プロフィール', 'レスラーメイク', 'スキル', 'パラメータ', '技装備', 'ＣＯＭロジック')),
    'yes_no': (0x0680, (256, 0, 512, 48), ('Yes', 'No'), ('はい', 'いいえ')),
    # The WRESTLER NAME screen: its captions, the name-entry keyboard, and the 入れ替え / 中間 values.
    'name_screen': (0x06F3, (0, 0, 128, 440), (
        'Short Name', 'Long Name', 'Flip Name', 'Separator', 'Hiragana', 'Katakana', 'Kanji', 'Kanji Conversion',
        'Alphanumeric', 'Symbols', 'Confirm', 'L1', 'R1', 'On', 'Off', 'None', '・', '＝'), (
        'SHORT NAME', 'LONG NAME', '入れ替え', '中間', 'ひらがな', 'カタカナ', '漢字', '漢字変換', '英数字', '記号',
        '決定', 'L1', 'R1', 'ON', 'OFF', 'なし', '・', '＝')),
    'skill_values': (0x0688, (0, 0, 256, 512), (
        'None', 'Finisher', 'Suplex', 'Power', 'Technical', 'Striking', 'Submission', 'Slow', 'Fast', 'Poor', 'Good',
        'Weak', 'Strong', 'Low', 'High', 'Normal', 'Cannot Climb', 'Can Climb', 'Jump Up', 'Run Up', 'Bomb'), (
        'なし', '必殺', 'スープレックス', 'パワー', 'テクニカル', '打撃', 'サブミッション', '遅い', '速い', '下手',
        '上手い', '弱い', '強い', '低い', '高い', '普通', '登れない', '登れる', '飛び登り', '駆け登り', 'バクダン')),
    # COM logic: the menu atlases (situations, then their variants in wrestler_logic.VARIANTS order) and the
    # damage captions.
    'logic_situations': (0x0698, (0, 0, 512, 512), tuple(range(22)), (
        '相手と離れている', '相手がピヨリか呼吸困難', '正面から組んでいる', '背後から組んでいる',
        'ジャーマンクラッチをされている', 'ハンマースルー', '相手がコーナーにもたれている', '相手がダウン',
        'ポスト飛び技', 'エプロン場内技', '相手が場外にいる', 'ロープ越し組み技', 'アピール設定１', 'アピール設定２',
        '隠し装備', 'キャッチ', '寝技クラッチの返し', 'フィニッシュ技の設定', 'タッグマッチ', 'その他',
        '相手がコーナー付近でダウン（正面登り）', '中央移動（フロントヘッドロック）')),
    'logic_variants': (0x0699, (0, 0, 512, 362), (
        '1.0', '1.1', '5.0', '5.1', '7.0', '7.1', '7.2', '7.3', '7.4', '8.0', '8.1', '9.0', '9.1', '11.0', '11.1'), (
        '相手が正面を向いている', '相手が背中を向けている', '投げる方向', '相手をロープに振って', '仰向けダウン',
        'うつ伏せダウン', '半ダウン', '片膝ダウン', '四つん這いダウン', '相手がコーナー付近でダウン',
        '相手がコーナー付近でピヨリか呼吸困難', '相手がロープ付近でダウン', '相手がリング中央でピヨリか呼吸困難',
        '自分-リング内、相手-エプロン', '自分-エプロン、相手-リング内')),
    'logic_variants_2': (0x069A, (0, 0, 512, 432), (
        *(f'12.{i}' for i in range(8)), *(f'13.{i}' for i in range(5)), *(f'14.{i}' for i in range(4)), 'arm_twist'), (
        '相手がピヨリか呼吸困難', '相手がダウン', '相手が半ダウン', '相手が片膝ダウン', '相手が四つん這いダウン',
        '相手が場外にいる', '相手と離れている', '相手がアピールをしている', '得意技１の後のアピール',
        '得意技２の後のアピール', '得意技３の後のアピール', '得意技４の後のアピール', '必殺技の後のアピール',
        'ガードポジションを取っている', 'マウントポジションを取っている', 'バックマウントを取っている', 'がぶっている',
        '腕捻りクラッチを腕捻りクラッチで返した時')),
    'logic_variants_3': (0x069B, (0, 0, 512, 358), (
        '15.0', '15.1', *(f'16.{i}' for i in range(4)), *(f'18.{i}' for i in range(3)), *(f'19.{i}' for i in range(6))), (
        '腕キャッチ', '足キャッチ', 'ガードポジションを取られている', 'マウントポジションを取られている',
        'バックマウントを取られている', 'がぶられている', '交代するタイミング', 'カットに入るタイミング',
        'ツープラトン・連携攻撃', '呼吸のタイミング', '中央引きずり', '場外エスケープ', 'リング復帰タイミング',
        '場外で相手を鉄柵に振る', '凶器を拾う')),
    'logic_damage': (0x069C, (0, 0, 128, 172), (
        'Damage', 'Low', 'Medium', 'High', 'Critical', 'Low / medium', 'High / critical'), (
        '相手ダメージ', '小', '中', '大', '瀕死', '小/中', '大/瀕死')),
    'moves_screen': (0x0693, (0, 0, 256, 432), (
        'Category Select', 'Category', 'Move Name', 'Attack Type', 'Main', 'Sub', 'Breathing',
        *(f'type.{i}' for i in range(11))), (
        'カテゴリー選別', '打撃技', '技名', '攻撃属性', 'メイン', 'サブ', '呼吸との相性', '打撃技', '蹴り技', '投げ技',
        '関節技', '絞め技', '馬力', '瞬発力', '腕力', 'テクニック', 'ラフ', 'バーリトゥード')),
    # The promotion editor (Edit Mode › COMPANY EDIT): its screen titles (English in the original game) and
    # its menu. One box per caption, each its whole centred line (a title's words stand far apart; a
    # translation is wider than the original).
    'company_titles': (0x066D, ((0, 33, 512, 63), (0, 65, 512, 95), (0, 130, 512, 160), (0, 162, 512, 192),
                                (0, 194, 512, 224)), (
        'Company Edit', 'Select Company Logo', 'Wrestler Trade', 'Rename', 'Shift Order'), (
        'COMPANY EDIT', 'SELECT COMPANY LOGO', 'WRESTLER TRADE', 'RENAME', 'SHIFT ORDER')),
    'company_menu': (0x06A6, ((0, 2, 512, 22), (0, 26, 512, 46)), ('Promotion Name', 'Promotion Logo'), (
        '団体名', '団体ロゴ')),
    # The Edit Mode menu (left-aligned lines): its promotion items.
    'company_editmenu': (0x0678, ((0, 50, 256, 70), (0, 74, 256, 94), (0, 98, 256, 118), (0, 122, 256, 142)), (
        'Promotion Edit', 'Promotion Transfer', 'Rename', 'Change Order'), (
        '団体エディット', '団体移籍', 'リネーム', '順番入れ替え')),
}
TEXTURES = tuple(sorted({spec[0] for spec in GROUPS.values()}))


# SHA-1 of the original game's caption textures (decoded payloads). A texture that still matches needs no
# reading: its captions are the GROUPS originals.
STOCK = {
    0x067C: '101c68a2f3f24325810b0c5836737ced0ad83d8d',
    0x0680: '3013bb947e69eeb506041cf334723ab12d727965',
    0x0683: 'f2e16a6d156cb289da8c026b43f3b166bb8d68e4',
    0x0684: 'e8367969d45e706de154eff79839d232d3860227',
    0x0687: 'efd7203df7a12f56d23e35b121809bc7deb9b2ee',
    0x0688: '181277dc1f2edc2a9964d33a4b2a400cd429f939',
    0x068B: '23da8eb192aa89cc84f44b7304f77769e9b9b36a',
    0x068C: 'e79c7ab0b4d4830437b2e915c4fa13b4f7b61d51',
    0x068D: '08810e2517dc258e9184508c956952ae3b0ced43',
    0x0692: '471baff668178f58ec6731d83718febfbf9b1829',
    0x0693: '447dcafae4c5c69247b2bad001f79a4b395da075',
    0x0698: '5196bc3f660cd6bd851c8fa6f49a74f2364969a0',
    0x0699: 'b266a77b27a527414cc61e0b9cf7439b0d391b81',
    0x069A: '10c99eda2c09344e52de97a94c4b3a14c839b977',
    0x069B: 'e7f5c08bf900b140732084b3ce8dad04ea26d9aa',
    0x069C: '273f2a207d94b5063a4002bdf62f4cf5fe3c172e',
    0x06F3: 'c3780316b08e00d53a99a5d7adb1eb8e218ee3d4',
    0x066D: 'ffa6e8d49f587804ca37d65d7a53030322a01c30',
    0x0678: 'c3a7f2d42c3d66907e12ec3c2c02b66b9130f563',
    0x06A6: '0e2f7e4543f564c1a5ad28b5ecbc3049d24ecce3',
}

# Captions the game writes with its font from a text table rather than drawing as a picture (the name
# screen's 空白): group -> (KC2FIRE.000 entry, the strings just before them (any width or case; a translated
# table moves them), slot keys, original strings).
TEXT_GROUPS = {
    'name_text': (0x05A1, ('ＯＦＦ', 'ＯＮ'), ('Space',), ('空白',)),
}

# ------------------------------------------------------------------------------------------- Red / Green
# Red and Green draw their edit screens' captions from the same five sheets (identical pictures in both
# games; all but 'misc' are stored twice). Each caption has its own box: 'menu' (edit menu, Wrestler Make),
# 'edit' (Skill Edit, Parameter Edit, Edit Moves, COM logic, the promotion menu), 'name' (name entry), 'team'
# (TEAM EDIT: the promotion editor's screens), 'misc' (INDEX, SETTING, ORDER, チームエディット).
# Entries are the archive's 0-based indices (file number - 1).
LEGACY_SHEETS = {
    'SLPM_652.06': ('KOC2DATA.BIN', {'menu': (98, 145), 'edit': (88, 135), 'name': (94, 141), 'team': (95, 142),
                                     'misc': (53,)}),
    'SLPM_651.76': ('KOC1DATA.BIN', {'menu': (129, 163), 'edit': (120, 154), 'name': (126, 160), 'team': (127, 161),
                                     'misc': (85,)}),
}
LEGACY_STOCK = frozenset((
    '89f22b957fd7c856e69bc080990f2ef8b1458193', 'cd8d4bab45010ca2954703e2ecc27890690dca67',      # menu
    '5c246d7f04e4d0d7c925a03ef61237a18dc47e09', '02ae4b2686bf61d6588a57ecde795795cc8ed341',      # edit
    'a05b40d69272217263d22145ad2e6d27ea056ef4', '685bd7af476dfc03044fdefc53a8b0a0155dde7b',      # name
    '10c523a6fa81a8f2e767f34c87ef881f6203feb6', '1c71e9c39a9b5ea49778a1218a7ddb7cd94d3e11',      # team
    '14ce576d726858b32b6dcc7fa0dbe4829d02ae88', '0f68fcce2eed4ef186703211cf575cbf9785f8f5',      # misc (G, R)
))


def _boxes(*slots):
    """(boxes, keys, originals) from (key, box, original) slots."""
    return tuple(s[1] for s in slots), tuple(s[0] for s in slots), tuple(s[2] for s in slots)


# group: (sheet, boxes (one per slot), slot keys, the original captions). Several slots may share a box (the
# game reuses a caption: 顔 on two pages, 入場タイプ on two rows).
LEGACY_GROUPS = {group: (sheet, *_boxes(*slots)) for group, sheet, slots in (
    ('tabs', 'menu', (
        ('Name Entry', (34, 141, 144, 155), 'ネームエントリー'),
        ('Wrestler Make', (44, 190, 135, 203), 'レスラーメイク'),
        ('Skill Edit', (36, 213, 142, 227), 'スキルエディット'),
        ('Parameter Edit', (25, 237, 153, 251), 'パラメータエディット'),
        ('Move Edit', (31, 259, 146, 276), '技装備エディット'),
        ('COM Logic', (47, 285, 131, 299), 'COMロジック'))),
    ('attire', 'menu', (
        ('Face / Other', (183, 99, 226, 115), '顔/他'),
        ('Upper Body', (234, 99, 286, 115), '上半身'),
        ('Lower Body', (290, 99, 342, 115), '下半身'),
        ('Entrance', (355, 99, 389, 115), '入場'))),
    ('match_parts', 'menu', (
        (0, (212, 123, 229, 139), '顔'), (1, (204, 147, 236, 163), '構え'), (2, (201, 172, 240, 186), 'ボディ'),
        (3, (204, 195, 237, 211), '身長'), (4, (179, 221, 262, 234), 'コスチューム'),
        ('glasses.MATCH', (184, 245, 255, 259), 'サングラス'), ('base', (194, 267, 246, 284), '基本色'),
        (6, (299, 123, 315, 139), '胸'), (7, (290, 147, 325, 163), '右肘'), (8, (291, 171, 325, 187), '左肘'),
        (9, (290, 195, 324, 211), '右手'), (10, (291, 219, 324, 235), '左手'), (11, (363, 124, 380, 139), '腰'),
        (12, (354, 147, 389, 163), '右膝'), (13, (355, 171, 389, 187), '左膝'), (14, (364, 195, 380, 211), '足'))),
    ('entrance_parts', 'menu', (
        (15, (212, 123, 229, 139), '顔'), (16, (406, 99, 482, 115), '入場タイプ'),
        (17, (406, 99, 482, 115), '入場タイプ'), ('entrance.18', (411, 123, 477, 138), 'オプション'),
        ('entrance.19', (418, 171, 470, 188), '前口上'), ('entrance.20', (414, 147, 476, 163), 'テーマ曲'),
        ('entrance.21', (409, 219, 479, 236), '入場実況'), ('entrance.22', (423, 198, 465, 210), 'コール'))),
    ('profile', 'edit', (
        ('Promotion', (94, 211, 164, 228), '所属団体'), ('Weight Class', (112, 235, 146, 252), '階級'),
        ('Nationality', (288, 371, 321, 388), '国籍'), ('Build', (439, 259, 473, 276), '体格'),
        ('Height', (113, 259, 146, 276), '身長'), ('Weight', (112, 283, 146, 300), '体重'),
        ('Birth Year', (112, 307, 146, 324), '生年'), ('Birth Month', (112, 331, 143, 347), '生月'),
        ('Birth Day', (112, 355, 144, 371), '生日'), ('Fighting Style', (76, 380, 180, 394), 'ファイトスタイル'),
        ('Reversal Type (Moves)', (114, 404, 143, 419), '返し'), ('Voice 1', (442, 307, 467, 324), '声１'),
        ('Voice 2', (442, 331, 470, 348), '声２'), ('Favourite Colour', (424, 355, 489, 371), '好きな色'),
        ('Popularity', (439, 379, 473, 395), '人気'))),
    # 返しスタイル's own cell (model.reversal_style): empty on the disc (the game draws 返し then ファイトスタイル's
    # スタイル); a picture there once one is written in Edit Mode (caption_art.MADE).
    ('reversal_style', 'edit', (('Reversal Style', (408, 448, 512, 464), '返しスタイル'),)),
    ('skills', 'edit', (
        ('Number of Soul Buttons', (97, 427, 156, 444), '魂ボタン'), ('Critical', (89, 452, 167, 466), 'クリティカル'),
        ('Health Recovery', (104, 476, 154, 492), '回復力'),
        ('Health Recovery (Bleeding)', (244, 35, 365, 52), '回復力（流血時）'),
        ('Breathing Technique', (288, 60, 322, 76), '呼吸'),
        ('Breathing Technique (Bleeding)', (252, 83, 356, 100), '呼吸（流血時）'),
        ('Mental Strength', (279, 107, 330, 124), '精神力'),
        ('Mental Strength (Bleeding)', (243, 131, 365, 148), '精神力（流血時）'),
        ('Neck Durability', (297, 155, 313, 172), '首'), ('Arm Durability', (297, 179, 313, 196), '腕'),
        ('Lower Back Durability', (297, 204, 313, 220), '腰'), ('Leg Durability', (297, 227, 313, 244), '膝'),
        ('Ring Post Climbing', (276, 253, 333, 266), 'コーナー'), ('Recovery Count', (257, 275, 345, 292), '復帰カウント'),
        ('Tagging', (286, 300, 323, 314), 'タッチ'), ('Breakup', (439, 285, 473, 299), 'カット'),
        ('Special Skills', (261, 395, 342, 412), '特殊スキル'), ('Setting 1', (371, 403, 414, 420), '設定１'),
        ('Setting 2', (371, 427, 417, 444), '設定２'), ('Setting 3', (427, 403, 473, 420), '設定３'))),
    # Parameter names are drawn in two parts: 突き + 技 (offence 1-5), 打撃 + 防御 (every defence).
    ('parameter_parts', 'edit', (
        ('Offence', (1, 67, 35, 84), '攻撃'), ('Moves', (1, 91, 17, 108), '技'), ('Defence', (1, 115, 35, 132), '防御'),
        ('Punches', (3, 139, 35, 156), '突き'), ('Kicks', (3, 163, 33, 180), '蹴り'), ('Throws', (1, 187, 36, 204), '投げ'),
        ('Joint Locks', (1, 211, 35, 228), '関節'), ('Chokeholds', (1, 235, 35, 252), '絞め'),
        ('Raw Power', (2, 260, 34, 276), '馬力'), ('Explosive Power', (1, 284, 35, 300), '瞬発'),
        ('Arm Strength', (1, 307, 34, 324), '腕力'), ('Technique', (9, 333, 35, 347), 'テク'),
        ('Rough Fighting', (11, 358, 35, 371), 'ラフ'), ('Mixed Martial Arts', (1, 379, 35, 396), '総合'),
        ('Strikes', (1, 403, 35, 420), '打撃'), ('Aerial Moves', (2, 428, 36, 444), '飛び'),
        ('Slams', (3, 452, 35, 467), '叩き'), ('Lariats', (12, 478, 34, 491), 'ラリ'))),
    ('screen', 'edit', (
        ('Remaining Points', (395, 35, 476, 51), '残りポイント'),
        ('Breathing Compatibility', (395, 59, 492, 76), '呼吸との相性'),
        ('Opponent Damage.1', (380, 206, 420, 218), '相手の'), ('Opponent Damage.2', (376, 221, 424, 234), 'ダメージ'),
        ('RATE', (396, 467, 429, 476), 'RATE'), ('NAME OF MOVE', (397, 483, 501, 492), 'NAME OF MOVE'),
        ('OFFENSE', (1, 499, 63, 508), 'OFFENSE'), ('DEFENSE', (65, 499, 127, 508), 'DEFENSE'),
        ('POINT', (129, 499, 167, 508), 'POINT'), ('MAIN', (170, 499, 202, 508), 'MAIN'),
        ('PARAMETER', (209, 499, 291, 508), 'PARAMETER'), ('SUB', (298, 499, 324, 508), 'SUB'),
        ('COMPATIBILITY', (330, 499, 433, 509), 'COMPATIBILITY'), ('DAMAGE', (444, 499, 501, 508), 'DAMAGE'),
        ('NEXT', (476, 19, 511, 28), 'NEXT'))),
    ('screen_misc', 'misc', (
        ('INDEX', (76, 27, 116, 36), 'INDEX'), ('IMAGE', (123, 27, 165, 36), 'IMAGE'),
        ('SETTING', (108, 43, 164, 52), 'SETTING'))),
    # Two-line captions: .1 above .2 (NICK / NAME …).
    ('name_screen', 'name', (
        ('Nick Name.1', (81, 5, 112, 14), 'NICK'), ('Nick Name.2', (78, 17, 115, 26), 'NAME'),
        ('Left Name.1', (129, 5, 161, 14), 'LEFT'), ('Left Name.2', (126, 17, 163, 26), 'NAME'),
        ('Right Name.1', (172, 5, 213, 14), 'RIGHT'), ('Right Name.2', (174, 17, 211, 26), 'NAME'),
        ('Change Common Name.1', (236, 5, 292, 14), 'CHANGE'),
        ('Change Common Name.2', (218, 17, 310, 26), 'COMMON NAME'),
        ('Center Point.1', (317, 5, 371, 14), 'CENTER'), ('Center Point.2', (325, 17, 364, 26), 'POINT'),
        ('Flip Name', (11, 171, 61, 188), '入替え'), ('Separator', (20, 196, 52, 212), '中間'))),
    # The promotion editor (Edit Mode › 団体エディット): its menu, its TEAM EDIT screens' captions and titles
    # (ORGANIZATION LOGO is drawn in two words), and ORDER.
    ('promotion_menu', 'edit', (
        ('Promotion Edit', (77, 115, 174, 132), '団体エディット'), ('Rename', (101, 141, 156, 155), 'リネーム'),
        ('Promotion Transfer', (94, 163, 163, 180), '団体移籍'), ('Swap', (95, 187, 158, 204), '入れ替え'))),
    ('promotion_screen', 'team', (
        ('Name Entry', (33, 5, 143, 19), 'ネームエントリー'), ('Promotion Logo', (56, 27, 117, 44), '団体ロゴ'),
        ('Organization Logo.1', (177, 3, 415, 28), 'ORGANIZATION'), ('Organization Logo.2', (420, 3, 508, 28), 'LOGO'))),
    ('promotion_misc', 'misc', (
        ('ORDER', (213, 41, 260, 55), 'ORDER'), ('Team Edit', (332, 57, 437, 71), 'チームエディット'))),
)}


class _Set:
    """One game's caption sources: archive, groups, texture copies (texture key -> entries), stock digests."""

    def __init__(self, archive, groups, copies, stock, text_groups, vocabulary_files):
        self.archive, self.groups, self.copies = archive, groups, copies
        self.stock, self.text_groups, self.vocabulary_files = stock, text_groups, vocabulary_files


_SETS = {}


def _set(serial=None):
    """The game's caption sources: its edit screens' captions, and every other lettering its screens draw from
    textures (model.game_screens' data: a group a texture, its copies, its digests on the disc)."""
    if serial not in _SETS:
        from koctool.model import game_screens
        extra = game_screens.caption_groups(serial or 'SLPM_656.02')
        extra_copies = game_screens.texture_copies(serial or 'SLPM_656.02')
        extra_stock = game_screens.stock(serial or 'SLPM_656.02')
        if serial in LEGACY_SHEETS:
            archive, copies = LEGACY_SHEETS[serial]
            vocabulary_files = (22, 21) if serial == 'SLPM_651.76' else (24, 23)
            _SETS[serial] = _Set(archive, {**LEGACY_GROUPS, **extra}, {**copies, **extra_copies},
                                 LEGACY_STOCK | extra_stock, {}, vocabulary_files)
        else:
            _SETS[serial] = _Set('KC2FIRE.000', {**GROUPS, **extra}, {**{t: (t,) for t in TEXTURES}, **extra_copies},
                                 frozenset(STOCK.values()) | extra_stock, TEXT_GROUPS, VOCABULARY_FILES)
    return _SETS[serial]


def slot_keys(group, serial=None):
    s = _set(serial)
    spec = s.groups.get(group) or s.text_groups.get(group)
    return spec[2] if spec else ()


def originals(serial=None):
    """{group: [Caption]} of the original game's captions (the default before / without reading)."""
    s = _set(serial)
    return {group: [Caption(text, text, True, 1.0) for text in spec[3]]
            for group, spec in (*s.groups.items(), *s.text_groups.items())}


def _strings(payload):
    """A text table's strings (Shift-JIS, separated by NUL padding)."""
    import re
    return [s.decode('cp932', 'replace') for s in re.split(rb'\x00+', bytes(payload)) if s]


def _text_captions(iso, edits, files, s):
    """{group: [Caption]} for a game's text groups, read from the project's text tables."""
    if not s.text_groups:
        return {}
    from koctool.model.wrestler_audio import read_archive_entries
    ids = sorted({spec[0] for spec in s.text_groups.values()})
    tables = dict(zip(ids, (_strings(p) for p in read_archive_entries(iso, s.archive, ids, edits, files))))
    import unicodedata

    def plain(text):
        return unicodedata.normalize('NFKC', text).strip().lower()
    result = {}
    for group, (file_id, anchors, _, originals_) in s.text_groups.items():
        strings = tables[file_id]
        marks = [plain(a) for a in anchors]
        first = next((i + len(marks) for i in range(len(strings) - len(marks))
                      if [plain(s) for s in strings[i:i + len(marks)]] == marks), None)
        found = strings[first:first + len(originals_)] if first is not None else []
        found += [''] * (len(originals_) - len(found))
        result[group] = [Caption(text, original, text == original, 1.0) for text, original in zip(found, originals_)]
    return result


def _cache_file(texture, digest, version=VERSION):
    base = os.environ.get('LOCALAPPDATA') or tempfile.gettempdir()
    name = f'{texture:04X}' if isinstance(texture, int) else str(texture)
    return Path(base) / 'KOCTool' / 'label-cache' / f'captions-v{version}-{name}-{digest[:20]}.json'


def _payloads(iso, edits, files, serial=None):
    """{texture key: payload}. Of a texture stored more than once (Red / Green sheets), an edited copy wins (a
    mod may change either)."""
    from koctool.model.wrestler_audio import read_archive_entries
    s = _set(serial)
    ids = sorted({i for copies in s.copies.values() for i in copies})
    by_id = dict(zip(ids, (bytes(p) for p in read_archive_entries(iso, s.archive, ids, edits, files))))
    result = {}
    for key, copies in s.copies.items():
        payloads = [by_id[i] for i in copies]
        result[key] = next((p for p in payloads if hashlib.sha1(p).hexdigest() not in s.stock), payloads[0])
    return result


def _groups_of(texture, serial=None):
    return [group for group, spec in _set(serial).groups.items() if spec[0] == texture]


def _load(path):
    try:
        stored = json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        # Older OCR results treated separate words as separate menu entries.
        # Keep exact captions saved by remember() and unrelated boxed sheets.
        previous = path.with_name(path.name.replace(f'captions-v{VERSION}-', f'captions-v{PREVIOUS_VERSION}-', 1))
        stored = json.loads(previous.read_text(encoding='utf-8'))
        for group, items in stored.items():
            if group in GROUPS and not isinstance(GROUPS[group][1][0], tuple):
                if any(item['score'] != 1.0 for item in items):
                    raise ValueError('Caption rows need to be read again.')
    return {group: [Caption(**item) for item in items] for group, items in stored.items()}


def cached(iso, edits, files, serial=None):
    """The captions when every texture is the original or was read before (no recognition), else None."""
    s = _set(serial)
    try:
        payloads = _payloads(iso, edits, files, serial)
        result = _text_captions(iso, edits, files, s)
    except Exception:
        return None
    stock = originals(serial)
    for texture, payload in payloads.items():
        digest = hashlib.sha1(payload).hexdigest()
        if digest in s.stock:
            result.update({g: stock[g] for g in _groups_of(texture, serial)})
            continue
        try:
            result.update(_load(_cache_file(texture, digest)))
        except (OSError, ValueError, KeyError):
            return None
    return result


def remember(iso, edits, files, written, known, serial=None):
    """Captions written by the tool (``written``: {(group, slot): text}, now in the project ``edits`` / ``files``)
    kept as the reading of their textures as they now are, so they are never read back off their pictures (a long
    caption narrowed into a small box reads as something else: Green's 胸 written ムネ read "It"). ``known``:
    {group: {slot key: text}}, the texture's other captions as they were."""
    s = _set(serial)
    payloads = _payloads(iso, edits, files, serial)
    stock = originals(serial)
    for texture, payload in payloads.items():
        groups = _groups_of(texture, serial)
        if not any(group == g for g, _ in written for group in groups):
            continue
        digest = hashlib.sha1(payload).hexdigest()
        if digest in s.stock:
            continue                            # (the disc's own again: its own captions)
        stored = {}
        for group in groups:
            keys, originals_ = s.groups[group][2], s.groups[group][3]
            captions = []
            for slot, original in enumerate(originals_):
                text = written.get((group, slot)) or known.get(group, {}).get(keys[slot]) or \
                    (stock[group][slot].text if slot < len(stock[group]) else original)
                captions.append(Caption(text, original, text == original, 1.0))
            stored[group] = captions
        try:
            cache = _cache_file(texture, digest)
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps({g: [asdict(c) for c in cs] for g, cs in stored.items()}, ensure_ascii=False),
                             encoding='utf-8')
        except OSError:
            pass


def _areas_file(texture, digest):
    # Mapping areas are independent of the OCR version.
    path = _cache_file(texture, digest, version=8)
    return path.with_name(path.stem + '-areas.json')


def remember_areas(iso, edits, files, areas, serial=None):
    """The areas of their bands captions were written in (``areas``: {(group, slot): (left, top, right, bottom)},
    caption_art.render's; a caption written in its bar's area is not in it), kept by their textures as they now are,
    beside ``remember``'s reading: Change Caption starts from them (the user, 2026-10-25: "allow the user to edit the
    mapping area of the text from the texture")."""
    s = _set(serial)
    for texture, payload in _payloads(iso, edits, files, serial).items():
        groups = _groups_of(texture, serial)
        digest = hashlib.sha1(payload).hexdigest()
        if digest in s.stock:
            continue                            # (the disc's own: every caption in its bar's area)
        stored = {f'{group}/{slot}': list(area) for (group, slot), area in areas.items() if group in groups}
        try:
            path = _areas_file(texture, digest)
            if stored:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(stored), encoding='utf-8')
            elif path.exists():
                path.unlink()
        except OSError:
            pass


def areas(iso, edits, files, serial=None):
    """{(group, slot): (left, top, right, bottom)}: the areas ``remember_areas`` kept for the textures as they now
    are."""
    found = {}
    for texture, payload in _payloads(iso, edits, files, serial).items():
        try:
            stored = json.loads(_areas_file(texture, hashlib.sha1(payload).hexdigest()).read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        for key, area in stored.items():
            group, _, slot = key.rpartition('/')
            if slot.isdigit() and len(area) == 4:
                found[group, int(slot)] = tuple(int(v) for v in area)
    return found


def _picture(payload):
    from koctool.archive.catalog import classify
    from koctool.viewers.ArchivePreview import decode_pictures
    try:
        decoded = decode_pictures(payload, classify(payload, alignment=128))
        return decoded[0]['pil_image'].convert('RGBA') if decoded else None
    except Exception:                           # a replaced entry that is no longer a picture
        return None


class _Progress:
    """Calls ``progress(message, percent)`` when the message or the whole percent changes."""

    def __init__(self, progress):
        self.progress, self.last = progress, None

    def __call__(self, message, percent):
        if self.progress is None:
            return
        key = (message, int(percent))
        if key != self.last:
            self.last = key
            self.progress(message, int(percent))


def _one_label(labels):
    """A boxed caption's reading: its label, or its lines' labels joined (None when the box holds nothing)."""
    from koctool.codecs.label_ocr import Label
    if not labels:
        return None
    if len(labels) == 1 or all(label.text is None for label in labels):
        return labels[0]
    texts = [label.text or '' for label in labels]
    joined = (' ' if all(t.isascii() for t in texts) else '').join(texts)
    box = (min(l.box[0] for l in labels), min(l.box[1] for l in labels), max(l.box[2] for l in labels),
           max(l.box[3] for l in labels))
    score = sum(label.score for label in labels) / len(labels)
    return Label(joined, box, score, native=(joined, score))


def _row_labels(image, original, region, count, unchanged):
    """Group words by the same vertical bands used by the caption artwork editor."""
    from bisect import bisect_right
    from koctool.codecs import label_ocr

    # The original sheet gives the row boundaries even when a translation
    # leaves a row empty. A modified source disc may only have the list bounds.
    reference = []
    if original is not None and image.size == original.size:
        reference = label_ocr.read_labels(original, region, skip=lambda box: True, latin=False)
    if len(reference) == count:
        cuts = [(a.box[3] + b.box[1]) // 2 for a, b in zip(reference, reference[1:])]
    else:
        cuts = [region[1] + (region[3] - region[1]) * i / count for i in range(1, count)]
    rows = [[] for _ in range(count)]
    for label in label_ocr.read_labels(image, region, skip=unchanged, latin=False):
        middle = (label.box[1] + label.box[3]) / 2
        rows[bisect_right(cuts, middle)].append(label)
    # Latin recognition receives one bounding box around the complete caption.
    return [_one_label(row) for row in rows]


def read(iso, edits, files, cancelled=None, progress=None, serial=None):
    """{group: [Caption]} for every group of the game (``serial``; KOC II by default), slots in their order.

    Textures that still match the original game resolve at once; a changed texture is read once and cached
    under its content. In a changed texture only the captions whose glyphs differ from the disc's original
    picture are recognised. Text groups come straight from the project's text tables. ``progress(message,
    percent)`` is told how the reading goes."""
    import numpy as np
    s = _set(serial)
    payloads = _payloads(iso, edits, files, serial)
    stock = originals(serial)
    try:
        result = _text_captions(iso, edits, files, s)
    except Exception:                           # an unreadable text table: its captions stay the original's
        result = {group: stock[group] for group in s.text_groups}
    base = None
    pending, latin_jobs = {}, {}
    digests = {texture: hashlib.sha1(payload).hexdigest() for texture, payload in payloads.items()}
    unread = []
    report = _Progress(progress)
    for texture, payload in payloads.items():
        groups = _groups_of(texture, serial)
        digest = digests[texture]
        if digest in s.stock:
            result.update({g: stock[g] for g in groups})
            continue
        cache = _cache_file(texture, digest)
        try:
            result.update(_load(cache))
            continue
        except (OSError, ValueError, KeyError):
            unread.append((texture, payload, groups, cache))
    to_read = len(unread)
    for texture, payload, groups, cache in unread:
        if cancelled is not None and cancelled.is_set():
            return None
        report(f'Reading caption textures ({len(pending) + 1} of {to_read})…',
               TEXTURE_SHARE * len(pending) / max(1, to_read))
        from koctool.codecs import label_ocr
        image = _picture(payload)
        # The disc's own picture, when it is the original game's: unchanged captions need no reading.
        if base is None:
            base = _payloads(iso, {}, {}, serial)
        original = None
        if hashlib.sha1(base[texture]).hexdigest() in s.stock:
            original = _picture(base[texture])
        # Compared as glyph ink, so a texture saved again with a slightly different palette keeps its
        # untouched captions; changed text differs by whole strokes.
        current = label_ocr.ink(image) if image is not None else None
        before = label_ocr.ink(original) if original is not None and image is not None and \
            original.size == image.size else None

        def unchanged(box):
            if before is None:
                return False
            x0, y0, x1, y1 = max(0, box[0] - 2), max(0, box[1] - 2), box[2] + 2, box[3] + 2
            return float(np.abs(current[y0:y1, x0:x1] - before[y0:y1, x0:x1]).max(initial=0.0)) < UNCHANGED
        found = {}
        for group in groups:
            region = s.groups[group][1]
            found[group] = []
            if image is None:
                continue
            if region and isinstance(region[0], tuple):
                # One box per slot (Red / Green): each caption read on its own.
                for x0, y0, x1, y1 in region:
                    box = (max(0, x0 - 1), max(0, y0 - 1), min(image.width, x1 + 1), min(image.height, y1 + 1))
                    found[group].append(_one_label(label_ocr.read_labels(image, box, skip=unchanged, latin=False)))
            elif image.width >= region[2] and image.height >= region[3]:
                found[group] = _row_labels(image, original, region, len(s.groups[group][3]), unchanged)
        # Every changed caption is also read as Latin letters (a translated disc), all of them together:
        # latin_ocr learns the disc's typeface from the whole set. The better reading wins below.
        for group, labels in found.items():
            for slot, label in enumerate(labels):
                if label is not None and label.text is not None:
                    latin_jobs[(texture, group, slot)] = (current, label.box)
        pending[texture] = (cache, found)
    if cancelled is not None and cancelled.is_set():
        return None
    texts = {}
    if latin_jobs:
        from koctool.codecs import latin_ocr
        report('Reading translated captions…', TEXTURE_SHARE)
        texts = latin_ocr.read(latin_jobs, vocabulary(iso, edits, files, serial), cancelled=cancelled,
                               progress=lambda done: report('Reading translated captions…',
                                                            TEXTURE_SHARE + (100 - TEXTURE_SHARE) * done))
        if texts is None:
            return None
    for texture, (cache, found) in pending.items():
        result_texture = {}
        for group, labels in found.items():
            captions = []
            for slot, text in enumerate(s.groups[group][3]):
                label = labels[slot] if slot < len(labels) else None
                if label is None:               # nothing to read: the interface keeps its English caption
                    captions.append(Caption('', text, False, 0.0))
                elif label.text is None:        # the same pixels as the original game
                    captions.append(Caption(text, text, True, 1.0))
                elif (texture, group, slot) in texts and _latin_wins(texts[(texture, group, slot)], label.native):
                    latin_text, score, _ = texts[(texture, group, slot)]
                    captions.append(Caption(latin_text, text, False, round(score, 3)))
                else:
                    # Same cells for both: the original's glyphs against the best glyph in each cell.
                    support, best = label.support(text)
                    verified = support >= MINIMUM and support >= best - MARGIN
                    captions.append(Caption(text if verified else label.text, text, verified,
                                            round(support if verified else label.score, 3)))
            result_texture[group] = captions
        result.update(result_texture)
        try:
            cache.parent.mkdir(parents=True, exist_ok=True)
            stored = {g: [asdict(c) for c in cs] for g, cs in result_texture.items()}
            cache.write_text(json.dumps(stored, ensure_ascii=False), encoding='utf-8')
        except OSError:
            pass
    return result


def _latin_wins(latin, native):
    """Whether a caption is Latin letters. Each reading flatters the other script: a short Latin caption can
    read well as full-width letters (On → ０n), Japanese strokes as letters (I, l, -). So a Japanese reading
    that is mostly Latin letters anyway loses; otherwise the Latin reading must be made mostly of vocabulary
    words to win on a close score, or else read clearly better."""
    import unicodedata
    _, latin_score, vocabulary_share = latin
    text, score = native
    letters = [c for c in unicodedata.normalize('NFKC', text or '') if c.isalnum()]
    if letters and sum(c.isascii() for c in letters) * 2 > len(letters):
        return True
    if vocabulary_share >= 0.5:
        return latin_score >= score - LATIN_MARGIN
    return latin_score >= score + LATIN_LEAD


# Text files (numbers, as the Text page shows them) whose words make up the vocabulary of a translated disc.
VOCABULARY_FILES = (1442, 1444, 1446, 1449, 1456, 2381, 2397, 2398, 2399, 2400, 2805, *range(2806, 2814),
                    *range(2878, 2886), 2902)


def _base_vocabulary():
    """English words the app knows: game data names, caption translations, slot names."""
    global _BASE_WORDS
    if _BASE_WORDS is None:
        import re
        from koctool.model.caption_english import TRANSLATIONS
        texts = [*TRANSLATIONS.values(),
                 *(str(k) for groups in (GROUPS, LEGACY_GROUPS) for spec in groups.values() for k in spec[2])]
        try:
            texts += json.loads((Path(__file__).with_name('english_names.json')).read_text(encoding='utf-8')).values()
        except (OSError, ValueError):
            pass
        _BASE_WORDS = frozenset(w for text in texts for w in re.findall(r'[A-Za-z0-9]+', text))
    return _BASE_WORDS


_BASE_WORDS = None


def vocabulary(iso, edits, files, serial=None):
    """The words a translated disc's captions are likely made of: the disc's own text, and the app's."""
    import re
    from koctool.model.wrestler_audio import read_archive_entries
    s = _set(serial)
    words = set(_base_vocabulary())
    try:
        for payload in read_archive_entries(iso, s.archive, [n - 1 for n in s.vocabulary_files], edits, files):
            words.update(re.findall(r'[A-Za-z0-9]+', bytes(payload).decode('cp932', 'replace')))
    except Exception:                           # unreadable text: the app's words still help
        pass
    return words
