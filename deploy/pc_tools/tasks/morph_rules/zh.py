#!/usr/bin/env python3
"""Rules that find the modifiers of a target via dependency parsing — Chinese.

The caller is tasks/morph_ud.py (loading the analyzer · telling the language apart · tidying phrases happen there). This file holds only the rules: modifiers(L, doc, text, names, single_target, extra_words).

**Each language has its own file.** They started from the same skeleton (look at the branches hanging off the target), but for each language the rules were fixed against sentences written to break them, and measured on sentences written blind.
These "rules exactly as measured" are kept per language — merging them into one file would let a fix for one language change the results of another, and re-measuring that needs a separate sentence set for each language.
Much overlaps (lists · helpers). Merging comes after tests have pinned the behavior.
"""
from __future__ import annotations

import re


def load(lang):
    """morph_ud loads the analyzer — this is used only when a rule has to re-analyze the text (all-caps English · the traditional-script 著)"""
    from .. import morph_ud
    return morph_ud.load(lang)


class _Run:
    def __getitem__(self, lang):
        from .. import morph_ud
        return morph_ud._RUN[lang]


_RUN = _Run()

MODELS = {"en": "en_core_web_sm", "zh": "zh_core_web_sm", "ru": "ru_core_news_sm", "ja": "ja_ginza"}

# nouns pointing at a photo, video or screen — saying something is 'in' them does not narrow the target (Russian is matched by prefix)
MEDIUM = {
    "en": {"photo", "picture", "image", "video", "clip", "footage", "frame", "screen", "scene", "shot", "camera", "feed", "recording", "pic", "snapshot", "screenshot", "view", "stream",
           "photograph", "cam", "cctv", "film", "movie", "display", "monitor feed", "livestream", "img", "vid"},
    "zh": {"照片", "图片", "图", "图像", "视频", "画面", "屏幕", "镜头", "录像", "影片", "截图", "监控", "摄像头", "相片", "影像", "片子", "画", "图里", "图中", "直播", "相机", "萤幕", "画面上", "图上", "片", "录影", "短片", "截屏", "视讯", "帧", "动图", "录屏", "快照", "记录仪", "行车记录仪"},
    "ru": {"фото", "фотограф", "снимк", "снимок", "снимке", "картинк", "изображени", "видео", "видеозапис", "запис", "кадр", "экран", "камер", "ролик", "сцен", "трансляци", "скриншот", "наблюдени", "съёмк", "съемк", "видеоряд", "стоп-кадр"},
    "ja": {"写真", "画像", "動画", "映像", "ビデオ", "画面", "カメラ", "録画", "フレーム", "シーン", "スクリーン", "スクショ", "スクリーンショット", "ライブ", "絵", "図", "写メ", "ムービー", "モニター", "防犯カメラ", "監視カメラ", "中継", "配信"},
}
# predicates meaning 'there is · is visible · was captured' — a modifier made only of these does not narrow the target
EXIST = {
    "en": {"be", "show", "see", "visible", "present", "appear", "capture", "picture", "display", "feature", "depict", "contain", "include", "exist", "find", "detect", "spot", "record", "film",
           "photograph", "shoot", "take", "catch", "have", "get", "notice", "observe", "identify", "recognize", "recognise", "view", "seen", "shown", "available"},
    "zh": {"出现", "显示", "拍到", "看到", "有", "在", "是", "拍", "看见", "拍摄", "看得见", "能看到", "可见", "存在", "照到", "录到", "入镜", "拍下", "看得到", "找到", "检测到", "识别", "到", "来", "出来", "里", "中", "上",
           "录", "照", "拍下来", "拍进去", "见", "露", "入", "识别到", "发现", "认出", "看", "有无", "无", "没有",
           "所示", "展示", "呈现", "拍摄到", "抓拍", "抓拍到", "录下", "录下来", "捕捉到", "航拍", "经过", "路过", "驶过"},
    "ru": {"видн", "видим", "показан", "изображ", "снят", "заснят", "запечатл", "присутств", "наход", "есть", "ест", "был", "имеющ", "име", "попавш", "попал", "появ", "встреча", "обнаруж", "найден", "замет", "вид",
           "распозна", "зафиксир", "записан", "оказа", "попада", "различим"},
    "ja": {"映る", "写る", "見える", "出る", "いる", "ある", "写す", "撮る", "居る", "映す", "登場", "存在", "出現", "見つかる", "検出", "認識", "うつる", "みえる", "でる", "現れる", "くる", "来る", "撮影", "ない", "無い",
           "収める", "収まる", "入る", "はいる", "確認", "見る", "写り込む", "映り込む", "録画", "撮れる", "写れる", "見かける"},
}
# quantity · demonstratives · comparison — not words that narrow the target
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
           "追踪", "跟踪", "帮忙", "麻烦", "看下", "加", "加起来", "合计", "总计", "计算", "数下", "找下", "问", "请问", "帮我", "列", "标", "说", "讲", "确认", "检查", "瞧", "瞅", "盯", "留意", "注意", "读", "认", "有无", "没有", "还有", "用", "不用", "需要", "查看", "搜索", "搜", "寻找", "定位", "清点", "标记", "标注", "框出", "分析", "筛选", "挑出"},
    "ru": {"найд", "найт", "посчита", "счита", "сосчита", "покаж", "показа", "скаж", "сказа", "есть", "ест", "был", "видн", "посмотр", "смотр", "определ", "подсчита", "отмет", "выдел", "провер", "ищ", "иска", "поищ",
           "находи", "присутств", "име", "мож", "мог", "нужн", "хоч", "хоте", "знат", "зна", "дай", "перечисл", "укаж", "указа", "обнаруж", "отслед", "след", "вид", "попал", "появ", "подскаж", "подсказа", "будь", "прош", "помог",
           "интерес", "выясн", "глян", "назов", "назва", "сообщ", "пересчита", "подсчит", "прикин", "уточн", "надо", "нужно", "можно", "хочу", "стоит"},
    "ja": {"探す", "数える", "見つける", "教える", "いる", "ある", "見る", "映る", "写る", "見える", "する", "くれる", "ください", "下さる", "もらう", "いただく", "できる", "知る", "わかる", "分かる", "調べる", "確認",
           "カウント", "検出", "特定", "表示", "示す", "なる", "出る", "居る", "欲しい", "ほしい", "頂く", "追う", "追跡", "お願い", "願う", "知らせる", "読む", "チェック", "ない", "無い", "くる", "来る", "言う", "伝える", "思う", "見せる", "出す", "撮る"},
}
# words that 'ask' about the target (what is it doing · where is it) — such a description does not narrow
WHAT = {"en": {"what", "where", "why", "when", "whose", "whom"}, "zh": {"什么", "哪里", "哪儿", "谁", "怎么", "干嘛", "啥", "为什么", "怎样", "如何", "怎么样", "干什么", "做什么", "哪", "何时", "为何"},
        "ru": {"что", "где", "кто", "как", "куда", "почему", "зачем", "чем", "когда", "откуда", "чего", "кого", "чём"}, "ja": {"何", "どこ", "誰", "だれ", "どう", "なに", "なぜ", "いつ", "どれ", "どちら", "なん", "どうして", "どのよう"}}
HOWMANY = {"en": {"many", "much"}, "zh": {"几", "多少", "几个", "多少个"}, "ru": {"сколько", "скольких", "сколько-нибудь"}, "ja": {"何", "いくつ", "なん", "幾つ", "何個", "何人", "何台", "何匹", "何本", "何枚"}}
PARTITIVE = {"en": {"many", "much", "any", "some", "all", "none", "which", "each", "most", "few", "several", "one", "number", "half", "both", "either", "rest", "majority"}}
COUNT_NOUN = {"en": {"number", "amount", "count", "total", "quantity", "sum", "tally", "lot", "bunch", "couple", "group", "kind", "type", "sort", "rest", "majority", "one", "ones"},
              "zh": {"数量", "数目", "总数", "个数", "数", "人数", "总量", "数字"}, "ru": {"количеств", "числ", "сумм", "итог"}, "ja": {"数", "台数", "人数", "個数", "本数", "枚数", "件数", "合計", "総数", "頭数", "匹数", "点数", "うち", "中", "内", "なか"}}
TEXT_NOUN = {"en": {"text", "writing", "letters", "word", "words", "label", "caption", "number", "name", "title"}, "zh": {"字", "文字", "内容", "字样", "数字", "号码"}, "ru": {"текст", "надпис", "слов", "букв", "номер"}, "ja": {"文字", "字", "テキスト", "内容", "数字", "番号", "名前"}}
POLITE = {"en": {"pls", "please", "plz", "thanks", "thx", "ty", "thank", "cheers", "hi", "hello", "hey", "sir", "moment", "second", "favor", "favour", "way", "chance", "idea", "question", "help", "look", "glance", "time"},
          "zh": {"谢谢", "麻烦", "劳驾", "一下", "帮忙", "问题", "你好", "您好", "拜托", "辛苦", "打扰", "不好意思", "谢了", "多谢", "感谢", "哈喽", "嗨"}, "ru": {"пожалуйст", "спасиб", "добр", "вопрос", "помощ", "минутк", "секунд"}, "ja": {"お願い", "手数", "お手数", "すみません", "質問", "恐縮", "ありがとう", "お疲れ様", "件"}}
PRON_HEAD = {"en": {"one", "ones", "those", "guy", "guys", "thing", "things"}, "zh": {"那个", "那些", "这个", "这些", "的", "家伙", "东西"}, "ru": {"те", "тот", "та", "тех", "того"}, "ja": {"やつ", "奴", "もの", "物", "方", "ほう", "の", "人たち", "ヤツ", "子"}}
NOT_MOD_PREP = {"en": {"of", "per", "than", "as", "like", "for", "to", "about", "during", "after", "before", "since", "until", "from", "via", "through", "by"},
                "ru": {"для", "к", "ко", "о", "об", "про", "из", "от", "по", "за", "через", "при", "до", "после"}}
HERE = {"en": {"here", "there", "now", "currently", "right", "then", "today", "yesterday", "again", "still", "too", "also", "please", "exactly", "roughly", "approximately", "about", "total", "altogether", "overall", "just"},
        "zh": {"这里", "那里", "现在", "目前", "这儿", "那儿", "一共", "总共", "还", "都", "也", "就", "大概", "到底", "现场", "此时", "当前", "里面", "里头", "其中", "今天", "昨天", "刚才", "刚刚", "之前", "当时"},
        "ru": {"тут", "там", "здесь", "сейчас", "теперь", "ещё", "еще", "всего", "итого", "примерно", "вообще", "сегодня", "вчера", "уже", "тоже"},
        "ja": {"ここ", "そこ", "今", "いま", "現在", "全部", "合計", "まだ", "もう", "だいたい", "ちょうど", "一体", "今日", "昨日", "さっき"}}
MOD_DEPS = {"en": {"amod", "acl", "relcl"}, "zh": {"amod", "acl"}, "ru": {"amod", "acl", "acl:relcl"}, "ja": {"acl", "amod"}}
COUNTER_JA = set("台人匹個本枚頭羽冊名つ箱脚艘機両杯着足通件体点株輪粒袋缶瓶束組皿切房尾丁棟軒戸席問社校基門張振口")
COUNTER_RE_JA = re.compile(r"^((何|なん|幾|いく|数)[0-9０-９一二三四五六七八九十百千]*|[0-9０-９一二三四五六七八九十百千]+)(" + "|".join(sorted(COUNTER_JA)) + r"|種類|か所|ヶ所|箇所|カ所|切れ|名様|人前)$")
FORMAL = {"ja": {"ところ", "こと", "とき", "時", "場合", "様子", "感じ", "状態", "状況", "ため", "はず", "わけ", "つもり", "よう", "最中", "途中", "所", "事", "方", "ほう", "もの", "物", "やつ", "奴", "の", "辺", "あたり", "辺り", "側", "たち", "達", "さん", "様"},
          "zh": {"时候", "时", "样子", "情况", "的", "期间", "当时"}, "en": {"thing", "way", "case", "moment", "time", "point", "kind", "sort", "type", "stage"}, "ru": {"момент", "случа", "раз"}}
INDEF = {"en": {"anyone", "anybody", "someone", "somebody", "everyone", "everybody", "nobody", "anything", "something", "everything"}}
NEG = {"not", "n't", "no", "never", "не", "нет", "без", "没", "不", "未", "无", "沒", "ない", "ぬ", "ず", "ん"}


# ---- closed classes used by the Chinese word-order rules
ZH_LOC = {"里", "中", "上", "内", "里面", "当中", "之中", "里头", "里边"}                       # position words after a media noun: '图片中' · '视频里'
ZH_QPART = {"吗", "呢", "吧", "啊", "呀", "嘛", "么", "哦", "哈", "啦", "呗", "咯", "哇", "嘞", "诶"}      # sentence-final particles — the question ends here
ZH_COORD = {"和", "跟", "与", "及", "或", "或者", "还是", "以及", "、"}
ZH_EXIST_HEAD = {"有", "没有", "有没有", "有无", "还有"}                                       # the head of '有 + noun + predicate' (pivotal construction)
ZH_CAPTURE = {"拍", "拍到", "拍摄", "拍下", "拍下来", "拍进去", "拍摄到", "录", "录到", "录下", "录下来", "照", "照到", "抓拍", "抓拍到", "航拍"}   # 'captured' — a modifier ending with this word talks about the photo
ZH_COLOR = set("红橙黄绿青蓝紫黑白灰粉棕褐金银")                                              # one-character color names — they fuse with the noun into one word, as in '红车'
ZH_REL_LOC = {"旁边", "旁", "边上", "下面", "底下", "下方", "上面", "上方", "后面", "后边", "前面", "前边", "背后", "对面", "两侧", "两边", "周围", "附近", "之间", "中间", "左边", "右边", "左侧", "右侧", "外面", "里面"}
ZH_EXCL = {"不用", "不要", "别管", "不算", "不管", "不用管", "忽略", "不计", "除外", "别数", "不数", "甭管", "排除"}       # 'leave out · do not count'
ZH_BENEF = {"帮", "给", "替", "请", "让", "告诉", "麻烦", "帮忙", "拜托"}
ZH_ZHU = ("著名", "显著", "著作", "名著", "土著", "著称", "卓著", "原著", "巨著", "编著", "论著", "专著", "著者", "著述", "著书", "译著", "遗著", "昭著")
MAX_GROUPS, MAX_BACK = 16, 30                                                                # caps on target positions and on words scanned backwards (a text with the same noun written a thousand times took tens of seconds)


def _zh_norm(text):
    """Turns the traditional '著' (坐著 · 拿著) into '着' — OpenCC t2s leaves this character as is (it is the same character as 著 in 著名). The character count stays the same."""
    if "著" not in text:
        return text
    keep = set()
    for w in ZH_ZHU:
        p = text.find(w)
        while p >= 0:
            keep.add(p + w.index("著"))
            p = text.find(w, p + 1)
    return "".join("着" if ch == "著" and i not in keep else ch for i, ch in enumerate(text))


def _zh_pivot_noun(doc, t, start):
    """Is it the noun of '有 (几个) <noun> …'? — skipping quantity words and demonstratives, the word right before is 有/没有, and the next one is not '的'"""
    if t.i + 1 < len(doc) and doc[t.i + 1].text == "的":
        return False
    j = t.i - 1
    while j >= start and (_is_counter("zh", doc[j]) or doc[j].pos_ in ("NUM", "DET")):
        j -= 1
    return j >= start and doc[j].text in ZH_EXIST_HEAD


def _zh_counted_noun(doc, t, end):
    """Is it the noun of '<noun> (一共) (有) 几/多少 …'? — word order tells even when the parser attaches 车 in '车有几辆是红色的' to the wrong place"""
    k = t.i + 1
    while k < end and k <= t.i + 3 and (doc[k].text in ZH_EXIST_HEAD or doc[k].text in ("一共", "总共", "大概", "都", "还")):
        k += 1
    if not (k < end and (doc[k].text in HOWMANY["zh"] or (doc[k].pos_ == "NUM" and doc[k].text[:1] == "几"))):
        return False
    k += 1
    while k < end and _d(doc[k]) == "mark:clf":
        k += 1
    return k >= end or doc[k].pos_ in ("PUNCT", "VERB", "ADV", "ADP", "AUX") or doc[k].text in ZH_QPART or doc[k].text == "是"    # '手里 有 几个 气球' — what is counted is the later noun (the earlier noun is counted only when a predicate follows)


def _zh_medloc_end(span, idx):
    """If span[idx] starts a 'media + position word' ('图片 中' · '视频 里' · '图里' · '画面上'), its end position, otherwise -1"""
    k = span[idx]
    if not _is_medium("zh", k):
        return -1
    if idx + 1 < len(span) and span[idx + 1].text in ZH_LOC:
        return idx + 1
    if len(k.text) >= 2 and k.text[-1] in "里中上内":
        return idx
    return -1


def _zh_clean(span, tg=()):
    """From the word sequence before '的', strips the request frame and keeps only the modifier chunks → [token lists…]. It goes by word order, not by the parse:
    everything up to the last 'fixed marker' (punctuation · 一下 · 帮我 · greetings · 'media+position word' · 有没有) is frame — dropped.
    It splits at quantity words and demonstratives attached to the target (几个 · 那些 · 三个) — what precedes may be frame ('出现了 几个 …') or a modifier ('货架上 那些 …'), so each chunk is checked separately.
    A sequence containing a question word (什么 · 哪), or a chunk ending in 'captured' (昨天在公园拍 的), is not a modifier."""
    sp = [k for k in span if k not in tg]
    if not sp:
        return []
    if any(_in("zh", k, WHAT) for k in sp):
        return []
    inside, cut, n, soft = set(sp), -1, len(sp), []
    for idx, k in enumerate(sp):
        prev = sp[idx - 1] if idx else None
        end = -1
        if (k.pos_ == "PUNCT" and k.text != "、") or k.text in POLITE["zh"] or k.text.endswith("一下") or k.text in ("有没有", "有无"):
            end = idx
        elif k.text == "没有" and prev is not None and prev.text == "有":
            end = idx                                              # 有 没有 (A-not-A question)
        elif (len(k.text) >= 2 and k.text.endswith("下") and k.text[:-1] in ASK["zh"]) or (k.text == "下" and prev is not None and prev.text in ASK["zh"]):
            end = idx                                              # 数下 · 看下
        elif k.text in ("我", "你", "您", "我们", "咱们", "咱") and prev is not None and prev.text in ZH_BENEF:
            end = idx                                              # 帮我 · 给我 · 告诉我
        elif _zh_medloc_end(sp, idx) >= 0:
            end = _zh_medloc_end(sp, idx)
        elif _d(k) != "mark:clf" and (k.text in HOWMANY["zh"] or (k.pos_ == "NUM" and k.text[:1] == "几") or (k.pos_ in ("NUM", "DET") and k.head not in inside)):
            e2 = idx                                               # quantity words and demonstratives attached to the target: '几个 [穿黄色马甲 的] 工人' — the 两 in '牵着 两条 狗' belongs to the 狗 inside the sequence, so it is left as is
            while e2 + 1 < n and (_d(sp[e2 + 1]) == "mark:clf" or (sp[e2 + 1].pos_ == "NUM" and sp[e2 + 1].head == k)):
                e2 += 1
            soft.append((idx, e2))
        if end > cut:
            cut = end
    segs, a = [], cut + 1
    for s0, e0 in soft:
        if s0 > cut:
            if s0 > a:
                segs.append(sp[a:s0])
            a = max(a, e0 + 1)
    if a < n:
        segs.append(sp[a:])
    out = []
    for sg in segs:
        while sg:
            k, nxt = sg[0], (sg[1] if len(sg) > 1 else None)
            if k.text in ("是", "这是", "那是", "都是", "就是", "也是", "的", "地", "得", "了", "过", "着") or k.text in ZH_COORD or k.text in HERE["zh"]:
                sg = sg[1:]
            elif len(k.text) >= 2 and k.text in ASK["zh"] and k.text not in EXIST["zh"] and not any(c in k.text for c in "没不无") and nxt is not None and nxt.pos_ not in ("NOUN", "PROPN"):
                sg = sg[1:]                                        # the 统计 in '统计 逆行 的 车辆' — if a noun follows right after ('检查 设备 的'), it may be the predicate of the modifier, so it is kept
            else:
                break
        core = [k for k in sg if k.text not in ("了", "过", "的", "着")]
        if core and core[-1].text in ZH_CAPTURE and not (len(core) >= 2 and core[-2].text in ("正在", "在")):
            continue                                               # '我 在 公园 拍 的 狗' · '行车记录仪 拍到 的 行人' — they talk about where, when or with which device it was shot
        if sg:
            out.append(sg)
    return out


def _d(t):
    return t.dep_.replace("_bunsetu", "")


def _lem(t):
    return (t.lemma_ or t.text).lower()


def _in(L, t, table):
    s = t.text.lower()
    if L == "ru":
        return any(s.startswith(p) for p in table[L])
    if L == "zh" and s.isascii() and s.isalpha() and "en" in table and s in table["en"]:
        return True                                              # 'how many 车' · '请count一下' — English words mixed in
    return _lem(t) in table[L] or s in table[L]


def _is_medium(L, t):
    s = t.text.lower()
    if L == "ru":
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
    if L == "ru":                                                # endings change with case and number: if the beginning matches enough, it counts as the same word
        k = max(3, min(len(w), len(s)) - 2)
        return len(w) >= 3 and len(s) >= 3 and s[:k] == w[:k] and abs(len(s) - len(w)) <= 3
    return False


def _name_spans(L, doc, text, names):
    """Positions where the target noun sits in the request → [token lists]. For a multi-word name ('police car' · 'пожарная машина' · '交通标志'), all of those words are the target."""
    out = []
    if L in ("zh", "ja"):
        low = text.lower()
        for n in sorted((x for x in names if x), key=len, reverse=True):
            pos, p = [], low.find(n)
            while p >= 0:
                pos.append(p)
                p = low.find(n, p + 1)
            if L == "zh" and len(pos) > MAX_GROUPS:              # very many occurrences of the same noun — only a few positions at the front and back are checked
                pos = pos[:MAX_GROUPS // 2] + pos[-MAX_GROUPS // 2:]
            for p in pos:
                sp = doc.char_span(p, p + len(n), alignment_mode="expand")
                fused = L == "zh" and sp is not None and len(sp) == 1 and sp[0].text == "有" + n      # '有人在抽烟吗' — the word segmenter (分词) groups '有人' into one word (VERB)
                if sp is not None and sum(len(t.text) for t in sp) <= len(n) + 2 and (any(t.pos_ in ("NOUN", "PROPN", "PRON") for t in sp) or fused) and (len(n) > 1 or len(sp) == 1 and len(sp[0].text) <= 2):
                    toks = list(sp)
                    if not any(set(toks) & set(o) for o in out):
                        out.append(toks)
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
    """A noun like 'the count of N' · 'number of N' · 'the text of N' resolves to the N inside it; a noun modifying another noun resolves to its head"""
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
    """Is it a noun that 'how many/how much' applies to? — either attached directly to the noun (how many cars · сколько машин · 几辆车), or there is a counter under the same predicate (車は何台 · 车有几辆)"""
    near = list(t.children) + [c for c in t.head.children if c != t] + ([t.head] if t.head != t else [])
    for c in near:
        if c.text.lower() in HOWMANY[L] or (L == "ja" and COUNTER_RE_JA.match(c.text) and c.text[0] in "何な幾い") or any(k.text.lower() in HOWMANY[L] for k in c.children if c in t.children or _is_counter(L, c) or c.pos_ == "NUM"):
            return True
    return False


def targets(L, doc, text, names, single_target=True):
    """Word groups of the target → ([token lists…], how they were found). Found by name; if not found (the interpretation model used another word), picked from the skeleton of the question only when there is a single target."""
    spans = _name_spans(L, doc, text, names)
    if spans:
        return spans, "name"
    if not single_target:
        return [], "none"
    for sent in reversed(list(doc.sents)):                       # pick from the question sentence, not from an earlier sentence describing the background
        cand = [t for t in sent if (t.pos_ in ("NOUN", "PROPN") or t.text.lower() in INDEF.get(L, ())) and not _is_medium(L, t) and not _in(L, t, WHAT) and not _in(L, t, POLITE)]
        real = [t for t in cand if not _in(L, t, COUNT_NOUN) and not _is_counter(L, t) and not _in(L, t, TEXT_NOUN) and not _in(L, t, QUANT) and not _in(L, t, FORMAL)]
        if L == "zh":
            if len(cand) > 80:                                   # a very long sentence — only the end part is checked (walking the ancestors for every noun gets slow)
                cand, real = cand[-80:], [t for t in real if t in set(cand[-80:])]
            cl, c_id = {}, 0                                     # '那个穿红衣服的人不用数，只数车' — the noun of a 'leave out' clause is not the target (when another clause has a noun)
            for t in sent:
                c_id += t.pos_ == "PUNCT"
                cl[t.i] = c_id
            excl = {cl[t.i] for t in sent if t.text in ZH_EXCL}
            if excl and any(cl[t.i] not in excl for t in real):
                cand, real = [t for t in cand if cl[t.i] not in excl], [t for t in real if cl[t.i] not in excl]
            hd = _zh_headless(doc, sent, real)                   # '戴帽子的有几个' — the target noun is not in the sentence: '的' takes the target position
            if hd is not None:
                return [[hd]], "frame"
            someone = next((t for t in sent if t.text == "有人"), None)
            if someone is not None:                              # '有人在抽烟吗' · '图里有人戴帽子吗'
                return [[someone]], "frame"
        if not real:
            continue
        pick, best = None, 0
        if L == "ru":                                            # the parser often errs on short imperatives — look at the case: 'сколько … <genitive>' · '<find> … <accusative>'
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
                continue                                         # nouns inside a clause describing the background (advcl) or a modifying clause are not the target
            h = t.head
            if CORE[dep] == 1 and not (_is_counter(L, h) or _in(L, h, COUNT_NOUN) or (dep == "pobj" and h.head != h and (_in(L, h.head, COUNT_NOUN) or h.head.text.lower() in PARTITIVE.get(L, ())
                                                                                                                      or (h.text.lower() in ("for", "at") and _in(L, h.head, ASK))))):
                continue                                         # a noun hanging off another noun only when that head is a counter or 'number of ~'
            if any(_d(a) in ("acl", "relcl", "acl:relcl") or (_d(a) == "advcl" and not (_in(L, a, EXIST) or _in(L, a, ASK))) for a in t.ancestors if a != h or not (_is_counter(L, h) or _in(L, h, COUNT_NOUN))):
                continue                                         # inside a modifying or background clause (白衣 in '白衣を着た医師' · 雨 in '雨が降っていたので'). '〜があるか' · '〜が映ったら' are part of the question
            r = _resolve(L, t, cand)
            if r is None or (r not in real and not (L == "ja" and r.pos_ in ("NOUN", "PROPN") and r != t)):
                continue
            sc = CORE[dep] * 10 + (20 if _asked(L, t) and dep != "obl" or _is_counter(L, h) else 0) + (5 if h.dep_ == "ROOT" or h == t else 0) + (3 if _in(L, h, ASK) or _in(L, h, EXIST) else 0) \
                + (15 if L == "zh" and t.i > sent.start and doc[t.i - 1].text == "的" else 0) + (20 if L == "zh" and (_zh_pivot_noun(doc, t, sent.start) or _zh_counted_noun(doc, t, sent.end)) else 0) + (20 if dep == "pobj" and h.text.lower() in ("for", "at") else 0) \
                + (50 if (L == "ja" and h.text in ("うち", "中", "内", "なか") and dep == "nmod") or (L == "en" and dep == "pobj" and h.text.lower() == "of" and h.head.text.lower() in PARTITIVE["en"]) else 0)
            if sc > best or (sc == best and L in ("ja", "zh")):   # on a tie, the later one (head-final languages)
                pick, best = r, sc
        if pick is None and L == "zh":                           # by word order: '<noun> (有) 几/多少' · '几/多少 (counter) <noun>' — when the parser read the noun as a prepositional phrase ('除了红色以外的车有几辆')
            for t in real:
                a = [doc[k] for k in range(t.i + 1, min(t.i + 3, sent.end))]
                b = [doc[k] for k in range(max(sent.start, t.i - 2), t.i)]
                if any(x.text in HOWMANY[L] for x in a[:2] if a and (a[0].text in HOWMANY[L] or a[0].text in ZH_EXIST_HEAD)) or any(x.text in HOWMANY[L] for x in b):
                    pick = t
        if pick is None:                                         # '…着てるやつ' · 'the ones wearing helmets' — the modifier is attached to a word that refers back to the target
            pick = next((t for t in sent if t.text.lower() in PRON_HEAD[L] and t.pos_ in ("NOUN", "PRON") and (t.dep_ == "ROOT" or _d(t) in ("dobj", "obj", "nsubj", "attr"))
                         and any(_d(c) in ("acl", "relcl", "acl:relcl", "amod") for c in t.children)), None)
        if pick is not None:
            return [[pick]], "frame"
    return [], "none"


def _zh_headless(doc, sent, real):
    """Finds a '的' with no head noun (戴帽子的 有几个 · 数一下 坐着的 · 有几个是 戴眼镜的) → that '的' token or None.
    Conditions: no noun that could be the target follows it, none in another clause of the same sentence either, and a question frame (有 · 几 · 多少 · find/count) is nearby.
    Not '这是昨天拍的' · '车是红色的' (是…的 with a subject)."""
    for t in reversed(list(sent)):
        if t.text != "的":
            continue
        if any(k.i > t.i and k.pos_ in ("NOUN", "PROPN") and _d(k) != "mark:clf" for k in sent) or any(_in("zh", k, WHAT) for k in sent):
            return None                                          # a noun follows (also '车辆 的 数量') — the ordinary '的 + noun'. With a question word ('牌子上写的什么') it is not a headless modifier
        j = t.i - 1
        while j >= sent.start and doc[j].pos_ != "PUNCT" and t.i - j <= MAX_BACK:
            j -= 1
        seg = [doc[k] for k in range(j + 1, t.i)]
        if not seg or any(k.i < seg[0].i for k in real):
            return None                                          # the earlier clause has a noun ('躺着的牛有几头，站着的不用算')
        cop = next((x for x in seg if x.text.endswith("是")), None)
        if cop is not None:
            subj = [x for x in seg if x.i <= cop.i]
            if any(x in real for x in subj) or any(x.text[:1] in "这那它他她" for x in subj):
                return None                                      # 是…的 with a subject: '车是红色的' · '这是昨天拍的'
        nxt = doc[t.i + 1] if t.i + 1 < sent.end else None
        frame_after = nxt is not None and (nxt.text in ZH_EXIST_HEAD or nxt.text in HOWMANY["zh"] or nxt.text[:1] == "几" or nxt.text in ("一共", "总共", "共", "都", "还", "各", "分别", "大概", "大约") or _in("zh", nxt, ASK))
        frame_before = any(x.text in HOWMANY["zh"] or x.text[:1] == "几" or x.text in ZH_EXIST_HEAD or _in("zh", x, ASK) for x in seg[:3])
        return t if (frame_after or frame_before) else None
    return None


def _grow(L, toks):
    """Adds to the target what forms one unit with the noun (the front part of a compound noun · suffixes like さん/たち)"""
    tg = set(toks)
    for _ in range(3):
        add = set()
        for t in tg:
            if _d(t) in ("compound", "compound:nn", "flat", "flat:name") and t.head not in tg and t.head.pos_ in ("NOUN", "PROPN") and (len(t.head.text) <= 2 or _is_counter(L, t.head)) and L in ("ja", "zh"):
                add.add(t.head)                                   # 店員さん · 人何人
            for c in t.children:
                if c not in tg and _d(c) in ("compound", "compound:nn", "flat", "flat:name") and L in ("zh", "ja") and c.pos_ in ("NOUN", "PROPN") and not (L == "zh" and len(c.text) >= 2 and c.text.endswith("色")):
                    add.add(c)                                    # the 黄色 in '黄色 安全帽' is not part of the noun (a color name)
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
    edge = lambda t: (t.pos_ == "PUNCT" or t.text.lower() in HOWMANY[L] or _in(L, t, WHAT) and L != "en" or t.text.lower() in HERE[L] or t.text in ("的", "の", "は", "が", "を", "って", "も", "，", "、")  # noqa: E731
                      or (L == "zh" and t.pos_ == "VERB" and t.text in ("有", "没有", "有没有", "有无", "找", "找找", "看", "看看", "数", "数一下", "帮", "请") and len(toks) > 1) or (L == "en" and t.text.lower() in ("that", "who", "which", "whom", "and", ",")) or _is_counter(L, t) and L == "zh")
    lead_zh = lambda t: L == "zh" and (t.pos_ == "DET" or _d(t) == "mark:clf" or _is_medium(L, t) or t.text in ("里", "中", "上", "里面", "内", "当中", "之中") or (t.pos_ == "NUM" and len(toks) > 1))  # noqa: E731
    neg_zh = lambda t: L == "zh" and t.text == "没有" and len(toks) > 1 and not (t.i > 0 and doc[t.i - 1].text == "有")  # noqa: E731 — the 没有 in '没有盖子 的 箱子' must not be stripped
    while toks and not neg_zh(toks[0]) and (edge(toks[0]) or (len(toks) > 1 and lead_zh(toks[0]))):   # '这张图里停着' → '停着' — a leading part pointing at the photo is not a modifier
        toks = toks[1:]
    while toks and edge(toks[-1]):
        toks = toks[:-1]
    if not toks:
        return ""
    lo, hi = toks[0], toks[-1]
    return text[lo.idx:hi.idx + len(hi.text)].strip(" ,，、。.?？!！:：;；—-")


def _under(p, pred):
    """Positions (.i) of the tokens under any token below p (excluding p) that matches pred — a single pass.
    Walking up the ancestors for every token becomes cubic on deep chains (the analyzer hangs hundreds of emoji in one chain) (3 minutes for 2,000 characters)"""
    out, stack = set(), [(c, False) for c in p.children]
    while stack:
        k, under = stack.pop()
        if under:
            out.add(k.i)
        nxt = under or pred(k)
        stack.extend((c, nxt) for c in k.children)
    return out


def _empty(L, c, tg):
    """Does that branch fail to narrow the target? — it holds only 'in/visible in the photo' · 'other/all' · counters · question words"""
    med = [v for v in c.subtree if v.pos_ in ("VERB", "AUX", "ADJ") and any(_d(k) in ("nsubj", "nsubjpass", "nsubj:pass") and _is_medium(L, k) for k in v.children)]
    content = [k for k in c.subtree if k not in tg and k.pos_ in ("NOUN", "PROPN", "VERB", "ADJ", "ADV", "NUM", "PRON", "X") and not any(k == v or v.is_ancestor(k) for v in med) and not _in(L, k, FORMAL)
               and not (L == "zh" and (_d(k) in ("auxpass", "aux:modal") or k.text in ("被", "所", "能", "可以", "能够")))]      # 被拍到 · 能看见 · 所示 — function words are not content
    if not content:
        return True
    if any(k.text.lower() in NEG or _d(k) == "neg" for k in c.subtree) and not all(_in(L, k, EXIST) or _is_medium(L, k) for k in content if k.pos_ in ("NOUN", "VERB", "ADJ")):
        return False
    for k in content:
        if _is_medium(L, k) or _in(L, k, QUANT) or _in(L, k, EXIST) or _is_counter(L, k) or k.text.lower() in HERE[L] or k.text.lower() in HOWMANY[L] or (_in(L, k, ASK) and (k.pos_ == "VERB" or (L == "zh" and len(k.text) >= 2)) and (k is not c if L == "zh" else k != c)):
            continue                                                # 'k != c' is always False when c is not a token (a temporary group from the word-order rules) — a quirk of the spaCy Token comparison. For Chinese, check with 'is not'
        if k.pos_ in ("PRON", "NUM") or (k.pos_ == "ADV" and L != "ru"):
            continue
        return False
    return True


def modifiers(L, doc, text, names, single_target=True, extra_words=0, detail=False):
    if L == "zh" and "著" in doc.text and _zh_norm(doc.text) != doc.text:     # noun_modifiers converts it before analysis (分析) — this is for calls that pass a doc directly
        nlp, _ = load("zh")
        if nlp is not None:
            with _RUN["zh"]:
                doc = nlp(_zh_norm(doc.text))
    groups, how = targets(L, doc, text, names, single_target)
    if L == "zh" and len(groups) > MAX_GROUPS:
        groups = list(groups)[:MAX_GROUPS // 2] + list(groups)[-MAX_GROUPS // 2:]
    out, seen_t = [], []
    all_tg = {t for g in groups for t in g}
    asks_what = any(_in(L, t, WHAT) for t in doc if not (L == "ja" and (_is_counter(L, t.head) or _d(t).startswith("nummod") or (t.i + 1 < len(doc) and doc[t.i + 1].text in COUNTER_JA))) and not (L == "zh" and _d(t) in ("det", "nummod"))
                    and _d(t) not in ("relcl", "acl:relcl") and not any(_d(a) in ("relcl", "acl:relcl") for a in t.ancestors) and not (L == "ru" and t.pos_ == "SCONJ"))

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
        absorb = extra_words if how != "name" else 0              # the noun was not found in the request: as many words as the concept name has extra words count as part of the noun ('police car' ↔ 'полицейскую машину')
        kids = sorted((c for t in tg for c in t.children if c not in tg), key=lambda c: -c.i if c.i < min(x.i for x in tg) else c.i)
        for c in kids:
            dep = _d(c)
            before = c.i < min(x.i for x in tg)
            sub = [k for k in c.subtree]
            has_de = L == "zh" and (any(k.text == "的" for k in c.children) or (sub[-1].i + 1 < len(doc) and doc[sub[-1].i + 1].text == "的") or sub[-1].text == "的")
            attributive = dep in MOD_DEPS[L] or (L == "zh" and dep in ("dep", "nmod:assmod", "nmod", "conj", "nsubj", "advmod", "compound:nn") and has_de and c.pos_ in ("VERB", "ADJ", "NOUN", "ADV")) \
                or (L == "ja" and dep == "nmod" and before) or (L == "zh" and dep == "amod") \
                or (L == "zh" and before and dep == "compound:nn" and len(c.text) >= 2 and c.text.endswith("色"))          # '黄色 安全帽' — a color name attached without 的
            prepositional = (dep in ("prep", "nmod", "nmod:prep") and not before and L in ("en", "ru")) or (L == "en" and dep in ("appos",) and False)
            if not (attributive or prepositional):
                continue
            if c.pos_ in ("DET", "NUM") or (c.pos_ == "PRON" and dep not in ("relcl", "acl", "acl:relcl")):
                continue
            if L == "zh" and before:                             # look only at what remains after stripping the request frame ('请帮我检测一下这张图片中 …')
                lo0 = min(x.i for x in tg)
                pre = [k for k in sorted(sub, key=lambda k: k.i) if k.i < lo0][-MAX_BACK:]
                if not pre or any(_in(L, doc[k], WHAT) for k in range(pre[0].i, lo0)):
                    continue                                     # '这个人穿的 什么 颜色的衣服' — a question word sits in between
                segs = [g for g in _zh_clean(pre, tg) if not _empty(L, type("X", (), {"subtree": g, "children": []})(), tg)]
                if absorb > 0 and len(segs) == 1 and len(segs[0]) == 1 and segs[0][0].i == lo0 - 1 and not segs[0][0].text.endswith("色") and segs[0][0].pos_ in ("ADJ", "NOUN", "PROPN"):
                    absorb -= 1                                  # 'electric bicycle' ↔ '电动 自行车' — when the noun is not found in the request, as many words as the concept name has extra words are part of the noun
                    continue
                for g in segs:
                    add(_phrase(L, doc, text, g, tg))
                continue
            elif _empty(L, c, tg):
                continue
            headn = next((k for k in c.children if _d(k) == "pobj"), c) if dep == "prep" else c
            if (prepositional or (L == "ja" and dep == "nmod")) and headn.pos_ in ("NOUN", "PROPN") and (_is_medium(L, headn) or _in(L, headn, QUANT) or _in(L, headn, FORMAL) or _is_counter(L, headn)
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
        if L in ("en", "ru") and not asks_what:                    # prepositional phrases and relative clauses right after the target: 'a tall man [in a dark suit] [who is carrying a briefcase]' · 'мужчину [в чёрном пальто] [и с рюкзаком]'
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
        if L == "zh":                                              # 'X 的 <target>' · '<target>，X 的，…' — modifiers joined with 的 are read by word order (the parser often errs)
            REQ = ("找", "找出", "找找", "数", "数数", "看看", "看", "查", "找到", "统计", "列出", "标出", "圈出", "有没有", "有无", "看下", "数一下", "找一下", "看一下")
            stop = lambda t: (t.pos_ == "PUNCT" and t.text != "、") or t.text in ("请", "帮", "帮我", "麻烦", "帮忙", "给我", "把", "将") or (t.text in REQ and (t.pos_ == "VERB" or len(t.text) >= 2))  # noqa: E731 — request words longer than two characters are taken regardless of part of speech ('数数' gets tagged ADJ). '、' joins modifiers (戴眼镜、背双肩包的)

            def np_break(j):                                       # '蓝色的车 和 红色的卡车' — a 和 after a noun joins nouns, not modifiers
                if doc[j].text not in ZH_COORD or j < 1 or doc[j - 1].pos_ not in ("NOUN", "PROPN"):
                    return False
                p = doc[j - 1]
                return p in all_tg or j < 2 or doc[j - 2].text == "的" or stop(doc[j - 2]) or _is_counter(L, doc[j - 2]) or doc[j - 2].pos_ in ("DET", "NUM")
            headless = len(tg) == 1 and doc[lo_i].text == "的"
            de_i = lo_i if headless else (lo_i - 1 if lo_i >= 2 and doc[lo_i - 1].text == "的" else None)
            if de_i is not None and de_i >= 1:
                j = de_i - 1
                while j >= 0 and de_i - j <= MAX_BACK and not stop(doc[j]) and not np_break(j) and doc[j] not in all_tg:
                    j -= 1
                segs = _zh_clean([doc[k] for k in range(j + 1, de_i)], tg)
            for span in (segs if de_i is not None and de_i >= 1 else ()):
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
        if L == "zh" and not (len(tg) == 1 and doc[lo_i].text == "的"):
            first = doc[lo_i]
            if how == "name" and len(tg) == 1 and first.text.lower() not in names and len(first.text) >= 2 and first.text[0] in ZH_COLOR and first.text[1:].lower() in names:
                add(text[first.idx:first.idx + 1])                 # '红车' · '黑狗' — a one-character color fused with the noun into one word (can be split only when the noun is known)
            # before the target: skipping quantity words and demonstratives, is there '有' or '几/多少/哪些'?
            j, q = lo_i - 1, False
            while j >= 0 and (_is_counter(L, doc[j]) or doc[j].pos_ in ("NUM", "DET") or doc[j].text in HOWMANY[L]):
                q = q or doc[j].text in HOWMANY[L] or doc[j].text[:1] == "几" or doc[j].text[:2] in ("哪些", "哪几")
                j -= 1
            ex = (j >= 0 and doc[j].text in ZH_EXIST_HEAD) or first.text == "有人"
            # '<reference noun> + 旁边/下面/后面 … (有) (几个) <target>' — a position relative to something in the scene
            k = j - 1 if (j >= 0 and doc[j].text in ZH_EXIST_HEAD) else j
            while k >= 0 and (doc[k].text in ZH_EXIST_HEAD or doc[k].text in HERE[L]):
                k -= 1
            if (q or ex) and k >= 1 and doc[k].text in ZH_REL_LOC and doc[k - 1].pos_ in ("NOUN", "PROPN") and not _is_medium(L, doc[k - 1]) and doc[k - 1] not in all_tg and not asks_what:
                add(text[doc[k - 1].idx:doc[k].idx + len(doc[k].text)])
            # pivotal and predicative forms by word order: '有几只狗 [在跑]' · '有没有车 [停在消防通道上]' · '几个人 [坐着]' · '有几辆车是 [红色] 的' — the parser attaches the predicate to the wrong place
            k0 = hi_i + 1
            if not (q or ex):                                      # '<target> (里) (有) 几个 [戴眼镜]' · '车有几辆是 [红色] 的' — the quantity comes after the target
                k = hi_i + 1
                while k < len(doc) and (doc[k].text in ZH_LOC or doc[k].text in ZH_EXIST_HEAD or doc[k].text in ("一共", "总共", "大概", "都", "还")):
                    k += 1
                if k < len(doc) and (doc[k].text in HOWMANY[L] or (doc[k].pos_ == "NUM" and doc[k].text[:1] == "几")):
                    k += 1
                    while k < len(doc) and (_d(doc[k]) == "mark:clf" or (_is_counter(L, doc[k]) and doc[k].text not in HOWMANY[L])):
                        k += 1
                    q, k0 = True, k
            if (q or ex) and not asks_what:
                rest, k = [], k0
                while k < len(doc) and k <= k0 + MAX_BACK:
                    t = doc[k]
                    if t.pos_ == "PUNCT" or t.is_space or (k > 0 and doc[k - 1].whitespace_) or t.text in ZH_QPART or t.text in HOWMANY[L] or (t.pos_ == "NUM" and t.text[:1] == "几") or t in all_tg or t.text in POLITE[L]:
                        break                                      # the clause ended — punctuation · a space · a final particle (吗 · 呢) · the next question (多少) · a greeting (谢谢)
                    rest.append(t)
                    k += 1
                while rest and rest[-1].text in ("没", "没有", "不", "否", "了", "的", "有"):
                    rest.pop()                                     # the tail of '有摩托车没' · the 的 of 是…的
                if rest and (rest[0].text in ZH_COORD or rest[0].text == "的"):
                    rest = []                                      # '有几只猫 和 狗' — it joins nouns
                while rest and (rest[0].text == "是" or rest[0].text in HERE[L]):
                    rest = rest[1:]
                if any(_is_medium(L, t) and (_zh_medloc_end(rest, i) >= 0 or (i + 1 < len(rest) and rest[i + 1].text == "的")) for i, t in enumerate(rest)):
                    rest = []                                      # '… 在视频的前半段' · '… 在这张照片上' — they talk about the video
                if re.match(r"^.?(经过|路过|过去|过来|过)$", "".join(t.text for t in rest if t.text != "了")):
                    rest = []                                      # '… 开过去了' · '… 走过' — saying it passed across the screen is the same as 'appeared'
                body = [t for t in rest if _d(t) != "nmod:tmod"]   # time nouns (今天 · 刚才) are not content
                if body and not _empty(L, type("X", (), {"subtree": body, "children": []})(), tg):
                    add(_phrase(L, doc, text, rest, tg))
        for h in heads:
            v = h.head
            if L == "ja" and _d(h) == "nmod" and _in(L, v, COUNT_NOUN) and v.i > h.i:      # '並んでいる客の人数' — the modifier got attached to '人数'
                for c in v.children:
                    if c not in tg and c.i < lo_i and _d(c) in ("acl", "amod") and not _empty(L, c, tg):
                        add(_phrase(L, doc, text, list(c.subtree), tg))
            if L == "en" and _d(h) == "nsubj" and _d(v) in ("ccomp", "xcomp") and v.pos_ == "VERB" and _in(L, v.head, ASK) and not _in(L, v, ASK) and not _in(L, v, EXIST) and not asks_what:
                body = [k for k in v.subtree if k not in tg and not any(a in tg for a in k.ancestors)]    # 'show me people wearing hats' — the parser read it as a clause
                fake = type("X", (), {"subtree": body, "children": []})()
                if body and not _empty(L, fake, tg):
                    add(_phrase(L, doc, text, body, tg))
            # prepositional phrases hanging off the predicate: 'Find the child in the striped shirt' · 'Посчитай рабочих без касок' — the parser attached them to the predicate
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
            # predicative form: the target that 'how many' applies to is the subject and the predicate is not of the 'there is/find' kind — 'How many cars are parked?' · 'Сколько столиков свободно?' · '有几辆车停着?' · '車は何台止まっていますか'
            part = None
            if L == "en" and _d(h) == "pobj" and h.head.text.lower() == "of" and h.head.head.text.lower() in PARTITIVE["en"]:
                part = h.head.head                                  # 'how many of the chairs are empty' — what sits in the subject slot is many
            subj = part or h
            pred = subj.head
            if L == "ja" and _d(h) == "nmod" and h.head.text in ("うち", "中", "内", "なか"):
                subj, pred = h.head, h.head.head                    # '車のうち、ライトがついているのは何台'
            quantified = part is not None or _asked(L, h) or (L == "ja" and subj != h) or (L == "en" and any(c.text.lower() in ("which", "any") for c in subj.children) or subj.text.lower() in ("which", "any"))
            if pred == subj or not quantified or asks_what:
                continue
            if _d(subj) not in ("nsubj", "nsubjpass", "nsubj:pass", "obl", "dep", "csubj") and not (L == "ja" and subj != h):
                continue
            comp = [pred]
            if L == "en" and _lem(pred) == "be":                    # 'are empty' · 'are on the shelf'
                comp = [k for k in pred.children if _d(k) in ("acomp", "attr", "prep", "advmod") and k != subj and k.pos_ in ("ADJ", "VERB", "ADP", "NOUN")]
            for p in comp:
                if p.pos_ not in ("VERB", "ADJ", "ADV", "ADP", "NOUN") or (p.pos_ == "NOUN" and L != "ja"):
                    continue
                if p == pred and (_in(L, p, ASK) or _in(L, p, EXIST) or _in(L, p, QUANT) or _is_counter(L, p)):
                    continue
                inner, under_cnt = _under(p, lambda a: a in tg), _under(p, lambda a: _is_counter(L, a))
                body = [k for k in p.subtree if k != subj and not subj.is_ancestor(k) and k not in tg and k.i not in inner
                        and _d(k) not in ("aux", "auxpass", "aux:pass", "cop", "expl", "mark", "discourse", "intj", "punct") and not _d(k).startswith("nummod") and k.pos_ not in ("AUX", "PUNCT", "PART") or k == p]
                body = [k for k in body if not (_is_counter(L, k) or k.text.lower() in HOWMANY[L] or k.i in under_cnt)]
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
    """The text to feed to the analysis — fixes the character that the traditional → simplified conversion leaves alone (著). The length stays the same"""
    return _zh_norm(text)
