"""Mapping TaskSpec attribute conditions → domain attribute groups (CLIP zero-shot).

- The verdict vocabulary is the groups · labels of the domain (`scenarios/urban_street.json`) — the same prompt templates · regions · head gate as the search runner.
- **Attributes · values outside the vocabulary are not swapped for a broader meaning** (requirement: "when beanie/leather is unsupported, do not silently substitute a broader meaning").
  Beanie · leather have dedicated groups (headwear_style · outerwear_material) — they are not judged as 'hat (hat or cap)' · 'jacket' instead.
  Examples outside the vocabulary: headwear.type=fedora → value_not_supported, bottom.material → attribute_not_supported.
- Things that are not people · vehicles (target "object") are judged on color only: the template of group 'color' holds the object's name ("a photo of a {} tumbler").
- One condition may need several groups: outerwear color = (outerwear is a jacket · coat) AND (upper-body color), hat color = (wears a hat) AND (hat color). Combined with a three-valued all.
- Three values of a group verdict: top label = the target and probability ≥ threshold → true / another label is top with probability ≥ threshold → false / otherwise (not confident) → unknown.
"""
from __future__ import annotations

import re

from . import i18n, langdata

# The Korean words the vocabulary reads are data: tasks/lang/ko/attributes.json, glosses in tasks/lang/ko/attributes.md.
# Word sets that mix languages keep their English part in tasks/lang/en/attributes.json and are joined here; tables whose order matters are kept whole.
_KO = langdata.load("ko", "attributes")
_EN = langdata.load("en", "attributes")

# color word → color name: Korean color words, plus the English spellings 'grey' · 'blonde' kept in their place (readers rely on the order)
COLOR = _KO["color"]

# target → canonical attribute → (rule that builds the part list). part = {"group", "label", "negate"}
# value dictionary: normalized value → group label
VALUES = _KO["values"]                             # group → {word (English or Korean, in the table's order) → label}

# canonical attribute names and aliases (role name prefixes are stripped before lookup)
ALIASES = {
    "person": {
        "top.color": ["top.color", "top_color", "upper.color", "upper_body.color", "shirt.color", "clothing.color", "clothes.color", "upper"],
        "bottom.color": ["bottom.color", "bottom_color", "lower.color", "lower_body.color", "pants.color", "trousers.color"],
        "hair.color": ["hair.color", "hair", "hair_color"],
        "headwear.type": ["headwear.type", "headwear", "hat.type", "hat", "head.type", "headgear"],
        "headwear.color": ["headwear.color", "hat.color", "cap.color", "helmet.color", "headwear_color"],
        "outerwear.type": ["outerwear.type", "outerwear", "jacket.type", "top.type", "upper.type", "clothing.type"],
        "outerwear.color": ["outerwear.color", "jacket.color", "coat.color"],
        "outerwear.material": ["outerwear.material", "outerwear_material", "jacket.material", "coat.material", "top.material", "upper.material",
                               "material", "clothing.material"],
        "eyewear": ["eyewear", "eyewear.type", "glasses"],
        "bag": ["bag", "bag.type", "carry", "carrying", "carried"],
        "gender": ["gender", "sex"],
    },
    "vehicle": {
        "color": ["color", "body.color", "vehicle.color", "car.color", "paint", "paint.color", "colour"],
        "body_type": ["body_type", "body.type", "type", "vehicle.type", "car.type", "shape", "class"],
        "taxi": ["taxi", "is_taxi", "taxi.status"],
        "emergency": ["emergency", "emergency.type", "service.type", "emergency_vehicle"],
    },
    "object": {
        "color": ["color", "colour", "object.color", "body.color", "paint", "paint.color"],
    },
}
OBJECT_COLORS = ["red", "orange", "yellow", "green", "blue", "purple", "pink", "brown", "black", "white", "gray", "silver"]


def object_groups(noun: str) -> dict:
    """Attribute groups for things that are not people · vehicles (just color for now). The object's name goes into the template — "a photo of a pink tumbler".
    noun is an English noun checked by the planner (letters · spaces · hyphens). There is no calibration table, so verdicts stay 'unmeasured'."""
    noun = re.sub(r"[^A-Za-z \-]", "", str(noun or "")).strip() or "object"
    return {"color": {"region": "full", "template": "a photo of a {} " + noun, "labels": list(OBJECT_COLORS), "min_prob": 0.5}}
TARGET_OF_CONCEPT = {"person": "person", "vehicle": "vehicle", "car": "vehicle", "truck": "vehicle", "bus": "vehicle", "motorbike": "vehicle"}


def _norm(s) -> str:
    if isinstance(s, bool):
        return "true" if s else "false"
    return re.sub(r"\s+", " ", str(s).strip().lower())


# ── attributes outside the vocabulary = 'free-text phrases' ──
# No verdict is made. CLIP only ranks the targets by similarity to the phrase; whether they match is decided by the confirmation stage (human · local VLM · external VLM).
# Basis: judging 15 free-text phrases with CLIP zero-shot on 10,000 person crops (PA-100K), only 1 exceeded the target precision (0.85)
# (for rain boots · child · checked shirt, only 1–4% of the 'true' calls were right). So CLIP's values are used only for ordering, never for counting.
FREE_REASON = "needs_confirmation"                 # reason code of the result item — unknown until confirmed
FREE_VALUE_MAX = 80
_FREE_OK = re.compile(r"^[a-z0-9][a-z0-9 ,.'/&+-]*$")
# attribute names that narrow the kind are not accepted as free-text phrases — given as the target name (concept), open-vocabulary detection finds that kind directly (the planner says so)
KIND_ATTRS = tuple(_EN["kind_attrs"]) + tuple(_KO["kind_attrs"])   # English names first, then the Korean ones (breed · kind · car model …)


def is_kind_attr(attribute, role_ids=()) -> bool:
    """Is this an attribute name that narrows the target's kind (breed · type …). A type attached to a part of the target, like 'headwear.type', is not — only the target name · role name may precede it."""
    a = _norm(attribute)
    for pre in (*(str(r).lower() + "." for r in role_ids), "person.", "vehicle.", "car.", "people.", "object."):
        if a.startswith(pre):
            a = a[len(pre):]
    return a in KIND_ATTRS


# ── word tables for free-text phrases ──
# action words that follow the target in a sentence (a value or attribute name starting with one reads as "<target> <word> …")
_FREE_VERBS = {"wearing", "holding", "carrying", "riding", "sitting", "standing", "lying", "walking", "running", "using", "pushing", "pulling",
               "looking", "eating", "drinking", "talking", "smoking", "sleeping", "kneeling", "crouching", "jumping", "waving", "pointing", "reading",
               "driving", "cycling", "playing", "working", "leaning", "bending", "falling", "watching", "fighting", "dancing", "singing", "swimming",
               "climbing", "crying", "laughing", "smiling", "waiting", "cooking", "writing", "following", "hugging", "feeding", "helping", "hitting",
               "kissing", "chasing", "touching", "lifting", "throwing", "catching", "kicking", "opening", "closing", "cleaning", "loading", "flying",
               "moving", "burning", "barking", "facing", "entering", "leaving", "queuing", "shopping", "typing", "texting", "calling"}
# actions that take an object after them — when given only as true · false without a value, 'something' is appended (holding = none → negation of 'holding something')
_FREE_TRANSITIVE = {"wearing", "holding", "carrying", "riding", "using", "pushing", "pulling", "eating", "drinking", "reading", "watching", "following",
                    "hugging", "feeding", "helping", "hitting", "kissing", "chasing", "touching", "lifting", "throwing", "catching", "kicking"}
# words read as actions even for non-person targets — other -ing words are often nouns on things (the writing of a sign · the painting of a wall · the smoking of a sign)
_OBJECT_VERBS = {"carrying", "pulling", "pushing", "holding", "moving", "flying", "burning", "falling", "facing", "entering", "leaving", "barking",
                 "chasing", "running", "walking", "sitting", "standing", "lying", "sleeping", "eating", "drinking", "swimming", "jumping", "wearing",
                 "waving", "riding", "following", "climbing", "playing", "fighting", "looking", "waiting"}
_LITERAL_ATTRS = {"text", "label", "name", "word", "words", "content", "contents", "writing", "lettering", "caption", "number", "value", "title", "brand"}   # the value is literal text (no · none included)
_GARMENT_STOP = {"missing", "off", "removed", "absent", "lost", "none", "unknown", "on", "up", "down", "holding", "wearing", "worn"}   # not words that describe a garment
_FREE_PARTICIPLE = {"accompanied", "followed", "surrounded", "covered", "filled", "attached", "connected", "tied", "chained"}   # + preposition: accompanied_by = child
_FREE_PREP = {"with", "without", "in", "on", "at", "near", "by", "from", "under", "over", "behind", "beside", "inside", "outside", "into", "onto",
              "to", "of", "for", "who", "that"}
_FREE_ADV = {"down", "up", "alone", "together", "away", "back", "a", "an", "the", "no"}       # words that follow an action word without an article
# one-word modifiers stating the target's state (when they come as attribute names with true · false values: parked = true → "vehicle that is parked")
_FREE_ADJ = {"open", "closed", "empty", "full", "wet", "dry", "dirty", "clean", "broken", "visible", "lit", "pregnant", "bald", "barefoot", "drunk",
             "asleep", "awake", "alone", "present", "male", "female", "tall", "short", "old", "young", "new", "flat", "loose", "tight", "sick",
             "dead", "alive", "naked", "blind", "deaf", "happy", "sad", "angry", "on", "off", "elderly", "homeless", "injured", "wounded", "seated",
             "handcuffed", "masked", "hooded", "bearded", "tattooed", "dressed", "parked", "occupied", "damaged", "dented", "cracked", "locked",
             "unlocked", "folded", "stacked", "tilted", "fallen", "disabled", "checked", "selected", "highlighted", "muted", "busy", "crowded"}
# names for what the target 'has' (when they come as attribute names with true · false values: helmet = true → "person with a helmet"). Anything outside the list falls back to the safe default form
_FREE_HAS = {"helmet", "hat", "cap", "mask", "glasses", "sunglasses", "beard", "mustache", "moustache", "tattoo", "backpack", "bag", "handbag", "umbrella",
             "phone", "cane", "crutches", "wheelchair", "stroller", "leash", "collar", "logo", "sticker", "rack", "trailer", "flag", "siren", "badge",
             "lanyard", "uniform", "vest", "jacket", "coat", "scarf", "gloves", "tie", "belt", "watch", "earrings", "necklace", "ponytail", "hood",
             "footwear", "shoes", "boots", "socks", "luggage", "suitcase", "basket", "cart", "box", "bottle", "cup", "book", "laptop", "camera",
             "headphones", "earphones", "lights", "headlights", "wheels", "spoiler", "sunroof", "muzzle", "harness", "saddle", "tag", "ribbon"}
# attire: group names (the value is the garment — footwear = rain boots) and names of a single garment (the value describes that garment — coat = red)
_GARMENT_GROUP = {"top": "top", "bottom": "pants", "outerwear": "jacket", "headwear": "hat", "footwear": "shoes", "bag": "bag", "eyewear": "glasses",
                  "accessory": "accessory", "accessories": "accessory", "clothing": "clothes", "clothes": "clothes", "wear": "clothes"}
_GARMENT_WORDS = {"hat", "cap", "mask", "uniform", "jacket", "coat", "pants", "trousers", "jeans", "shorts", "skirt", "dress", "shirt", "sweater",
                  "hoodie", "glasses", "sunglasses", "helmet", "vest", "tie", "belt", "scarf", "gloves", "shoes", "sneakers", "socks", "boots",
                  "sandals", "watch", "backpack", "bag", "suit"}
_FREE_DETAIL = {"pattern", "material", "style", "length", "print", "texture", "fit", "condition", "color", "colour"}   # attributes describing a garment: shoes.color red → red shoes
_FREE_ITEM = {"type", "kind", "name", "item"}                       # the value is the garment's name: headwear.type fedora
_FREE_SELF = {"age", "role", "occupation", "job", "profession", "description", "identity", "group", "who"}   # attributes saying what the target (person) itself is
_DIRECT_PERSON = {"state", "condition", "status", "posture", "pose", "action", "activity", "behavior", "behaviour", "expression", "emotion", "mood"}   # person who is …
_DIRECT_OBJECT = {"state", "condition", "status", "appearance", "description", "size", "shape", "age", "material", "pattern", "texture", "style",
                  "look", "color", "colour"}                        # … box (the value describes the target directly)
# English words that refer to people (checked in target names) — free-text phrases about people sit behind a settings switch (off by default).
# **Only clear cases count as people** (casting wide treated things like 'mens running shoes' · 'gingerbread man' · 'vacuum cleaner' as people, so
# requests looking for things were rejected or turned into person searches). Missed words go to open-vocabulary detection as before — on the free-text side, at run time it is guarded once more by whether the actual target looks like a person
# (worker.b_attribute_phrase). The list cannot be complete (recorded as a limitation in the contract document).
PERSON_NOUNS = {
    "person", "people", "human", "man", "men", "woman", "women", "boy", "girl", "child", "children", "kid", "baby", "infant", "toddler", "teenager",
    "teen", "adult", "elder", "elderly", "senior", "lady", "gentleman", "guy", "male", "female", "worker", "officer", "policeman", "policewoman", "cop",
    "police", "rider", "cyclist", "biker", "motorcyclist", "pedestrian", "passenger", "customer", "shopper", "employee", "clerk",
    "cashier", "waiter", "waitress", "chef", "cook", "nurse", "doctor", "dentist", "surgeon", "patient", "student", "teacher", "professor", "athlete",
    "referee", "swimmer", "jogger", "skateboarder", "firefighter", "fireman", "courier", "tourist", "visitor", "guest", "bystander", "spectator",
    "audience", "protester", "crowd", "skier", "surfer", "skater", "hiker", "farmer", "fisherman", "mechanic", "engineer", "scientist", "painter",
    "janitor", "vendor", "seller", "lifeguard", "paramedic", "astronaut", "clown", "cowboy",
    "mother", "father", "mom", "mum", "dad", "parent", "grandmother", "grandfather", "grandma", "grandpa", "grandparent", "grandchild", "grandson",
    "granddaughter", "son", "daughter", "brother", "sister", "uncle", "aunt", "husband", "wife", "boyfriend", "girlfriend", "bride", "groom", "couple",
    "family", "friend", "neighbor", "stranger", "newborn", "schoolgirl", "schoolboy", "youth", "folks", "someone", "somebody", "anyone", "everyone",
    "individual", "monk", "nun", "priest", "thief", "burglar", "robber", "intruder", "suspect", "victim", "criminal",
    "prisoner", "beggar", "homeless", "refugee", "immigrant", "foreigner", "citizen", "resident", "tenant", "owner", "boss", "secretary",
    "businessman", "businesswoman", "salesman", "saleswoman", "deliveryman", "postman", "mailman", "workman", "craftsman", "sportsman", "cameraman",
    "dancer", "singer", "musician", "actor", "actress", "performer", "artist", "photographer", "reporter", "journalist", "politician",
    "pilot", "sailor", "captain", "crew", "attendant", "porter", "maid", "nanny", "babysitter", "caregiver", "volunteer", "member", "bodyguard",
    "soldier", "manager",
}
# plurals that are names of things (joggers = trousers · runners = sneakers · mums = chrysanthemums) — not treated as person words
_PLURAL_THINGS = {"joggers", "runners", "mums", "sliders", "loafers", "trainers", "boxers", "jumpers"}
# words that may precede a person word (closed list). If a word outside the list precedes it, it is not treated as a person — 'gingerbread man' · 'iron man' · 'game boy' · 'honda pilot' · 'font family'.
_PERSON_MODS = {
    "a", "an", "the", "two", "three", "four", "five", "several", "many", "some",
    "old", "young", "elderly", "little", "tall", "short", "fat", "thin", "slim", "bald", "blonde", "blond", "injured", "drunk", "homeless", "naked",
    "uniformed", "armed", "masked", "hooded", "male", "female", "adult", "teen", "teenage", "senior", "junior", "middle", "aged", "pregnant", "disabled",
    "blind", "deaf", "sick", "dead", "sleeping", "crying", "smiling", "running", "walking", "standing", "sitting", "lying", "dancing", "working", "kneeling",
    # preceding words naming a workplace · role (only before clear person words: construction worker · delivery man · office worker). Vehicle · place names are not included ('subway surfers')
    "delivery", "construction", "office", "factory", "security", "school", "shop", "store", "hotel", "hospital", "restaurant", "farm",
    "postal", "mail", "medical", "military", "army", "navy", "fire", "rescue", "sales", "cleaning", "maintenance", "warehouse",
}
# words that can be a person or a thing — a person only when used alone or after one of the preceding words set per word ('vacuum cleaner' · 'record player' · 'mouth guard' · 'table runner' ·
# 'golf driver' · 'toy soldier' · 'task manager' · 'window cleaner' · 'car guard' are things or cannot be told apart → not treated as people)
_AGENT_BASIC = {"a", "an", "the", "old", "young", "elderly", "male", "female"}
AGENT_NOUNS = {
    "driver": {"bus", "taxi", "cab", "truck", "lorry", "train", "tram", "delivery", "ambulance", "forklift", "crane", "tractor", "race", "racing"},
    "guard": {"security", "prison", "police", "army", "armed"},
    "player": {"football", "soccer", "basketball", "baseball", "tennis", "hockey", "volleyball", "rugby", "cricket", "badminton", "chess"},
    "cleaner": {"office", "school", "hotel", "hospital"},
    "runner": {"marathon", "relay"},
    "builder": {"construction", "house"},
    "conductor": {"bus", "train", "tram", "orchestra"},
    "staff": {"hotel", "hospital", "office", "school", "store", "shop", "security", "medical", "cleaning", "kitchen"},
}
# words right after a person word that describe that person. If a thing's name follows right after, it is a thing ('kids running shoes' · 'baby sleeping bag' · 'man eating plant').
_AFTER_VERB = _FREE_VERBS | {"queuing", "shopping", "typing", "texting", "calling", "begging", "stealing", "kissing", "hugging", "injured", "dressed",
                             "seated", "masked", "wounded", "tattooed", "bearded", "hooded", "handcuffed", "undressed", "naked", "drunk"}
_AFTER_END = {"down", "up", "alone", "together", "asleep", "awake", "outside", "inside", "nearby", "away"}      # accepted only at the end of the name ('man down alarm' is a thing)
_AFTER_NEXT = {"a", "an", "the", "his", "her", "their", "on", "in", "at", "with", "to", "up", "down", "over", "near", "by", "into", "through", "across",
               "along", "behind", "under", "beside", "alone", "together", "away", "outside", "inside"}             # words that may follow an action word (articles · prepositions · adverbs)
_PERSON_PREP = {"with", "without", "in", "on", "at", "near", "by", "from", "under", "behind", "beside", "wearing", "holding", "carrying", "riding", "who", "that"}
# a name ending in one of these words is a thing ('baby on board sign' · 'staff only door' · 'men at work sign')
_THING_HEADS = {"sign", "sticker", "plaque", "poster", "certificate", "logo", "icon", "label", "symbol", "badge", "banner", "board", "notice", "decal",
                "door", "room", "area", "zone", "lane", "seat", "button", "light", "alarm", "card", "list", "book", "toy", "doll", "figure", "statue"}
_THING_IDIOMS = {("at", "work"), ("at", "play"), ("on", "duty"), ("on", "call"), ("in", "training"), ("on", "board"), ("in", "isolation"), ("in", "road"),
                 ("in", "law"), ("on", "demand")}
_DETERMINERS = {"a", "an", "the", "his", "her", "their"}
# '<group · part> of <person>' — judged by the latter part (group of people · face of a woman). Other '<person> of …' forms (employee of the month · family of ducks) are not treated as people.
_OF_HEADS = {"group", "groups", "lot", "lots", "pair", "pairs", "line", "bunch", "team", "crowd", "couple", "family", "number", "row", "queue",
             "face", "faces", "hand", "hands", "back", "head", "photo", "picture", "image", "portrait", "silhouette", "shadow"}
_PERSON_ADJ = {"elderly", "homeless", "male", "female"}             # person words used as modifiers — in sentences, person is appended after them
# human body parts — as target names they are searched like things ('how many faces do you see?' — examples: tasks/lang/ko/attributes.md), but a free-text phrase attached to them is a phrase about a person (asks for the switch)
BODY_PARTS = {"face", "head", "hair", "hand", "arm", "leg", "foot", "feet", "body", "eye", "skin", "beard", "mustache", "moustache", "tattoo",
              "mouth", "nose", "ear", "lip", "tooth", "teeth", "finger", "neck", "shoulder", "knee"}
_BODY_MODS = {"a", "an", "the", "human", "left", "right", "bare", "both", "upper", "lower", "whole", "full"}


def _person_word(w: str) -> str | None:
    """If a single word is a person word, the word from the list (plural to singular: babies → baby, policemen → policeman). Words that can be a person or a thing (AGENT_NOUNS) are returned too."""
    if w in _PLURAL_THINGS:
        return None
    for c in (w, w[:-1] if w.endswith("s") else w, w[:-2] if w.endswith(("ses", "xes", "ches", "shes")) else w, w[:-3] + "y" if w.endswith("ies") else w,
              w[:-3] + "man" if w.endswith("men") else w):                 # '-es' is stripped only in forms like waitresses ('manes' is not read as man)
        if c in PERSON_NOUNS or c in AGENT_NOUNS:
            return c
    return None


def person_noun_in(concept: str) -> str | None:
    """If the target name **clearly** refers to a person, returns that person word. Otherwise None.
    Person:  old woman · police officer · delivery workers · bus driver · person lying down · man riding a bike · man with a red hat · group of people
    Not:     baby stroller · woman's bag · vacuum cleaner · golf driver · gingerbread man · game boy · kids running shoes · baby on board sign · family of ducks
    Rule: [preceding word (closed list)]* + person word + (end | adverb at the end | action word + (end | article · preposition · adverb …) | prepositional phrase). If a preceding word is outside the list, or a thing's name follows right after, it is not a person.
    It errs on the side of 'missing a person' — mistaking a thing for a person would reject requests looking for things or turn them into person searches."""
    c = _norm(concept)
    if not c or not c.isascii():
        return None
    words = re.findall(r"[a-z]+", re.sub(r"'s\b", " ", c))
    if not words:
        return None
    if "of" in words[1:]:                                           # only '<group · part> of <person>' is judged by the latter part
        k = words.index("of")
        head = [w for w in words[:k] if w not in ("a", "an", "the")]
        return person_noun_in(" ".join(words[k + 1:])) if len(head) == 1 and head[0] in _OF_HEADS else None
    contexts = set().union(*AGENT_NOUNS.values())

    def pw(k: int):                                                 # the k-th word if it is a person word. 'runners' (sneakers) is a person only after a set preceding word ('marathon runners')
        w = words[k]
        if w in _PLURAL_THINGS:
            return w[:-1] if k > 0 and words[k - 1] in AGENT_NOUNS.get(w[:-1], ()) else None
        return _person_word(w)

    i, last = 0, None
    while i < len(words):                                           # from the front: while preceding words · person words continue — the last person word among them is the head
        w = words[i]
        if pw(i):
            last = i
        elif w not in _PERSON_MODS and w not in contexts:
            break
        i += 1
    if last is None:
        return None
    word, before, rest = pw(last), words[:last], words[last + 1:]
    if word in AGENT_NOUNS:                                         # at least one of the set preceding words is required — alone ('runner' = carpet runner · 'driver' = golf club) or with only person words before it ('mens driver' · 'baby guard') does not count
        ctx = AGENT_NOUNS[word]
        if not any(w in ctx for w in before) or not all(w in _AGENT_BASIC or w in ctx or _person_word(w) in PERSON_NOUNS for w in before):
            return None
    elif not all(w in _PERSON_MODS or _person_word(w) for w in before):
        return None
    if not rest:
        return word
    if tuple(rest[:2]) in _THING_IDIOMS or (words[-1] in _THING_HEADS and not set(rest) & _DETERMINERS):   # 'man holding a sign' is a person (there is an article)
        return None                                                 # 'baby on board sign' · 'men at work'
    r0 = rest[0]
    if r0 in _AFTER_END:
        return word if len(rest) == 1 else None                     # 'woman alone' — 'man down alarm' is a thing
    if r0 in _AFTER_VERB:
        return word if len(rest) == 1 or rest[1] in _AFTER_NEXT else None   # 'man riding a bike' — 'kids running shoes' is a thing
    if r0 in _PERSON_PREP:
        return word if len(rest) >= 2 else None                     # 'man with a red hat' — 'doctor who' is not
    return None                                                     # a thing's name follows ('baby stroller')


def is_person_target(concept_key: str, concept: str = "") -> bool:
    """Is this role a person — a target that uses the person vocabulary (person), or a target name made of words referring to a person"""
    return TARGET_OF_CONCEPT.get(_norm(concept_key)) == "person" or person_noun_in(concept_key) is not None or person_noun_in(concept) is not None


def body_part_in(concept: str) -> bool:
    """Is the target name a human body part ('face' · 'human hand') — not a person word, but attaching a modifier makes it a phrase about a person.
    If another noun precedes it, it is a part of a thing · animal ('clock face' · 'chair leg' · 'dog face')."""
    words = re.findall(r"[a-z]+", _norm(concept))
    if not words or not (words[-1] in BODY_PARTS or (words[-1].endswith("s") and words[-1][:-1] in BODY_PARTS)
                         or (words[-1].endswith("ies") and words[-1][:-3] + "y" in BODY_PARTS)):
        return False
    return all(w in _BODY_MODS or _person_word(w) in PERSON_NOUNS for w in words[:-1])


_FREE_TRUE = {"true", "yes"}
_FREE_FALSE = set(_EN["_free_false"]) | set(_KO["_free_false"])   # false · no · none and the Korean word for 'none'
# values read as true · false only for attributes about a person's attire · what they hold (helmet = not wearing · footwear = barefoot · holding = nothing).
# for other attributes they are plain values — car + wheel = missing is 'a car with a wheel missing', not 'a car without wheels'
_FREE_TRUE_WEAR = {"present", "wearing", "worn"}
_FREE_FALSE_WEAR = {"nothing", "absent", "not present", "not wearing", "not worn", "without", "barefoot"}
_UNCOUNT = {"footwear", "headwear", "eyewear", "outerwear", "clothing", "clothes", "luggage", "jewelry", "makeup", "hair", "denim", "leather", "fur", "cargo",
            "something"}
_PLAIN_NOUN = {"tvmonitor": "tv monitor", "pottedplant": "potted plant", "diningtable": "dining table", "aeroplane": "airplane", "motorbike": "motorcycle"}


def phrase_noun(concept_key: str, noun: str) -> str:
    """The target name to put into a free-text phrase — uses the target as the request named it (vehicle for vehicles). Using the detection class's first name (car) would ask a truck 'is this a parked car'."""
    k = _norm(concept_key)
    k = k if re.fullmatch(r"[a-z][a-z \-]{0,40}", k) else _norm(noun)
    return _PLAIN_NOUN.get(k, k)


def _a(np: str) -> str:
    """a/an before an English noun phrase — not added if there is already an article · quantity, or the last word is plural (pants · boots · glasses) · uncountable"""
    words = np.split()
    if (words[0] in ("a", "an", "the", "no", "some", "two", "three", "his", "her", "their", "its", "my", "your")
            or (words[-1].endswith("s") and not words[-1].endswith(("ss", "us")))
            or words[-1] in _UNCOUNT):
        return np
    return f"{'an' if np[0] in 'aeiou' else 'a'} {np}"


def domain_target(concept_key: str) -> bool:
    """Is this target name a target of an installed domain (other than the curated one) — targets judged by domain vocabulary, like worker · forklift"""
    import domains as _domains
    for name in _domain_names():
        if name == CURATED_DOMAIN:
            continue
        try:
            if _domain_targets(_domains.load(name), concept_key):
                return True
        except Exception:                                            # noqa: BLE001
            continue
    return False


def _problem(code: str, msg, **more) -> dict:
    """One reason an attribute condition could not be resolved: message is the text in the server's language (what records · tests see), msg is the id and values (the planner renders it in the requested language)"""
    return {"code": code, "message": msg.text(i18n.DEFAULT), "msg": msg, **more}


def free_phrase(person: bool, noun: str, attribute, value) -> tuple[dict | None, dict | None]:
    """Attribute condition outside the vocabulary → ({"text": English sentence for CLIP, "claim": English sentence asked at confirmation, "phrase": the words describing the target, "negate", "person_phrase"}, None)
    or (None, reason). Accepts English only (letters · digits · spaces · a few symbols) — CLIP and the confirmation question are English. No translation (the interpreter LLM writes it in English).
    The sentence is used only for ranking and for asking confirmation — how it was built is written into the plan as is.

    **Never changes the condition's meaning**. So natural sentences are built only for **forms on closed lists**,
    and everything else falls back to the default form with the attribute name and value inserted as is: '<target> whose <attribute> is <value>' · for true · false, '<target> for which "<attribute>" is true'.
    The same meaning wins over natural English. Parts of speech are not guessed from word shape (-ing · -ed) — 'topping' · 'earring' are nouns.
    negate: the sentence is built in the affirmative, and True when the value is negative (false · none …) — the confirmation answer is flipped when carried over to the condition's value.
    person_phrase: the sentence says 'what kind of person the target is' (age = child · description = old woman) — a phrase about a person even if the target name is not a person."""
    noun = "person" if person else (re.sub(r"[^a-z \-]", "", _norm(noun)).strip() or "object")
    words = re.sub(r"\s+", " ", re.sub(r"[._]+", " ", _norm(attribute))).strip().split()
    # if the target's own name is prefixed, strip it (person.holding → holding · dog.collar.color → collar color). A prefix matching only one word of the name is not stripped —
    # for 'wine glass', wine.color is the color of the wine, not of the glass
    for own in ((["person"], ["people"]) if person else (noun.split(),)):
        if len(words) > len(own) and words[:len(own)] == own:
            words = words[len(own):]
            break
    prefix = words[0] if len(words) > 1 and words[0] in ("is", "are", "has", "have") else None            # is_running · has_backpack
    if prefix:
        words = words[1:]
    attr = " ".join(words)
    raw = "" if isinstance(value, bool) else re.sub(r"\s+", " ", _norm(value)).strip(" .,")
    verbs = _FREE_VERBS if person else _OBJECT_VERBS
    wearish = bool(words) and person and (words[0] in _GARMENT_GROUP or words[0] in _GARMENT_WORDS or (len(words) == 1 and words[0] in _FREE_TRANSITIVE))
    literal = bool(words) and words[-1] in _LITERAL_ATTRS
    truth = (value if isinstance(value, bool) else None if literal else True if raw in _FREE_TRUE else False if raw in _FREE_FALSE
             else True if wearish and len(words) == 1 and raw in _FREE_TRUE_WEAR else False if wearish and len(words) == 1 and raw in _FREE_FALSE_WEAR else None)
    v = attr if truth is not None else raw
    if not v or len(v) > FREE_VALUE_MAX or not _FREE_OK.match(v) or not attr or len(attr) > FREE_VALUE_MAX or not _FREE_OK.match(attr):
        return None, _problem("value_not_supported", i18n.Msg("attribute.free_phrase_needs_english", attribute=str(attribute), value=str(value), max_chars=str(FREE_VALUE_MAX)))
    w0, wl, vw = words[0], words[-1], v.split()
    v0, one = vw[0], len(words) == 1
    about_person = False
    if truth is not None:                                          # ── true · false · none: the phrase is in the attribute name ──
        if (prefix in (None, "has", "have") and wl in _FREE_HAS and len(words) <= 2 and w0 != "no" and w0 not in _FREE_VERBS and w0 not in _FREE_PREP
                and w0 not in ("a", "an", "the") and not _person_word(w0)):
            phrase = f"{noun} with {_a(attr)}"                     # helmet · has_backpack · roof rack
        elif w0 in verbs and prefix in (None, "is", "are"):        # wearing a mask · watching tv · is_running · holding(= none)
            phrase = f"{noun} {attr}" + (" something" if one and w0 in _FREE_TRANSITIVE else "")
        elif one and attr in _FREE_ADJ and prefix in (None, "is", "are"):   # parked · open · occupied · injured (has_fallen is not guessed)
            phrase = f"{noun} that is {attr}"
        elif w0 in ("with", "without", "in", "on", "at", "near", "under", "behind", "beside", "inside", "outside") and not one and prefix is None:
            phrase = f"{noun} {attr}"                              # with a cane · on a leash
        elif w0 == "no" and not one and wl in _FREE_HAS:
            phrase = f"{noun} with {attr}"                         # no_helmet = true → with no helmet
        else:                                                      # no guessing what it means: is_child · earring · turning · sealed
            phrase = f"{noun} for which '{' '.join(([prefix] if prefix else []) + words)}' is true"
    else:
        after = v0 in _FREE_PREP or v0 in verbs                    # the value starts with a preposition · action word — a form that attaches right after the target ('lying down' · 'with a flat tire')
        plain = v0.isalpha() and not after and v0 not in ("on", "off", "not", "no")   # the value is a modifier placed before the target (or garment) ('red' · 'striped')
        whose = f"{noun} whose {attr} is {v}"                      # the default form with the attribute name in it — the safest for meaning
        pn = person_noun_in(v)
        if prefix:
            phrase = f"{noun} whose {prefix} {attr} is {v}"        # starts with is_/has_ but the value is not true · false — no guessing
        elif one and w0 in verbs:                                  # holding = umbrella · sitting = on a bench · lying = down · looking = left
            bare = v0 in _FREE_PREP or v0 in _FREE_ADV or w0 not in _FREE_TRANSITIVE
            phrase = f"{noun} {attr} {v if bare else _a(v)}"
        elif len(words) >= 2 and wl in _FREE_PREP and (w0 in verbs or w0 in _FREE_PARTICIPLE) and all(w.isalpha() for w in words):
            phrase = f"{noun} {attr} {v if v0 in _FREE_PREP or v0 in _FREE_ADV else _a(v)}"   # talking.to = child · accompanied_by = child · standing.next.to = car
        elif one and w0 in ("on", "in", "with", "without", "at", "near", "under", "behind", "beside", "inside", "outside"):
            phrase = f"{noun} {attr} {v}"                          # on = fire · with = a cane
        elif person and (w0 in _GARMENT_GROUP or w0 in _GARMENT_WORDS):
            verb = "carrying" if w0 in ("bag", "backpack") else "wearing"
            group = w0 in _GARMENT_GROUP
            gname = _GARMENT_GROUP.get(w0, w0)
            item = vw[-1] in _GARMENT_WORDS or vw[-1] in _GARMENT_GROUP.values()      # the value ends with a garment name (rain boots · red dress)
            if len(words) == 2 and wl in _FREE_DETAIL and plain:    # shoes.color red → red shoes · top.pattern striped → a striped top
                phrase = f"person {verb} {_a(f'{v} {gname}')}"
            elif len(words) == 2 and wl in _FREE_ITEM and plain:    # headwear.type fedora → a fedora · hat.type cowboy → a cowboy hat
                phrase = f"person {verb} {_a(v if group or v.endswith(w0) else f'{v} {w0}')}"
            elif one and plain and item:                            # footwear = rain boots · hat = fedora hat · clothing = red dress
                phrase = f"person {verb} {_a(v)}"
            elif one and plain and not group and len(vw) == 1 and v not in _GARMENT_STOP:   # coat = red → a red coat · mask = surgical
                phrase = f"person {verb} {_a(f'{v} {w0}')}"
            else:                                                  # top = red · helmet = missing · outerwear.hood = up · glasses = on head · shirt.text = …
                phrase = whose
        elif one and attr in _FREE_SELF and pn and (person or noun == "object"):   # age = child · description = police officer — the words are the person
            phrase, about_person = (v if pn not in _PERSON_ADJ else f"{v} person"), True
        elif one and attr in _FREE_SELF and person and plain and len(vw) <= 2:   # description = tall → tall person
            phrase = f"{v} person"
        elif one and attr in _DIRECT_PERSON and person:            # posture = lying down · state = injured
            phrase = f"person {v}" if after else f"person who is {v}"
        elif one and attr in _DIRECT_OBJECT and not person and (after or plain):   # state = dented → dented box · state = with a flat tire
            simple = all(w.isalpha() and w not in _FREE_PREP and w not in _FREE_VERBS and not _person_word(w) for w in vw)   # only modifiers + the target name
            if after:
                phrase = f"{noun} {v}"
            elif re.search(rf"(?<![a-z]){re.escape(noun)}(?![a-z])", v):
                phrase = v if simple and v.endswith(noun) else whose   # 'police car' — 'person sitting on the chair' does not say what the chair is
            else:
                phrase = f"{v} {noun}" if simple else whose
        elif one and attr in _DIRECT_PERSON and not person and after:   # cow + posture = lying down
            phrase = f"{noun} {v}"
        else:                                                      # an attribute pointing to a part · property · relation of the target — its name goes into the sentence
            phrase = whose
    art = "an" if phrase[0] in "aeiou" else "a"
    return {"text": f"a photo of {art} {phrase}", "claim": f"this is {art} {phrase}", "phrase": phrase, "negate": truth is False,
            "person_phrase": about_person}, None


def canonical_attribute(target: str, attribute: str, role_ids=()) -> str | None:
    a = _norm(attribute)
    for rid in role_ids:                                       # "person.top.color" · "car.color"
        if a.startswith(rid.lower() + "."):
            a = a[len(rid) + 1:]
    for pre in ("person.", "vehicle.", "car.", "people.", "object."):
        if a.startswith(pre):
            a = a[len(pre):]
    for canon, names in ALIASES.get(target, {}).items():
        if a in names:
            return canon
    return None


_COLOR_SUFFIX_PATTERN = _KO["_color_suffix_pattern"]   # the Korean word for 'color', alone or with the genitive particle, at the end of a value — stripped
_COLOR_SUFFIX = _KO["_color_suffix"]                   # the Korean word for 'color' — added to look a bare color word up


def _color(v: str) -> str:
    v = _norm(v)
    v = re.sub(_COLOR_SUFFIX_PATTERN, "", v) if v not in COLOR else v
    return COLOR.get(v, COLOR.get(v + _COLOR_SUFFIX, v))


def resolve(target: str, attribute: str, value, groups: dict, role_ids=()) -> tuple[list | None, dict | None]:
    """→ (part list, None) or (None, problem). groups = group definitions of the domain target (name → {labels, ...})."""
    canon = canonical_attribute(target, attribute, role_ids)
    supported = sorted(ALIASES.get(target, {}))
    if canon is None:
        return None, _problem("attribute_not_supported", i18n.Msg("attribute.not_in_vocabulary", attribute=str(attribute)), supported=supported)
    v = _norm(value)

    def label_in(group: str, val: str, table: dict | None = None):
        labels = (groups.get(group) or {}).get("labels") or []
        if table is not None:
            lb = table.get(val)
        else:
            c = _color(val)
            lb = next((x for x in labels if x.lower() == c), None)
        return lb if lb in labels else None

    def fail(group, table=None):
        labels = (groups.get(group) or {}).get("labels") or []
        opts = sorted({k for k, lb in (table or {}).items() if lb in labels}) if table else labels
        return None, _problem("value_not_supported", i18n.Msg("attribute.value_not_in_vocabulary", attribute=str(attribute), value=str(value)), supported_values=opts)

    if canon == "headwear.type" and VALUES["headwear_style"].get(v) and label_in("headwear_style", v, VALUES["headwear_style"]):
        # hat types (beanie · brimmed hat): the group has a 'no hat' option, so it is judged as one group — not widened to a generic 'hat'
        return [{"group": "headwear_style", "label": VALUES["headwear_style"][v], "negate": False}], None
    if canon == "outerwear.material":
        lb = label_in("outerwear_material", v, VALUES["outerwear_material"])
        if not lb:
            return fail("outerwear_material", VALUES["outerwear_material"])
        return [{"group": "outerwear", "label": "a jacket or coat", "negate": False}, {"group": "outerwear_material", "label": lb, "negate": False}], None
    if canon in ("top.color", "bottom.color", "hair.color", "color"):
        g = {"top.color": "top_color", "bottom.color": "bottom_color", "hair.color": "hair", "color": "color"}[canon]
        lb = label_in(g, v)
        return ([{"group": g, "label": lb, "negate": False}], None) if lb else fail(g)
    if canon == "headwear.color":
        lb = label_in("headwear_color", v)
        if not lb:
            return fail("headwear_color")
        return [{"group": "headwear", "label": "no hat, bare head", "negate": True}, {"group": "headwear_color", "label": lb, "negate": False}], None
    if canon == "outerwear.color":
        lb = label_in("top_color", v)
        if not lb:
            return fail("top_color")
        return [{"group": "outerwear", "label": "a jacket or coat", "negate": False}, {"group": "top_color", "label": lb, "negate": False}], None
    group = {"headwear.type": "headwear", "outerwear.type": "outerwear", "eyewear": "eyewear", "bag": "bag", "gender": "gender",
             "body_type": "body_type", "taxi": "taxi", "emergency": "emergency"}[canon]
    table = VALUES[group]
    lb = label_in(group, v, table)
    if not lb and canon == "headwear.type":                      # the accepted-values list shows the hat types too
        table = {**table, **{k: x for k, x in VALUES["headwear_style"].items() if x in ((groups.get("headwear_style") or {}).get("labels") or [])}}
    return ([{"group": group, "label": lb, "negate": False}], None) if lb else fail(group, table)


def vocabulary(domain: dict) -> dict:
    """Attribute vocabulary for the capability list — canonical attributes per target and their accepted values"""
    out = {}
    for target, attrs in ALIASES.items():
        groups = (object_groups("object") if target == "object" else ((domain.get("targets") or {}).get(target) or {}).get("groups") or {})
        out[target] = {}
        for canon in attrs:
            if canon == "outerwear.material":
                labels = (groups.get("outerwear_material") or {}).get("labels") or []
                out[target][canon] = sorted({k for k, lb in VALUES["outerwear_material"].items() if lb in labels and re.fullmatch(r"[a-z][a-z \-]*", k)})
                continue
            if canon in ("top.color", "bottom.color", "hair.color", "color", "headwear.color", "outerwear.color"):
                g = {"top.color": "top_color", "bottom.color": "bottom_color", "hair.color": "hair", "color": "color",
                     "headwear.color": "headwear_color", "outerwear.color": "top_color"}[canon]
                vals = (groups.get(g) or {}).get("labels") or []
            else:
                g = {"headwear.type": "headwear", "outerwear.type": "outerwear", "eyewear": "eyewear", "bag": "bag", "gender": "gender",
                     "body_type": "body_type", "taxi": "taxi", "emergency": "emergency"}[canon]
                labels = (groups.get(g) or {}).get("labels") or []
                vals = sorted({k for k, lb in VALUES[g].items() if lb in labels and re.fullmatch(r"[a-z][a-z \-]*", k)})
                if canon == "headwear.type":
                    st = (groups.get("headwear_style") or {}).get("labels") or []
                    vals = sorted(set(vals) | {k for k, lb in VALUES["headwear_style"].items() if lb in st and re.fullmatch(r"[a-z][a-z \-]*", k)})
            out[target][canon] = vals
    return out


# ── choosing a domain ── unties the common task API (v1) from being bound to urban_street alone.
# The curated aliases for people · vehicles (ALIASES · VALUES) exist only in urban_street. Other domains (warehouse_demo etc.) use group names as attribute names
# and labels as values, as is (generic_resolve). The first domain that can resolve all conditions is chosen, and its name · version are pinned in the plan.
CURATED_DOMAIN = "urban_street"
TRUE_WORDS = set(_EN["true_words"]) | set(_KO["true_words"])      # true · yes · 1 · o and the Korean yes · present · wearing words
FALSE_WORDS = set(_EN["false_words"]) | set(_KO["false_words"])   # false · no · 0 · none · x and the Korean no · none · not-wearing words


def _attr_key(attribute: str, role_ids=(), target: str = "") -> str:
    a = _norm(attribute)
    for rid in list(role_ids) + [target, "person", "vehicle", "object", "people"]:
        if rid and a.startswith(str(rid).lower() + "."):
            a = a[len(str(rid)) + 1:]
    a = re.sub(r"[.\s\-]+", "_", a)
    return re.sub(r"_(type|state|status|kind)$", "", a)


def generic_resolve(groups: dict, attribute: str, value, role_ids=(), target: str = "") -> tuple[list | None, dict | None]:
    """Resolves domain groups by using the attribute name as is (e.g. warehouse_demo's helmet = ['a safety helmet', 'no helmet']).
    Values: the label as is (ignoring case · articles) · when exactly one label contains all words of the value · true/false for two-label groups (true = the first label).
    Never swapped for a broader meaning — spanning several labels gives value_not_supported."""
    key = _attr_key(attribute, role_ids, target)
    name = next((g for g in groups if _attr_key(g) == key), None)       # both reduced by the same rule, then compared
    if name is None and target:                                          # 'forklift.state' → the case where the target prefix was dropped and only 'state' is left
        name = next((g for g in groups if _attr_key(g) == _attr_key(f"{target}_{key}")), None)
    if name is None:
        return None, _problem("attribute_not_supported", i18n.Msg("attribute.not_in_domain_vocabulary", attribute=str(attribute)), supported=sorted(groups))
    labels = list((groups[name] or {}).get("labels") or [])
    v = _norm(value)
    if len(labels) == 2 and v in TRUE_WORDS:
        return [{"group": name, "label": labels[0], "negate": False}], None
    if len(labels) == 2 and v in FALSE_WORDS:
        return [{"group": name, "label": labels[0], "negate": True}], None
    bare = lambda x: re.sub(r"^(a|an|the) ", "", x.lower().strip())
    exact = [lb for lb in labels if bare(lb) == bare(v)]
    if exact:
        return [{"group": name, "label": exact[0], "negate": False}], None
    words = set(re.findall("[a-z\uac00-\ud7a3]+", v)) - {"a", "an", "the"}          # words: runs of a-z and Hangul syllables (U+AC00–U+D7A3)
    cands = [lb for lb in labels if words and words <= set(re.findall("[a-z\uac00-\ud7a3]+", lb.lower()))]   # Hangul syllables (U+AC00–U+D7A3)
    if len(cands) == 1:
        return [{"group": name, "label": cands[0], "negate": False}], None
    return None, _problem("value_not_supported", i18n.Msg("attribute.value_not_in_domain_vocabulary", attribute=str(attribute), value=str(value)), supported_values=labels)


def _domain_targets(dom: dict, concept_key: str) -> list:
    """Target names in this domain that match the concept — looked up by target name · alias · detection class."""
    out = []
    for tname, t in (dom.get("targets") or {}).items():
        names = {tname.lower()} | {str(a).lower() for a in (t.get("aliases") or [])} | {str(c).lower() for c in (t.get("detector_classes") or [])}
        if concept_key.lower() in names:
            out.append(tname)
    return out


def choose_domain(concept_key: str, conds: list, role_ids=(), noun: str | None = None) -> dict:
    """Chooses the domain that resolves the attribute conditions → {"target_type", "domain", "domain_version", "groups", "regions", "resolved": [(condition, parts)], "problems": [...],
    "tried": [domain names], "tried_parts": [(domain name, [unresolved attributes])], "elsewhere"?: [ids of conditions that resolve in another domain]}. Order: urban_street (curated aliases) → other domains (by name) → a thing in no domain gets color only (object)."""
    import domains as _domains
    names = [CURATED_DOMAIN] + sorted(n for n in _domain_names() if n != CURATED_DOMAIN)
    tried, tried_parts, first_fail, somewhere = [], [], None, set()
    tgt_alias = TARGET_OF_CONCEPT.get(concept_key)
    for name in names:
        try:
            dom = _domains.load(name)
        except Exception:                                            # noqa: BLE001
            continue
        tnames = ([tgt_alias] if name == CURATED_DOMAIN and tgt_alias else []) or _domain_targets(dom, concept_key)
        for tname in tnames:
            t = (dom.get("targets") or {}).get(tname) or {}
            groups = t.get("groups") or {}
            if not groups:
                continue
            resolved, problems = [], []
            for c in conds:
                if name == CURATED_DOMAIN and tname in ALIASES:
                    parts, prob = resolve(tname, c["attribute"], c["value"], groups, role_ids=role_ids)
                else:
                    parts, prob = generic_resolve(groups, c["attribute"], c["value"], role_ids=role_ids, target=tname)
                (problems.append((c, prob)) if prob else resolved.append((c, parts)))
            somewhere |= {c["condition_id"] for c, _ in resolved}
            tried.append(f"{name}.{tname}" + (i18n.source_text(i18n.Msg("attributes.choose_domain.failed_conditions", attributes=', '.join(str(c['attribute']) for c, _ in problems))) if problems else ""))   # source text: the same whatever language the request asks for
            tried_parts.append((f"{name}.{tname}", [str(c["attribute"]) for c, _ in problems]))     # the same content as tried, without text (the planner writes it in the requested language)
            info = {"target_type": tname, "domain": name, "domain_version": str(dom.get("version")), "groups": groups,
                    "regions": t.get("regions") or {"full": 1.0}, "resolved": resolved, "problems": problems, "tried": tried, "tried_parts": tried_parts}
            if not problems:
                return info
            missing = sum(1 for _, pr in problems if pr["code"] == "attribute_not_supported")   # the reason from a domain that has the attribute but not the value is more precise
            if first_fail is None or missing < first_fail["_missing"]:
                first_fail = {**info, "_missing": missing}
    if first_fail is None:                                             # a thing in no domain — color only
        groups = object_groups(noun or concept_key)
        resolved, problems = [], []
        for c in conds:
            parts, prob = resolve("object", c["attribute"], c["value"], groups, role_ids=role_ids)
            (problems.append((c, prob)) if prob else resolved.append((c, parts)))
        return {"target_type": "object", "domain": None, "domain_version": None, "groups": groups, "regions": {"full": 1.0},
                "resolved": resolved, "problems": problems, "tried": tried, "tried_parts": tried_parts}
    first_fail.pop("_missing", None)
    # elsewhere: conditions that do not resolve in this domain but exist in another domain's vocabulary — not downgraded to free-text phrases (there is a way to judge them: ask per domain)
    return {**first_fail, "tried": tried, "tried_parts": tried_parts, "elsewhere": sorted(somewhere & {c["condition_id"] for c, _ in first_fail["problems"]})}


def node_groups(params: dict) -> tuple[dict, dict, bool]:
    """attribute.clip parameters → (group definitions, regions, whether the calibration table is used). Things get the color group, everything else the target of the domain pinned in the plan
    (old plans without domain: urban_street). Running · configuration cross-check · improvement all see the same definitions through this function."""
    if params["target_type"] == "object":
        return object_groups(params.get("object_noun") or "object"), {"full": 1.0}, False
    import domains as _domains
    name = params.get("domain") or CURATED_DOMAIN
    t = (_domains.load(name).get("targets") or {}).get(params["target_type"]) or {}
    return t.get("groups") or {}, t.get("regions") or {"full": 1.0}, name == CURATED_DOMAIN


def _domain_names() -> list:
    """Names of installed domains (domains.list_domains() → (domain list, error))"""
    import domains as _domains
    try:
        res = _domains.list_domains()
    except Exception:                                                # noqa: BLE001
        return []
    items = res[0] if isinstance(res, tuple) else res
    return [d if isinstance(d, str) else d.get("domain") for d in items if d]


def domain_vocabularies() -> dict:
    """For the capability list · interpreter prompt: per-target attributes of domains other than urban_street (group name → labels)"""
    import domains as _domains
    out = {}
    try:
        cur = {t: set((tv.get("groups") or {})) for t, tv in (_domains.load(CURATED_DOMAIN).get("targets") or {}).items()}
    except Exception:                                                # noqa: BLE001
        cur = {}
    for name in sorted(n for n in _domain_names() if n and n != CURATED_DOMAIN):
        try:
            dom = _domains.load(name)
        except Exception:                                            # noqa: BLE001
            continue
        tg = {t: {g: list((gv or {}).get("labels") or []) for g, gv in (tv.get("groups") or {}).items()}
              for t, tv in (dom.get("targets") or {}).items()
              if tv.get("groups") and not set(tv["groups"]) <= cur.get(t, set())}   # targets urban_street already fully covers (vehicle color · vehicle type) are not repeated
        if tg:
            out[name] = {"version": str(dom.get("version")), "targets": tg,
                         "aliases": {t: list(tv.get("aliases") or []) for t, tv in (dom.get("targets") or {}).items() if t in tg and tv.get("aliases")}}
    return out


# ── calibration table (calib_attributes.py --table) ──
import json as _json
from pathlib import Path as _Path

CALIBRATION = _Path(__file__).resolve().parent / "calibration" / "attribute_thresholds.json"


def calibration() -> dict:
    try:
        return _json.loads(CALIBRATION.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def evidence_for(target: str, parts: list, cal: dict | None = None, domain: str | None = CURATED_DOMAIN) -> list:
    """Evidence status of the 'true' verdict for each part of a condition: measured (precision) · unreliable · unmeasured. A negated (negate) part looks at the 'false' side.
    The calibration table was measured with urban_street's templates — groups of other domains are left unmeasured even if their names are the same."""
    cal = calibration() if cal is None else cal
    if domain != CURATED_DOMAIN:
        cal = {}
    out = []
    for pt in parts:
        g = ((cal.get("targets") or {}).get(target) or {}).get(pt["group"]) or {}
        ent = (g.get("labels") or {}).get(pt["label"])
        side = "false" if pt.get("negate") else "true"
        st = (ent or {}).get(side) or {"state": "unmeasured"}
        out.append({"group": pt["group"], "label": pt["label"], "side": side, "state": st.get("state", "unmeasured"),
                    "min_prob": st.get("min_prob"), "precision": st.get("precision"), "best_precision": st.get("best_precision"),
                    "dataset": (ent or {}).get("dataset") or g.get("dataset"), "n": (ent or {}).get("n") or g.get("n")})
    return out



def config_sha256(target_type: str, groups: dict, used: list, regions: dict | None) -> str:
    """Fingerprint of the approved attribute-verdict configuration: the group definitions used (templates · labels · regions · thresholds) + region ratios. Pinned in the plan and cross-checked again at run time."""
    import hashlib
    body = {"target_type": target_type, "groups": {g: groups.get(g) for g in sorted(set(used))}, "regions": regions or {}}
    return hashlib.sha256(_json.dumps(body, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def calibration_sha256() -> str | None:
    import hashlib
    try:
        return hashlib.sha256(CALIBRATION.read_bytes()).hexdigest()
    except OSError:
        return None
