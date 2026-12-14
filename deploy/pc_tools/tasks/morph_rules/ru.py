#!/usr/bin/env python3
"""Rules for finding a target's modifiers with dependency parsing — Russian.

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
    "ru": {"фото", "фотограф", "снимк", "снимок", "снимке", "картинк", "изображени", "видео", "видеозапис", "запис", "кадр", "экран", "камер", "ролик", "сцен", "трансляци", "скриншот", "наблюдени", "съёмк", "съемк", "видеоряд", "стоп-кадр",
           "фотк", "фоточк", "видос", "скрин", "файл", "рисунк", "рисунок", "фрагмент", "гиф", "стрим", "эфир", "клип", "отрывк", "отрывок", "вложени", "слайд", "пикч"},   # colloquial names of the footage
    "ja": {"写真", "画像", "動画", "映像", "ビデオ", "画面", "カメラ", "録画", "フレーム", "シーン", "スクリーン", "スクショ", "スクリーンショット", "ライブ", "絵", "図", "写メ", "ムービー", "モニター", "防犯カメラ", "監視カメラ", "中継", "配信"},
}
# predicates meaning 'is there · is visible · was captured' — a modifier made only of these does not narrow the target
EXIST = {
    "en": {"be", "show", "see", "visible", "present", "appear", "capture", "picture", "display", "feature", "depict", "contain", "include", "exist", "find", "detect", "spot", "record", "film",
           "photograph", "shoot", "take", "catch", "have", "get", "notice", "observe", "identify", "recognize", "recognise", "view", "seen", "shown", "available"},
    "zh": {"出现", "显示", "拍到", "看到", "有", "在", "是", "拍", "看见", "拍摄", "看得见", "能看到", "可见", "存在", "照到", "录到", "入镜", "拍下", "看得到", "找到", "检测到", "识别", "到", "来", "出来", "里", "中", "上",
           "录", "照", "拍下来", "拍进去", "见", "露", "入", "识别到", "发现", "认出", "看", "有无", "无", "没有"},
    "ru": {"видн", "видим", "показан", "изображ", "снят", "заснят", "запечатл", "присутств", "наход", "есть", "был", "имеющ", "име", "попавш", "попал", "появ", "встреча", "обнаруж", "найден", "замет", "вид",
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
    "ru": {"друг", "все", "всё", "всех", "всего", "всем", "вся", "тот", "эт", "так", "сам", "кажд", "люб", "нескольк", "мног", "остальн", "разн", "различн", "одинаков", "цел", "общ", "единственн", "последн", "перв", "скольк", "какой", "ин", "прочи", "тут", "там", "здесь", "ещё", "еще", "тоже", "также", "вообще", "итого", "количеств", "числ", "штук", "средн"},
    "ja": {"他", "全て", "すべて", "全部", "同じ", "色々", "いろいろ", "様々", "さまざま", "多く", "たくさん", "何", "どの", "どんな", "その", "この", "あの", "各", "別", "ほか", "全", "残り", "複数", "いくつか", "大勢", "全員", "これ", "それ", "あれ", "ここ", "そこ", "みんな", "皆", "合計", "全体", "一緒", "だけ", "のみ", "数", "個数", "人数", "台数", "それぞれ", "各々", "おのおの", "一つ一つ", "内", "中"},
}
# predicates asking to find · count · tell (not a description of the target)
ASK = {
    "en": {"find", "count", "show", "tell", "see", "look", "list", "give", "locate", "spot", "identify", "check", "search", "be", "have", "get", "know", "need", "want", "let", "can", "do", "detect", "mark",
           "highlight", "point", "say", "report", "tally", "number", "appear", "exist", "pick", "track", "follow", "would", "could", "please", "help", "like", "wonder", "ask", "notice", "figure", "work", "total",
           "add", "sum", "circle", "flag", "label", "read", "note", "watch", "monitor", "keep"},
    "zh": {"找", "找出", "数", "看", "看看", "告诉", "有", "是", "在", "显示", "帮", "请", "查", "查找", "统计", "数数", "找到", "列出", "标出", "出现", "看到", "能", "想", "知道", "要", "给", "算", "找找", "数一下", "找一下", "看一下", "检测", "识别", "圈出", "指出",
           "追踪", "跟踪", "帮忙", "麻烦", "看下", "加", "加起来", "合计", "总计", "计算", "数下", "找下", "问", "请问", "帮我", "列", "标", "说", "讲", "确认", "检查", "瞧", "瞅", "盯", "留意", "注意", "读", "认", "有无", "没有", "还有", "用", "不用", "需要"},
    "ru": {"найд", "найт", "посчита", "счита", "сосчита", "покаж", "показа", "скаж", "сказа", "есть", "был", "видн", "посмотр", "смотр", "определ", "подсчита", "отмет", "выдел", "провер", "ищ", "иска", "поищ",
           "находи", "присутств", "име", "мож", "мог", "нужн", "хоч", "хоте", "знат", "зна", "дай", "перечисл", "укаж", "указа", "обнаруж", "отслед", "след", "вид", "попал", "появ", "подскаж", "подсказа", "будь", "прош", "помог",
           "интерес", "выясн", "глян", "назов", "назва", "сообщ", "пересчита", "подсчит", "прикин", "уточн", "надо", "нужно", "можно", "хочу"},
    "ja": {"探す", "数える", "見つける", "教える", "いる", "ある", "見る", "映る", "写る", "見える", "する", "くれる", "ください", "下さる", "もらう", "いただく", "できる", "知る", "わかる", "分かる", "調べる", "確認",
           "カウント", "検出", "特定", "表示", "示す", "なる", "出る", "居る", "欲しい", "ほしい", "頂く", "追う", "追跡", "お願い", "願う", "知らせる", "読む", "チェック", "ない", "無い", "くる", "来る", "言う", "伝える", "思う", "見せる", "出す", "撮る"},
}
# words that 'ask' about the target (what is it doing · where is it) — that description is not a narrowing word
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
        "ru": {"тут", "там", "здесь", "сейчас", "теперь", "ещё", "еще", "всего", "итого", "примерно", "вообще", "сегодня", "вчера", "уже", "тоже",
               "точно", "приблизительно", "ориентировочно", "конкретно", "навскидку", "обычно", "суммарно", "реально"},   # hedges after "сколько N"
        "ja": {"ここ", "そこ", "今", "いま", "現在", "全部", "合計", "まだ", "もう", "だいたい", "ちょうど", "一体", "今日", "昨日", "さっき"}}
MOD_DEPS = {"en": {"amod", "acl", "relcl"}, "zh": {"amod", "acl"}, "ru": {"amod", "acl", "acl:relcl"}, "ja": {"acl", "amod"}}
COUNTER_JA = set("台人匹個本枚頭羽冊名つ箱脚艘機両杯着足通件体点株輪粒袋缶瓶束組皿切房尾丁棟軒戸席問社校基門張振口")
COUNTER_RE_JA = re.compile(r"^((何|なん|幾|いく|数)[0-9０-９一二三四五六七八九十百千]*|[0-9０-９一二三四五六七八九十百千]+)(" + "|".join(sorted(COUNTER_JA)) + r"|種類|か所|ヶ所|箇所|カ所|切れ|名様|人前)$")
FORMAL = {"ja": {"ところ", "こと", "とき", "時", "場合", "様子", "感じ", "状態", "状況", "ため", "はず", "わけ", "つもり", "よう", "最中", "途中", "所", "事", "方", "ほう", "もの", "物", "やつ", "奴", "の", "辺", "あたり", "辺り", "側", "たち", "達", "さん", "様"},
          "zh": {"时候", "时", "样子", "情况", "的", "期间", "当时"}, "en": {"thing", "way", "case", "moment", "time", "point", "kind", "sort", "type", "stage"}, "ru": {"момент", "случа", "раз"}}
INDEF = {"en": {"anyone", "anybody", "someone", "somebody", "everyone", "everybody", "nobody", "anything", "something", "everything"}}
NEG = {"not", "n't", "no", "never", "не", "нет", "без", "没", "不", "未", "无", "沒", "ない", "ぬ", "ず", "ん"}


def _d(t):
    return t.dep_.replace("_bunsetu", "")


def _lem(t):
    return (t.lemma_ or t.text).lower()


# Russian list entries are stems. A SHORT stem must be followed by an inflectional ending, not by more stem:
# 'раз' matches 'раза' but not 'разбитых', 'так' matches 'такие' but not 'такси', 'ин' not 'иностранных', 'чем' not 'чемоданов', 'сам' not 'самокатах'.
_RU_END = re.compile(r"^(?:[аяуюеёиыойь]|ой|ая|яя|ое|ее|ие|ые|их|ых|ого|его|ому|ему|им|ым|ими|ыми|ую|юю|ей|ою|ею|ий|ый|ом|ем|ём|ов|ев|ёв|ам|ям|ах|ях|ами|ями|ью|от|ет|ёт|ут|ют|ит|ат|ят|ешь|ёшь|ишь|ете|ёте|ите|те|йте|ьте"
                     r"|[аеиоуыя]?(?:л|ла|ло|ли|ть)|ен|ена|ено|ены|на|но|ны)?(?:ся|сь)?$")
_RU_HOW = re.compile(r"^ско(?:ль?к[оа]?|к[оа]?)$")               # сколько · скока · скок · сколко · скоко (chat spellings)
_RU_REL = re.compile(r"^(к[оа]тор|что$|кто$|чей|чья|чьё|чьи|где$)")
RU_FOCUS = {"только", "лишь", "исключительно", "кроме"}


def _in(L, t, table):
    s = t.text.lower()
    if L == "ru":
        short = 3 if (table is EXIST or table is ASK) else 4     # verb stems take long tails ('появ·ляется'); nominal stems do not
        return any(s.startswith(p) and (len(p) > short or _RU_END.match(s[len(p):]) is not None) for p in table[L])
    return _lem(t) in table[L] or s in table[L]


def _hm(L, t):
    s = t.text.lower()
    return s in HOWMANY[L] or (L == "ru" and _RU_HOW.match(s) is not None)


def _case(t):
    return (t.morph.get("Case") or [""])[0]


def _num(t):
    return (t.morph.get("Number") or [""])[0]


def _ru_adj(t):
    return t.pos_ == "ADJ" or (t.pos_ == "VERB" and "Part" in t.morph.get("VerbForm"))


def _ru_agree(a, n):
    """the adjective/participle agrees with the noun in number and case (Nom~Acc and Gen~Acc are spelled alike)"""
    ca, cn = _case(a), _case(n)
    return bool(ca and cn) and _num(a) == _num(n) and (ca == cn or {ca, cn} in ({"Nom", "Acc"}, {"Gen", "Acc"}))


def _ru_subst(t):
    """an adjective/participle standing for a noun ('сколько отдыхающих' · 'полицейских без фуражки') — not one that modifies a noun"""
    return _ru_adj(t) and not (_d(t) in ("amod", "acl") and t.head != t and t.head.pos_ in ("NOUN", "PROPN"))


def _ru_kolvo(doc):
    """token positions of the abbreviation 'кол-во'(= количество): the tokenizer splits it into 'кол' '-' 'во'"""
    out = set()
    for i in range(len(doc) - 2):
        if doc[i].text.lower() in ("кол", "к") and doc[i + 1].text == "-" and doc[i + 2].text.lower() == "во":
            out |= {i, i + 1, i + 2}
    return out


def _ru_bare(t, kol=()):
    return not any(_d(k) == "case" and k.i not in kol and k.i < t.i for k in t.children)


def _ru_asking(sent):
    return any(_hm("ru", t) or "Imp" in t.morph.get("Mood") for t in sent) or sent.text.rstrip().endswith("?") or any(_in("ru", t, ASK) for t in list(sent)[:2])


def _prep_banned(L, p, hn):
    """the preposition does not introduce a restriction ('для отчёта' · 'за последний час' · 'из них').
    Russian decides by case, not by the word alone: 'за' + instrumental is a place ('за столом' · 'за рулём'), 'из' + a bare noun is material or origin ('из стекла')."""
    w = p.text.lower()
    if w not in NOT_MOD_PREP.get(L, ()):
        return False
    if L == "ru" and hn is not None and hn.pos_ == "NOUN":
        if w == "за" and _case(hn) == "Ins":
            return False
        if w == "из" and _case(hn) == "Gen" and not any(k.pos_ in ("DET", "NUM", "PRON") for k in hn.children) and not _is_medium(L, hn):
            return False
    return True


def _ru_src_of_medium(doc, p, hn):
    """'на фото с дрона' · 'на видео из интернета' — a source right after the word for the footage describes the footage"""
    if p is None or p.i == 0 or p.text.lower() not in ("с", "со", "из", "от") or _case(hn) != "Gen":
        return False
    return doc[p.i - 1].pos_ in ("NOUN", "PROPN") and _is_medium("ru", doc[p.i - 1])


def _ru_rel_span(doc, start, rel):
    """the relative clause from `start`(the pronoun or its preposition) to the end of its clause — without a comma the parse often loses the tail"""
    v = rel.head if rel.head.i > rel.i and rel.head.pos_ in ("VERB", "AUX", "ADJ", "NOUN") else None
    end = max([k.i for k in v.subtree] + [rel.i]) if v is not None else rel.i
    stop = rel.sent.end
    while end + 1 < stop and doc[end + 1].pos_ != "PUNCT" and not _hm("ru", doc[end + 1]):
        end += 1
    return [doc[k] for k in range(start, end + 1)]


def _ru_rel_other(rel, T, tg):
    """the relative clause is about something else: 'который' disagrees with the target in number (or gender), or the parse hung the clause on a word for the footage"""
    if rel.text.lower().startswith(("котор", "катор")):
        if _num(rel) and _num(T) and _case(T) and _num(rel) != _num(T) and not (_num(T) == "Sing" and _case(T) == "Gen"):
            return True                                           # ('машины' is tagged Gen.Sing as often as Nom.Plur — no verdict there)
        gr, gt = (rel.morph.get("Gender") or [""])[0], (T.morph.get("Gender") or [""])[0]
        if _num(rel) == "Sing" and _num(T) == "Sing" and gr and gt and gr != gt:
            return True
    v = rel.head
    return _d(v) in ("acl:relcl", "relcl", "acl") and v.head not in tg and v.head.pos_ in ("NOUN", "PROPN") and _is_medium("ru", v.head)


def _ru_asks_what(doc, tgs):
    """is the request a question ABOUT the target (что делает · где · какого цвета)? Not: indefinites (кто-нибудь), 'which' on the target (какие машины …, кто из людей …), relatives (тех, кто … · лошадь, что …)"""
    n = len(doc)
    for t in doc:
        if not _in("ru", t, WHAT) or t.pos_ == "SCONJ" or _d(t) in ("relcl", "acl:relcl") or any(_d(a) in ("relcl", "acl:relcl") for a in t.ancestors):
            continue
        if t.i + 2 < n and doc[t.i + 1].text == "-" and doc[t.i + 2].text.lower() in ("то", "нибудь", "либо"):
            continue
        if t in tgs or (t.head in tgs and _d(t) in ("det", "amod")):
            continue
        if t.i + 1 < n and doc[t.i + 1].text.lower() == "из" and doc[t.i + 1].head in tgs:
            continue
        p = t.i - 1
        while p >= 0 and doc[p].pos_ == "PUNCT":
            p -= 1
        more = t.i + 1 < n and doc[t.i + 1].pos_ != "PUNCT" and _RU_REL.match(t.text.lower()) is not None and _d(t) not in ("obj", "iobj", "obl", "advmod", "ROOT")
        if p >= 0 and more and (doc[p] in tgs or doc[p].text.lower() in ("те", "тех", "тем", "теми", "все", "всех", "всем", "тот", "того", "та", "ту")):
            continue
        return True
    return False


def _is_medium(L, t):
    s = t.text.lower()
    if L == "ru":
        if _case(t) == "Ins" and any(_d(k) == "case" and k.text.lower() in ("с", "со") for k in t.children):
            return False                                         # 'человек с камерой' — with it, not in it
        return any(s.startswith(p) for p in MEDIUM[L])
    if L in ("zh", "ja"):
        return s in MEDIUM[L] or any((s.endswith(m) or s.startswith(m)) and len(s) <= len(m) + 1 for m in MEDIUM[L] if len(m) >= 2)
    return _lem(t) in MEDIUM[L] or s in MEDIUM[L]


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
                if len(ws) == 1 and (seg[0].pos_ not in ("NOUN", "PROPN") and seg[0].text.lower() not in INDEF.get(L, ()) or (_d(seg[0]) == "compound" and seg[0].head.pos_ in ("NOUN", "PROPN") and not _word_match(L, seg[0].head, ws[0]))) \
                        and not (L == "ru" and _ru_subst(seg[0])):
                    continue
                out.append(seg)
    return out


def _resolve(L, t, cand):
    """A name like 'count of N' · 'number of N' · 'text of N' resolves to the N inside it; a name modifying another name resolves to its head"""
    for _ in range(3):
        if L == "ja" and t.text in ("さん", "様", "たち", "達", "君", "ちゃん", "氏", "ら", "方", "くん"):       # 店員さん · 選手たち — the name is the preceding word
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
    """Is it a name that 'how many/how much' applies to — attached directly to the name (how many cars · сколько машин · 几辆车), or with a counter under the same predicate (車は何台 · 车有几辆)"""
    near = list(t.children) + [c for c in t.head.children if c != t] + ([t.head] if t.head != t else [])
    for c in near:
        if _hm(L, c) or (L == "ja" and COUNTER_RE_JA.match(c.text) and c.text[0] in "何な幾い") or any(_hm(L, k) for k in c.children if c in t.children or _is_counter(L, c) or c.pos_ == "NUM"):
            return True
    return False


def targets(L, doc, text, names, single_target=True):
    """The target's word groups → ([token lists…], how they were found). Found by name; if not found (the interpretation model wrote other words), picked from the question's skeleton only when there is a single target."""
    spans = _name_spans(L, doc, text, names)
    if spans:
        if L == "ru" and len(spans) > 1:                         # the name also occurs in a background sentence ('Вчера тут стояла красная машина. Сколько машин сейчас?')
            ask = [sp for sp in spans if _ru_asking(sp[0].sent)]
            if ask and len(ask) < len(spans):
                spans = ask
        return spans[:12], "name"
    if not single_target:
        return [], "none"
    for sent in reversed(list(doc.sents)):                       # pick from the asking sentence, not from an earlier sentence giving background
        cand = [t for t in sent if (t.pos_ in ("NOUN", "PROPN") or t.text.lower() in INDEF.get(L, ())) and not _is_medium(L, t) and not _in(L, t, WHAT) and not _in(L, t, POLITE)]
        real = [t for t in cand if not _in(L, t, COUNT_NOUN) and not _is_counter(L, t) and not _in(L, t, TEXT_NOUN) and not _in(L, t, QUANT) and not _in(L, t, FORMAL)]
        if not real and not (L == "ru" and any(_hm(L, t) for t in sent)):
            continue
        pick, best = None, 0
        if L == "ru":                                            # the parser often errs on short imperatives — look at case: 'сколько … <genitive>' · '<find> … <accusative>'
            kol = _ru_kolvo(doc)
            how_i = next((t.i for t in sent if _hm(L, t)), None)
            case = _case

            def in_clause(t):
                return any(_d(a) in ("acl", "acl:relcl", "advcl") for a in t.ancestors)
            cand = [t for t in cand if t.i not in kol]
            real = [t for t in real if t.i not in kol]
            pool = [t for t in real if t.pos_ == "NOUN" and not in_clause(t) and _ru_bare(t, kol)]
            if how_i is not None:
                hw = doc[how_i]
                nx = doc[how_i + 1] if how_i + 1 < sent.end else None
                if nx is not None and nx.text.lower() == "из" and _d(nx) == "case" and nx.head in real and nx.head.pos_ == "NOUN":
                    pick = nx.head                                # 'сколько из этих людей …' — the partitive names the target
                if pick is None:                                  # the noun that сколько counts by syntax, then the first one after it
                    pick = next((t for t in pool if t.i > how_i and (hw.head == t or t.head == hw) and case(t) in ("Gen", "Nom", "Acc")), None)
                if pick is None:
                    pick = next((t for t in pool if t.i > how_i and case(t) == "Gen" and _num(t) == "Plur"), None) or next((t for t in pool if t.i > how_i and case(t) in ("Gen", "Nom", "Acc")), None)
                if pick is None and hw.head != hw and hw.head.i > how_i and not any(t.i > how_i for t in pool):
                    g = hw.head                                   # counted by сколько but kept out of the pool: a footage word used as a thing ('сколько камер направлено …'), an adjective standing for a noun ('сколько отдыхающих …')
                    if not in_clause(g) and _ru_bare(g, kol) and not _in(L, g, QUANT) and ((g.pos_ == "NOUN" and _is_medium(L, g)) or (real and _ru_subst(g))):
                        pick = g
            else:
                for a in reversed([t for t in sent if _in(L, t, ASK) and _d(t) not in ("acl", "acl:relcl", "advcl") and not in_clause(t)]):   # the thing asked for follows the asking word: '…, посчитай машины' (not the nouns of the background before it)
                    after = [t for t in pool if t.i > a.i]
                    pick = next((t for t in after if case(t) == "Acc"), None) or next((t for t in after if case(t) in ("Gen", "Nom") and t.dep_ != "ROOT"), None)
                    if pick is not None:
                        break
                if pick is None and any(_in(L, t, ASK) for t in sent if t.i <= sent.start + 2 or t.dep_ == "ROOT"):
                    pick = next((t for t in pool if case(t) == "Acc"), None) or next((t for t in pool if case(t) in ("Gen", "Nom") and t.dep_ != "ROOT"), None)
            if pick is not None:
                return [[pick]], "frame"
        CORE = {"dobj": 3, "obj": 3, "nsubj": 3, "nsubjpass": 3, "nsubj:pass": 3, "attr": 3, "obl": 2, "dep": 2, "npadvmod": 2, "ccomp": 2, "conj": 2, "ROOT": 2, "nmod": 1, "compound": 1, "compound:nn": 1, "pobj": 1}
        for t in cand:
            dep = "ROOT" if t.dep_ == "ROOT" else _d(t)
            if dep not in CORE:
                continue                                         # names inside a background clause (advcl) · a modifying clause are not the target
            if L == "ru" and not _ru_bare(t, kol):
                continue                                         # a noun with its own preposition is where/with what, not the thing asked for ('тех, кто без каски' → not 'каски')
            h = t.head
            if CORE[dep] == 1 and not (_is_counter(L, h) or _in(L, h, COUNT_NOUN) or (dep == "pobj" and h.head != h and (_in(L, h.head, COUNT_NOUN) or h.head.text.lower() in PARTITIVE.get(L, ())
                                                                                                                      or (h.text.lower() in ("for", "at") and _in(L, h.head, ASK))))):
                continue                                         # a name hanging off another name only when that head is a counter · 'number of ~'
            if any(_d(a) in ("acl", "relcl", "acl:relcl") or (_d(a) == "advcl" and not (_in(L, a, EXIST) or _in(L, a, ASK))) for a in t.ancestors if a != h or not (_is_counter(L, h) or _in(L, h, COUNT_NOUN))):
                continue                                         # inside a modifying clause · background clause (the 白衣 in '白衣を着た医師' · the 雨 in '雨が降っていたので'). '〜があるか' · '〜が映ったら' are part of the question
            r = _resolve(L, t, cand)
            if r is None or (r not in real and not (L == "ja" and r.pos_ in ("NOUN", "PROPN") and r != t)):
                continue
            sc = CORE[dep] * 10 + (20 if _asked(L, t) and dep != "obl" or _is_counter(L, h) else 0) + (5 if h.dep_ == "ROOT" or h == t else 0) + (3 if _in(L, h, ASK) or _in(L, h, EXIST) else 0) \
                + (15 if L == "zh" and t.i > sent.start and doc[t.i - 1].text == "的" else 0) + (20 if dep == "pobj" and h.text.lower() in ("for", "at") else 0) \
                + (50 if (L == "ja" and h.text in ("うち", "中", "内", "なか") and dep == "nmod") or (L == "en" and dep == "pobj" and h.text.lower() == "of" and h.head.text.lower() in PARTITIVE["en"]) else 0)
            if sc > best or (sc == best and L in ("ja", "zh")):   # on a tie, the later one (head-final languages)
                pick, best = r, sc
        if pick is None:                                         # '…着てるやつ' · 'the ones wearing helmets' — the modifier is attached to a word that refers back to the target
            pick = next((t for t in sent if t.text.lower() in PRON_HEAD[L] and t.pos_ in ("NOUN", "PRON") and (t.dep_ == "ROOT" or _d(t) in ("dobj", "obj", "nsubj", "attr"))
                         and any(_d(c) in ("acl", "relcl", "acl:relcl", "amod") for c in t.children)), None)
        if pick is None and L == "ru":                           # no noun at all: 'покажи тех, кто без каски' · 'есть кто-нибудь в маске?' — the pronoun stands for the target
            pick = next((t for t in sent if t.pos_ in ("PRON", "DET") and t.text.lower() in ("те", "тех", "тем", "все", "всех", "кто", "кого")
                         and not (_d(t) == "det" and t.head.pos_ in ("NOUN", "PROPN")) and not any(_d(a) in ("acl", "acl:relcl", "advcl") for a in t.ancestors)), None)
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
    edge = lambda t: (t.pos_ == "PUNCT" or _hm(L, t) or _in(L, t, WHAT) and L != "en" or t.text.lower() in HERE[L] or t.text in ("的", "の", "は", "が", "を", "って", "も", "，", "、")  # noqa: E731
                      or (L == "zh" and t.pos_ == "VERB" and t.text in ("有", "没有", "有没有", "有无", "找", "找找", "看", "看看", "数", "数一下", "帮", "请") and len(toks) > 1) or (L == "en" and t.text.lower() in ("that", "who", "which", "whom", "and", ",")) or _is_counter(L, t) and L == "zh"
                      or (L == "ru" and len(toks) > 1 and (_in(L, t, POLITE) or (_in(L, t, ASK) and re.search(r"(й|и|ь)(те)?$", t.text.lower()) is not None))))   # '… у входа посчитай' — the asking word is not part of the phrase
    lead_zh = lambda t: L == "zh" and (t.pos_ == "DET" or _d(t) == "mark:clf" or _is_medium(L, t) or t.text in ("里", "中", "上", "里面", "内", "当中", "之中") or (t.pos_ == "NUM" and len(toks) > 1))  # noqa: E731
    while toks and (edge(toks[0]) or (len(toks) > 1 and lead_zh(toks[0]))):   # '这张图里停着' → '停着' — a leading part pointing at the photo is not a modifier
        toks = toks[1:]
    while toks and edge(toks[-1]):
        toks = toks[:-1]
    if not toks:
        return ""
    lo, hi = toks[0], toks[-1]
    return text[lo.idx:hi.idx + len(hi.text)].strip(" \t\r\n,，、。.?？!！:：;；—-")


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
    if not content:
        return True
    if any(k.text.lower() in NEG or _d(k) == "neg" for k in c.subtree) and not all(_in(L, k, EXIST) or _is_medium(L, k) for k in content if k.pos_ in ("NOUN", "VERB", "ADJ")):
        return False
    for k in content:
        if _is_medium(L, k) or _in(L, k, QUANT) or _in(L, k, EXIST) or _is_counter(L, k) or k.text.lower() in HERE[L] or _hm(L, k) or (_in(L, k, ASK) and k.pos_ == "VERB" and k != c):
            continue
        if k.pos_ in ("PRON", "NUM") or (k.pos_ == "ADV" and L != "ru") or (L == "ru" and _in(L, k, COUNT_NOUN)):
            continue
        return False
    return True


def modifiers(L, doc, text, names, single_target=True, extra_words=0, detail=False):
    groups, how = targets(L, doc, text, names, single_target)
    out, seen_t = [], []
    asks_what = any(_in(L, t, WHAT) for t in doc if not (L == "ja" and (_is_counter(L, t.head) or _d(t).startswith("nummod") or (t.i + 1 < len(doc) and doc[t.i + 1].text in COUNTER_JA))) and not (L == "zh" and _d(t) in ("det", "nummod"))
                    and _d(t) not in ("relcl", "acl:relcl") and not any(_d(a) in ("relcl", "acl:relcl") for a in t.ancestors) and not (L == "ru" and t.pos_ == "SCONJ"))

    def add(s):
        if s and s not in out and not any(s in o for o in out):
            out[:] = [o for o in out if o not in s] + [s]

    if L == "ru":
        asks_what = _ru_asks_what(doc, {t for g in groups for t in g})
        which = lambda t: any(_in(L, k, WHAT) and _d(k) in ("det", "amod") for k in t.children)   # noqa: E731 — 'какие машины …' · 'какая порода …'
    X = lambda span: type("X", (), {"subtree": span, "children": []})()   # noqa: E731

    if groups:
        groups = list(groups) + [[t] for t in doc if t.text.lower() in PRON_HEAD[L] and t.pos_ in ("NOUN", "PRON") and not any(t in g for g in groups) and _d(t) not in ("advcl", "acl", "obl", "nmod")
                                 and any(_d(c) in ("acl", "relcl", "acl:relcl", "amod") for c in t.children)]
    for toks in groups:
        tg = _grow(L, toks)
        seen_t += [t.text for t in sorted(tg, key=lambda t: t.i)]
        heads = [t for t in tg if t.head not in tg or t.head == t]
        absorb = extra_words if how != "name" else 0              # the name was not found in the request: as many words as the concept name's extra words count as part of the name ('police car' ↔ 'полицейскую машину')
        used = set()                                              # token positions already taken as part of the name
        kids = sorted((c for t in tg for c in t.children if c not in tg), key=lambda c: -c.i if c.i < min(x.i for x in tg) else c.i)
        for c in kids:
            dep = _d(c)
            before = c.i < min(x.i for x in tg)
            sub = [k for k in c.subtree]
            has_de = L == "zh" and (any(k.text == "的" for k in c.children) or (sub[-1].i + 1 < len(doc) and doc[sub[-1].i + 1].text == "的") or sub[-1].text == "的")
            attributive = dep in MOD_DEPS[L] or (L == "zh" and dep in ("dep", "nmod:assmod", "nmod", "conj", "nsubj", "advmod", "compound:nn") and has_de and c.pos_ in ("VERB", "ADJ", "NOUN", "ADV")) \
                or (L == "ja" and dep == "nmod" and before) or (L == "zh" and dep == "amod")
            prepositional = (dep in ("prep", "nmod", "nmod:prep") and not before and L in ("en", "ru")) or (L == "en" and dep in ("appos",) and False)
            if not (attributive or prepositional):
                continue
            if c.pos_ in ("DET", "NUM") or (c.pos_ == "PRON" and dep not in ("relcl", "acl", "acl:relcl")):
                continue
            if _empty(L, c, tg):
                continue
            headn = next((k for k in c.children if _d(k) == "pobj"), c) if dep == "prep" else c
            if (prepositional or (L == "ja" and dep == "nmod")) and headn.pos_ in ("NOUN", "PROPN") and (_is_medium(L, headn) or _in(L, headn, QUANT) or _in(L, headn, FORMAL) or _is_counter(L, headn)
                                                                                               or (L == "ja" and any(_is_medium(L, k) for k in sub if k.pos_ in ("NOUN", "PROPN")))):
                continue
            if asks_what and dep in ("acl",) and L == "en" and not before:
                continue                                            # 'What are the children doing?'
            if prepositional and L in NOT_MOD_PREP:
                p = c if dep == "prep" else next((k for k in c.children if _d(k) == "case"), None)
                if p is not None and _prep_banned(L, p, headn):
                    continue
                if L == "ru" and p is not None and (_ru_src_of_medium(doc, p, c) or (p.text.lower() == "у" and any(which(t) for t in tg))):
                    continue                                        # 'на фото с дрона' · 'какая порода у собаки'(the thing asked about is the owner)
                if L == "ru" and p is None and how != "name" and dep == "nmod" and c.pos_ == "NOUN":
                    words = [k for k in sub if k.pos_ != "PUNCT"]   # a bare noun hanging on a target picked by the frame: the tail of its name ('сотрудников полиции') or the thing measured ('пар обуви')
                    after_c = doc[c.i + 1] if c.i + 1 < len(doc) else None
                    if len(words) == 1 and (after_c is None or after_c.pos_ not in ("NOUN", "PROPN", "ADJ", "X")):
                        continue
                    if absorb > 0 and len(words) == 2 and words[0].pos_ == "ADJ":
                        absorb -= 1                                 # 'знаков дорожного движения' ↔ 'traffic sign'
                        used.update(k.i for k in words)
                        continue
            if absorb > 0 and before and dep in ("amod", "compound") and len([k for k in sub if not _hm(L, k)]) == 1 and L in ("en", "ru"):
                absorb -= 1
                continue
            add(_phrase(L, doc, text, sub, tg))
        lo_i, hi_i = min(x.i for x in tg), max(x.i for x in tg)
        if L == "ru":
            # Agreement by word order — the parse of short chat input often hangs the adjective elsewhere ('скока тачек красных' · 'сколько красных и синих машин' · 'собаки белые есть?')
            T = max((t for t in tg if t.pos_ in ("NOUN", "PROPN")), key=lambda t: t.i, default=None) or max(tg, key=lambda t: t.i)
            done = {c.i for t in tg for c in t.children} | used
            j, chain = lo_i - 1, []
            while j >= 0:
                a = doc[j]
                if _ru_adj(a) and _ru_agree(a, T):
                    chain.append(a)
                    j -= 1
                elif chain and a.text.lower() in (",", "и", "или") and j > 0 and _ru_adj(doc[j - 1]) and _ru_agree(doc[j - 1], T):
                    j -= 1
                else:
                    break
            for a in chain:
                if a.i in done:
                    continue
                if absorb > 0:
                    absorb -= 1
                    continue
                if not _empty(L, X([a]), tg):
                    add(_phrase(L, doc, text, [a], tg))
            a = doc[hi_i + 1] if hi_i + 1 < len(doc) else None
            if a is not None and a.i not in done and _ru_adj(a) and _ru_agree(a, T) and not (_d(a) in ("amod", "acl") and a.head.i > a.i and a.head.pos_ in ("NOUN", "PROPN")) \
                    and (_case(T) != "Nom" or any(_hm(L, k) or _in(L, k, ASK) or _in(L, k, WHAT) for k in T.sent if k != a and k not in tg)):
                span = [k for k in a.subtree if k.i >= a.i]
                if any(k in tg for k in span):
                    span = [a]
                stop = next((k.i for k in span if k.pos_ == "PUNCT" or _hm(L, k)), None)
                span = [k for k in span if stop is None or k.i < stop] or [a]
                if not _empty(L, X(span), tg):
                    add(_phrase(L, doc, text, span, tg))
            # 'машин красного цвета' · 'BMW чёрного цвета' — a bare genitive with its adjective right after the target, hung on the verb by the parse
            if hi_i + 2 < len(doc):
                a, nn = doc[hi_i + 1], doc[hi_i + 2]
                if a.pos_ == "ADJ" and nn.pos_ == "NOUN" and a.head == nn and _case(a) == "Gen" and _case(nn) == "Gen" and _ru_bare(nn) and nn.head not in tg and nn not in tg and nn.i not in used:
                    span = [k for k in nn.subtree if k.i >= a.i and k not in tg]
                    if absorb > 0:
                        absorb -= 1
                    elif not _empty(L, X(span), tg):
                        add(_phrase(L, doc, text, span, tg))
            # 'посчитай машины, но только красные' · 'Тут много машин. Сколько красных?' — the adjective stands alone after 'только' or 'сколько'
            for a in doc:
                if a.i == 0 or a in tg or a.i in done or not _ru_adj(a) or not _case(a) or (_d(a) in ("amod", "acl") and a.head != a and a.head.pos_ in ("NOUN", "PROPN")):
                    continue
                prev, nxt = doc[a.i - 1], (doc[a.i + 1] if a.i + 1 < len(doc) else None)
                if not (_hm(L, prev) or prev.text.lower() in RU_FOCUS) or (nxt is not None and nxt.pos_ not in ("PUNCT", "ADP") and not nxt.is_sent_start):
                    continue
                if not _empty(L, X([a]), tg):
                    add(_phrase(L, doc, text, [a], tg))
            # 'сколько столов свободно' — a short adjective after the counted target, tagged as an adverb and hung on the noun
            if _asked(L, T) and not asks_what:
                j = hi_i + 1
                while j < len(doc) and (doc[j].text.lower() in HERE[L] or doc[j].pos_ == "AUX"):
                    j += 1
                a = doc[j] if j < len(doc) else None
                if a is not None and a.pos_ == "ADV" and a.text.lower().endswith("о") and len(a.text) > 3 and (j + 1 == len(doc) or doc[j + 1].pos_ in ("PUNCT", "ADP")) \
                        and not (_in(L, a, QUANT) or _in(L, a, EXIST) or _in(L, a, ASK) or _in(L, a, WHAT) or _hm(L, a) or a.text.lower() in HERE[L]):
                    add(_phrase(L, doc, text, [a], tg))
        if L in ("en", "ru") and not asks_what:                    # prepositional phrases · relative clauses right after the target: 'a tall man [in a dark suit] [who is carrying a briefcase]' · 'мужчину [в чёрном пальто] [и с рюкзаком]'
            i, n = hi_i + 1, len(doc)
            while i < n:
                t = doc[i]
                if t.text in (",", "and", "и", "а", "но", "or", "или") and i + 1 < n:
                    i += 1
                    continue
                if L == "ru" and t.text.lower() in HERE[L] and i + 1 < n:
                    i += 1                                          # 'сколько людей тут без масок'
                    continue
                if L == "ru" and t.pos_ == "ADV" and i + 1 < n and doc[i + 1].pos_ == "ADP" and doc[i + 1].text.lower() in ("от", "с", "со", "к", "ко") and _d(doc[i + 1]) == "case" \
                        and doc[i + 1].head.i > i + 1 and doc[i + 1].head not in tg and doc[i + 1].head.pos_ in ("NOUN", "PROPN") and not _in(L, t, QUANT):
                    hn = doc[i + 1].head                            # 'слева от двери' · 'рядом с машиной' — a place adverb with its own complement: position relative to something in the scene
                    span = [t] + [k for k in hn.subtree if k.i > i]
                    end = max(k.i for k in span)
                    if not _is_medium(L, hn):
                        add(_phrase(L, doc, text, span, tg))
                    i = end + 1
                    continue
                if L == "ru" and t.pos_ == "ADP" and _d(t) == "case" and t.head.i > t.i and t.head.pos_ in ("PRON", "DET", "ADJ") and _RU_REL.match(t.head.text.lower()) and t.head.text.lower().startswith(("кот", "кат", "ч")):
                    span = _ru_rel_span(doc, i, t.head)             # 'тарелки на которых есть еда' — the relative pronoun comes after its preposition
                    if len(span) > 2 and not _empty(L, X(span), tg):
                        add(_phrase(L, doc, text, span, tg))
                    i = span[-1].i + 1
                    continue
                if t.pos_ == "ADP" and not _prep_banned(L, t, (t.head if _d(t) == "case" else None) if L == "ru" else None):
                    hn = next((k for k in t.children if _d(k) == "pobj"), None) if L == "en" else (t.head if _d(t) == "case" else None)
                    if hn is None or hn.i < t.i or hn in tg:
                        break
                    cut = {x.i for k in hn.subtree if _d(k) in ("relcl", "acl:relcl") and k.i > hn.i for x in k.subtree}
                    span = [k for k in hn.subtree if k.i >= t.i and k.i not in cut and _d(k) not in ("relcl", "acl:relcl")]
                    if hn.pos_ == "PRON" or not span:
                        break
                    end = max(k.i for k in span)
                    fake = type("X", (), {"subtree": span, "children": []})()
                    if not (_is_medium(L, hn) or _in(L, hn, QUANT) or _in(L, hn, FORMAL) or _empty(L, fake, tg) or (L == "ru" and (_ru_src_of_medium(doc, t, hn) or (t.text.lower() == "у" and any(which(x) for x in tg))))):
                        add(_phrase(L, doc, text, span, tg))
                    i = end + 1
                    continue
                if L == "ru" and t.pos_ in ("PRON", "DET", "SCONJ", "ADV", "ADJ") and _RU_REL.match(t.text.lower()) and i + 1 < n and doc[i + 1].pos_ != "PUNCT":
                    span = _ru_rel_span(doc, i, t)                  # 'собаку каторая лежит' · 'людей что стоят у входа посчитай' — to the end of the clause, whatever the parse made of it
                    if not _empty(L, X(span), tg) and not _ru_rel_other(t, T, tg):
                        add(_phrase(L, doc, text, span, tg))
                    i = span[-1].i + 1
                    continue
                if (L == "en" and t.text.lower() in ("who", "that", "which", "whose")) \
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
                    if p is None or _prep_banned(L, p, c if L == "ru" else None) or _empty(L, c, tg) or (L == "ru" and (_ru_src_of_medium(doc, p, c) or (p.text.lower() == "у" and any(which(x) for x in tg)))):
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
            if L == "ru" and pred != subj and _hm(L, pred):
                subj, pred = pred, pred.head                        # 'скока людей сидит' · 'сколко окон открыто' — the parse hung the name on the counting word
            if L == "ja" and _d(h) == "nmod" and h.head.text in ("うち", "中", "内", "なか"):
                subj, pred = h.head, h.head.head                    # '車のうち、ライトがついているのは何台'
            quantified = part is not None or _asked(L, h) or (L == "ja" and subj != h) or (L == "ru" and which(h)) or (L == "en" and any(c.text.lower() in ("which", "any") for c in subj.children) or subj.text.lower() in ("which", "any"))
            if pred == subj or not quantified or asks_what:
                continue
            if _d(subj) not in ("nsubj", "nsubjpass", "nsubj:pass", "obl", "dep", "csubj") and not (L in ("ja", "ru") and subj != h):
                continue
            comp = [pred]
            if L == "en" and _lem(pred) == "be":                    # 'are empty' · 'are on the shelf'
                comp = [k for k in pred.children if _d(k) in ("acomp", "attr", "prep", "advmod") and k != subj and k.pos_ in ("ADJ", "VERB", "ADP", "NOUN")]
            for p in comp:
                if p.pos_ not in ("VERB", "ADJ", "ADV", "ADP", "NOUN") or (p.pos_ == "NOUN" and L != "ja"):
                    continue
                if p == pred and (_in(L, p, ASK) or _in(L, p, EXIST) or _in(L, p, QUANT) or _is_counter(L, p)):
                    continue
                if L == "ru" and p == pred and (p.like_num or any(ch.isdigit() for ch in p.text) or (re.match(r"^сто(ит|ят|ил[аои]?)$", p.text.lower()) and _case(h) == "Nom")):
                    continue                                        # 'сколько людей было в 15:30' — a clock time is not a property
                inner, under_cnt = _under(p, lambda a: a in tg), _under(p, lambda a: _is_counter(L, a))
                body = [k for k in p.subtree if k != subj and not subj.is_ancestor(k) and k not in tg and k.i not in inner
                        and _d(k) not in ("aux", "auxpass", "aux:pass", "cop", "expl", "mark", "discourse", "intj", "punct") and not _d(k).startswith("nummod") and k.pos_ not in ("AUX", "PUNCT", "PART") or k == p]
                body = [k for k in body if not (_is_counter(L, k) or _hm(L, k) or k.i in under_cnt)]
                if p == pred:
                    body = [k for k in body if k == p or not (k.i < subj.i and L in ("en", "ru"))]
                fake = type("X", (), {"subtree": body})()
                if not body or _empty(L, fake, tg):
                    continue
                add(_phrase(L, doc, text, body, tg))
    if detail:
        return out, {"targets": seen_t, "how": how, "parse": " ".join(f"{t.text}/{t.pos_}/{t.dep_}>{t.head.text}" for t in doc)}
    return out


def prepare(text: str) -> str:
    """The text to feed to the analyzer — all-uppercase text is lowercased (otherwise the analyzer reads every word as a proper noun and finds nothing). The length stays the same"""
    letters = [ch for ch in text if ch.isalpha()]
    if len(letters) >= 4 and sum(ch.isupper() for ch in letters) > 0.6 * len(letters) and len(text.lower()) == len(text):
        return text.lower()
    return text
