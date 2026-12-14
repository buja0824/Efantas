#!/usr/bin/env python3
"""Rules for finding a target's modifiers with dependency parsing — Japanese.

The caller is tasks/morph_ud.py (it handles loading the analyzer, picking the language and tidying phrases). This file holds only rules: modifiers(L, doc, text, names, single_target, extra_words).

**Each language has its own file.** They started from the same skeleton (look at the branches hanging off the target), but for each language the rules were fixed with sentences written to break them, and measured with sentences written without looking.
Those "rules as measured" are kept per language — merging them into one file would let a fix for one language change another language's results, and re-measuring that needs a separate sentence set per language.
There is a lot of overlap (lists · helpers). Merging comes after tests have pinned the behavior.
"""
from __future__ import annotations

import re

MODELS = {"en": "en_core_web_sm", "zh": "zh_core_web_sm", "ru": "ru_core_news_sm", "ja": "ja_ginza"}

# nouns for photo · video · screen — saying something is 'in' them does not narrow the target (Russian matches by prefix)
MEDIUM = {
    "en": {"photo", "picture", "image", "video", "clip", "footage", "frame", "screen", "scene", "shot", "camera", "feed", "recording", "pic", "snapshot", "screenshot", "view", "stream",
           "photograph", "cam", "cctv", "film", "movie", "display", "monitor feed", "livestream", "img", "vid"},
    "zh": {"照片", "图片", "图", "图像", "视频", "画面", "屏幕", "镜头", "录像", "影片", "截图", "监控", "摄像头", "相片", "影像", "片子", "画", "图里", "图中", "直播", "相机", "萤幕", "画面上", "图上", "片", "录影", "短片", "截屏", "视讯"},
    "ru": {"фото", "фотограф", "снимк", "снимок", "снимке", "картинк", "изображени", "видео", "видеозапис", "запис", "кадр", "экран", "камер", "ролик", "сцен", "трансляци", "скриншот", "наблюдени", "съёмк", "съемк", "видеоряд", "стоп-кадр"},
    "ja": {"写真", "画像", "動画", "映像", "ビデオ", "画面", "カメラ", "録画", "フレーム", "シーン", "スクリーン", "スクショ", "スクリーンショット", "ライブ", "絵", "図", "写メ", "ムービー", "モニター", "防犯カメラ", "監視カメラ", "中継", "配信",
           "静止画", "クリップ", "ショット", "キャプチャ", "サムネイル", "サムネ", "スナップ", "ファイル", "データ", "ドラレコ", "ドライブレコーダー"},
}
# predicates meaning 'is there · is visible · was captured' — a modifier made only of these does not narrow the target
EXIST = {
    "en": {"be", "show", "see", "visible", "present", "appear", "capture", "picture", "display", "feature", "depict", "contain", "include", "exist", "find", "detect", "spot", "record", "film",
           "photograph", "shoot", "take", "catch", "have", "get", "notice", "observe", "identify", "recognize", "recognise", "view", "seen", "shown", "available"},
    "zh": {"出现", "显示", "拍到", "看到", "有", "在", "是", "拍", "看见", "拍摄", "看得见", "能看到", "可见", "存在", "照到", "录到", "入镜", "拍下", "看得到", "找到", "检测到", "识别", "到", "来", "出来", "里", "中", "上",
           "录", "照", "拍下来", "拍进去", "见", "露", "入", "识别到", "发现", "认出", "看", "有无", "无", "没有"},
    "ru": {"видн", "видим", "показан", "изображ", "снят", "заснят", "запечатл", "присутств", "наход", "есть", "ест", "был", "имеющ", "име", "попавш", "попал", "появ", "встреча", "обнаруж", "найден", "замет", "вид",
           "распозна", "зафиксир", "записан", "оказа", "попада", "различим"},
    "ja": {"映る", "写る", "見える", "出る", "いる", "ある", "写す", "撮る", "居る", "映す", "登場", "存在", "出現", "見つかる", "検出", "認識", "うつる", "みえる", "でる", "現れる", "くる", "来る", "撮影", "ない", "無い",
           "収める", "収まる", "入る", "はいる", "確認", "見る", "写り込む", "映り込む", "録画", "撮れる", "写れる", "見かける"},
}
# quantity · deixis · comparison — not words that narrow the target
QUANT = {
    "en": {"many", "much", "other", "same", "all", "several", "few", "more", "total", "whole", "entire", "different", "various", "such", "only", "any", "some", "every", "each", "another", "single",
           "numerous", "multiple", "remaining", "additional", "extra", "certain", "particular", "specific", "individual", "separate", "distinct", "own", "exact", "actual", "main", "next", "last", "first",
           "most", "least", "fewer", "less", "enough", "both", "either", "no", "none", "overall", "combined", "else", "rest", "kind", "type", "sort", "lot", "couple", "bunch", "plenty", "number", "amount", "count", "there", "here", "also", "just"},
    "zh": {"其他", "所有", "全部", "别的", "其它", "一些", "这些", "那些", "同样", "不同", "各种", "多", "多少", "几", "每", "任何", "整个", "一共", "总共", "别", "另", "另外", "剩下", "其余", "同", "这", "那", "这个", "那个", "哪些", "都", "全", "各", "某", "一", "两", "几个", "所有的", "全部的", "其他的", "一下", "总数", "数量", "个数"},
    "ru": {"друг", "все", "всё", "всех", "всего", "всем", "вся", "тот", "эт", "так", "сам", "кажд", "люб", "нескольк", "мног", "остальн", "разн", "различн", "одинаков", "цел", "общ", "единственн", "последн", "перв", "скольк", "какой", "ин", "прочи", "тут", "там", "здесь", "ещё", "еще", "тоже", "также", "вообще", "итого", "количеств", "числ", "штук"},
    "ja": {"他", "全て", "すべて", "全部", "同じ", "色々", "いろいろ", "様々", "さまざま", "多く", "たくさん", "何", "どの", "どんな", "その", "この", "あの", "各", "別", "ほか", "全", "残り", "複数", "いくつか", "大勢", "全員", "これ", "それ", "あれ", "ここ", "そこ", "みんな", "皆", "合計", "全体", "一緒", "だけ", "のみ", "数", "個数", "人数", "台数", "それぞれ", "各々", "おのおの", "一つ一つ", "内", "中", "多数", "少数", "大量", "少量", "無数", "大半", "半数", "一部", "あらゆる"},
}
# predicates asking to find · count · tell (not a description of the target)
ASK = {
    "en": {"find", "count", "show", "tell", "see", "look", "list", "give", "locate", "spot", "identify", "check", "search", "be", "have", "get", "know", "need", "want", "let", "can", "do", "detect", "mark",
           "highlight", "point", "say", "report", "tally", "number", "appear", "exist", "pick", "track", "follow", "would", "could", "please", "help", "like", "wonder", "ask", "notice", "figure", "work", "total",
           "add", "sum", "circle", "flag", "label", "read", "note", "watch", "monitor", "keep"},
    "zh": {"找", "找出", "数", "看", "看看", "告诉", "有", "是", "在", "显示", "帮", "请", "查", "查找", "统计", "数数", "找到", "列出", "标出", "出现", "看到", "能", "想", "知道", "要", "给", "算", "找找", "数一下", "找一下", "看一下", "检测", "识别", "圈出", "指出",
           "追踪", "跟踪", "帮忙", "麻烦", "看下", "加", "加起来", "合计", "总计", "计算", "数下", "找下", "问", "请问", "帮我", "列", "标", "说", "讲", "确认", "检查", "瞧", "瞅", "盯", "留意", "注意", "读", "认", "有无", "没有", "还有", "用", "不用", "需要"},
    "ru": {"найд", "найт", "посчита", "счита", "сосчита", "покаж", "показа", "скаж", "сказа", "есть", "ест", "был", "видн", "посмотр", "смотр", "определ", "подсчита", "отмет", "выдел", "провер", "ищ", "иска", "поищ",
           "находи", "присутств", "име", "мож", "мог", "нужн", "хоч", "хоте", "знат", "зна", "дай", "перечисл", "укаж", "указа", "обнаруж", "отслед", "след", "вид", "попал", "появ", "подскаж", "подсказа", "будь", "прош", "помог",
           "интерес", "выясн", "глян", "назов", "назва", "сообщ", "пересчита", "подсчит", "прикин", "уточн", "надо", "нужно", "можно", "хочу", "стоит"},
    "ja": {"探す", "数える", "見つける", "教える", "いる", "ある", "見る", "映る", "写る", "見える", "する", "くれる", "ください", "下さる", "もらう", "いただく", "できる", "知る", "わかる", "分かる", "調べる", "確認",
           "カウント", "検出", "特定", "表示", "示す", "なる", "出る", "居る", "欲しい", "ほしい", "頂く", "追う", "追跡", "お願い", "願う", "知らせる", "読む", "チェック", "ない", "無い", "くる", "来る", "言う", "伝える", "思う", "見せる", "出す", "撮る"},
}
# words that 'ask' about the target (what is it doing · where is it) — that description is not a narrowing word
WHAT = {"en": {"what", "where", "why", "when", "whose", "whom"}, "zh": {"什么", "哪里", "哪儿", "谁", "怎么", "干嘛", "啥", "为什么", "怎样", "如何", "怎么样", "干什么", "做什么", "哪", "何时", "为何"},
        "ru": {"что", "где", "кто", "как", "куда", "почему", "зачем", "чем", "когда", "откуда", "чего", "кого", "чём"}, "ja": {"何", "どこ", "誰", "だれ", "どう", "なに", "なぜ", "いつ", "どれ", "どちら", "なん", "どうして", "どのよう"}}
HOWMANY = {"en": {"many", "much"}, "zh": {"几", "多少", "几个", "多少个"}, "ru": {"сколько", "скольких", "сколько-нибудь"}, "ja": {"何", "いくつ", "なん", "幾つ", "何個", "何人", "何台", "何匹", "何本", "何枚", "どれくらい", "どのくらい", "どれぐらい", "どのぐらい", "どれだけ", "どれほど"}}
PARTITIVE = {"en": {"many", "much", "any", "some", "all", "none", "which", "each", "most", "few", "several", "one", "number", "half", "both", "either", "rest", "majority"}}
COUNT_NOUN = {"en": {"number", "amount", "count", "total", "quantity", "sum", "tally", "lot", "bunch", "couple", "group", "kind", "type", "sort", "rest", "majority", "one", "ones"},
              "zh": {"数量", "数目", "总数", "个数", "数", "人数", "总量", "数字"}, "ru": {"количеств", "числ", "сумм", "итог"}, "ja": {"数", "台数", "人数", "個数", "本数", "枚数", "件数", "合計", "総数", "頭数", "匹数", "点数", "うち", "中", "内", "なか"}}
TEXT_NOUN = {"en": {"text", "writing", "letters", "word", "words", "label", "caption", "number", "name", "title"}, "zh": {"字", "文字", "内容", "字样", "数字", "号码"}, "ru": {"текст", "надпис", "слов", "букв", "номер"}, "ja": {"文字", "字", "テキスト", "内容", "数字", "番号", "名前", "色", "種類", "ナンバー", "表情", "特徴", "向き", "大きさ", "サイズ", "形", "車種", "服装", "年齢", "性別", "位置", "場所", "速度", "速さ", "動き", "行動"}}
POLITE = {"en": {"pls", "please", "plz", "thanks", "thx", "ty", "thank", "cheers", "hi", "hello", "hey", "sir", "moment", "second", "favor", "favour", "way", "chance", "idea", "question", "help", "look", "glance", "time"},
          "zh": {"谢谢", "麻烦", "劳驾", "一下", "帮忙", "问题"}, "ru": {"пожалуйст", "спасиб", "добр", "вопрос", "помощ", "минутк", "секунд"}, "ja": {"お願い", "手数", "お手数", "すみません", "質問", "恐縮", "ありがとう", "お疲れ様", "件"}}
PRON_HEAD = {"en": {"one", "ones", "those", "guy", "guys", "thing", "things"}, "zh": {"那个", "那些", "这个", "这些", "的", "家伙", "东西"}, "ru": {"те", "тот", "та", "тех", "того"}, "ja": {"やつ", "奴", "もの", "物", "方", "ほう", "の", "人たち", "ヤツ", "子"}}
NOT_MOD_PREP = {"en": {"of", "per", "than", "as", "like", "for", "to", "about", "during", "after", "before", "since", "until", "from", "via", "through", "by"},
                "ru": {"для", "к", "ко", "о", "об", "про", "из", "от", "по", "за", "через", "при", "до", "после"}}
HERE = {"en": {"here", "there", "now", "currently", "right", "then", "today", "yesterday", "again", "still", "too", "also", "please", "exactly", "roughly", "approximately", "about", "total", "altogether", "overall", "just"},
        "zh": {"这里", "那里", "现在", "目前", "这儿", "那儿", "一共", "总共", "还", "都", "也", "就", "大概", "到底", "现场", "此时", "当前"},
        "ru": {"тут", "там", "здесь", "сейчас", "теперь", "ещё", "еще", "всего", "итого", "примерно", "вообще", "сегодня", "вчера", "уже", "тоже"},
        "ja": {"ここ", "そこ", "今", "いま", "現在", "全部", "合計", "まだ", "もう", "だいたい", "ちょうど", "一体", "今日", "昨日", "さっき"}}
MOD_DEPS = {"en": {"amod", "acl", "relcl"}, "zh": {"amod", "acl"}, "ru": {"amod", "acl", "acl:relcl"}, "ja": {"acl", "amod"}}
COUNTER_JA = set("台人匹個本枚頭羽冊名つ箱脚艘機両杯着足通件体点株輪粒袋缶瓶束組皿切房尾丁棟軒戸席問社校基門張振口")
COUNTER_RE_JA = re.compile(r"^((何|なん|幾|いく|数)[0-9０-９一二三四五六七八九十百千]*|[0-9０-９一二三四五六七八九十百千]+)(" + "|".join(sorted(COUNTER_JA)) + r"|種類|か所|ヶ所|箇所|カ所|切れ|名様|人前)$")
FORMAL = {"ja": {"ところ", "こと", "とき", "時", "場合", "様子", "感じ", "状態", "状況", "ため", "はず", "わけ", "つもり", "よう", "最中", "途中", "所", "事", "方", "ほう", "もの", "物", "やつ", "奴", "の", "辺", "あたり", "辺り", "側", "たち", "達", "さん", "様"},
          "zh": {"时候", "时", "样子", "情况", "的", "期间", "当时"}, "en": {"thing", "way", "case", "moment", "time", "point", "kind", "sort", "type", "stage"}, "ru": {"момент", "случа", "раз"}}
INDEF = {"en": {"anyone", "anybody", "someone", "somebody", "everyone", "everybody", "nobody", "anything", "something", "everything"}}
# ---- closed sets used by the extra Japanese rules
DEGREE_JA = ("くらい", "ぐらい", "だけ", "ほど")                              # どれ/どの + … = asks about an amount
AMOUNT_SUFFIX_JA = {"以上", "以下", "未満", "程度", "前後", "近く", "余り", "ほど", "くらい", "ぐらい", "超"}   # <number+counter>+… = an amount
LOC_SUFFIX_JA = {"上", "中", "内"}                                           # 画面上 · 写真内 — attached to a medium, it is part of the medium
MOTION_JA = {"出る", "でる", "入る", "はいる", "来る", "くる"}                  # means 'appears/was captured' only when a medium is also present
SHOOT_JA = {"撮る", "撮影", "写す", "録画", "撮れる", "録る"}                   # shooting — where and when it was shot does not narrow the target
APPEAR_JA = {"写る", "映る", "うつる", "写り込む", "映り込む", "出る", "でる", "登場", "収まる", "載る"}   # 'この〜に映っている' — predicates of appearing (not いる · ある: 'このベンチにいる人')
PLURAL_JA = "々達等ら"
CONJ_P_JA = {"と", "や", "か", "とか", "やら", "も", "および", "及び", "または", "又は", "あるいは", "もしくは", "ならびに", "・", "&", "＆"}   # words that join nouns side by side (closed set)
INTERROG_JA = re.compile(r"^(何|なに|なん|どこ|どれ|どの|どんな|どう|どっち|どちら|誰|だれ|いつ|なぜ|どうして|どういう|いくら)")
KATA_JA = re.compile(r"[\u30A0-\u30FF]")
MAX_PRED = 400
MAX_GROUPS = 8                                                               # if the target occurs more often than this, look only at the first and last MAX_GROUPS // 2 (four from each end; long repetitive text slows down quadratically)
NEG = {"not", "n't", "no", "never", "не", "нет", "без", "没", "不", "未", "无", "沒", "ない", "ぬ", "ず", "ん"}


def _d(t):
    return t.dep_.replace("_bunsetu", "")


def _lem(t):
    return (t.lemma_ or t.text).lower()


def _in(L, t, table):
    s = t.text.lower()
    if L == "ru":
        return any(s.startswith(p) for p in table[L])
    return _lem(t) in table[L] or s in table[L]


def _is_medium(L, t):
    s = t.text.lower()
    if L == "ru":
        return any(s.startswith(p) for p in MEDIUM[L])
    if L == "ja":
        if s in MEDIUM[L]:
            return True
        for m in MEDIUM[L]:
            if len(m) < 2 or len(s) <= len(m):
                continue
            if s.startswith(m) and len(s) <= len(m) + 1:
                return True                                       # 写真内 · 画像中
            if s.endswith(m) and not (KATA_JA.match(s[-len(m) - 1]) and KATA_JA.match(m[0])):
                return True                                       # 集合写真 · 添付ファイル · 車載カメラ — the head comes last. 'ドライブ' is not 'ライブ'
        return False
    if L == "zh":
        return s in MEDIUM[L] or any((s.endswith(m) or s.startswith(m)) and len(s) <= len(m) + 1 for m in MEDIUM[L] if len(m) >= 2)
    return _lem(t) in MEDIUM[L] or s in MEDIUM[L]


def _ja_mediumish(t):
    """A medium noun, or a medium with a position word attached ('画面/上' · '写真/内')"""
    if _is_medium("ja", t):
        return True
    if t.text in LOC_SUFFIX_JA:
        comp = [k for k in t.children if _d(k) == "compound"]
        return bool(comp) and _is_medium("ja", comp[-1])
    if t.text == "目" and any(_d(k) == "compound" and k.text == "枚" for k in t.children):
        return True                                               # '2枚目の車' · '3枚目に写っている人' — says which photo in order (枚 is the counter for photos)
    return bool(re.match(r"^[0-9０-９一二三四五六七八九十]+枚目$", t.text))


def _ja_deictic_medium(t):
    """Recognizes a medium noun not in the list by its position: the 〜 in 'この〜に映っている/写っている/出てくる' — it points at the received material ('この一枚に' · 'このカットに')"""
    if t.pos_ not in ("NOUN", "PROPN") or _d(t) != "obl" or t.head.pos_ != "VERB":
        return False
    if not any(k.text in ("に", "で", "には", "では") and _d(k) == "case" for k in t.children):
        return False
    v = t.head
    return _lem(v) in APPEAR_JA and any(_d(k) == "det" and k.text in ("この", "その", "あの", "これら", "こちら") for k in t.children)


def _ja_passive(v):
    return any(k.pos_ == "AUX" and (k.lemma_ in ("れる", "られる") or k.text in ("れ", "られ", "れる", "られる")) for k in v.children)


def _ja_progressive(v):
    for k in v.children:
        if k.text in ("てる", "でる", "とる", "ている", "でいる", "てい", "でい"):
            return True
        if k.text in ("て", "で") and any(g.text in ("い", "いる", "おり", "おる", "おっ") or g.lemma_ in ("いる", "居る", "おる") for g in k.children):
            return True
    return False


def _ja_interrog(t):
    """Is it a question word (何 · どんな · どの · どこ · 誰 …)? Not the 何 of a counting question (NUM) or indefinites such as '何か/誰も'"""
    if t.pos_ not in ("PRON", "DET", "ADV") or not (t.text in WHAT["ja"] or (t.pos_ != "ADV" and INTERROG_JA.match(t.text))):
        return False
    nxt = t.doc[t.i + 1].text if t.i + 1 < len(t.doc) else ""
    return nxt not in ("か", "も", "でも", "かしら") and not (len(t.text) > 1 and t.text[-1] in "かも")


def _ja_degree_q(t):
    """'どれくらい · どのくらい · どれだけ · どれほど' — asks about an amount"""
    if t.text in ("どれくらい", "どのくらい", "どれぐらい", "どのぐらい", "どれだけ", "どれほど"):
        return True
    return t.text in ("どれ", "どの") and t.i + 1 < len(t.doc) and t.doc[t.i + 1].text in DEGREE_JA


def _ja_count_q(t):
    """Is it a word of a counting question: 何人 · いくつ · <何>+台"""
    if (COUNTER_RE_JA.match(t.text) and t.text[0] in "何な幾い") or t.text in ("いくつ", "幾つ", "何個"):
        return True
    return _is_counter("ja", t) and (any(k.text in ("何", "なん", "幾") for k in t.children) or (t.i > 0 and t.doc[t.i - 1].text in ("何", "なん", "幾")))


def _ja_adnominal(c):
    """Is the noun before the target a modifier — in Japanese a noun modifies a noun only when joined with 'の' ('駅からの人'). Nouns joined with 'と · や · か · 、' are separate targets side by side"""
    cs = sorted((k for k in c.children if _d(k) in ("case", "mark", "cc") and k.i > c.i), key=lambda k: k.i)
    if cs:
        return cs[-1].text not in CONJ_P_JA                        # '友達との写真' ends in の, so it is a modifier
    nxt = c.doc[c.i + 1] if c.i + 1 < len(c.doc) else None       # joined by a comma · conjunction without a particle: '犬、猫、鳥' · '車およびトラック'
    return not (nxt is not None and nxt.pos_ in ("PUNCT", "CCONJ", "SYM"))


def _ja_amount(h):
    """'5台以上' · '10人程度' — states an amount"""
    return h.text in AMOUNT_SUFFIX_JA and any(k.pos_ == "NUM" or _is_counter("ja", k) for k in h.children)


def _is_counter(L, t):
    if L == "ja":
        if bool(COUNTER_RE_JA.match(t.text)) or t.text in ("いくつ", "幾つ", "何個") or (len(t.text) <= 2 and (t.text in COUNTER_JA or t.text in ("種類", "か所", "箇所")) and any((c.text in HOWMANY["ja"] or c.pos_ == "NUM") and c.i == t.i - 1 for c in t.children)):
            return True                                           # it is a counter only when a number or 何 is attached right before it (in '何人の人' the latter 人 is the target)
        if t.i > 0 and len(t.text) <= 2 and t.pos_ in ("NOUN", "NUM"):
            p = t.doc[t.i - 1]                                    # check by word order — the parser sometimes attaches 何 to the predicate ('何/obl>寝 匹/obl>寝')
            if p.pos_ == "NUM" and (t.text in COUNTER_JA or p.text in ("何", "なん", "幾")):
                return True                                       # in 何+<short noun>, if 何 was read as a number, that noun is a counter (何隻 · 何輌) — even if not in the list
        return False
    if L == "zh":
        return t.pos_ == "NUM" or _d(t) == "mark:clf" or bool(re.match(r"^(几|多少|[0-9一二三四五六七八九十两]+)\S?$", t.text))
    return False


def _word_match(L, t, w):
    s, lm = t.text.lower(), _lem(t)
    if s == w or lm == w:
        return True
    if L == "en":
        return s.rstrip("s") == w.rstrip("s") and len(w) >= 3 or (s.endswith("es") and s[:-2] == w) or (s.endswith("ies") and s[:-3] + "y" == w) or \
            (w, s) in (("person", "people"), ("man", "men"), ("woman", "women"), ("child", "children"), ("foot", "feet"), ("mouse", "mice"), ("goose", "geese"), ("tooth", "teeth"))
    if L == "ru":                                                # endings change with case · number: if the beginnings match enough, treat them as the same word
        k = max(3, min(len(w), len(s)) - 2)
        return len(w) >= 3 and len(s) >= 3 and s[:k] == w[:k] and abs(len(s) - len(w)) <= 3
    return False


def _name_spans(L, doc, text, names):
    """Positions of the target's name in the request → [token lists]. For a multi-word name ('police car' · 'пожарная машина' · '交通标志'), all of those words are the target."""
    out = []
    if L in ("zh", "ja"):
        low = text.lower()
        for n in sorted((x for x in names if x), key=len, reverse=True):
            p = low.find(n)
            while p >= 0:
                sp = doc.char_span(p, p + len(n), alignment_mode="expand")
                if L == "ja" and sp is not None and len(n) == 1 and not (len(sp) == 1 and (sp[0].text == n or (len(sp[0].text) == 2 and sp[0].text[0] == n and sp[0].text[1] in PLURAL_JA)) and not _is_counter(L, sp[0])):
                    sp = None                                     # a one-character name only when it is the whole word (人 · 人々) — the 車 in '駐車' and the 人 in '何人/10人' are not the target
                if sp is not None and sum(len(t.text) for t in sp) <= len(n) + 2 and any(t.pos_ in ("NOUN", "PROPN", "PRON") for t in sp) and (len(n) > 1 or len(sp) == 1 and len(sp[0].text) <= 2):
                    toks = list(sp)
                    if not any(set(toks) & set(o) for o in out):
                        out.append(toks)
                p = low.find(n, p + 1)
        return out
    toks = [t for t in doc if t.pos_ != "PUNCT" or t.text == "-"]
    for n in sorted((x for x in names if x), key=lambda x: -len(x.split())):
        ws = n.replace("-", " ").split()
        if not ws:
            continue
        for i in range(len(toks) - len(ws) + 1):
            seg = toks[i:i + len(ws)]
            if all(_word_match(L, seg[j], ws[j]) for j in range(len(ws))) and seg[-1].pos_ in ("NOUN", "PROPN", "ADJ", "PRON", "X", "VERB") and not any(set(seg) & set(o) for o in out):
                if len(ws) == 1 and (seg[0].pos_ not in ("NOUN", "PROPN") and seg[0].text.lower() not in INDEF.get(L, ()) or (_d(seg[0]) == "compound" and seg[0].head.pos_ in ("NOUN", "PROPN") and not _word_match(L, seg[0].head, ws[0]))):
                    continue
                out.append(seg)
    return out


def _resolve(L, t, cand):
    """A name like 'count of N' · 'number of N' · 'text of N' resolves to the N inside it; a name modifying another name resolves to its head"""
    for _ in range(3):
        if L == "ja" and t.text in ("さん", "様", "たち", "達", "君", "ちゃん", "氏", "ら", "方", "くん"):       # 店員さん · 選手たち — the name is the preceding word
            inner = [k for k in t.children if _d(k) == "compound" and k.pos_ in ("NOUN", "PROPN")]
            return inner[-1] if inner else None
        if _in(L, t, COUNT_NOUN) or _in(L, t, TEXT_NOUN) or _is_counter(L, t) or (L == "ja" and t.pos_ in ("NOUN", "PROPN") and _in(L, t, ASK)):
            inner = [k for k in t.children if k.pos_ in ("NOUN", "PROPN") and k in cand] + [g for k in t.children if _d(k) == "prep" for g in k.children if g.pos_ in ("NOUN", "PROPN") and g in cand]
            if not inner:
                return None
            t = inner[-1] if L == "ja" and _is_counter(L, t) else inner[0]   # '帽子の人何人' — the noun right before the counter is what is counted
            continue
        if _d(t) in ("nmod:assmod", "amod", "compound", "compound:nn") and t.head in cand and t.head != t and not _in(L, t.head, COUNT_NOUN) and not _is_counter(L, t.head):
            t = t.head
            continue
        break
    return t


def _asked(L, t):
    """Is it a name that 'how many/how much' applies to — attached directly to the name (how many cars · сколько машин · 几辆车), or with a counter under the same predicate (車は何台 · 车有几辆)"""
    if L == "ja" and _ja_count_q(t):
        return True                                               # '何人が帽子を…' · '人何人座ってる' — a counting question sits in the target position
    near = list(t.children) + [c for c in t.head.children if c != t] + ([t.head] if t.head != t else [])
    for c in near:
        if L == "ja" and _ja_degree_q(c):
            return True                                           # '車はどれくらい止まって…' · 'どれだけの人が…'
        if c.text.lower() in HOWMANY[L] or (L == "ja" and COUNTER_RE_JA.match(c.text) and c.text[0] in "何な幾い") or any(k.text.lower() in HOWMANY[L] for k in c.children if c in t.children or _is_counter(L, c) or c.pos_ == "NUM"):
            return True
    return False


def targets(L, doc, text, names, single_target=True):
    """The target's word groups → ([token lists…], how they were found). Found by name; if not found (the interpretation model wrote other words), picked from the question's skeleton only when there is a single target."""
    spans = _name_spans(L, doc, text, names)
    if spans:
        return spans, "name"
    if not single_target:
        return [], "none"
    for sent in reversed(list(doc.sents)):                       # pick from the asking sentence, not from an earlier sentence giving background
        cand = [t for t in sent if (t.pos_ in ("NOUN", "PROPN") or t.text.lower() in INDEF.get(L, ())) and not _is_medium(L, t) and not _in(L, t, WHAT) and not _in(L, t, POLITE)]
        real = [t for t in cand if not _in(L, t, COUNT_NOUN) and not _is_counter(L, t) and not _in(L, t, TEXT_NOUN) and not _in(L, t, QUANT) and not _in(L, t, FORMAL) and not (L == "ja" and _in(L, t, ASK))]   # '人の検出' · '〜か確認' — a request phrased as a noun is not the target
        if L == "ja":                                            # '何人が帽子をかぶって…' · '店から何人出てきた' — the counting question is in the target position (there is no separate name)
            q = next((t for t in sent if _ja_count_q(t) and not any(k.pos_ in ("NOUN", "PROPN") and _d(k) in ("nmod", "compound") and k in real for k in t.children)
                      and (_d(t) == "nsubj" or (_d(t) in ("obl", "advmod") and t.head.pos_ in ("VERB", "ADJ") and not any(k in real and _d(k) == "obj" and k.i < t.i for k in t.head.children)))
                      and not any(k in real and k.i < t.i and (_d(k) in ("nsubj", "dislocated") or (_d(k) == "obl" and not any(g.text in ("に", "で", "から", "へ", "まで", "より") for g in k.children if _d(g) == "case")))
                                  for k in t.head.children)), None)                # if there is a separate topic in front ('犬は何匹が…' · '車って何台くらい…'), that is the target
            if q is not None and not (_d(q) != "nsubj" and (_in(L, q.head, EXIST) or _in(L, q.head, ASK)) and _lem(q.head) not in MOTION_JA):
                return [[q]], "frame"
        if not real:
            continue
        pick, best = None, 0
        if L == "ru":                                            # the parser often errs on short imperatives — look at case: 'сколько … <genitive>' · '<find> … <accusative>'
            how_i = next((t.i for t in sent if t.text.lower() in HOWMANY["ru"]), None)

            def case(t):
                return (t.morph.get("Case") or [""])[0]
            pool = [t for t in real if t.pos_ == "NOUN" and not any(_d(a) in ("acl", "acl:relcl", "advcl") for a in t.ancestors) and not any(_d(k) == "case" for k in t.children)]
            if how_i is not None:
                pick = next((t for t in pool if t.i > how_i and case(t) in ("Gen", "Nom", "Acc")), None)
            elif any(_in(L, t, ASK) for t in sent if t.i <= sent.start + 2 or t.dep_ == "ROOT"):
                pick = next((t for t in pool if case(t) == "Acc"), None) or next((t for t in pool if case(t) in ("Gen", "Nom") and t.dep_ != "ROOT"), None)
            if pick is not None:
                return [[pick]], "frame"
        CORE = {"dobj": 3, "obj": 3, "nsubj": 3, "nsubjpass": 3, "nsubj:pass": 3, "attr": 3, "obl": 2, "dep": 2, "npadvmod": 2, "ccomp": 2, "conj": 2, "ROOT": 2, "nmod": 1, "compound": 1, "compound:nn": 1, "pobj": 1}
        for t in cand:
            dep = "ROOT" if t.dep_ == "ROOT" else _d(t)
            if dep not in CORE:
                continue                                         # names inside a background clause (advcl) · a modifying clause are not the target
            h = t.head
            if CORE[dep] == 1 and not (_is_counter(L, h) or _in(L, h, COUNT_NOUN) or (dep == "pobj" and h.head != h and (_in(L, h.head, COUNT_NOUN) or h.head.text.lower() in PARTITIVE.get(L, ())
                                                                                                                      or (h.text.lower() in ("for", "at") and _in(L, h.head, ASK))))):
                continue                                         # a name hanging off another name only when that head is a counter · 'number of ~'
            if any(_d(a) in ("acl", "relcl", "acl:relcl") or (_d(a) == "advcl" and not (_in(L, a, EXIST) or _in(L, a, ASK) or (L == "ja" and any(k.text == "か" and _d(k) == "mark" for k in a.children)))) for a in t.ancestors if a != h or not (_is_counter(L, h) or _in(L, h, COUNT_NOUN))):
                continue                                         # inside a modifying clause · background clause (the 白衣 in '白衣を着た医師' · the 雨 in '雨が降っていたので'). '〜があるか' · '〜が映ったら' are part of the question
            r = _resolve(L, t, cand)
            if r is None or (r not in real and not (L == "ja" and r.pos_ in ("NOUN", "PROPN") and r != t)):
                continue
            rival = L == "ja" and dep == "obj" and any(k in real and _d(k) == "nsubj" for k in h.children)   # '人は何人マスクをして…' — what is counted is the subject
            sc = CORE[dep] * 10 + (20 if _asked(L, t) and dep != "obl" and not rival or _is_counter(L, h) else 0) + (5 if h.dep_ == "ROOT" or h == t else 0) + (3 if _in(L, h, ASK) or _in(L, h, EXIST) else 0) \
                + (15 if L == "zh" and t.i > sent.start and doc[t.i - 1].text == "的" else 0) + (20 if dep == "pobj" and h.text.lower() in ("for", "at") else 0) \
                + (50 if (L == "ja" and h.text in ("うち", "中", "内", "なか") and dep == "nmod") or (L == "en" and dep == "pobj" and h.text.lower() == "of" and h.head.text.lower() in PARTITIVE["en"]) else 0)
            if sc > best or (sc == best and L in ("ja", "zh")):   # on a tie, the later one (head-final languages)
                pick, best = r, sc
        if pick is None:                                         # '…着てるやつ' · 'the ones wearing helmets' — the modifier is attached to a word that refers back to the target
            pick = next((t for t in sent if t.text.lower() in PRON_HEAD[L] and t.pos_ in ("NOUN", "PRON") and (t.dep_ == "ROOT" or _d(t) in ("dobj", "obj", "nsubj", "attr"))
                         and any(_d(c) in ("acl", "relcl", "acl:relcl", "amod") for c in t.children)), None)
        if pick is not None:
            return [[pick]], "frame"
    return [], "none"


def _grow(L, toks):
    """Adds to the target what is attached to the name as one unit (the front part of a compound noun · suffixes like さん/たち)"""
    tg = set(toks)
    for _ in range(3):
        add = set()
        for t in tg:
            if _d(t) in ("compound", "compound:nn", "flat", "flat:name") and t.head not in tg and t.head.pos_ in ("NOUN", "PROPN") and (len(t.head.text) <= 2 or _is_counter(L, t.head)) and L in ("ja", "zh"):
                add.add(t.head)                                   # 店員さん · 人何人
            for c in t.children:
                if c not in tg and _d(c) in ("compound", "compound:nn", "flat", "flat:name") and L in ("zh", "ja") and c.pos_ in ("NOUN", "PROPN"):
                    add.add(c)
        if not add:
            break
        tg |= add
    return tg


def _phrase(L, doc, text, toks, tg):
    toks = sorted((t for t in toks if t not in tg and t.pos_ != "PUNCT"), key=lambda t: t.i)
    if not toks:
        return ""
    lo, hi = toks[0].i, toks[-1].i
    inside = [t for t in tg if lo < t.i < hi]
    if inside:                                                   # the target is stuck in the middle (the parse is wrong) — only the longer of the parts before or after the target
        cut = min(t.i for t in inside)
        a, b = [t for t in toks if t.i < cut], [t for t in toks if t.i > max(x.i for x in inside)]
        toks = a if len(a) >= len(b) else b
    indef = lambda t: L == "ja" and t.i + 1 < len(doc) and doc[t.i + 1].text in ("か", "も", "でも") and t.pos_ == "PRON"  # noqa: E731 — '何か持っている' · '誰もいない'
    edge = lambda t: not indef(t) and (t.pos_ == "PUNCT" or t.text.lower() in HOWMANY[L] or _in(L, t, WHAT) and L != "en" or t.text.lower() in HERE[L] or t.text in ("的", "の", "は", "が", "を", "って", "も", "，", "、")  # noqa: E731
                      or (L == "zh" and t.pos_ == "VERB" and t.text in ("有", "没有", "有没有", "有无", "找", "找找", "看", "看看", "数", "数一下", "帮", "请") and len(toks) > 1) or (L == "en" and t.text.lower() in ("that", "who", "which", "whom", "and", ",")) or _is_counter(L, t) and L == "zh")
    lead_zh = lambda t: L == "zh" and (t.pos_ == "DET" or _d(t) == "mark:clf" or _is_medium(L, t) or t.text in ("里", "中", "上", "里面", "内", "当中", "之中") or (t.pos_ == "NUM" and len(toks) > 1))  # noqa: E731
    while toks and (edge(toks[0]) or (len(toks) > 1 and lead_zh(toks[0]))):   # '这张图里停着' → '停着' — a leading part pointing at the photo is not a modifier
        toks = toks[1:]
    while toks and edge(toks[-1]):
        toks = toks[:-1]
    if not toks:
        return ""
    lo, hi = toks[0], toks[-1]
    return text[lo.idx:hi.idx + len(hi.text)].strip(" ,，、。.?？!！:：;；—-")


def _under(p, pred):
    """Positions (.i) of the words lying under words below p that match pred (excluding p) — a single pass.
    Walking up the ancestors for every word becomes cubically slow on deep chains (the analyzer hangs hundreds of emoji in one line) (3 minutes for 2,000 characters)"""
    out, stack = set(), [(c, False) for c in p.children]
    while stack:
        k, under = stack.pop()
        if under:
            out.add(k.i)
        nxt = under or pred(k)
        stack.extend((c, nxt) for c in k.children)
    return out


def _empty(L, c, tg):
    """Does that branch fail to narrow the target — it is only 'in/visible in the photo' · 'other/all' · counters · question words"""
    med = [v for v in c.subtree if v.pos_ in ("VERB", "AUX", "ADJ") and any(_d(k) in ("nsubj", "nsubjpass", "nsubj:pass") and _is_medium(L, k) for k in v.children)]
    content = [k for k in c.subtree if k not in tg and k.pos_ in ("NOUN", "PROPN", "VERB", "ADJ", "ADV", "NUM", "PRON", "X") and not any(k == v or v.is_ancestor(k) for v in med) and not _in(L, k, FORMAL)]
    mh = set()
    if L == "ja":
        sub = list(c.subtree)
        inside = set(sub)
        mh = {k for k in sub if k not in tg and k.pos_ in ("NOUN", "PROPN") and (_ja_mediumish(k) or _ja_deictic_medium(k))}
        part = {x for m in mh for x in m.subtree if x != m and x in inside}       # 'ドローンの映像' · '昨日撮った写真' · '防犯カメラ映像' — words modifying the medium are part of the medium
        content = [k for k in content if k not in part and any(ch.isalnum() for ch in k.text)]   # emoji · symbols are not content
        head = c if hasattr(c, "pos_") else None
        if head is not None and head.pos_ == "VERB" and _lem(head) in SHOOT_JA and not any(_d(k) == "obj" and k not in tg for k in head.children):
            if _ja_passive(head) or not _ja_progressive(head):
                return True                                       # '公園で撮影した犬' · '夜に撮られた車' — where, when and with what it was shot does not narrow the target
            return False                                          # '撮影している人' — the target is the one shooting
        for v in content:
            if v.pos_ != "VERB":
                continue
            if _in(L, v, EXIST) and not _ja_passive(v) and any(_d(k) == "obj" and k not in tg and not _ja_interrog(k) for k in v.children):
                return False                                      # 'カメラを見ている人' · '写真を撮っている人' — the target is the one doing it (the medium is the object)
            if _lem(v) in MOTION_JA and _d(v) != "fixed" and not mh and not any(_d(k) == "obl" and _in(L, k, FORMAL) for x in sub if x.pos_ == "VERB" for k in x.children):
                return False                                      # '入ってくる人' · '出てきた車' — without a medium ('画面に' · '動画に') it is motion
    if not content:
        return True
    if any(k.text.lower() in NEG or _d(k) == "neg" for k in c.subtree) and not all(_in(L, k, EXIST) or _is_medium(L, k) for k in content if k.pos_ in ("NOUN", "VERB", "ADJ")):
        return False
    if L == "ja" and any(k.text in NEG for k in c.subtree) and any(_d(k) == "nsubj" and k not in tg and k not in mh and (k.pos_ != "PRON" or (k.i + 1 < len(k.doc) and k.doc[k.i + 1].text == "も")) for k in c.subtree):
        return False                                              # '誰もいない部屋' · '何もない棚' — what is absent is not the target but something else inside it
    for k in content:
        if k in mh:
            continue
        if _is_medium(L, k) or _in(L, k, QUANT) or _in(L, k, EXIST) or _is_counter(L, k) or k.text.lower() in HERE[L] or k.text.lower() in HOWMANY[L] or (_in(L, k, ASK) and k.pos_ == "VERB" and k != c):
            continue
        if k.pos_ in ("PRON", "NUM") or (k.pos_ == "ADV" and L != "ru"):
            continue
        return False
    return True


def modifiers(L, doc, text, names, single_target=True, extra_words=0, detail=False):
    names = names or ()
    groups, how = targets(L, doc, text, names, single_target)
    if L == "ja" and how == "frame" and groups:                    # the name was not found and it was picked from the skeleton: if the same word appears again, that is the target too ('映っている人のうち、立っている人は')
        first = groups[0][0]
        groups = list(groups) + [[t] for t in doc if t != first and t.text == first.text and t.pos_ in ("NOUN", "PROPN") and not _is_counter(L, t)]
        stack, conj = [first], []                                  # we do not know which of the side-by-side names is the target — look at all of them ('白い犬と黒い猫')
        while stack:
            x = stack.pop()
            for k in x.children:
                if _d(k) == "nmod" and k.i < x.i and k.pos_ in ("NOUN", "PROPN") and not _ja_adnominal(k) and k not in conj:
                    conj.append(k)
                    stack.append(k)
        groups += [[k] for k in conj]
    if len(groups) > MAX_GROUPS:
        groups = list(groups[:MAX_GROUPS // 2]) + list(groups[-(MAX_GROUPS // 2):])
    out, seen_t = [], []
    tgall = {t for g in groups for t in g}
    asks_what = any(not (L == "ja" and (_is_counter(L, t.head) or _d(t).startswith("nummod") or (t.i + 1 < len(doc) and doc[t.i + 1].text in COUNTER_JA)
                                        or (t.pos_ == "NUM" and t.text in ("何", "なん")) or (_ja_degree_q(t) and (t.head.pos_ in ("VERB", "ADJ", "AUX") or t.head in tgall)))) and not (L == "zh" and _d(t) in ("det", "nummod"))
                    and _d(t) not in ("relcl", "acl:relcl") and not any(_d(a) in ("relcl", "acl:relcl") for a in t.ancestors) and not (L == "ru" and t.pos_ == "SCONJ")
                    for t in doc if _in(L, t, WHAT))               # same condition — check the word first (do not scan the upper branches of every word)

    def add(s):
        if s and s not in out and not any(s in o for o in out):
            out[:] = [o for o in out if o not in s] + [s]

    if groups:
        groups = list(groups) + [[t] for t in doc if t.text.lower() in PRON_HEAD[L] and t.pos_ in ("NOUN", "PRON") and not any(t in g for g in groups) and _d(t) not in ("advcl", "acl", "obl", "nmod")
                                 and any(_d(c) in ("acl", "relcl", "acl:relcl", "amod") for c in t.children)]
    for toks in groups:
        tg = _grow(L, toks)
        seen_t += [t.text for t in sorted(tg, key=lambda t: t.i)]
        heads = [t for t in tg if t.head not in tg or t.head == t]
        absorb = extra_words if how != "name" else 0              # the name was not found in the request: as many words as the concept name's extra words count as part of the name ('police car' ↔ 'полицейскую машину')
        kids = sorted((c for t in tg for c in t.children if c not in tg), key=lambda c: -c.i if c.i < min(x.i for x in tg) else c.i)
        for c in kids:
            dep = _d(c)
            before = c.i < min(x.i for x in tg)
            sub = [k for k in c.subtree]
            has_de = L == "zh" and (any(k.text == "的" for k in c.children) or (sub[-1].i + 1 < len(doc) and doc[sub[-1].i + 1].text == "的") or sub[-1].text == "的")
            attributive = dep in MOD_DEPS[L] or (L == "zh" and dep in ("dep", "nmod:assmod", "nmod", "conj", "nsubj", "advmod", "compound:nn") and has_de and c.pos_ in ("VERB", "ADJ", "NOUN", "ADV")) \
                or (L == "ja" and dep == "nmod" and before and _ja_adnominal(c)) or (L == "zh" and dep == "amod")
            prepositional = (dep in ("prep", "nmod", "nmod:prep") and not before and L in ("en", "ru")) or (L == "en" and dep in ("appos",) and False)
            if not (attributive or prepositional):
                continue
            if c.pos_ in ("DET", "NUM") or (c.pos_ == "PRON" and dep not in ("relcl", "acl", "acl:relcl")):
                continue
            if _empty(L, c, tg):
                continue
            headn = next((k for k in c.children if _d(k) == "pobj"), c) if dep == "prep" else c
            if L == "ja" and any(_ja_interrog(k) for k in sub):
                continue                                            # 'どんな服を着た人がいますか' — a question about the target
            if L == "ja" and dep == "acl" and before:
                nx = doc[max(k.i for k in sub) + 1] if max(k.i for k in sub) + 1 < len(doc) else None
                if nx is not None and nx.pos_ == "SCONJ" and nx.text != "の":
                    continue                                        # '〜を確認したところ人は…' — when a connective (ところ · ので) follows, it is not a clause modifying the target (the parse is wrong)
            bound = _in(L, headn, QUANT) or _in(L, headn, FORMAL)
            if L == "ja" and dep == "nmod" and bound and any(((_d(k) in ("compound", "nmod") and k.pos_ in ("NOUN", "PROPN")) or (_d(k) in ("acl", "amod") and k.pos_ == "ADJ")) and not (_ja_mediumish(k) or _in(L, k, QUANT) or _is_counter(L, k) or k.pos_ == "NUM")
                                                          for k in headn.children):
                bound = False                                       # '駐車中の車' · 'エリア内の人' · '入口あたりの人' · '奥の方の車' · '赤い方の車' — a position word · formal noun with content attached is a modifier
            if (prepositional or (L == "ja" and dep == "nmod")) and headn.pos_ in ("NOUN", "PROPN") and (_is_medium(L, headn) or bound or _is_counter(L, headn) or (L == "ja" and _ja_amount(headn))
                                                                                                      or (L == "ja" and any(_is_medium(L, k) for k in sub if k.pos_ in ("NOUN", "PROPN")))):
                continue
            if asks_what and dep in ("acl",) and L == "en" and not before:
                continue                                            # 'What are the children doing?'
            if prepositional and L in NOT_MOD_PREP:
                p = c if dep == "prep" else next((k for k in c.children if _d(k) == "case"), None)
                if p is not None and p.text.lower() in NOT_MOD_PREP[L]:
                    continue
            if absorb > 0 and before and dep in ("amod", "compound") and len(sub) == 1 and L in ("en", "ru"):
                absorb -= 1
                continue
            add(_phrase(L, doc, text, sub, tg))
        lo_i, hi_i = min(x.i for x in tg), max(x.i for x in tg)
        if L in ("en", "ru") and not asks_what:                    # prepositional phrases · relative clauses right after the target: 'a tall man [in a dark suit] [who is carrying a briefcase]' · 'мужчину [в чёрном пальто] [и с рюкзаком]'
            i, n = hi_i + 1, len(doc)
            while i < n:
                t = doc[i]
                if t.text in (",", "and", "и", "а", "но", "or", "или") and i + 1 < n:
                    i += 1
                    continue
                if t.pos_ == "ADP" and t.text.lower() not in NOT_MOD_PREP[L]:
                    hn = next((k for k in t.children if _d(k) == "pobj"), None) if L == "en" else (t.head if _d(t) == "case" else None)
                    if hn is None or hn.i < t.i or hn in tg:
                        break
                    span = [k for k in hn.subtree if k.i >= t.i and not (_d(k) in ("relcl", "acl:relcl") or any(_d(a) in ("relcl", "acl:relcl") and a.i > hn.i for a in k.ancestors if hn.is_ancestor(a) or a == hn))]
                    if hn.pos_ == "PRON" or not span:
                        break
                    end = max(k.i for k in span)
                    fake = type("X", (), {"subtree": span, "children": []})()
                    if not (_is_medium(L, hn) or _in(L, hn, QUANT) or _in(L, hn, FORMAL) or _empty(L, fake, tg)):
                        add(_phrase(L, doc, text, span, tg))
                    i = end + 1
                    continue
                if (L == "en" and t.text.lower() in ("who", "that", "which", "whose") or L == "ru" and t.pos_ in ("PRON", "DET", "SCONJ", "ADV") and re.match(r"^(котор|что$|кто$|чей|чья|чьё|чьи|где$)", t.text.lower())) \
                        and t.head.pos_ in ("VERB", "AUX", "ADJ") and t.head.i > t.i:
                    v = t.head
                    span = [k for k in v.subtree if k.i >= t.i]
                    fake = type("X", (), {"subtree": span, "children": []})()
                    if span and not _empty(L, fake, tg):
                        add(_phrase(L, doc, text, span, tg))
                    i = max(k.i for k in span) + 1 if span else n
                    continue
                break
        if L == "zh":                                              # 'X 的 <target>' · '<target>，X 的，…' — modifiers joined with 的 are checked by word order (the parse is often wrong)
            stop = lambda t: t.pos_ == "PUNCT" or t.text in ("请", "帮", "帮我", "麻烦", "帮忙", "给我", "把", "将") or (t.pos_ == "VERB" and t.text in ("找", "找出", "找找", "数", "数数", "看看", "看", "查", "找到", "统计", "列出", "标出", "圈出", "有没有", "有无", "看下", "数一下", "找一下", "看一下"))  # noqa: E731
            if lo_i >= 2 and doc[lo_i - 1].text == "的":
                j = lo_i - 2
                while j >= 0 and not stop(doc[j]) and not (doc[j].text == "的" and False):
                    j -= 1
                span = [doc[k] for k in range(j + 1, lo_i - 1)]
                while span and (_in(L, span[0], QUANT) and span[0].pos_ in ("DET", "NUM", "PRON") or _is_counter(L, span[0]) or span[0].text in ("有", "没有") and len(span) > 1 and span[1].text not in ("人",) and False):
                    span = span[1:]
                fake = type("X", (), {"subtree": span, "children": []})()
                if span and not _empty(L, fake, tg) and not (len(span) <= 2 and all(_is_medium(L, k) or k.text in ("里", "中", "上", "里面", "内") for k in span)):
                    add(_phrase(L, doc, text, span, tg))
            if hi_i + 2 < len(doc) and doc[hi_i + 1].text in ("，", ",", "、"):
                j = hi_i + 2
                while j < len(doc) and doc[j].pos_ != "PUNCT":
                    j += 1
                if j - 1 > hi_i + 1 and doc[j - 1].text == "的":
                    span = [doc[k] for k in range(hi_i + 2, j - 1)]
                    fake = type("X", (), {"subtree": span, "children": []})()
                    if span and not _empty(L, fake, tg):
                        add(_phrase(L, doc, text, span, tg))
        for h in heads:
            v = h.head
            if L == "ja" and _d(h) == "nmod" and _in(L, v, COUNT_NOUN) and v.i > h.i:      # '並んでいる客の人数' — the modifier is attached to '人数'
                for c in v.children:
                    if c not in tg and c.i < lo_i and _d(c) in ("acl", "amod") and not _empty(L, c, tg):
                        add(_phrase(L, doc, text, list(c.subtree), tg))
            if L == "en" and _d(h) == "nsubj" and _d(v) in ("ccomp", "xcomp") and v.pos_ == "VERB" and _in(L, v.head, ASK) and not _in(L, v, ASK) and not _in(L, v, EXIST) and not asks_what:
                body = [k for k in v.subtree if k not in tg and not any(a in tg for a in k.ancestors)]    # 'show me people wearing hats' — the parser read it as a clause
                fake = type("X", (), {"subtree": body, "children": []})()
                if body and not _empty(L, fake, tg):
                    add(_phrase(L, doc, text, body, tg))
            # prepositional phrase hanging off the predicate: 'Find the child in the striped shirt' · 'Посчитай рабочих без касок' — the parser attached it to the predicate
            if L in ("en", "ru") and v != h and _d(h) in ("dobj", "obj", "nsubj", "attr", "conj", "obl", "nsubjpass", "nsubj:pass") and (_in(L, v, ASK) or v.dep_ == "ROOT"):
                for c in v.children:
                    if c in tg or c.i < max(x.i for x in tg) or _d(c) not in ("prep", "obl", "nmod"):
                        continue
                    p = c if _d(c) == "prep" else next((k for k in c.children if _d(k) == "case"), None)
                    if p is None or p.text.lower() in NOT_MOD_PREP[L] or _empty(L, c, tg):
                        continue
                    headn = next((k for k in c.children if _d(k) == "pobj"), c) if _d(c) == "prep" else c
                    if headn.pos_ in ("NOUN", "PROPN") and (_is_medium(L, headn) or _in(L, headn, QUANT)):
                        continue
                    if any(k.pos_ == "PRON" and k.text.lower() in ("me", "us", "мне", "нам", "меня") for k in c.subtree) or asks_what:
                        continue
                    add(_phrase(L, doc, text, list(c.subtree), tg))
            # predicative form: the target that 'how many' applies to is the subject and the predicate is not of the 'be/find' kind — 'How many cars are parked?' · 'Сколько столиков свободно?' · '有几辆车停着?' · '車は何台止まっていますか'
            part = None
            if L == "en" and _d(h) == "pobj" and h.head.text.lower() == "of" and h.head.head.text.lower() in PARTITIVE["en"]:
                part = h.head.head                                  # 'how many of the chairs are empty' — what sits in the subject position is many
            subj = part or h
            pred = subj.head
            if L == "ja" and _d(h) == "nmod" and h.head.text in ("うち", "中", "内", "なか"):
                subj, pred = h.head, h.head.head                    # '車のうち、ライトがついているのは何台'
            elif L == "ja" and _d(h) == "compound" and _ja_count_q(h.head) and h.head.head != h.head:
                subj, pred = h.head, h.head.head                    # '人何人座ってる？' — attached to the counter without a particle
            quantified = part is not None or _asked(L, h) or (L == "ja" and subj != h) or (L == "en" and any(c.text.lower() in ("which", "any") for c in subj.children) or subj.text.lower() in ("which", "any"))
            if pred == subj or not quantified or asks_what:
                continue
            if _d(subj) not in ("nsubj", "nsubjpass", "nsubj:pass", "obl", "dep", "csubj") and not (L == "ja" and (subj != h or (_d(subj) == "advmod" and _ja_count_q(subj)))):
                continue
            comp = [pred]
            if L == "en" and _lem(pred) == "be":                    # 'are empty' · 'are on the shelf'
                comp = [k for k in pred.children if _d(k) in ("acomp", "attr", "prep", "advmod") and k != subj and k.pos_ in ("ADJ", "VERB", "ADP", "NOUN")]
            for p in comp:
                if p.pos_ not in ("VERB", "ADJ", "ADV", "ADP", "NOUN") or (p.pos_ == "NOUN" and L != "ja"):
                    continue
                if p == pred and (_in(L, p, ASK) or _in(L, p, EXIST) or _in(L, p, QUANT) or _is_counter(L, p)):
                    acts = L == "ja" and p.pos_ == "VERB" and not _is_counter(L, p) and not _ja_passive(p) and (
                        any(_d(k) == "obj" and k not in tg and k.pos_ in ("NOUN", "PROPN") and not _is_counter(L, k) for k in p.children)             # '人は何人マスクをしていますか' · '何人がカメラを見ていますか'
                        or (_lem(p) in MOTION_JA and any(_d(k) == "obl" and k not in tg and k.pos_ in ("NOUN", "PROPN") and not _is_counter(L, k) and not _ja_mediumish(k) and not _ja_deictic_medium(k)
                                                         and not _in(L, k, QUANT) and any(g.text in ("から", "に", "へ", "を") for g in k.children) for k in p.children)))   # '店から何人出てきましたか'
                    if not acts:
                        continue
                if sum(1 for _ in p.subtree) > MAX_PRED:
                    continue                                        # hundreds of words under one predicate — not a request a person wrote (repetitive text slows down quadratically)
                inner, under_cnt = _under(p, lambda a: a in tg), _under(p, lambda a: _is_counter(L, a))
                body = [k for k in p.subtree if k != subj and not subj.is_ancestor(k) and k not in tg and k.i not in inner
                        and _d(k) not in ("aux", "auxpass", "aux:pass", "cop", "expl", "mark", "discourse", "intj", "punct") and not _d(k).startswith("nummod") and k.pos_ not in ("AUX", "PUNCT", "PART") or k == p]
                body = [k for k in body if not (_is_counter(L, k) or k.text.lower() in HOWMANY[L] or k.i in under_cnt)]
                if p == pred:
                    body = [k for k in body if k == p or not (k.i < subj.i and L in ("en", "ru"))]
                fake = type("X", (), {"subtree": body})()
                if not body or _empty(L, fake, tg):
                    continue
                cut = [t.i for t in tg if min(k.i for k in body) < t.i < max(k.i for k in body)] if L == "ja" else []
                if cut:                                             # 'ベンチに 何人 座っていますか' — the counter is in the middle: emit the parts before and after separately
                    for side in ([k for k in body if k.i < min(cut)], [k for k in body if k.i > max(cut)]):
                        if side and not _empty(L, type("X", (), {"subtree": side})(), tg):
                            add(_phrase(L, doc, text, side, tg))
                    continue
                add(_phrase(L, doc, text, body, tg))
    if L == "ja" and not asks_what:                                # '〜のは何人/何台' — the predicate is nominalized with 'の' and made the subject of the counting question ('車のうち駐車しているのは何台' · '傘をさしているのは何人')
        for q in doc:
            if not _ja_count_q(q) or not (single_target or any(t in tgall for t in q.subtree)):
                continue
            for c in q.children:
                if c.i < q.i and _d(c) in ("csubj", "nsubj", "dislocated", "advcl") and c.pos_ in ("VERB", "ADJ") and any(k.text == "の" and k.i > c.i and _d(k) in ("mark", "case") for k in c.children):
                    grown = set().union(*[_grow(L, g) for g in groups]) if groups else set()
                    if not _empty(L, c, grown):
                        add(_phrase(L, doc, text, [k for k in c.subtree if not (_d(k) == "case" and k.head in grown)], grown))
    if detail:
        return out, {"targets": seen_t, "how": how, "parse": " ".join(f"{t.text}/{t.pos_}/{t.dep_}>{t.head.text}" for t in doc)}
    return out
