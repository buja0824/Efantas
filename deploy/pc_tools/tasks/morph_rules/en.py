#!/usr/bin/env python3
"""Rules for finding a target's modifiers by dependency parsing — English.

Called from tasks/morph_ud.py (loading the analyzer · detecting the language · tidying phrases happen there). This file holds only the rules: modifiers(L, doc, text, names, single_target, extra_words).

**Each language has its own file.** They started from the same skeleton (look at the branches hanging from the target), but per language the rules were fixed with sentences written to break them, and measured with sentences written blind.
Those "rules exactly as measured" are kept per language — merging them into one file would let a fix for one language change another language's results, and re-measuring that needs a separate sentence set per language.
There is a lot of overlap (lists · helpers). Merging comes after tests pin the behavior.
"""
from __future__ import annotations

import re


def load(lang):
    """morph_ud loads the analyzer — used only when a rule must re-analyze the text (all-caps English · 著 in Traditional Chinese)"""
    from .. import morph_ud
    return morph_ud.load(lang)


class _Run:
    def __getitem__(self, lang):
        from .. import morph_ud
        return morph_ud._RUN[lang]


_RUN = _Run()

MODELS = {"en": "en_core_web_sm", "zh": "zh_core_web_sm", "ru": "ru_core_news_sm", "ja": "ja_ginza"}

# names pointing to the photo · video · screen — saying something is 'in' them does not narrow the target (Russian is matched by the word's beginning)
MEDIUM = {
    "en": {"photo", "picture", "image", "video", "clip", "footage", "frame", "screen", "scene", "shot", "camera", "feed", "recording", "pic", "snapshot", "screenshot", "view", "stream",
           "photograph", "cam", "cctv", "film", "movie", "display", "monitor feed", "livestream", "img", "vid",
           # the same class, words the list did not have — containers ("the attached file"), formats, kinds of photo, kinds of camera
           "file", "attachment", "upload", "gif", "jpg", "jpeg", "png", "selfie", "timelapse", "thumbnail", "dashcam", "webcam"},
    "zh": {"照片", "图片", "图", "图像", "视频", "画面", "屏幕", "镜头", "录像", "影片", "截图", "监控", "摄像头", "相片", "影像", "片子", "画", "图里", "图中", "直播", "相机", "萤幕", "画面上", "图上", "片", "录影", "短片", "截屏", "视讯"},
    "ru": {"фото", "фотограф", "снимк", "снимок", "снимке", "картинк", "изображени", "видео", "видеозапис", "запис", "кадр", "экран", "камер", "ролик", "сцен", "трансляци", "скриншот", "наблюдени", "съёмк", "съемк", "видеоряд", "стоп-кадр"},
    "ja": {"写真", "画像", "動画", "映像", "ビデオ", "画面", "カメラ", "録画", "フレーム", "シーン", "スクリーン", "スクショ", "スクリーンショット", "ライブ", "絵", "図", "写メ", "ムービー", "モニター", "防犯カメラ", "監視カメラ", "中継", "配信"},
}
# predicates meaning 'there is · is seen · was filmed' — a modifier made of these alone does not narrow the target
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
    "ja": {"他", "全て", "すべて", "全部", "同じ", "色々", "いろいろ", "様々", "さまざま", "多く", "たくさん", "何", "どの", "どんな", "その", "この", "あの", "各", "別", "ほか", "全", "残り", "複数", "いくつか", "大勢", "全員", "これ", "それ", "あれ", "ここ", "そこ", "みんな", "皆", "合計", "全体", "一緒", "だけ", "のみ", "数", "個数", "人数", "台数", "それぞれ", "各々", "おのおの", "一つ一つ", "内", "中"},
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
# words that 'ask' about the target (what is it doing · where is it) — such a predicate does not narrow it
WHAT = {"en": {"what", "where", "why", "when", "whose", "whom"}, "zh": {"什么", "哪里", "哪儿", "谁", "怎么", "干嘛", "啥", "为什么", "怎样", "如何", "怎么样", "干什么", "做什么", "哪", "何时", "为何"},
        "ru": {"что", "где", "кто", "как", "куда", "почему", "зачем", "чем", "когда", "откуда", "чего", "кого", "чём"}, "ja": {"何", "どこ", "誰", "だれ", "どう", "なに", "なぜ", "いつ", "どれ", "どちら", "なん", "どうして", "どのよう"}}
HOWMANY = {"en": {"many", "much"}, "zh": {"几", "多少", "几个", "多少个"}, "ru": {"сколько", "скольких", "сколько-нибудь"}, "ja": {"何", "いくつ", "なん", "幾つ", "何個", "何人", "何台", "何匹", "何本", "何枚"}}
PARTITIVE = {"en": {"many", "much", "any", "some", "all", "none", "which", "each", "most", "few", "several", "one", "number", "half", "both", "either", "rest", "majority"}}
COUNT_NOUN = {"en": {"number", "amount", "count", "total", "quantity", "sum", "tally", "lot", "bunch", "couple", "group", "kind", "type", "sort", "rest", "majority", "one", "ones"},
              "zh": {"数量", "数目", "总数", "个数", "数", "人数", "总量", "数字"}, "ru": {"количеств", "числ", "сумм", "итог"}, "ja": {"数", "台数", "人数", "個数", "本数", "枚数", "件数", "合計", "総数", "頭数", "匹数", "点数", "うち", "中", "内", "なか"}}
TEXT_NOUN = {"en": {"text", "writing", "letters", "word", "words", "label", "caption", "number", "name", "title"}, "zh": {"字", "文字", "内容", "字样", "数字", "号码"}, "ru": {"текст", "надпис", "слов", "букв", "номер"}, "ja": {"文字", "字", "テキスト", "内容", "数字", "番号", "名前"}}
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
NEG = {"not", "n't", "no", "never", "не", "нет", "без", "没", "不", "未", "无", "沒", "ない", "ぬ", "ず", "ん"}
# ---- English only ----
# Of the 'is there / is shown' and 'find / count' verbs, the ones that still only say 'is there' when the target itself is the doer.
# Every other verb of those lists is a real predicate when the target does it: 'people taking photos' · 'how many kids have glasses' · 'people looking at the camera'.
EXIST_INTR = {"be", "appear", "exist", "show", "feature"}       # only when they have no object: 'show up' · 'feature in the clip'
PHOTO_VERB = {"take", "shoot", "get", "have"}          # of EXIST: verbs whose object is normally the picture ('this was taken in …'), not a thing in it
# After these a camera / screen / monitor is a thing in the scene, not the medium: 'people with cameras' · 'behind the camera'.
OBJ_PREP = {"with", "without", "behind", "near", "beside", "under", "above", "below", "against", "around"}
# 'in this gif' · 'on this street' · 'in the 2nd one' — with these a 'this/these' noun or an anaphoric 'one' points at what is being looked at as a whole.
SCENE_PREP = {"in", "on", "at", "from", "inside", "within"}
FILE_RE = re.compile(r"(?i)^[\w\-.]*\.(jpe?g|png|gif|bmp|webp|heic|tiff?|mp4|mov|avi|mkv|webm)$|^(img|dsc|dscn|pxl|vid|mvi|screenshot)[_\-]?\d+\w*$")
PERSON_INDEF = {"anyone", "anybody", "someone", "somebody", "everyone", "everybody", "nobody"}
CHAT = {"lol", "lmao", "haha", "btw", "asap", "tbh", "idk", "omg", "fyi", "pls", "plz", "thx", "ty"}     # chat fillers the tagger reads as verbs / nouns
REL_PRON = {"who", "that", "which"}
# predicates that open a request — in short imperatives the analyzer often reads them as nouns (re-read at the start of modifiers)
LEAD_VERB = {"count", "show", "find", "spot", "list", "tally", "number", "mark", "locate", "detect", "check", "report", "identify", "highlight", "track", "search", "select", "pick", "flag",
             "get", "give", "tell", "circle", "outline", "label", "tag", "note", "describe", "watch", "scan", "display", "total", "estimate", "inspect", "verify", "confirm", "monitor", "box"}
LEAD = "please "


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
    if L in ("zh", "ja"):
        return s in MEDIUM[L] or any((s.endswith(m) or s.startswith(m)) and len(s) <= len(m) + 1 for m in MEDIUM[L] if len(m) >= 2)
    return _lem(t) in MEDIUM[L] or s in MEDIUM[L] or (L == "en" and bool(FILE_RE.match(s)))


def _qv(L, k, table):
    """QUANT / FORMAL are lists of nouns and adjectives; matched by lemma they also swallowed verbs — 'pointing'(point) · 'resting'(rest) · 'typing'(type) · 'sorting'(sort).
    A verb counts as one of them only if it is also an asking verb ('count' · 'number' · 'total')."""
    return _in(L, k, table) and not (L == "en" and k.pos_ == "VERB" and not (table is QUANT and _in(L, k, ASK)))


def _hm_head(t):
    """'how many ppl' — the word that 'how many' hangs on is the thing asked about, whatever tag the tagger gave it"""
    return t.pos_ in ("ADJ", "X", "VERB", "ADV", "INTJ") and any(c.text.lower() in HOWMANY["en"] and _d(c) == "amod" and any(g.text.lower() == "how" for g in c.children) for c in t.children)


def _who_subj(t):
    """'who is wearing a hat' — 'who' as the doer of a content verb stands for the person asked about ('who is that man' does not: the head is 'be')"""
    return t.text.lower() == "who" and t.tag_ == "WP" and _d(t) in ("nsubj", "nsubjpass") and t.head.pos_ == "VERB" and _d(t.head) not in ("relcl", "acl", "advcl")


def _doer(k, doers):
    """is this verb something the target itself does (active)? Then it narrows the target even if its lemma is in EXIST / ASK.
    Not when it is passive ('people shown'), has another doer ('cars you see' · 'people the camera caught'), is an infinitive ('cars to count') or only says 'is there'."""
    if k.pos_ != "VERB" or _d(k) == "prep":
        return False
    kids = list(k.children)
    deps = [_d(c) for c in kids]
    obj = next((c for c in kids if _d(c) == "dobj"), None)
    if _lem(k) in EXIST_INTR and obj is None:
        return False                                               # 'show up' · 'appear' · 'feature in' — with an object it is a real predicate ('signs showing a speed limit')
    if _lem(k) in PHOTO_VERB and "agent" not in deps and (any(_d(c) == "nsubjpass" and c in doers for c in kids) or (k.tag_ == "VBN" and _d(k) == "acl" and k.head in doers)):
        return True                                                # 'seats (that are) taken' — what is taken is the target, not the picture
    if "nsubjpass" in deps or "auxpass" in deps:
        return False
    if obj is not None and _is_medium("en", obj) and any(_d(c) == "det" and c.text.lower() in ("this", "these", "the", "that") for c in obj.children):
        return False                                               # 'who took this photo' — about the picture itself ('people taking photos' has no such determiner)
    do = next((c for c in kids if _d(c) == "aux" and _lem(c) == "do"), None)
    if do is not None and any(do.i < c.i < k.i and c.pos_ in ("NOUN", "PROPN", "PRON") and c not in doers for c in kids):
        return False                                               # 'how many people does this photo have' — the doer stands between 'does' and the verb
    subs = [c for c in kids if _d(c) == "nsubj"]
    if any(not (c in doers or c.text.lower() in REL_PRON) for c in subs):
        return False
    if k.tag_ in ("VBD", "VBN") and obj is None and "aux" not in deps and _in("en", k, EXIST):
        return False                                               # 'how many people pictured here' — a passive participle the tagger read as past tense
    if subs:
        return True
    return k.tag_ == "VBG" and _d(k) in ("acl", "relcl", "ROOT", "conj", "xcomp", "ccomp")


def _stranded(v):
    """'who is the man talking to' — the clause ends in a preposition without an object: the gap is what is being asked"""
    last = max(v.subtree, key=lambda k: k.i if k.pos_ != "PUNCT" else -1)
    return last.pos_ == "ADP" and _d(last) == "prep" and not any(_d(k) in ("pobj", "pcomp") for k in last.children)


def _not_mod(L, p):
    """is this preposition one that does not narrow (NOT_MOD_PREP)? 'by the door' (place: the noun has a determiner; 'by color' has none) and 'to the left/right' do narrow"""
    s = p.text.lower()
    if s not in NOT_MOD_PREP.get(L, ()):
        return False
    if L == "en":
        hn = next((k for k in p.children if _d(k) == "pobj"), None)
        if hn is not None and hn.pos_ in ("NOUN", "PROPN"):
            if s == "by" and _d(p) == "prep" and any(_d(k) in ("det", "poss") for k in hn.children) and not _in(L, hn, FORMAL) and not _is_medium(L, hn):
                return False
            if s == "to" and hn.text.lower() in ("left", "right"):
                return False
    return True


def _pp_kind(L, p, hn):
    """a prepositional phrase → 'skip' (it asks, or points at the picture / scene as a whole), 'real' (its noun is a thing in the scene although a closed list has the word), or ''."""
    if L != "en" or hn is None:
        return ""
    s = p.text.lower()
    if any(k.tag_ in ("WDT", "WP", "WP$") and _d(k) in ("det", "pobj", "poss") for k in [hn] + list(hn.children)):
        return "skip"                                              # 'and in which room' — a question, not a restriction
    if s in SCENE_PREP and (hn.text.lower() in ("one", "ones") or any(_d(k) == "det" and k.text.lower() in ("this", "these") for k in hn.children)):
        return "skip"                                              # 'in this gif' · 'in this room' · 'in the 2nd one'
    if hn.pos_ in ("NOUN", "PROPN"):
        if _is_medium(L, hn) and s in OBJ_PREP:
            return "real"                                          # 'with cameras' · 'behind the camera'
        if (_in(L, hn, QUANT) or _in(L, hn, COUNT_NOUN) or _in(L, hn, FORMAL)) and any(_d(k) in ("compound", "nummod", "appos") for k in hn.children):
            return "real"                                          # 'in the parking lot' · 'with number 42' — not 'a lot of' / 'the number of'
        if hn.text.lower() in HERE[L] and hn.pos_ == "NOUN" and _d(hn) == "pobj" and any(_d(k) == "det" for k in hn.children):
            return "real"                                          # 'on the right' — not 'right now'
        if _in(L, hn, FORMAL) and s not in ("at", "in", "by", "for", "of", "to"):
            return "real"                                          # 'on the stage' — not 'at this stage' · 'in any case' · 'by the way'
    return ""


def _shouty(text):
    """ALL CAPS or Title Case Input — the tagger reads every word as a proper noun; parse the lower-cased text instead (same length, so positions hold)"""
    ws = re.findall(r"[A-Za-z]{2,}", text)
    if len(ws) < 2:
        return False
    return sum(w.isupper() for w in ws) / len(ws) >= 0.6 or (len(ws) >= 3 and sum(w[0].isupper() for w in ws) / len(ws) >= 0.8)


def _is_counter(L, t):
    if L == "ja":
        return bool(COUNTER_RE_JA.match(t.text)) or t.text in ("いくつ", "幾つ", "何個") or (len(t.text) <= 2 and (t.text in COUNTER_JA or t.text in ("種類", "か所", "箇所")) and any(c.text in HOWMANY["ja"] or c.pos_ == "NUM" for c in t.children))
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
    if L == "ru":                                                # endings change with case · number: if the beginning matches enough, it counts as the same word
        k = max(3, min(len(w), len(s)) - 2)
        return len(w) >= 3 and len(s) >= 3 and s[:k] == w[:k] and abs(len(s) - len(w)) <= 3
    return False


def _name_spans(L, doc, text, names):
    """Places in the request where the target's name sits → [token lists]. For multi-word names ('police car' · 'пожарная машина' · '交通标志') all those words are the target."""
    out = []
    if L in ("zh", "ja"):
        low = text.lower()
        for n in sorted((x for x in names if x), key=len, reverse=True):
            p = low.find(n)
            while p >= 0:
                sp = doc.char_span(p, p + len(n), alignment_mode="expand")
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
                if len(ws) == 1 and (seg[0].pos_ not in ("NOUN", "PROPN") and seg[0].text.lower() not in INDEF.get(L, ()) and not (L == "en" and _hm_head(seg[0])) or (_d(seg[0]) == "compound" and seg[0].head.pos_ in ("NOUN", "PROPN") and not _word_match(L, seg[0].head, ws[0]))):
                    continue
                out.append(seg)
    return out


def _resolve(L, t, cand):
    """For names like 'the count of N' · 'number of N' · 'the text of N', resolves to the N inside; for a noun modifying another noun, to its head"""
    for _ in range(3):
        if L == "ja" and t.text in ("さん", "様", "たち", "達", "君", "ちゃん", "氏", "ら", "方", "くん"):       # 店員さん · 選手たち — the noun is the preceding word
            inner = [k for k in t.children if _d(k) == "compound" and k.pos_ in ("NOUN", "PROPN")]
            return inner[-1] if inner else None
        if _in(L, t, COUNT_NOUN) or _in(L, t, TEXT_NOUN) or _is_counter(L, t):
            inner = [k for k in t.children if k.pos_ in ("NOUN", "PROPN") and k in cand] + [g for k in t.children if _d(k) == "prep" for g in k.children if g.pos_ in ("NOUN", "PROPN") and g in cand]
            if not inner:
                return None
            t = inner[0]
            continue
        if _d(t) in ("nmod:assmod", "amod", "compound", "compound:nn") and t.head in cand and t.head != t and not _in(L, t.head, COUNT_NOUN) and not _is_counter(L, t.head):
            t = t.head
            continue
        break
    return t


def _asked(L, t):
    """Is this a name that 'how many/how much' applies to — attached directly to the name (how many cars · сколько машин · 几辆车), or a counting word under the same predicate (車は何台 · 车有几辆)"""
    near = list(t.children) + [c for c in t.head.children if c != t] + ([t.head] if t.head != t else [])
    for c in near:
        if c.text.lower() in HOWMANY[L] or (L == "ja" and COUNTER_RE_JA.match(c.text) and c.text[0] in "何な幾い") or any(k.text.lower() in HOWMANY[L] for k in c.children if c in t.children or _is_counter(L, c) or c.pos_ == "NUM"):
            return True
    return False


def targets(L, doc, text, names, single_target=True):
    """Word groups of the target → ([token lists…], how they were found). Found by name; if not found (the interpreter model wrote other words), picked by the structure of the question, but only when there is a single target."""
    spans = _name_spans(L, doc, text, names)
    if spans:
        return spans, "name"
    if not single_target:
        return [], "none"
    g_pick, g_best, g_pron = None, 0, None                       # the best candidate over all sentences (a later sentence wins a tie)
    for sent in reversed(list(doc.sents)):                       # pick from the question sentence, not from an earlier sentence giving the context
        cand = [t for t in sent if (t.pos_ in ("NOUN", "PROPN") or t.text.lower() in INDEF.get(L, ()) or (L == "en" and (_who_subj(t) or _hm_head(t)))) and not _is_medium(L, t) and not _in(L, t, WHAT) and not _in(L, t, POLITE)
                and not (L == "en" and t.text.lower() in CHAT)]
        real = [t for t in cand if not _in(L, t, COUNT_NOUN) and not _is_counter(L, t) and not _in(L, t, TEXT_NOUN) and not _in(L, t, QUANT) and not _in(L, t, FORMAL)]
        if not real:
            continue
        pick, best = None, 0
        if L == "ru":                                            # parsing often goes wrong in short imperatives — look at the case: 'сколько … <genitive>' · '<find> … <accusative>'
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
                continue                                         # names inside a clause giving context (advcl) · a modifying clause are not targets
            h = t.head
            if CORE[dep] == 1 and not (_is_counter(L, h) or _in(L, h, COUNT_NOUN) or (dep == "pobj" and h.head != h and (_in(L, h.head, COUNT_NOUN) or h.head.text.lower() in PARTITIVE.get(L, ())
                                                                                                                      or (h.text.lower() in ("for", "at") and _in(L, h.head, ASK))))):
                continue                                         # a name hanging from another name only when that head is a counting word · 'the number of ~'
            if any(_d(a) in ("acl", "relcl", "acl:relcl") or (_d(a) == "advcl" and not (_in(L, a, EXIST) or _in(L, a, ASK))) for a in t.ancestors if a != h or not (_is_counter(L, h) or _in(L, h, COUNT_NOUN))):
                continue                                         # inside a modifying clause · context clause (白衣 in '白衣を着た医師' · 雨 in '雨が降っていたので'). '〜があるか' · '〜が映ったら' are part of the question
            r = _resolve(L, t, cand)
            if r is None or (r not in real and not (L == "ja" and r.pos_ in ("NOUN", "PROPN") and r != t)):
                continue
            sc = CORE[dep] * 10 + (20 if _asked(L, t) and dep != "obl" or _is_counter(L, h) else 0) + (5 if h.dep_ == "ROOT" or h == t else 0) + (3 if _in(L, h, ASK) or _in(L, h, EXIST) else 0) \
                + (15 if L == "zh" and t.i > sent.start and doc[t.i - 1].text == "的" else 0) + (20 if dep == "pobj" and h.text.lower() in ("for", "at") else 0) \
                + (50 if (L == "ja" and h.text in ("うち", "中", "内", "なか") and dep == "nmod") or (L == "en" and dep == "pobj" and h.text.lower() == "of" and h.head.text.lower() in PARTITIVE["en"]) else 0)
            if L == "en":                                        # 'who' as doer is the person asked about; 'my boss' · 'my friend' belongs to the speaker's side of the story
                sc += (10 if _who_subj(t) else 0) - (10 if any(_d(k) == "poss" and k.pos_ == "PRON" for k in t.children) else 0)
            if sc > best or (sc == best and L in ("ja", "zh")):   # on a tie, the later one (languages where the head comes last)
                pick, best = r, sc
        if L == "en":                                            # do not stop at the last sentence ('How many parked cars? It's for a school project')
            if pick is not None and best > g_best:
                g_pick, g_best = pick, best
            if g_pron is None:
                g_pron = next((t for t in sent if t.text.lower() in PRON_HEAD[L] and t.pos_ in ("NOUN", "PRON") and (t.dep_ == "ROOT" or _d(t) in ("dobj", "obj", "nsubj", "attr"))
                               and any(_d(c) in ("acl", "relcl", "acl:relcl", "amod") for c in t.children)), None)
            continue
        if pick is None:                                         # '…着てるやつ' · 'the ones wearing helmets' — the modifier is attached to a word that refers back to the target
            pick = next((t for t in sent if t.text.lower() in PRON_HEAD[L] and t.pos_ in ("NOUN", "PRON") and (t.dep_ == "ROOT" or _d(t) in ("dobj", "obj", "nsubj", "attr"))
                         and any(_d(c) in ("acl", "relcl", "acl:relcl", "amod") for c in t.children)), None)
        if pick is not None:
            return [[pick]], "frame"
    if g_pick is not None or g_pron is not None:
        return [[g_pick if g_pick is not None else g_pron]], "frame"
    return [], "none"


def _grow(L, toks):
    """Adds to the target what forms one unit with the name (the first part of a compound noun · suffixes like さん/たち)"""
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
    if inside:                                                   # the target got caught in the middle (the parse was wrong) — only the longer of the parts before or after the target
        cut = min(t.i for t in inside)
        a, b = [t for t in toks if t.i < cut], [t for t in toks if t.i > max(x.i for x in inside)]
        toks = a if len(a) >= len(b) else b
    edge = lambda t: (t.pos_ == "PUNCT" or t.text.lower() in HOWMANY[L] or _in(L, t, WHAT) and L != "en" or t.text.lower() in HERE[L] and not (L == "en" and _d(t) == "pobj" and t.pos_ == "NOUN") or t.text in ("的", "の", "は", "が", "を", "って", "も", "，", "、")  # noqa: E731
                      or (L == "zh" and t.pos_ == "VERB" and t.text in ("有", "没有", "有没有", "有无", "找", "找找", "看", "看看", "数", "数一下", "帮", "请") and len(toks) > 1) or (L == "en" and t.text.lower() in ("that", "who", "which", "whom", "and", ",")) or _is_counter(L, t) and L == "zh")
    lead_zh = lambda t: L == "zh" and (t.pos_ == "DET" or _d(t) == "mark:clf" or _is_medium(L, t) or t.text in ("里", "中", "上", "里面", "内", "当中", "之中") or (t.pos_ == "NUM" and len(toks) > 1))  # noqa: E731
    while toks and (edge(toks[0]) or (len(toks) > 1 and lead_zh(toks[0]))):   # '这张图里停着' → '停着' — the leading part pointing to the photo is not a modifier
        toks = toks[1:]
    while toks and edge(toks[-1]):
        toks = toks[:-1]
    if not toks:
        return ""
    lo, hi = toks[0], toks[-1]
    return text[lo.idx:hi.idx + len(hi.text)].strip(" ,，、。.?？!！:：;；—-\t\r\n")


def _under(p, pred):
    """Positions (.i) of the words lying under those words below p that match pred (excluding p) — a single pass.
    Walking up the ancestors for every word becomes cubic on deep chains (the analyzer hangs hundreds of emoji in one line) (3 minutes for 2,000 characters)"""
    out, stack = set(), [(c, False) for c in p.children]
    while stack:
        k, under = stack.pop()
        if under:
            out.add(k.i)
        nxt = under or pred(k)
        stack.extend((c, nxt) for c in k.children)
    return out


def _empty(L, c, tg, keep=(), doers=None):
    """Does that branch fail to narrow the target — it is only 'in/seen in the photo' · 'other/all' · counting words · question words
    keep = words that are real whatever the closed lists say (the noun of 'with cameras'); doers = who counts as the target when asking 'does the target do this verb' (default: the target)."""
    doers = set(tg) if doers is None else doers
    if keep and any(k in keep for k in c.subtree):
        return False
    med = [v for v in c.subtree if v.pos_ in ("VERB", "AUX", "ADJ") and any(_d(k) in ("nsubj", "nsubjpass", "nsubj:pass") and _is_medium(L, k) for k in v.children)]
    content = [k for k in c.subtree if k not in tg and k.pos_ in ("NOUN", "PROPN", "VERB", "ADJ", "ADV", "NUM", "PRON", "X") and not any(k == v or v.is_ancestor(k) for v in med) and not _qv(L, k, FORMAL)]
    if not content:
        return True
    if L == "en":
        content = [k for k in content if k.text.lower() not in CHAT]
        if not content:
            return True
        if any(k in keep or ((_in(L, k, ASK) or _in(L, k, EXIST)) and not _in(L, k, QUANT) and _doer(k, doers)) for k in content):
            return False                                            # a verb of the closed lists that the target itself does is a real predicate
    if any(k.text.lower() in NEG or _d(k) == "neg" for k in c.subtree) and not all(_in(L, k, EXIST) or _is_medium(L, k) for k in content if k.pos_ in ("NOUN", "VERB", "ADJ")):
        return False
    for k in content:
        if _is_medium(L, k) or _qv(L, k, QUANT) or _in(L, k, EXIST) or _is_counter(L, k) or k.text.lower() in HERE[L] or k.text.lower() in HOWMANY[L] or (_in(L, k, ASK) and k.pos_ == "VERB" and k != c):
            continue
        if k.pos_ in ("PRON", "NUM") or (k.pos_ == "ADV" and L != "ru"):
            continue
        if L == "en" and _d(k) == "compound" and _is_medium(L, k.head):
            continue                                                # 'dashcam clip' · 'group photo' · 'drone video' — the first word names the medium too
        return False
    return True


def modifiers(L, doc, text, names, single_target=True, extra_words=0, detail=False, _lead=False):
    if L == "en" and doc.text == text and _shouty(text) and len(text.lower()) == len(text):      # 'HOW MANY PARKED CARS' — parse it lower-cased, cut the phrases from the original
        nlp, _ = load(L)
        if nlp is not None:
            with _RUN[L]:
                doc = nlp(text.lower())
    if (L == "en" and not _lead and len(doc) > 2 and len(doc.text) == len(text) and doc[0].lower_ in LEAD_VERB and doc[0].text.isascii()
            and doc[1].pos_ not in ("ADP", "PUNCT", "CCONJ")):
        # short imperatives ('Count parked cars.' · 'show me parked cars'): the analyzer reads the first word as a noun or the modifier as a predicate and misses it.
        # so it reads once more with 'please' in front — that reading is used only when the first word is read as a predicate (modifiers are cut from the original text, so the added word never appears).
        # for a sentence whose first word was read correctly, the re-read result is used only when the first reading came out empty
        plain = modifiers(L, doc, text, names, single_target, extra_words, detail, _lead=True)
        misread = doc[0].pos_ not in ("VERB", "AUX")
        nlp, _ = load(L) if misread or not (plain[0] if detail else plain) else (None, None)
        if nlp is not None:
            with _RUN[L]:
                d2 = nlp(LEAD + doc.text[0].lower() + doc.text[1:])
            if len(d2) > 2 and d2[1].lower_ == doc[0].lower_ and d2[1].pos_ == "VERB":
                got = modifiers(L, d2, LEAD + text, names, single_target, extra_words, detail, _lead=True)
                ws = [w for w in (got[0] if detail else got) if not w.lower().startswith(LEAD.strip())]
                if ws:
                    return (ws, got[1]) if detail else ws
        if misread:                                                # not found even on re-reading: use the first reading but strip the request word stuck before the modifier ('count parked' → 'parked')
            first = doc[0].text.lower() + " "
            ws = [w[len(first):].strip() if w.lower().startswith(first) else w for w in (plain[0] if detail else plain)]
            ws = [w for i, w in enumerate(ws) if w and w not in ws[:i]]
            return (ws, plain[1]) if detail else ws
        return plain
    groups, how = targets(L, doc, text, names, single_target)
    out, seen_t = [], []

    def _asks(toks_):
        return any(_in(L, t, WHAT) for t in toks_ if not (L == "ja" and (_is_counter(L, t.head) or _d(t).startswith("nummod") or (t.i + 1 < len(doc) and doc[t.i + 1].text in COUNTER_JA))) and not (L == "zh" and _d(t) in ("det", "nummod"))
                   and _d(t) not in ("relcl", "acl:relcl") and not any(_d(a) in ("relcl", "acl:relcl") for a in t.ancestors) and not (L == "ru" and t.pos_ == "SCONJ")
                   and not (L == "en" and t.text.lower() == "when"))        # 'tell me when a person wearing a mask shows up' asks for a time, not what the person is doing
    asks_what = _asks(doc)
    all_tg = {t for g in groups for t in g}
    _q_cache = {}

    def _sent_q(sent_):
        """(asks what / where about the target, only 'where', has a question word that is not a relative pronoun) — for one sentence, computed once"""
        if sent_.start not in _q_cache:
            aw = _asks(sent_) or any(t.text.lower() == "which" and _d(t) == "det" and t.head not in all_tg and not any(a in all_tg for a in t.head.ancestors) for t in sent_)
            _q_cache[sent_.start] = (aw, aw and all(t.text.lower() == "where" for t in sent_ if _in(L, t, WHAT)),
                                     any(t.tag_ in ("WP", "WDT") and not any(_d(a) in ("relcl", "acl:relcl") for a in t.ancestors) for t in sent_))
        return _q_cache[sent_.start]

    def add(s):
        if s and s not in out and not any(s in o for o in out):
            out[:] = [o for o in out if o not in s] + [s]

    if groups:
        groups = list(groups) + [[t] for t in doc if t.text.lower() in PRON_HEAD[L] and t.pos_ in ("NOUN", "PRON") and not any(t in g for g in groups) and _d(t) not in ("advcl", "acl", "obl", "nmod")
                                 and any(_d(c) in ("acl", "relcl", "acl:relcl", "amod") for c in t.children)]
    for toks in groups:
        tg = _grow(L, toks)
        seen_t += [t.text for t in sorted(tg, key=lambda t: t.i)]
        where_only = gap = False
        if L == "en":                                              # a 'what/where' in another sentence does not ask about this target; 'which way are the cars facing' does
            asks_what, where_only, gap = _sent_q(toks[0].sent)
        heads = [t for t in tg if t.head not in tg or t.head == t]
        absorb = extra_words if how != "name" else 0              # the name was not found in the request: as many words as the concept name's extra words count as part of the name ('police car' ↔ 'полицейскую машину')
        kids = sorted((c for t in tg for c in t.children if c not in tg), key=lambda c: -c.i if c.i < min(x.i for x in tg) else c.i)
        for c in kids:
            dep = _d(c)
            before = c.i < min(x.i for x in tg)
            sub = [k for k in c.subtree]
            has_de = L == "zh" and (any(k.text == "的" for k in c.children) or (sub[-1].i + 1 < len(doc) and doc[sub[-1].i + 1].text == "的") or sub[-1].text == "的")
            attributive = dep in MOD_DEPS[L] or (L == "zh" and dep in ("dep", "nmod:assmod", "nmod", "conj", "nsubj", "advmod", "compound:nn") and has_de and c.pos_ in ("VERB", "ADJ", "NOUN", "ADV")) \
                or (L == "ja" and dep == "nmod" and before) or (L == "zh" and dep == "amod") \
                or (L == "en" and dep == "compound" and before and any(_d(k) == "nummod" for k in c.children))       # '2-door cars' · 'two-story houses'
            if absorb > 0 and before and dep == "compound" and L in ("en", "ru") and not attributive:
                absorb -= 1                                         # 'unoccupied parking spots' ↔ 'parking space' — the name's extra word is the compound, not the adjective before it
                continue
            prepositional = (dep in ("prep", "nmod", "nmod:prep") and not before and L in ("en", "ru")) or (L == "en" and dep in ("appos",) and False)
            if not (attributive or prepositional):
                continue
            if c.pos_ in ("DET", "NUM") or (c.pos_ == "PRON" and dep not in ("relcl", "acl", "acl:relcl")):
                continue
            headn = next((k for k in c.children if _d(k) == "pobj"), c) if dep == "prep" else c
            kind = _pp_kind(L, c, headn if headn is not c else None) if dep == "prep" else ""
            if kind == "skip" or (L == "en" and dep == "prep" and headn is c and not any(_d(k) == "pcomp" for k in c.children)):
                continue                                            # 'on average' — a preposition with no object is a fixed adverbial
            if _empty(L, c, tg, keep={headn} if kind == "real" else ()):
                continue
            if kind != "real" and (prepositional or (L == "ja" and dep == "nmod")) and headn.pos_ in ("NOUN", "PROPN") and (_is_medium(L, headn) or _in(L, headn, QUANT) or _in(L, headn, FORMAL) or _is_counter(L, headn)
                                                                                               or (L == "ja" and any(_is_medium(L, k) for k in sub if k.pos_ in ("NOUN", "PROPN")))):
                continue
            if asks_what and dep in ("acl",) and L == "en" and not before and not (where_only and any(_d(k) == "dobj" for k in c.children)):
                continue                                            # 'What are the children doing?' — but 'where is the man [wearing a red hat]' describes whom to locate
            if L == "en" and dep == "acl" and not before and gap and _stranded(c):
                continue                                            # 'who is the man talking to'
            if prepositional and L in NOT_MOD_PREP:
                p = c if dep == "prep" else next((k for k in c.children if _d(k) == "case"), None)
                if p is not None and _not_mod(L, p):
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
                q = t                                                # 'next to the tree' · 'close to the gate' · 'across from the bank' — two words that work as one preposition
                if L == "en" and t.pos_ in ("ADV", "ADJ", "ADP", "SCONJ") and i + 1 < n and doc[i + 1].text.lower() in ("to", "from") and doc[i + 1].head == t and t.text.lower() not in HERE[L] \
                        and t.text.lower() not in HOWMANY[L] and not any(_d(k) == "pobj" for k in t.children):
                    q = doc[i + 1]
                if (t.pos_ == "ADP" and not _not_mod(L, t)) or q is not t:
                    hn = next((k for k in q.children if _d(k) == "pobj"), None) if L == "en" else (t.head if _d(t) == "case" else None)
                    if hn is None or hn.i < t.i or hn in tg:
                        break
                    cut = set()                                      # the same span without walking every token's ancestors (walking them is cubic: 2,000 characters of 'car with a car with a …' took 77 s)
                    for k in hn.subtree:
                        if k not in cut and _d(k) in ("relcl", "acl:relcl"):
                            cut.add(k)
                            if k.i > hn.i:
                                cut.update(k.subtree)
                    span = [k for k in hn.subtree if k.i >= t.i and k not in cut]
                    if q is not t:
                        span = [t] + [k for k in span if k is not t]
                    if (hn.pos_ == "PRON" and not (L == "en" and hn.text.lower() in ("one", "ones"))) or not span:
                        break
                    end = max(k.i for k in span)
                    fake = type("X", (), {"subtree": span, "children": []})()
                    kind = _pp_kind(L, q, hn)
                    if kind == "real":
                        if not _empty(L, fake, tg, keep={hn}):
                            add(_phrase(L, doc, text, span, tg))
                    elif kind != "skip" and not (_is_medium(L, hn) or _in(L, hn, QUANT) or _in(L, hn, FORMAL) or _empty(L, fake, tg)):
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
        if L == "en" and not asks_what and hi_i + 1 < len(doc):    # a participle right after the target that the parser attached elsewhere: 'count the bags [left unattended]' · 'cars [not moving]'
            j = hi_i + 1
            if doc[j].text.lower() in ("not", "n't") and j + 1 < len(doc):
                j += 1
            t = doc[j]
            kd = [_d(k) for k in t.children]
            if t.pos_ == "VERB" and not (t.head in tg and _d(t) in ("acl", "relcl")) and "aux" not in kd and "auxpass" not in kd and not (gap and _stranded(t)) \
                    and (t.tag_ in ("VBG", "VBN") and all(k in tg for k in t.children if _d(k) in ("nsubj", "nsubjpass")) or t.tag_ == "VBD" and "nsubj" not in kd and "nsubjpass" not in kd and _d(t) != "ROOT"):
                body = [k for k in t.subtree if k.i > hi_i and k not in tg]
                fake = type("X", (), {"subtree": body, "children": []})()
                if body and not _empty(L, fake, tg):
                    add(_phrase(L, doc, text, body, tg))
        if L == "zh":                                              # 'X 的 <target>' · '<target>，X 的，…' — modifiers joined with 的 are read in linear order (the parse is often wrong)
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
        def _predicate(h, forced=None):
            part = None
            if forced is not None:
                subj, pred = forced, forced.head
                if _d(pred) in ("aux", "auxpass") and pred.head != pred:
                    pred = pred.head
            else:
                if L == "en" and _d(h) == "pobj" and h.head.text.lower() == "of" and h.head.head.text.lower() in PARTITIVE["en"]:
                    part = h.head.head                              # 'how many of the chairs are empty' — what sits in the subject position is many
                subj = part or h
                if L == "en":                                       # 'how many cars and trucks are parked' — the second name shares the first one's place
                    for _ in range(3):
                        if _d(subj) == "conj" and subj.head.pos_ in ("NOUN", "PROPN") and subj.head != subj:
                            subj = subj.head
                pred = subj.head
                if L == "ja" and _d(h) == "nmod" and h.head.text in ("うち", "中", "内", "なか"):
                    subj, pred = h.head, h.head.head                # '車のうち、ライトがついているのは何台'
            quantified = forced is not None or part is not None or _asked(L, h) or (L == "ja" and subj != h) or (L == "en" and any(c.text.lower() in ("which", "any") for c in subj.children) or subj.text.lower() in ("which", "any")) \
                or (L == "en" and (subj.text.lower() in PERSON_INDEF or _who_subj(subj) or (subj.i > 0 and doc[subj.i - 1].text.lower() in ("which", "any"))))    # 'does anyone have a gun' · 'who is wearing a hat'
            if pred == subj or not quantified or asks_what:
                return
            if _d(subj) not in ("nsubj", "nsubjpass", "nsubj:pass", "obl", "dep", "csubj") and not (L == "ja" and h is not None and subj != h):
                return
            doers = set(tg) | {subj}
            comp = [pred]
            if L == "en" and _lem(pred) == "be":                    # 'are empty' · 'are on the shelf'
                comp = [k for k in pred.children if _d(k) in ("acomp", "attr", "prep", "advmod") and k != subj and k.pos_ in ("ADJ", "VERB", "ADP", "NOUN")]
            for p in comp:
                if p.pos_ not in ("VERB", "ADJ", "ADV", "ADP", "NOUN") or (p.pos_ == "NOUN" and L != "ja"):
                    continue
                if p == pred and (_qv(L, p, QUANT) or _is_counter(L, p) or ((_in(L, p, ASK) or _in(L, p, EXIST)) and not (L == "en" and _doer(p, doers)))):
                    continue                                        # not when the target itself does it — 'how many people are looking at the camera' · 'how many kids have glasses'
                keep = ()
                if L == "en" and p != pred and p.pos_ == "ADP":     # the phrase after 'be' gets the same reading as one after the name
                    hn_ = next((k for k in p.children if _d(k) == "pobj"), None)
                    kind = _pp_kind(L, p, hn_)
                    if kind == "skip" or _not_mod(L, p) or p.i < subj.i or (kind != "real" and hn_ is not None and hn_.pos_ in ("NOUN", "PROPN") and _is_medium(L, hn_)):
                        continue                                    # 'for my homework …, how many trees are in the picture' · 'in this picture from our trip, how many horses are there'
                    keep = {hn_} if kind == "real" else ()
                inner, under_cnt = _under(p, lambda a: a in tg), _under(p, lambda a: _is_counter(L, a))
                body = [k for k in p.subtree if k != subj and not subj.is_ancestor(k) and k not in tg and k.i not in inner
                        and _d(k) not in ("aux", "auxpass", "aux:pass", "cop", "expl", "mark", "discourse", "intj", "punct") and not _d(k).startswith("nummod") and k.pos_ not in ("AUX", "PUNCT", "PART") or k == p]
                body = [k for k in body if not (_is_counter(L, k) or k.text.lower() in HOWMANY[L] or k.i in under_cnt)]
                if p == pred:
                    body = [k for k in body if k == p or not (k.i < subj.i and L in ("en", "ru"))]
                fake = type("X", (), {"subtree": body})()
                if not body or _empty(L, fake, tg, keep=keep, doers=doers):
                    continue
                add(_phrase(L, doc, text, body, tg))

        for h in heads:
            v = h.head
            if L == "ja" and _d(h) == "nmod" and _in(L, v, COUNT_NOUN) and v.i > h.i:      # '並んでいる客の人数' — the modifier got attached to '人数'
                for c in v.children:
                    if c not in tg and c.i < lo_i and _d(c) in ("acl", "amod") and not _empty(L, c, tg):
                        add(_phrase(L, doc, text, list(c.subtree), tg))
            if L == "en" and _d(h) == "nsubj" and _d(v) in ("ccomp", "xcomp") and v.pos_ == "VERB" and _in(L, v.head, ASK) and not _in(L, v, ASK) and not _in(L, v, EXIST) and not asks_what and not (gap and _stranded(v)):
                body = [k for k in v.subtree if k not in tg and not any(a in tg for a in k.ancestors)]    # 'show me people wearing hats' — the parser read it as a clause
                fake = type("X", (), {"subtree": body, "children": []})()
                if body and not _empty(L, fake, tg):
                    add(_phrase(L, doc, text, body, tg))
            # prepositional phrases hanging from the predicate: 'Find the child in the striped shirt' · 'Посчитай рабочих без касок' — the parser attached them to the predicate
            if L in ("en", "ru") and v != h and _d(h) in ("dobj", "obj", "nsubj", "attr", "conj", "obl", "nsubjpass", "nsubj:pass") and (_in(L, v, ASK) or v.dep_ == "ROOT"):
                for c in v.children:
                    if c in tg or c.i < max(x.i for x in tg) or _d(c) not in ("prep", "obl", "nmod"):
                        continue
                    p = c if _d(c) == "prep" else next((k for k in c.children if _d(k) == "case"), None)
                    headn = next((k for k in c.children if _d(k) == "pobj"), c) if _d(c) == "prep" else c
                    kind = _pp_kind(L, p, headn if headn is not c else None) if p is not None and _d(c) == "prep" else ""
                    if p is None or _not_mod(L, p) or kind == "skip" or _empty(L, c, tg, keep={headn} if kind == "real" else ()):
                        continue
                    if kind != "real" and headn.pos_ in ("NOUN", "PROPN") and (_is_medium(L, headn) or _in(L, headn, QUANT) or (L == "en" and _in(L, headn, FORMAL))):
                        continue
                    if any(k.pos_ == "PRON" and k.text.lower() in ("me", "us", "мне", "нам", "меня") for k in c.subtree) or asks_what:
                        continue
                    add(_phrase(L, doc, text, list(c.subtree), tg))
            # predicative form: the target that 'how many' applies to is the subject and the predicate is not of the 'there is/find' kind — 'How many cars are parked?' · 'Сколько столиков свободно?' · '有几辆车停着?' · '車は何台止まっていますか' (→ _predicate)
            _predicate(h)
        if L == "en" and single_target and toks is groups[0]:      # 'i see some cars, how many are parked' · '…, how many of them are wearing hats' — a bare 'how many' stands for the target
            for m in doc:
                if m.text.lower() in HOWMANY["en"] and _d(m) in ("nsubj", "nsubjpass") and m not in tg and any(c.text.lower() == "how" for c in m.children) \
                        and not any(_d(c) == "prep" and any(g.pos_ in ("NOUN", "PROPN") for g in c.children) for c in m.children):
                    direct = any(k.head == m.head and _d(k) in ("dobj", "attr", "nsubj", "nsubjpass", "dative", "oprd") for k in tg)
                    if direct and not (m.head.tag_ in ("VBN", "VBD", "VBG") and m.head.i == lo_i - 1):
                        continue
                    asks_what = _sent_q(m.sent)[0]
                    _predicate(None, m)
    if detail:
        return out, {"targets": seen_t, "how": how, "parse": " ".join(f"{t.text}/{t.pos_}/{t.dep_}>{t.head.text}" for t in doc)}
    return out


def prepare(text: str) -> str:
    """The text fed to the analyzer — text in all caps or with every word capitalized is lowercased (otherwise the analyzer reads every word as a proper noun). The length stays the same"""
    return text.lower() if _shouty(text) else text
