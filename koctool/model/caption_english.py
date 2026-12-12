"""Direct English translations of the Japanese the wrestler editor shows: the game's captions (read from its
caption textures), the skill values, the move categories and attack types, and the move situations and
clutch setups the Moves tab names. Used for hover text; ``english(text)`` returns None for anything else.
"""
import re

TRANSLATIONS = {
    # Edit menu (the page's tabs)
    'プロフィール': 'Profile', 'レスラーメイク': 'Wrestler Make', 'スキル': 'Skill', 'パラメータ': 'Parameter',
    '技装備': 'Move Equipment', 'ＣＯＭロジック': 'COM Logic', 'COMロジック': 'COM Logic',
    # Profile
    '所属団体': 'Affiliated Promotion', '名前': 'Name', 'ニックネーム': 'Nickname', '階級': 'Weight Class',
    '国籍': 'Nationality', '体格': 'Physique', '身長・体重': 'Height · Weight', '生年月日': 'Date of Birth',
    'ファイトスタイル': 'Fight Style', '返しタイプ（確率）': 'Reversal Type (Probability)',
    '返しタイプ（技）': 'Reversal Type (Move)', '声１': 'Voice 1', '声２': 'Voice 2', '好きな色': 'Favourite Colour',
    '人気': 'Popularity', 'はい': 'Yes', 'いいえ': 'No',
    # Red / Green edit screens: the edit menu, Wrestler Make, Skill Edit, Parameter Edit, COM logic
    'ネームエントリー': 'Name Entry', 'スキルエディット': 'Skill Edit', 'パラメータエディット': 'Parameter Edit',
    '技装備エディット': 'Move Equipment Edit', '顔/他': 'Face / Other', '上半身': 'Upper Body', '下半身': 'Lower Body',
    'ボディ': 'Body', '身長': 'Height', 'コスチューム': 'Costume', '基本色': 'Base Colours', '入場タイプ': 'Entrance Type',
    '体重': 'Weight', '生年': 'Birth Year', '生月': 'Birth Month', '生日': 'Birth Day', '返し': 'Reversal',
    '返しスタイル': 'Reversal Style', '魂ボタン': 'Soul Buttons', '回復力': 'Recovery',
    '回復力（流血時）': 'Recovery (When Bleeding)', '呼吸': 'Breathing', '呼吸（流血時）': 'Breathing (When Bleeding)',
    '精神力（流血時）': 'Mental Strength (When Bleeding)', '首': 'Neck', '腕': 'Arm', '膝': 'Knee', 'コーナー': 'Corner',
    '復帰カウント': 'Recovery Count', 'タッチ': 'Tag', 'カット': 'Cut', '特殊スキル': 'Special Skill',
    '複合特殊スキル': 'Combined Special Skill', '単体特殊スキル': 'Individual Special Skill', '設定１': 'Setting 1',
    '設定２': 'Setting 2', '設定３': 'Setting 3', '残りポイント': 'Remaining Points', '相手の': "Opponent's",
    'ダメージ': 'Damage', '相手のダメージ': "Opponent's Damage", '攻撃': 'Offence', '技': 'Moves', '防御': 'Defence',
    '突き': 'Punch', '蹴り': 'Kick', '投げ': 'Throw', '関節': 'Joint Lock', '絞め': 'Choke', '瞬発': 'Explosiveness',
    'テク': 'Technique', '総合': 'Mixed Martial Arts', '飛び': 'Aerial', '叩き': 'Slam', 'ラリ': 'Lariat',
    '突き技': 'Punching Moves', '打撃防御': 'Strike Defence', '蹴り防御': 'Kick Defence', '投げ防御': 'Throw Defence',
    '関節防御': 'Joint Lock Defence', '絞め防御': 'Choke Defence', '飛び防御': 'Aerial Defence',
    '叩き防御': 'Slam Defence', 'ラリ防御': 'Lariat Defence', 'テク防御': 'Technique Defence',
    'ラフ防御': 'Rough Fighting Defence', '総合防御': 'Mixed Martial Arts Defence',
    # Wrestler name screen
    '入れ替え': 'Swap', '入替え': 'Swap', '中間': 'Middle', '空白': 'Blank', 'ひらがな': 'Hiragana', 'カタカナ': 'Katakana',
    '漢字': 'Kanji', '漢字変換': 'Kanji Conversion', '英数字': 'Alphanumeric', '記号': 'Symbols', '決定': 'Confirm',
    'ＯＮ': 'On', 'ＯＦＦ': 'Off', '・': 'Middle Dot', '＝': 'Equals Sign',
    # Appearance
    '顔': 'Face', '構え': 'Stance', '体型': 'Body Type', 'ボディサイズ': 'Body Size', '特殊衣装': 'Special Costume',
    'サングラス': 'Sunglasses', '胸': 'Chest', '右肘': 'Right Elbow', '左肘': 'Left Elbow', '右手': 'Right Hand',
    '左手': 'Left Hand', '腰': 'Waist', '右膝': 'Right Knee', '左膝': 'Left Knee', '足': 'Feet',
    '入場衣装': 'Entrance Costume', '衣装タイプ': 'Costume Type', 'ベルト': 'Belt', 'オプション': 'Option',
    '前口上': 'Introduction Speech', 'テーマ曲': 'Theme Song', '入場実況': 'Entrance Commentary', 'コール': 'Call',
    '肌': 'Skin', '髪': 'Hair', '目': 'Eyes', '模様１': 'Pattern 1', '模様２': 'Pattern 2', 'レンズ': 'Lens',
    'フレーム': 'Frame', '透明度': 'Transparency', '色１': 'Colour 1', '色２': 'Colour 2',
    '試合用': 'For Matches', '入場用': 'For Entrances',
    # Skills
    '魂ボタン数': 'Number of Soul Buttons', 'クリティカル': 'Critical', '体力回復': 'Health Recovery',
    '体力回復（流血）': 'Health Recovery (Bleeding)', '呼吸法': 'Breathing Technique',
    '呼吸法（流血）': 'Breathing Technique (Bleeding)', '精神力': 'Mental Strength',
    '精神力（流血）': 'Mental Strength (Bleeding)', '首耐久度': 'Neck Durability', '腕耐久度': 'Arm Durability',
    '腰耐久度': 'Lower Back Durability', '脚耐久度': 'Leg Durability', '移動速度': 'Movement Speed',
    'ポスト登り': 'Post Climbing', 'モード用特殊スキル': 'Special Skill for Modes',
    '試合用特殊スキル': 'Special Skill for Matches', '→設定１': 'Setting 1', '→設定２': 'Setting 2',
    '→設定３': 'Setting 3',
    # Skill values
    'なし': 'None', '必殺': 'Certain Kill', 'スープレックス': 'Suplex', 'パワー': 'Power', 'テクニカル': 'Technical',
    '打撃': 'Striking', 'サブミッション': 'Submission', '遅い': 'Slow', '速い': 'Fast', '下手': 'Poor',
    '上手い': 'Skilful', '弱い': 'Weak', '強い': 'Strong', '低い': 'Low', '高い': 'High', '普通': 'Normal',
    '登れない': 'Cannot Climb', '登れる': 'Can Climb', '飛び登り': 'Jump Climb', '駆け登り': 'Run Climb',
    'バクダン': 'Bomb',
    # Parameters / attack types
    '打撃技': 'Striking Moves', '蹴り技': 'Kicking Moves', '投げ技': 'Throwing Moves', '関節技': 'Joint Lock Moves',
    '絞め技': 'Choking Moves', '馬力': 'Horsepower', '瞬発力': 'Explosive Power', '腕力': 'Arm Strength',
    'テクニック': 'Technique', 'ラフ': 'Rough', 'バーリトゥード': 'Vale Tudo', '飛び技': 'Flying Moves',
    '叩きつけ技': 'Slamming Moves', 'ラリアット': 'Lariat',
    # Moves screen
    'カテゴリー選別': 'Category Selection', '技名': 'Move Name', '攻撃属性': 'Attack Attribute', 'メイン': 'Main',
    'サブ': 'Sub', '呼吸との相性': 'Compatibility with Breathing',
    # Move categories
    'ダッシュ技': 'Dash Moves', 'カウンター技': 'Counter Moves', 'コーナー技': 'Corner Moves',
    'クラッチ設定': 'Clutch Setting', '正面クラッチ技': 'Front Clutch Moves', '背面クラッチ技': 'Back Clutch Moves',
    'ジャーマンクラッチ返し': 'German Clutch Reversal', '仰向け技': 'Face-Up Moves', 'うつ伏せ技': 'Face-Down Moves',
    'クラッチ引起こし': 'Clutch Pick-Up', '半ダウン技': 'Half-Down Moves', '片膝ダウン技': 'One-Knee-Down Moves',
    '四つん這い技': 'All-Fours Moves', 'トップロープ飛び技': 'Top-Rope Flying Moves',
    '場外飛び技': 'Outside Flying Moves', 'エプロン飛び技': 'Apron Flying Moves',
    'ロープ越し掴み技': 'Over-the-Rope Grab Moves', '隠し装備': 'Hidden Equipment',
    '寝技クラッチの返し': 'Ground Clutch Reversal', 'キャッチ': 'Catch', 'ツープラトン': 'Double-Team Move',
    'アピール': 'Taunt', '入場': 'Entrance', '試合後アピール': 'Post-Match Taunt',
    # Move situations
    'がぶり': 'Front Facelock', 'エプロンから掴み': 'Grab from the Apron', 'エプロン場内技': 'Apron Moves (Inside)',
    'エプロン場外技': 'Apron Moves (Outside)', 'ガードポジション': 'Guard Position', 'コーナー': 'Corner',
    'コーナーダウン': 'Corner Down', 'コーナー組み': 'Corner Grapple', 'コール時': 'During the Call',
    'ジャーマン': 'German', 'ジャーマン返し': 'German Reversal', 'タイアップ': 'Tie-Up', 'ダウンダッシュ': 'Down Dash',
    'バックドロップ': 'Backdrop', 'バックマウント': 'Back Mount', 'パワーボム': 'Powerbomb',
    'ブレーンバスター': 'Brainbuster', 'ホーミングダッシュ': 'Homing Dash', 'マウントポジション': 'Mount Position',
    'リングイン': 'Ring Entry', 'リング内から掴み': 'Grab from Inside the Ring', 'ロープダッシュ': 'Rope Dash',
    'ロープ越し場外技': 'Over-the-Rope Outside Moves', '何もしない': 'Do Nothing', '入場歩き': 'Entrance Walk',
    '右足キャッチ': 'Right Leg Catch', '対角線ダッシュ': 'Diagonal Dash', '待機': 'Standby', '正面': 'Front',
    '正面登り': 'Front Climb', '正面組み': 'Front Grapple', '片膝ダッシュ技': 'One-Knee Dash Moves',
    '登場アピール': 'Arrival Taunt', '相手ダッシュ': 'Opponent Dashing', '立ち打撃': 'Standing Strike',
    '背後': 'Behind', '背面登り': 'Back Climb', '背面組み': 'Back Grapple', '腕キャッチ１': 'Arm Catch 1',
    '腕キャッチ２': 'Arm Catch 2', '腕側': 'Arm Side', '腕捻り': 'Arm Twist', '走り場外技': 'Running Outside Moves',
    '足側': 'Leg Side', '途中アピール': 'Mid-Match Taunt', '頭側': 'Head Side', '頭掴み': 'Head Grab',
    # Clutch setups
    'エクスプロイダー': 'Exploder', 'ガードポジション（ひねり胴タックル）': 'Guard Position (Twisting Body Tackle)',
    'ガードポジション（リフトタックル）': 'Guard Position (Lift Tackle)',
    'ガードポジション（両足タックル）': 'Guard Position (Double-Leg Tackle)',
    'ガードポジション（抱え上げ両足タックル）': 'Guard Position (Lifting Double-Leg Tackle)',
    'ガードポジション（片足タックル）': 'Guard Position (Single-Leg Tackle)',
    'ガードポジション（胴タックル）': 'Guard Position (Body Tackle)', 'コブラ': 'Cobra',
    'サイドスープレックス': 'Side Suplex', 'ショルダー': 'Shoulder', 'タイガー': 'Tiger', 'タイガー’８５': "Tiger '85",
    'ダブルアーム': 'Double Arm', 'ノーザンライト': 'Northern Lights', 'ハーフネルソン': 'Half Nelson',
    'バックマウント（バックタックル）': 'Back Mount (Back Tackle)',
    'バックマウント（バック抱え上げタックル）': 'Back Mount (Back Lifting Tackle)',
    'バックマウント（バック胴タックル）': 'Back Mount (Back Body Tackle)',
    'パワーボム（ダイナミックアピール）': 'Powerbomb (Dynamic Taunt)',
    'パワーボム（ノートンアピール）': 'Powerbomb (Norton Taunt)',
    'パワーボム（拝みアピール）': 'Powerbomb (Praying Taunt)', 'フルネルソン': 'Full Nelson', 'フロント': 'Front',
    'ボディスラム': 'Body Slam', '喉輪': 'Throat Grip', '横抱えバックドロップ': 'Side-Hold Backdrop',
    '裏投げ': 'Uranage', '足掴み': 'Leg Grab', 'ＤＤＴ': 'DDT',
    # COM logic: situations and variants (menu atlases 0698..069B), damage (069C)
    '相手と離れている': 'Away from the Opponent', '相手がピヨリか呼吸困難': 'Opponent Dazed or Out of Breath',
    '正面から組んでいる': 'Grappling from the Front', '背後から組んでいる': 'Grappling from Behind',
    'ジャーマンクラッチをされている': 'Caught in a German Clutch', 'ハンマースルー': 'Hammer Throw',
    '相手がコーナーにもたれている': 'Opponent Leaning on the Corner', '相手がダウン': 'Opponent Down',
    'ポスト飛び技': 'Post Flying Moves', 'エプロン場内技': 'Apron Moves (Inside)',
    '相手が場外にいる': 'Opponent Outside the Ring', 'ロープ越し組み技': 'Over-the-Rope Grapples',
    'アピール設定１': 'Taunt Setting 1', 'アピール設定２': 'Taunt Setting 2',
    'フィニッシュ技の設定': 'Finishing Move Setting', 'タッグマッチ': 'Tag Match', 'その他': 'Other',
    '相手がコーナー付近でダウン（正面登り）': 'Opponent Down near the Corner (Front Climb)',
    '中央移動（フロントヘッドロック）': 'Move to the Centre (Front Headlock)',
    '相手が正面を向いている': 'Opponent Facing You', '相手が背中を向けている': 'Opponent Facing Away',
    '投げる方向': 'Throw Direction', '相手をロープに振って': 'After Whipping the Opponent into the Ropes',
    '仰向けダウン': 'Face-Up Down', 'うつ伏せダウン': 'Face-Down Down', '半ダウン': 'Half Down',
    '片膝ダウン': 'One-Knee Down', '四つん這いダウン': 'All-Fours Down',
    '相手がコーナー付近でダウン': 'Opponent Down near the Corner',
    '相手がコーナー付近でピヨリか呼吸困難': 'Opponent Dazed or Out of Breath near the Corner',
    '相手がロープ付近でダウン': 'Opponent Down near the Ropes',
    '相手がリング中央でピヨリか呼吸困難': 'Opponent Dazed or Out of Breath in the Ring Centre',
    '自分-リング内、相手-エプロン': 'You in the Ring, Opponent on the Apron',
    '自分-エプロン、相手-リング内': 'You on the Apron, Opponent in the Ring',
    '相手が半ダウン': 'Opponent Half Down', '相手が片膝ダウン': 'Opponent on One Knee',
    '相手が四つん這いダウン': 'Opponent on All Fours', '相手がアピールをしている': 'Opponent Taunting',
    '得意技１の後のアピール': 'Taunt after Specialty Move 1', '得意技２の後のアピール': 'Taunt after Specialty Move 2',
    '得意技３の後のアピール': 'Taunt after Specialty Move 3', '得意技４の後のアピール': 'Taunt after Specialty Move 4',
    '必殺技の後のアピール': 'Taunt after the Finisher', 'ガードポジションを取っている': 'In Guard Position (on Top)',
    'マウントポジションを取っている': 'In Mount Position (on Top)', 'バックマウントを取っている': 'In Back Mount (on Top)',
    'がぶっている': 'Holding a Front Facelock', '腕捻りクラッチを腕捻りクラッチで返した時':
        'When an Arm-Twist Clutch Is Reversed with an Arm-Twist Clutch',
    '腕キャッチ': 'Arm Catch', '足キャッチ': 'Leg Catch',
    'ガードポジションを取られている': 'Held in Guard Position', 'マウントポジションを取られている': 'Held in Mount Position',
    'バックマウントを取られている': 'Held in Back Mount', 'がぶられている': 'Caught in a Front Facelock',
    '交代するタイミング': 'Timing to Tag Out', 'カットに入るタイミング': 'Timing to Break Up a Pin',
    'ツープラトン・連携攻撃': 'Double-Team · Combination Attack', '呼吸のタイミング': 'Breathing Timing',
    '中央引きずり': 'Drag to the Centre', '場外エスケープ': 'Escape Outside', 'リング復帰タイミング': 'Timing to Return to the Ring',
    '場外で相手を鉄柵に振る': 'Whip the Opponent into the Barricade Outside', '凶器を拾う': 'Pick Up a Weapon',
    '相手ダメージ': 'Opponent Damage', '小': 'Low', '中': 'Medium', '大': 'High', '瀕死': 'Critical',
    '小/中': 'Low / Medium', '大/瀕死': 'High / Critical',
    # COM logic: actions
    'うつ伏せにする': 'Turn Face Down', 'うつ伏せ技（腕側）を出す': 'Use a Face-Down Move (Arm Side)',
    'うつ伏せ技（腕部）': 'Face-Down Move (Arm)', 'うつ伏せ技（足側）を出す': 'Use a Face-Down Move (Leg Side)',
    'うつ伏せ技（足部）': 'Face-Down Move (Leg)', 'うつ伏せ技（頭側）を出す': 'Use a Face-Down Move (Head Side)',
    'うつ伏せ技（頭部）': 'Face-Down Move (Head)', 'がぶり技': 'Front Facelock Move',
    'がぶり返し技': 'Front Facelock Reversal', 'こだわらない': 'No Preference', 'しない': "Don't", 'する': 'Do',
    'アピールしない': 'No Taunt', 'エプロンからの掴み技': 'Grab Move from the Apron',
    'エプロンからの掴み技を出す': 'Use a Grab Move from the Apron', 'エプロンに出ない': "Don't Go onto the Apron",
    'エプロンへ': 'Onto the Apron', 'エプロンダッシュ場外技': 'Apron Dash Outside Move',
    'エプロンダッシュ場外技を出す': 'Use an Apron Dash Outside Move', 'エプロン場内技を出す': 'Use an Apron Move (Inside)',
    'カウンター技を出す': 'Use a Counter Move', 'ガードポジション技': 'Guard Position Move',
    'ガードポジション返し技': 'Guard Position Reversal', 'クラッチ引き起こし': 'Clutch Pick-Up',
    'クラッチ引き起こしへ': 'To Clutch Pick-Up', 'コーナーダウン技': 'Corner Down Move',
    'コーナーダウン技を出す': 'Use a Corner Down Move', 'コーナー組み技': 'Corner Grapple Move',
    'コーナー組み技を出す': 'Use a Corner Grapple Move', 'ダウンダッシュ技': 'Down Dash Move',
    'ダウンダッシュ技を出す': 'Use a Down Dash Move', 'ダッシュして場外へ降りる': 'Dash and Drop Outside',
    'バックマウント技': 'Back Mount Move', 'バックマウント返し技': 'Back Mount Reversal',
    'ホーミングダッシュ技': 'Homing Dash Move', 'ホーミングダッシュ技を出す': 'Use a Homing Dash Move',
    'マウントポジション技': 'Mount Position Move', 'マウントポジション返し技': 'Mount Position Reversal',
    'リング内からの掴み技': 'Grab Move from Inside the Ring', 'リング内からの掴み技を出す': 'Use a Grab Move from Inside the Ring',
    'ロープへ': 'To the Ropes', 'ロープダッシュ技': 'Rope Dash Move', 'ロープダッシュ技を出す': 'Use a Rope Dash Move',
    'ロープ越し場外技を出す': 'Use an Over-the-Rope Outside Move', '仰向けにする': 'Turn Face Up',
    '仰向け技（腕側）を出す': 'Use a Face-Up Move (Arm Side)', '仰向け技（腕部）': 'Face-Up Move (Arm)',
    '仰向け技（足側）を出す': 'Use a Face-Up Move (Leg Side)', '仰向け技（足部）': 'Face-Up Move (Leg)',
    '仰向け技（頭側）を出す': 'Use a Face-Up Move (Head Side)', '仰向け技（頭部）': 'Face-Up Move (Head)',
    '半ダウン技を出す': 'Use a Half-Down Move', '半ダウン状態へ': 'To Half Down', '右足キャッチ技': 'Right Leg Catch Move',
    '四つん這い技（腕側）を出す': 'Use an All-Fours Move (Arm Side)', '四つん這い技（腕部）': 'All-Fours Move (Arm)',
    '四つん這い技（足側）を出す': 'Use an All-Fours Move (Leg Side)', '四つん這い技（足部）': 'All-Fours Move (Leg)',
    '四つん這い技（頭側）を出す': 'Use an All-Fours Move (Head Side)', '四つん這い技（頭部）': 'All-Fours Move (Head)',
    '四つん這い状態へ': 'To All Fours', '回り込む': 'Circle Around', '場外へ': 'To the Outside',
    '場外へ降りる': 'Drop to the Outside', '多い': 'Often', '対角線へ': 'Across the Ring (Diagonal)',
    '対角線ダッシュ技': 'Diagonal Dash Move', '対角線ダッシュ技を出す': 'Use a Diagonal Dash Move', '少ない': 'Rarely',
    '引き起こす': 'Pick Up', '得意技１を出す': 'Use Specialty Move 1', '得意技２を出す': 'Use Specialty Move 2',
    '得意技３を出す': 'Use Specialty Move 3', '得意技４を出す': 'Use Specialty Move 4', '必殺技を出す': 'Use the Finisher',
    '打撃技を出す': 'Use a Striking Move', '技の前にアピール': 'Taunt before the Move',
    '技の前にアピールしない': 'No Taunt before the Move', '拾う': 'Pick Up', '拾わない': "Don't Pick Up",
    '振らない': "Don't Whip", '振る': 'Whip', '早い': 'Early', '正面から組む': 'Grapple from the Front',
    '正面クラッチ': 'Front Clutch', '正面登り飛び技': 'Front-Climb Flying Move',
    '正面登り飛び技を出す': 'Use a Front-Climb Flying Move', '片膝ダウンダッシュ技': 'One-Knee-Down Dash Move',
    '片膝ダウンダッシュ技を出す': 'Use a One-Knee-Down Dash Move', '片膝ダウン技を出す': 'Use a One-Knee-Down Move',
    '片膝ダウン状態へ': 'To One Knee Down', '登らない': "Don't Climb", '立ち打撃技': 'Standing Striking Move',
    '素立ち状態へ': 'To Standing', '背後から組む': 'Grapple from Behind', '背後クラッチ': 'Back Clutch',
    '背面登り飛び技': 'Back-Climb Flying Move', '背面登り飛び技を出す': 'Use a Back-Climb Flying Move',
    '走り場外技を出す': 'Use a Running Outside Move', '逆さ吊りにする': 'Hang Upside Down', '間合いを取る': 'Keep Distance',
    # COM logic: Red / Green menus and actions
    'うつ伏せ技（腕側）': 'Face-Down Move (Arm Side)', 'うつ伏せ技（腕側）へ': 'To a Face-Down Move (Arm Side)',
    'うつ伏せ技（足側）': 'Face-Down Move (Leg Side)', 'うつ伏せ技（足側）へ': 'To a Face-Down Move (Leg Side)',
    'うつ伏せ技（頭側）': 'Face-Down Move (Head Side)', 'うつ伏せ技（頭側）へ': 'To a Face-Down Move (Head Side)',
    '仰向け技（腕側）': 'Face-Up Move (Arm Side)', '仰向け技（腕側）へ': 'To a Face-Up Move (Arm Side)',
    '仰向け技（足側）': 'Face-Up Move (Leg Side)', '仰向け技（足側）へ': 'To a Face-Up Move (Leg Side)',
    '仰向け技（頭側）': 'Face-Up Move (Head Side)', '仰向け技（頭側）へ': 'To a Face-Up Move (Head Side)',
    '四つん這い技（腕側）': 'All-Fours Move (Arm Side)', '四つん這い技（腕側）へ': 'To an All-Fours Move (Arm Side)',
    '四つん這い技（足側）': 'All-Fours Move (Leg Side)', '四つん這い技（足側）へ': 'To an All-Fours Move (Leg Side)',
    '四つん這い技（頭側）': 'All-Fours Move (Head Side)', '四つん這い技（頭側）へ': 'To an All-Fours Move (Head Side)',
    'エプロンダッシュ技': 'Apron Dash Move', 'エプロンダッシュ技へ': 'To an Apron Dash Move',
    'カウンター技へ': 'To a Counter Move', 'コーナー組みから雪崩式へ': 'From a Corner Grapple to an Avalanche Move',
    'スワンダイブ技': 'Springboard Move', 'スワンダイブ技へ': 'To a Springboard Move',
    'スワンダイブ技を出さない': "Don't Use a Springboard Move", 'ダウンダッシュ技へ': 'To a Down Dash Move',
    'ダッシュして場外に降りる': 'Dash and Drop to the Outside', 'トペ': 'Tope', 'トペへ': 'To a Tope',
    'ノーマル': 'Normal', 'パフォーマンス（相手ダウン）': 'Performance (Opponent Down)',
    'パフォーマンス（相手ピヨリ、呼吸困難）': 'Performance (Opponent Dazed, Out of Breath)',
    'パフォーマンス（相手半ダウン）': 'Performance (Opponent Half Down)',
    'パフォーマンス（相手四つん這いダウン）': 'Performance (Opponent on All Fours)',
    'パフォーマンス（相手場外）': 'Performance (Opponent Outside)',
    'パフォーマンス（相手片膝ダウン）': 'Performance (Opponent on One Knee)', 'フィニッシュ': 'Finish',
    'フロントヘッドロック': 'Front Headlock', 'プランチャ': 'Plancha', 'プランチャへ': 'To a Plancha',
    'ホーミングダッシュ技へ': 'To a Homing Dash Move', 'ロープダッシュ技へ': 'To a Rope Dash Move',
    'ロープ越しにエプロンから組む': 'Grapple over the Rope from the Apron',
    'ロープ越しにリングから組む': 'Grapple over the Rope from the Ring',
    'ロープ越しに組みに行く': 'Go for an Over-the-Rope Grapple', '中央移動（引きずり）': 'Move to the Centre (Drag)',
    '予告アピール': 'Announcing Taunt', '前から組む': 'Grapple from the Front', '前から組んで': 'Grappling from the Front',
    '半ダウン技（正面）': 'Half-Down Move (Front)', '半ダウン技（正面）へ': 'To a Half-Down Move (Front)',
    '半ダウン技（背後）': 'Half-Down Move (Behind)', '半ダウン技（背後）へ': 'To a Half-Down Move (Behind)',
    '各引き起こしへ': 'To Each Pick-Up', '合体・連携攻撃': 'Double-Team · Combination Attack', '場外': 'Outside',
    '場外に降りる': 'Drop to the Outside', '大／瀕死': 'High / Critical', '対角線': 'Diagonal',
    '対角線ダッシュ技へ': 'To a Diagonal Dash Move', '小／中': 'Low / Medium', '引き起こしへ': 'To Pick-Up',
    '後ろから組む': 'Grapple from Behind', '後ろから組んで': 'Grappling from Behind',
    '得意技１フィニッシュ': 'Specialty Move 1 Finish', '得意技２フィニッシュ': 'Specialty Move 2 Finish',
    '得意技３フィニッシュ': 'Specialty Move 3 Finish', '得意技４フィニッシュ': 'Specialty Move 4 Finish',
    '必殺技フィニッシュ': 'Finisher Finish', '正面登り飛び技へ': 'To a Front-Climb Flying Move',
    '片膝ダウンダッシュ技へ': 'To a One-Knee-Down Dash Move', '片膝ダウン引き起こしへ': 'To a One-Knee-Down Pick-Up',
    '片膝ダウン技へ': 'To a One-Knee-Down Move', '相手がうつ伏せダウン': 'Opponent Down Face-Down',
    '相手がコーナーダウン': 'Opponent Down in the Corner',
    '相手がコーナー付近でピヨリ、呼吸困難': 'Opponent Dazed, Out of Breath near the Corner',
    '相手がピヨリ、呼吸困難（正面）': 'Opponent Dazed, Out of Breath (Front)',
    '相手がピヨリ、呼吸困難（背後）': 'Opponent Dazed, Out of Breath (Behind)',
    '相手がロープ付近でピヨリ、呼吸困難': 'Opponent Dazed, Out of Breath near the Ropes',
    '相手が仰向けダウン': 'Opponent Down Face-Up', '相手と離れて': 'Away from the Opponent',
    '羽交い締め': 'Full Nelson Hold', '背面・特殊正面登り飛び技': 'Back · Special Front-Climb Flying Move',
    '背面・特殊正面登り飛び技へ': 'To a Back · Special Front-Climb Flying Move',
    '自分…エプロン、相手…リング内': 'You on the Apron, Opponent in the Ring',
    '自分…リング内、相手…エプロン': 'You in the Ring, Opponent on the Apron',
    '転がす（うつ伏せへ）': 'Roll Over (to Face Down)', '転がす（仰向けへ）': 'Roll Over (to Face Up)',
    '返し技（がぶり）': 'Reversal (Front Facelock)', '返し技（ガードポジション）': 'Reversal (Guard Position)',
    '返し技（バックマウント）': 'Reversal (Back Mount)', '返し技（マウントポジション）': 'Reversal (Mount Position)',
    '隠し装備（がぶり）': 'Hidden Equipment (Front Facelock)', '隠し装備（ガードポジション）': 'Hidden Equipment (Guard Position)',
    '隠し装備（バックマウント）': 'Hidden Equipment (Back Mount)', '隠し装備（マウントポジション）': 'Hidden Equipment (Mount Position)',
    '隠し装備（腕捻り）': 'Hidden Equipment (Arm Twist)', '隠し装備（足掴み）': 'Hidden Equipment (Leg Grab)',
    '雪崩式技': 'Avalanche Move',
    # The promotion editor (KOC II Edit Mode › COMPANY EDIT; Red / Green 団体エディット / TEAM EDIT).
    '団体名': 'Promotion Name', '団体ロゴ': 'Promotion Logo', '団体エディット': 'Promotion Edit',
    '団体移籍': 'Promotion Transfer', 'リネーム': 'Rename', 'チームエディット': 'Team Edit',
    '順番入れ替え': 'Change Order',
    'COMPANY EDIT': 'Promotion Edit', 'SELECT COMPANY LOGO': 'Select Promotion Logo',
    'WRESTLER TRADE': 'Wrestler Transfer', 'SHIFT ORDER': 'Change Order', 'ORGANIZATION LOGO': 'Promotion Logo',
}
# Controller glyphs in captions, in words.
GLYPHS = {'□': 'Square', '×': 'Cross', '○': 'Circle', '△': 'Triangle', '（魂）': '(Soul)', '魂': 'Soul',
          'Ｒ１': 'R1', 'Ｒ２': 'R2', 'R1': 'R1', 'R2': 'R2', '＋': '', '+': ''}
_FULL_WIDTH = str.maketrans({chr(c): chr(c - 0xFEE0) for c in range(0xFF01, 0xFF5F)})   # (all full-width ASCII)


def _glyphs(text):
    """'□×（魂）' → 'Square + Cross (Spirit)'; None unless the text is only controller glyphs."""
    words, rest = [], text
    while rest:
        match = next((g for g in sorted(GLYPHS, key=len, reverse=True) if rest.startswith(g)), None)
        if match is None:
            return None
        if GLYPHS[match]:                       # '＋' only joins buttons
            words.append(GLYPHS[match])
        rest = rest[len(match):]
    return ' + '.join(words).replace(' + (Soul)', ' (Soul)') if words else None


_NAMES = None


def _names():
    """english_names.json: the games' drop-down values (moves, parts, entrance items, voices, profile
    and skill values) translated, keyed by the exact game text."""
    global _NAMES
    if _NAMES is None:
        import json
        from pathlib import Path
        try:
            _NAMES = json.loads((Path(__file__).with_name('english_names.json')).read_text(encoding='utf-8'))
        except (OSError, ValueError):
            _NAMES = {}
    return _NAMES


_TEXT = None


def _text():
    """text_english.json: the English of the games' other text — menus, mode text, scripts and the text files'
    entries (Game Text's rows; the user, 2026-10-23: "Not everything has english hover tooltips") — keyed by the
    exact game text (a script line's fields one by one, a voice line without its code)."""
    global _TEXT
    if _TEXT is None:
        import json
        from pathlib import Path
        try:
            _TEXT = json.loads((Path(__file__).with_name('text_english.json')).read_text(encoding='utf-8'))
        except (OSError, ValueError):
            _TEXT = {}
    return _TEXT


def _latin(text):
    """``text`` in half-width when it is English already (full-width Latin, digits and spaces), else None."""
    plain = text.translate(_FULL_WIDTH).replace('　', ' ')
    return plain if plain.isascii() else None


def _by_line(text):
    """A multi-line text's English line by line (a script's quoted record shown as one row: its lines' English, each
    known with the record's opening / closing quote on its first / last line), or None unless every line is known."""
    lines = text.replace('\r\n', '\n').split('\n')
    result = []
    for n, line in enumerate(lines):
        plain = line.strip(' 　')
        if not plain:
            result.append('')
            continue
        # (as the line is in the file: the whole text's hover strips its ends, a last line's 　 with them)
        variants = (line, plain, plain + '　', plain + ' ')
        found = next(filter(None, map(english, variants)), None)
        if found is None and n == 0:
            found = next(filter(None, (english('"' + v) for v in variants)), None)
            found = found and found.lstrip('"')         # (the record's quotes are not shown: nor in its English)
        if found is None and n == len(lines) - 1:
            found = next(filter(None, (english(v + '"') for v in variants)), None)
            found = found and found.rstrip('"')
        found = found or _latin(plain)
        if found is None:
            return None
        result.append(found)
    return '\n'.join(result)


# A voice script's line code before its words: 'a1＿', 'ｂ903＿', 'ip88＿', 'ＶＳ176＿'
_CODE = re.compile(r'^([A-Za-zＡ-Ｚａ-ｚ]+[0-9０-９]+)＿(.+)$', re.S)


def english(text):
    """The direct English for ``text``, or None (text already in English, or not in the list). Compound
    captions translate by parts: 'name · 3', 'name　□' (a name and the buttons); a script line by its
    Japanese fields (tab-separated), a voice line without its code."""
    if not text:
        return None
    found = (TRANSLATIONS.get(text) or TRANSLATIONS.get(text.replace('→ ', '→')) or _names().get(text)
             or _text().get(text)) or None
    if found is None:
        from koctool.model.dialogue_english import english as dialogue
        found = dialogue(text) or None          # (an empty English is none: the rules below try the text's parts)
    if found is None and text != text.strip(' 　\r\n'):
        found = english(text.strip(' 　\r\n'))
    if found is None and '\n' in text:
        found = _by_line(text)
    if found is None and '\t' in text:
        words = [part.strip(' 　') for part in text.split('\t')]
        words = [part for part in words if part and _latin(part) is None]
        translated = [english(part) for part in words]
        found = ' · '.join(translated) if words and all(translated) else None
    if found is None:
        code = _CODE.match(text)
        if code:
            rest = english(code.group(2))
            found = f'{_latin(code.group(1)) or code.group(1)}: {rest}' if rest else None
    if found is None:
        # Half-width digits read from a texture: look them up as the game's full-width digits.
        widened = re.sub(r'[0-9]', lambda m: chr(ord(m.group()) + 0xFEE0), text)
        found = TRANSLATIONS.get(widened)
    if found is None:
        found = _glyphs(text)
    if found is None and ' · ' in text:
        # (every part: "Regular roster · 新日本プロレス"; else the head's and the tail as it is: "name · 3")
        parts = text.split(' · ')
        translated = [english(part) or _latin(part) for part in parts]
        if all(translated) and any(_latin(part) is None for part in parts):
            found = ' · '.join(translated)
        else:
            head, tail = text.rsplit(' · ', 1)
            head_english = english(head)
            found = f'{head_english} · {tail}' if head_english else None
    if found is None and '　' in text:
        parts = [part for part in text.split('　') if part]
        translated = [english(part) or _latin(part) for part in parts]
        found = ' '.join(translated) if parts and all(translated) else None
    return found


def with_english(text):
    """``text`` and, on the line under it, its English (a roster's or list's hover: the user, 2026-10-23, "Hover
    tooltips to have english translation ... the wrestler editor, promotion, arenas, referees"); ``text`` alone when
    it is English already or has none."""
    found = describe((text or '').strip())
    return f'{text}\n{found}' if found and found != text else (text or '')


def describe(text, fallback=None):
    """'English' for Japanese ``text`` (its direct translation, else ``fallback``); None for English text."""
    if not text:
        return None
    if text in TRANSLATIONS:                     # including symbols such as ＝
        return TRANSLATIONS[text]
    if text.translate(_FULL_WIDTH).isascii():
        return None
    return english(text) or fallback
