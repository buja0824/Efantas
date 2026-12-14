"""Collecting person photos from the internet — gathers photo candidates by a search term (a name, etc.), and only the faces the user personally checks and picks in the app become person identification references.

Safeguards (terms Article 8 · Appendix A-2):
- Off by default. Person identification must be on, and it turns on only with separate consent + typing the confirmation phrase (identity.set_settings). MCP cannot turn it on, start it or approve it.
- The only collection paths are official search APIs and addresses the user gives directly:
    wikidata (name → representative photo of the person item) · commons (Wikimedia Commons search) · openverse (openly licensed photos) — work without a key
    brave (Brave Search image search) — the user's own key (BRAVE_SEARCH_API_KEY)
    urls (image addresses written by the user)
  There is no collector that scrapes SNS platforms, no feature that opens places requiring login, and no feature that searches the internet by face.
  Sources left out and why (as of 2026-10-10): the Bing Image Search API ended 2025-08, the Google Custom Search JSON API stopped new sign-ups · ends 2027-01,
  the Naver Search API bans automated collection · AI use from 2026-09, the Kakao (Daum) Search API bans storing search results, and services that scrape search results on your behalf are not used.
- One person at a time (one search term). Caps on candidates · daily runs. There is no feature to collect many people at once (no indiscriminate collection).
- Candidates are not references until the user checks them. Unpicked candidates are deleted when the check is finished or after 24 hours.
- Turning it off deletes the collected candidates and the references·features registered through collection. Search terms and collection history stay in the audit log (cannot be turned off).

Helper: groups mutually similar candidate faces and reports 'the number of photos that back each other up (support)' and the largest group (in_main_group) — meant to make it easier for the user
to weed out namesakes when they are mixed in; nothing is approved automatically. If an already registered person (person_id) is given, the similarity to their references is added too.
"""
from __future__ import annotations

import hashlib
import io
import ipaddress
import json
import os
import re
import secrets
import shutil
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import numpy as np

from . import device, i18n, identity
from .identity import IdentityError

# The release this request comes from; packaging_test keeps it equal to the app version.
UA = {"User-Agent": "Efantas/0.95.0 (local desktop tool; person reference search started by its user)"}
MAX_CANDIDATES = 80                    # cap on candidates one collection keeps
PER_PROVIDER = {"wikidata": 9, "commons": 30, "openverse": 40, "brave": 60, "urls": 20}
PROVIDER_ORDER = ("wikidata", "commons", "openverse", "brave", "urls")
DAILY_MAX = 20                         # number of collections that can be started within 24 hours
CANDIDATE_TTL_S = 24 * 3600            # how long unpicked candidates are kept
IMG_MAX_BYTES = 12 * 1024 * 1024
IMG_MAX_PIXELS = 40_000_000
THUMB_SIDE = 640                       # long side of the copy for the check screen
FETCH_TIMEOUT = (5, 15)
FETCH_WORKERS = 4
GROUP_MIN = 3                          # minimum number of photos for reporting a group as 'likely the same person'
NEAR_DUP = 0.93                        # face features this similar mean another copy of the same photo
BRAVE_KEYS = ("BRAVE_SEARCH_API_KEY", "BRAVE_API_KEY", "BRAVEAPI_KEY")
WIKIDATA = "https://www.wikidata.org/w/api.php"
COMMONS = "https://commons.wikimedia.org/w/api.php"
OPENVERSE = "https://api.openverse.org/v1/images/"
BRAVE = "https://api.search.brave.com/res/v1/images/search"


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _strip_html(t) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", str(t or ""))).strip()[:200]


# ── search sources ── each function yields [{provider, image_url, thumb_url, page_url, title, license, creator}]. Keys are never left in responses·logs.
_GUARD = threading.local()   # stop check while a collection job calls a search source — checked on every request inside the source (a source may call several times)


def _get_json(url: str, params: dict, headers: dict | None = None):
    chk = getattr(_GUARD, "check", None)
    if chk is not None:
        chk()                                                            # after it is turned off, not even this source's next request is sent
    import requests
    r = requests.get(url, params=params, headers={**UA, "Accept": "application/json", **(headers or {})}, timeout=20)
    if r.status_code != 200:
        raise IdentityError("search_failed", f"HTTP {r.status_code}", 502)
    return r.json()


def _commons_rows(pages) -> list:
    out = []
    for p in sorted((pages or {}).values(), key=lambda p: p.get("index", 0)):
        ii = (p.get("imageinfo") or [{}])[0]
        if not str(ii.get("mime") or "").startswith("image/") or not ii.get("url"):
            continue
        m = ii.get("extmetadata") or {}
        out.append({"provider": "commons", "image_url": ii["url"], "thumb_url": ii.get("thumburl") or ii["url"], "page_url": ii.get("descriptionurl"),
                    "title": str(p.get("title") or "").replace("File:", "")[:200], "license": (m.get("LicenseShortName") or {}).get("value"),
                    "creator": _strip_html((m.get("Artist") or {}).get("value"))})
    return out


def _commons(q: str, n: int) -> list:
    d = _get_json(COMMONS, {"action": "query", "generator": "search", "gsrnamespace": 6, "gsrsearch": f"{q} filetype:bitmap", "gsrlimit": min(n, 50),
                            "prop": "imageinfo", "iiprop": "url|size|mime|extmetadata", "iiurlwidth": 960, "format": "json"})
    return _commons_rows((d.get("query") or {}).get("pages"))[:n]


def _wikidata(q: str, n: int) -> list:
    """Name → person (P31=Q5) item → representative photo (P18). The item description (e.g. 'American astronaut') is appended to the title so namesakes can be told apart."""
    lang = "ko" if re.search("[\uac00-\ud7a3]", q) else "en"           # Hangul syllables (U+AC00–U+D7A3)
    d = _get_json(WIKIDATA, {"action": "wbsearchentities", "search": q, "language": lang, "uselang": lang, "type": "item", "limit": 7, "format": "json"})
    ids = [e["id"] for e in d.get("search") or []]
    if not ids:
        return []
    d = _get_json(WIKIDATA, {"action": "wbgetentities", "ids": "|".join(ids), "props": "claims|labels|descriptions", "languages": f"{lang}|en", "format": "json"})
    files, meta = [], {}
    for qid in ids:
        e = (d.get("entities") or {}).get(qid) or {}
        cl = e.get("claims") or {}
        val = lambda c: ((c.get("mainsnak") or {}).get("datavalue") or {}).get("value")
        if not any((val(c) or {}).get("id") == "Q5" for c in cl.get("P31") or [] if isinstance(val(c), dict)):
            continue                                                    # person items only
        pick = lambda m: ((m.get(lang) or m.get("en") or {}).get("value") or "")
        label, desc = pick(e.get("labels") or {}), pick(e.get("descriptions") or {})
        for c in (cl.get("P18") or [])[:3]:
            name = val(c)
            if isinstance(name, str) and name not in meta:
                files.append(name)
                meta[name] = {"qid": qid, "title": f"{label} — {desc}"[:200] if desc else label[:200]}
    if not files:
        return []
    d = _get_json(COMMONS, {"action": "query", "titles": "|".join("File:" + f for f in files[:n]), "prop": "imageinfo",
                            "iiprop": "url|size|mime|extmetadata", "iiurlwidth": 960, "format": "json"})
    out = []
    for r in _commons_rows((d.get("query") or {}).get("pages")):
        m = meta.get(r["title"]) or meta.get(r["title"].replace("_", " ")) or {}
        out.append({**r, "provider": "wikidata", "page_url": f"https://www.wikidata.org/wiki/{m['qid']}" if m.get("qid") else r["page_url"],
                    "title": m.get("title") or r["title"]})
    return out[:n]


def _openverse(q: str, n: int) -> list:
    """Openly licensed photo search. Anonymous requests: 20 per page · 20 per minute · 200 per day (from the response headers, as of 2026-10-10)."""
    out = []
    for page in range(1, (n + 19) // 20 + 1):
        d = _get_json(OPENVERSE, {"q": q, "page_size": 20, "page": page})
        for x in d.get("results") or []:
            if x.get("mature") or not x.get("url"):
                continue
            lic = " ".join(str(v) for v in (x.get("license"), x.get("license_version")) if v)
            out.append({"provider": "openverse", "image_url": x["url"], "thumb_url": x.get("thumbnail") or x["url"], "page_url": x.get("foreign_landing_url"),
                        "title": str(x.get("title") or "")[:200], "license": ("CC " + lic.upper()) if lic and not lic.lower().startswith(("cc", "pdm")) else lic.upper() or None,
                        "creator": str(x.get("creator") or "")[:200] or None})
        if page >= int(d.get("page_count") or 1):
            break
    return out[:n]


def _brave_key() -> str | None:
    return device.secret(*BRAVE_KEYS)


def _brave(q: str, n: int) -> list:
    """Brave Search image search (the user's own key). count 1~200, safesearch off|strict.
    The response shape, as seen in a real response (as of 2026-10-10): {type: "images", query, results: [{title, url(the hosting page), source(site), thumbnail{src,width,height},
    properties{url(image), width, height}, meta_url, confidence}]}. thumbnail.src is a copy Brave has shrunk."""
    key = _brave_key()
    if not key:
        raise IdentityError("source_needs_key", i18n.Msg("collect.error.brave_key_missing"), 409)
    d = _get_json(BRAVE, {"q": q, "count": min(n, 200), "safesearch": "strict", "spellcheck": "false"}, {"X-Subscription-Token": key})
    out = []
    for x in d.get("results") or []:
        if not isinstance(x, dict):
            continue
        img = (x.get("properties") or {}).get("url") or (x.get("thumbnail") or {}).get("src")
        if img:
            out.append({"provider": "brave", "image_url": img, "thumb_url": (x.get("thumbnail") or {}).get("src") or img, "page_url": x.get("url"),
                        "title": str(x.get("title") or "")[:200], "license": None, "creator": str(x.get("source") or "")[:200] or None})
    return out[:n]


SEARCHERS = {"wikidata": _wikidata, "commons": _commons, "openverse": _openverse, "brave": _brave}


def providers() -> list:
    bk = bool(_brave_key())
    return [
        {"provider": "wikidata", "name": "Wikidata", "ready": True, "needs": None, "max": PER_PROVIDER["wikidata"],
         "note": i18n.Msg("collect.provider.wikidata")},
        {"provider": "commons", "name": "Wikimedia Commons", "ready": True, "needs": None, "max": PER_PROVIDER["commons"],
         "note": i18n.Msg("collect.provider.commons")},
        {"provider": "openverse", "name": "Openverse", "ready": True, "needs": None, "max": PER_PROVIDER["openverse"],
         "note": i18n.Msg("collect.provider.openverse")},
        {"provider": "brave", "name": "Brave Search", "ready": bk, "needs": None if bk else i18n.Msg("collect.provider.brave_needs"),
         "max": PER_PROVIDER["brave"],
         "note": i18n.Msg("collect.provider.brave")},
        {"provider": "urls", "name": i18n.Msg("collect.provider.urls_name"), "ready": True, "needs": None, "max": PER_PROVIDER["urls"],
         "note": i18n.Msg("collect.provider.urls")},
    ]


NOT_INCLUDED = [                                                      # sources left out and why — the sentences (Msg) are rendered in the requested language where they go out
    {"name": "Bing Image Search API", "why": i18n.Msg("collect.excluded.bing")},
    {"name": "Google Custom Search JSON API", "why": i18n.Msg("collect.excluded.google")},
    {"name": i18n.Msg("collect.excluded.naver_name"), "why": i18n.Msg("collect.excluded.naver")},
    {"name": i18n.Msg("collect.excluded.kakao_name"), "why": i18n.Msg("collect.excluded.kakao")},
    {"name": i18n.Msg("collect.excluded.sns_name"), "why": i18n.Msg("collect.excluded.sns")},
    {"name": i18n.Msg("collect.excluded.reverse_name"), "why": i18n.Msg("collect.excluded.reverse")},
]


# ── downloading ── public addresses only (private·loopback addresses rejected), size·format caps
def _safe_url(url: str) -> str:
    u = urlsplit(str(url or "").strip())
    if u.scheme not in ("http", "https") or not u.hostname or u.username or u.password:
        raise IdentityError("url_not_allowed", i18n.Msg("collect.error.public_http_only"), 400)
    if u.port not in (None, 80, 443):
        raise IdentityError("url_not_allowed", i18n.Msg("collect.error.default_ports_only"), 400)
    try:
        addrs = {a[4][0] for a in socket.getaddrinfo(u.hostname, u.port or (443 if u.scheme == "https" else 80), proto=socket.IPPROTO_TCP)}
    except OSError as e:
        raise IdentityError("url_unreachable", i18n.Msg("collect.error.host_not_found"), 400) from e
    if not addrs or not all(ipaddress.ip_address(a.split("%")[0]).is_global for a in addrs):
        raise IdentityError("url_not_allowed", i18n.Msg("collect.error.private_address"), 400)
    return u.geturl()


def _fetch(url: str) -> bytes:
    """Downloads one image. Up to 4 redirects, re-checking the address every time."""
    import requests
    for _ in range(5):
        url = _safe_url(url)
        with requests.get(url, headers=UA, timeout=FETCH_TIMEOUT, stream=True, allow_redirects=False) as r:
            if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("Location"):
                url = urljoin(url, r.headers["Location"])
                continue
            if r.status_code != 200:
                raise IdentityError("fetch_failed", f"HTTP {r.status_code}", 502)
            ct = str(r.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            if ct and not (ct.startswith("image/") or ct in ("application/octet-stream", "binary/octet-stream")):
                raise IdentityError("fetch_failed", i18n.Msg("collect.error.not_image", content_type=str(ct)), 415)
            buf = bytearray()
            for chunk in r.iter_content(65536):
                buf += chunk
                if len(buf) > IMG_MAX_BYTES:
                    raise IdentityError("fetch_failed", i18n.Msg("collect.error.image_too_large"), 413)
            return bytes(buf)
    raise IdentityError("fetch_failed", i18n.Msg("collect.error.too_many_redirects"), 502)


def _decode(data: bytes):
    import cv2
    try:
        from PIL import Image
        with Image.open(io.BytesIO(data)) as im:
            w, h = im.size
        if w * h > IMG_MAX_PIXELS:
            return None
    except Exception:                                                # noqa: BLE001 — formats PIL does not know are checked again below
        pass
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    return img if img is not None and img.size and img.shape[0] >= 32 and img.shape[1] >= 32 else None


class _Pool(ThreadPoolExecutor):
    """If the job ends with an exception (the collection was discarded, etc.), downloads not yet started are cancelled — only the running ones are waited for"""
    def __exit__(self, exc_type, exc_val, exc_tb):
        self.shutdown(wait=True, cancel_futures=exc_type is not None)
        return False


class _Stopped(Exception):
    """When a collection job stops (turning off · discarding finished first) — nothing more is written"""


def _host(url) -> str | None:
    try:
        return urlsplit(str(url)).hostname
    except ValueError:
        return None


class Collector:
    def __init__(self, store: identity.IdentityStore):
        self.s = store
        self.root = store.root / "collections"
        # the same lock as the person identification store — so collection approval · discarding · collection job writes do not interleave with turning off (set_settings).
        # being a single lock, the lock order cannot cross and deadlock
        self.lock = store.lock
        self.running: dict = {}
        self.stopped: set = set()                                        # collections discarded while running — the job stops without writing more
        # collections confirmed but whose list (meta) could not be deleted — not shown again for checking · in lists · as thumbnails (so references are not duplicated). Kept outside that collection's folder so it holds after a restart too
        self.confirmed: set = {x for x in store._confirmed_collections() if re.fullmatch(r"col_[0-9a-f]{12}", x)}
        self.reported: set = set()                                       # collections automatic cleanup could not discard and already wrote to the audit log — the same line is not piled up again

    # storage
    def _cdir(self, cid: str) -> Path:
        return self.root / cid

    def _meta_read(self, cid: str) -> tuple:
        """Collection list (meta.json) → (state, list). "ok" · "garbage" (missing · broken · wrong shape · no permission · not a collection ID shape — deleted as leftovers) ·
        "unknown" (other read errors — may be temporary, like running out of file descriptors: cleanup does not delete it, the same rule as the person list)"""
        if not re.fullmatch(r"col_[0-9a-f]{12}", cid or ""):
            return "garbage", None
        p = self._cdir(cid) / "meta.json"
        try:
            if not p.is_file():
                return "garbage", None
            m = json.loads(p.read_text(encoding="utf-8"))
        except (FileNotFoundError, NotADirectoryError, PermissionError, ValueError):
            return "garbage", None
        except OSError:
            return "unknown", None
        ok = (isinstance(m, dict) and m.get("collection_id") == cid and isinstance(m.get("state"), str) and isinstance(m.get("expires_at"), str)
              and isinstance(m.get("candidates"), list) and all(isinstance(c, dict) for c in m["candidates"]))      # fields always written from the start
        return ("ok", m) if ok else ("garbage", None)

    def _meta(self, cid: str) -> dict | None:
        return self._meta_read(cid)[1]

    @staticmethod
    def _expired(m: dict, now: float | None = None) -> bool:
        """Has the period (24 hours) passed — if the expiry time cannot be read, it counts as passed (the same rule as the person list)"""
        try:
            return identity._ts(m["expires_at"]) <= (time.time() if now is None else now)
        except (KeyError, TypeError, ValueError, OverflowError):
            return True

    def _open(self, cid: str) -> dict | None:
        """The usable collection list — collections already confirmed (whose list could not be deleted) or past their period (that could not be discarded) count as absent"""
        if cid in self.confirmed:
            return None
        m = self._meta(cid)
        return m if m is not None and not self._expired(m) else None

    def _save(self, m: dict):
        self.s._write(self._cdir(m["collection_id"]) / "meta.json", json.dumps(m, ensure_ascii=False).encode())

    def _check(self, cid: str):
        """May the collection job continue — if discarded (stop mark · folder missing) or internet collection has no effect, _Stopped: nothing more is asked, received or written.
        Called per source · per download · right before each download (so the name does not go to remaining sources after turning off)."""
        with self.lock:
            if cid in self.stopped or not self._cdir(cid).is_dir() or not self.s.active_collect()[0]:
                raise _Stopped(cid)

    def _save_confirmed(self):
        """Keeps the list of collections confirmed but whose list could not be deleted (called inside the lock) — if it cannot be written, it holds only while this server runs"""
        try:
            self.s._write(self.s._dir() / "collections_confirmed.json", json.dumps(sorted(self.confirmed)).encode())
        except OSError:
            pass

    def _keep(self, cid: str, name: str, data: bytes):
        """One file a collection job writes — inside the lock, only while that collection still exists and collection has effect. If turning off · discarding finished first, it does not write and stops the job
        (so a late write does not revive a deleted folder, or a new file created during deletion does not leave the folder behind)."""
        with self.lock:
            self._check(cid)
            self.s._write(self._cdir(cid) / name, data)

    def _starts(self, add: bool = False) -> int:
        p = self.root / "starts.json"
        now = time.time()
        try:
            ts = [t for t in json.loads(p.read_text()) if now - t < 86400] if p.is_file() else []
        except ValueError:
            ts = []
        if add:
            ts.append(now)
            self.root.mkdir(parents=True, exist_ok=True)
            self.s._write(p, json.dumps(ts).encode())
        return len(ts)

    def limits(self) -> dict:
        return {"max_candidates": MAX_CANDIDATES, "per_provider": PER_PROVIDER, "daily_collections": DAILY_MAX, "collections_last_24h": self._starts(),
                "candidate_ttl_hours": CANDIDATE_TTL_S // 3600, "one_person_per_collection": True, "max_urls": PER_PROVIDER["urls"]}

    # start
    def start(self, query: str, use: list | None = None, urls: list | None = None, person_id: str | None = None) -> dict:
        ok, why = self.s.active_collect()
        if not ok:
            raise IdentityError(why[0], why[1], 409)
        q = re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f]", " ", str(query or ""))).strip()
        urls = [str(u).strip() for u in (urls or []) if str(u).strip()]
        if not (2 <= len(q) <= 80):
            raise IdentityError("bad_request", i18n.Msg("collect.error.query_length"), 400)
        if len(urls) > PER_PROVIDER["urls"]:
            raise IdentityError("limit_exceeded", i18n.Msg("collect.error.too_many_urls", max=str(PER_PROVIDER['urls'])), 400)
        ready = {p["provider"]: p for p in providers()}
        use = list(dict.fromkeys(use)) if use else [p for p in PROVIDER_ORDER if p != "urls" and ready[p]["ready"]]
        bad = [p for p in use if p not in SEARCHERS and p != "urls"]
        if bad:
            raise IdentityError("bad_request", i18n.Msg("collect.error.unknown_providers", providers=str(bad)), 400, details={"providers": list(PROVIDER_ORDER)})
        need = [p for p in use if p in ready and not ready[p]["ready"]]
        if need:
            raise IdentityError("source_needs_key", i18n.Msg("collect.error.providers_need_key", providers=str(need), needs=ready[need[0]]['needs'] or "None"), 409)
        use = [p for p in use if p != "urls"]
        seed = None
        if person_id:
            if self.s.person(person_id) is None:
                raise IdentityError("identity_reference_not_found", i18n.Msg("collect.error.person_not_found", person_id=str(person_id)), 404)
            seed = person_id
        with self.lock:
            ok, why = self.s.active_collect()                            # checked again here so it does not interleave with turning off (same lock) — it may have been turned off between the check above and this lock
            if not ok:
                raise IdentityError(why[0], why[1], 409)
            self.expire()
            if any(t.is_alive() for t in self.running.values()):
                raise IdentityError("collection_busy", i18n.Msg("collect.error.busy"), 409)
            if self._starts() >= DAILY_MAX:
                raise IdentityError("limit_exceeded", i18n.Msg("collect.error.daily_limit", max=str(DAILY_MAX)), 429)
            self._starts(add=True)
            cid = "col_" + secrets.token_hex(6)
            self._cdir(cid).mkdir(parents=True, exist_ok=True)
            m = {"collection_id": cid, "query": q, "providers": use + (["urls"] if urls else []), "seed_person_id": seed, "state": "running",
                 "created_at": _now(), "expires_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + CANDIDATE_TTL_S)),
                 "progress": {}, "candidates": [], "_urls": urls}
            self._save(m)
            self.s.audit("collection_started", collection_id=cid, query=q, providers=m["providers"], urls=len(urls), **({"seed_person_id": seed} if seed else {}))
            t = threading.Thread(target=self._run, args=(cid,), name=f"identity-collect-{cid}", daemon=True)
            self.running = {cid: t}
            t.start()
        return self.public(m)

    def _run(self, cid: str):
        try:
            m = self._meta(cid)
            if m is None:                                                # discarded right after starting
                return
            try:
                self._collect(m)
                m["state"] = "ready"
            except _Stopped:
                return                                                   # turning off · discarding finished first — discard already wrote the fact of discarding to the audit log
            except Exception as e:                                       # noqa: BLE001
                m.update(state="failed", error={"code": getattr(e, "code", "internal_error"), "message": ""})
                msg = getattr(e, "msg", None)                             # for a sentence, the record gets the source text and the side field the id and values — rendered in the requested language when queried
                i18n.keep(m, "error.message", i18n.clip(msg, 300) if isinstance(msg, i18n.Msg) else (getattr(e, "message", None) or f"{type(e).__name__}")[:300], cut=300)
            m.pop("_urls", None)
            try:                                                         # if it was turned off while running (folder deleted), do not write again
                self._keep(cid, "meta.json", json.dumps(m, ensure_ascii=False).encode())
            except _Stopped:
                return
            c = m["candidates"]
            self.s.audit("collection_finished", collection_id=cid, state=m["state"], candidates=len(c),
                         per_provider={p: v for p, v in m["progress"].items()}, suggested=sum(1 for x in c if x.get("suggested_face_index") is not None))
        finally:
            with self.lock:
                self.stopped.discard(cid)

    def _collect(self, m: dict):
        import cv2
        q, cid = m["query"], m["collection_id"]
        hits, seen_url = [], set()
        for p in m["providers"]:
            self._check(cid)                                             # do not send the search term to remaining sources after turning off
            pr = m["progress"].setdefault(p, {"found": 0, "fetched": 0, "with_face": 0, "error": None})
            _GUARD.check = lambda: self._check(cid)                      # and on every request inside a source too (_get_json)
            try:
                rows = ([{"provider": "urls", "image_url": u, "thumb_url": u, "page_url": None, "title": "", "license": None, "creator": None} for u in m.get("_urls") or []]
                        if p == "urls" else SEARCHERS[p](q, PER_PROVIDER[p]))
            except _Stopped:
                raise
            except IdentityError as e:                                    # the record gets the source text and the side field (m[_msgs]) the id and values — rendered in the requested language when queried
                i18n.keep(m, f"progress.{p}.error", i18n.clip(i18n.joined([f"{e.code}: ", e.msg or e.message], ""), 200), cut=200)
                continue
            except Exception as e:                                       # noqa: BLE001 — if one source fails, the rest continue
                pr["error"] = type(e).__name__
                continue
            finally:
                _GUARD.check = None
            for r in rows:
                if r["image_url"] not in seen_url:
                    seen_url.add(r["image_url"])
                    hits.append(r)
                    pr["found"] += 1
        self._keep(cid, "meta.json", json.dumps(m, ensure_ascii=False).encode())

        def grab(r):                                                     # fetch the check-screen size first, the original if that fails
            last = None
            for u in dict.fromkeys((r["thumb_url"], r["image_url"])):
                self._check(cid)                                         # no new downloads after turning off (ones in progress are waited for to the end)
                try:
                    return _fetch(u), u
                except IdentityError as e:
                    last = e
            raise last
        eng = self.s.engine()
        seed = ([np.load(p).astype(np.float32).reshape(-1) for _, _, p in self.s.embeddings(m["seed_person_id"])] if m.get("seed_person_id") else [])
        seed = np.stack([v / (float(np.linalg.norm(v)) or 1.0) for v in seed]) if seed else None
        cands, embs, shas = [], {}, set()
        with _Pool(max_workers=FETCH_WORKERS) as ex:
            futs = {ex.submit(grab, r): r for r in hits}
            for k, fu in enumerate(as_completed(futs), start=1):
                self._check(cid)                                         # on stopping, _Pool cancels the remaining downloads
                r = futs[fu]
                pr = m["progress"][r["provider"]]
                try:
                    data, used = fu.result()
                except Exception:                                        # noqa: BLE001
                    continue
                pr["fetched"] += 1
                sha = hashlib.sha256(data).hexdigest()
                img = _decode(data)
                if img is None or sha in shas or len(cands) >= MAX_CANDIDATES:
                    continue
                shas.add(sha)
                with self.s.elock:
                    faces = eng.detect(img)
                usable = [i for i, f in enumerate(faces) if f["px"] >= identity.REF_MIN_FACE_PX and f["score"] >= identity.REF_MIN_SCORE and not f.get("clipped")]
                if not usable and used != r["image_url"]:                 # if the face is small in the small copy, look at the original once more
                    self._check(cid)
                    try:
                        data2 = _fetch(r["image_url"])
                        img2 = _decode(data2)
                        if img2 is not None:
                            with self.s.elock:
                                f2 = eng.detect(img2)
                            u2 = [i for i, f in enumerate(f2) if f["px"] >= identity.REF_MIN_FACE_PX and f["score"] >= identity.REF_MIN_SCORE and not f.get("clipped")]
                            if u2:
                                data, img, faces, usable, sha = data2, img2, f2, u2, hashlib.sha256(data2).hexdigest()
                    except IdentityError:
                        pass
                if not usable:
                    continue
                pr["with_face"] += 1
                c_id = f"c{len(cands) + 1:03d}"
                h, w = img.shape[:2]
                sc = min(1.0, THUMB_SIDE / max(h, w))
                th = img if sc == 1.0 else cv2.resize(img, (max(1, round(w * sc)), max(1, round(h * sc))), interpolation=cv2.INTER_AREA)
                okj, buf = cv2.imencode(".jpg", th, [cv2.IMWRITE_JPEG_QUALITY, 85])
                if not okj:
                    continue
                self._keep(cid, f"{c_id}.jpg", buf.tobytes())
                flist = []
                for i, f in enumerate(faces[:12]):
                    ent = {"face_index": i, "bbox": [int(round(v * sc)) for v in f["bbox"]], "px": f["px"], "score": f["score"], "usable": i in usable}
                    if i in usable:
                        with self.s.elock:
                            e, crop = eng.embed(img, f["row"]), eng.aligned(img, f["row"])
                        embs[(c_id, i)] = e
                        bio = io.BytesIO()
                        np.save(bio, e.astype(np.float32))
                        self._keep(cid, f"{c_id}_f{i}.npy", bio.getvalue())
                        okc, cb = cv2.imencode(".jpg", crop, [cv2.IMWRITE_JPEG_QUALITY, 92])
                        if okc:
                            self._keep(cid, f"{c_id}_f{i}.jpg", cb.tobytes())
                        if seed is not None:
                            ent["similarity_to_person"] = round(float(np.max(seed @ e)), 4)
                    flist.append(ent)
                cands.append({"candidate_id": c_id, "provider": r["provider"], "title": r["title"], "page_url": r["page_url"], "image_url": r["image_url"],
                              "source_host": _host(r["page_url"] or r["image_url"]), "license": r["license"], "creator": r["creator"],
                              "width": int(w), "height": int(h), "thumb_size": [int(th.shape[1]), int(th.shape[0])], "image_sha256": sha, "faces": flist})
                if k % 8 == 0:
                    m["candidates"] = cands
                    self._keep(cid, "meta.json", json.dumps(m, ensure_ascii=False).encode())
        self._group(cands, embs, seed is not None)
        order = {p: i for i, p in enumerate(PROVIDER_ORDER)}
        cands.sort(key=lambda c: (c.get("suggested_face_index") is None, -max((f.get("support", 0) for f in c["faces"]), default=0), order.get(c["provider"], 9), c["candidate_id"]))
        m["candidates"] = cands

    @staticmethod
    def _group(cands: list, embs: dict, seeded: bool):
        """Groups mutually similar candidate faces. support = the number of other photos that look like the same person (excluding copies of the same photo). Reports the largest group (3 or more photos).
        If an already registered person (seed) is given, reports the similarity to that person instead of groups. Either way, approval is up to the user."""
        keys = list(embs)
        if not keys:
            return
        E = np.stack([embs[k] for k in keys])
        S = E @ E.T
        n = len(keys)
        dup = {}                                                         # other copies of the same photo (the first one stands for them)
        for a in range(n):
            for b in range(a):
                if keys[a][0] != keys[b][0] and S[a, b] >= NEAR_DUP and b not in dup:
                    dup[a] = b
                    break
        parent = list(range(n))

        def find(x):
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x
        for a in range(n):
            for b in range(a):
                if keys[a][0] != keys[b][0] and S[a, b] >= identity.TRUE_MIN:
                    parent[find(a)] = find(b)
        groups = {}
        for a in range(n):
            if a not in dup:
                groups.setdefault(find(a), set()).add(keys[a][0])        # group size = number of distinct photos
        main = max(groups, key=lambda g: len(groups[g])) if groups else None
        main_ok = main is not None and len(groups[main]) >= GROUP_MIN
        by = {c["candidate_id"]: c for c in cands}
        for a, (c_id, fi) in enumerate(keys):
            f = next(x for x in by[c_id]["faces"] if x["face_index"] == fi)
            f["support"] = int(sum(1 for b in range(n) if b != a and b not in dup and keys[b][0] != c_id and S[a, b] >= identity.TRUE_MIN))
            f["in_main_group"] = bool(main_ok and find(a) == main)
            if a in dup:
                by[c_id]["near_duplicate_of"] = keys[dup[a]][0]
        for c in cands:
            us = [f for f in c["faces"] if f["usable"]]
            if seeded:
                best = max(us, key=lambda f: f.get("similarity_to_person", -1.0))
                c["suggested_face_index"] = best["face_index"] if best.get("similarity_to_person", -1.0) >= identity.TRUE_MIN else None
            else:
                mg = [f for f in us if f.get("in_main_group")]
                c["suggested_face_index"] = max(mg, key=lambda f: f["support"])["face_index"] if mg else None
        return

    # queries
    @staticmethod
    def public(m: dict, candidates: bool = True) -> dict:
        out = {k: m.get(k) for k in ("collection_id", "query", "providers", "seed_person_id", "state", "created_at", "expires_at", "progress", "error") if m.get(k) is not None}
        c = m.get("candidates") or []
        out["candidate_count"] = len(c)
        out["suggested_count"] = sum(1 for x in c if x.get("suggested_face_index") is not None)
        if candidates:
            out["candidates"] = [{**x, "thumbnail": f"/api/v1/identity/collections/{m['collection_id']}/candidates/{x['candidate_id']}.jpg"} for x in c]
        if isinstance(m.get(i18n.SIDE), dict):                         # per-source · whole-collection error text (source + side field in the record) in the requested language
            out = i18n.show({**out, i18n.SIDE: m[i18n.SIDE]})
        out["note"] = i18n.Msg("collect.candidates_note")
        return out

    def get(self, cid: str) -> dict:
        self.expire()
        m = self._open(cid)
        if m is None:
            raise IdentityError("collection_not_found", i18n.Msg("collect.error.collection_gone", collection_id=str(cid)), 404)
        return self.public(m)

    def list(self) -> list:
        self.expire()
        ms = [self._open(d.name) for d in sorted(self.root.iterdir()) if d.is_dir()] if self.root.is_dir() else []
        return [self.public(m, candidates=False) for m in ms if m]

    def thumb(self, cid: str, cand_id: str) -> Path:
        m = self._open(cid)
        if m is None or not any(c["candidate_id"] == cand_id for c in m.get("candidates") or []):
            raise IdentityError("collection_not_found", i18n.Msg("collect.error.candidate_not_found"), 404)
        return self._cdir(cid) / f"{cand_id}.jpg"

    # confirm (only what the user picked becomes references) · discard · expire
    def confirm(self, cid: str, select: list, label: str | None = None, person_id: str | None = None) -> dict:
        """Confirms · registers · deletes the remaining candidates within one lock — rejected if turning off (same lock) finished first, and if the confirmation comes first, turning off deletes those references too"""
        with self.lock:
            return self._confirm(cid, select, label, person_id)

    def _confirm(self, cid: str, select: list, label: str | None, person_id: str | None) -> dict:
        ok, why = self.s.active_collect()
        if not ok:
            raise IdentityError(why[0], why[1], 409)
        m = self._open(cid)
        if m is None:
            raise IdentityError("collection_not_found", i18n.Msg("identity.collection_not_found", collection_id=str(cid)), 404)
        if m["state"] != "ready":
            raise IdentityError("collection_not_ready", i18n.Msg("collect.error.not_ready", state=str(m['state'])), 409)
        if not isinstance(select, list) or not select:
            raise IdentityError("selection_required", i18n.Msg("collect.error.selection_required"), 400)
        if len(select) > identity.MAX_REFS:
            raise IdentityError("limit_exceeded", i18n.Msg("collect.error.too_many_selected", max=str(identity.MAX_REFS)), 400)
        by = {c["candidate_id"]: c for c in m["candidates"]}
        faces, seen = [], set()
        for it in select:
            c = by.get((it or {}).get("candidate_id")) if isinstance(it, dict) else None
            if c is None:
                raise IdentityError("bad_request", i18n.Msg("collect.error.candidate_not_in_collection"), 400)
            us = [f for f in c["faces"] if f["usable"]]
            fi = it.get("face_index")
            if fi is None:
                if len(us) != 1:
                    raise IdentityError("reference_face_ambiguous", i18n.Msg("collect.error.candidate_faces_ambiguous", candidate_id=str(c['candidate_id']), count=str(len(us))), 409,
                                        details={"faces": us})
                fi = us[0]["face_index"]
            f = next((x for x in us if x["face_index"] == fi), None)
            if f is None or (c["candidate_id"], fi) in seen:
                raise IdentityError("bad_request", i18n.Msg("collect.error.candidate_face_unusable", candidate_id=str(c['candidate_id']), face_index=str(fi)), 400)
            seen.add((c["candidate_id"], fi))
            d = self._cdir(cid)
            src = c["page_url"] or c["image_url"]
            faces.append({"emb": np.load(d / f"{c['candidate_id']}_f{fi}.npy"), "crop_jpg": (d / f"{c['candidate_id']}_f{fi}.jpg").read_bytes(),
                          "image_sha256": c["image_sha256"], "source_note": i18n.source_text(i18n.Msg("identity_collect.Collector.source_note", provider=str(c['provider']), query=str(m['query']), src=str(src))),
                          "face_bbox": f["bbox"], "face_px": f["px"], "det_score": f["score"], "provider": c["provider"], "source_url": src, "collection_id": cid})
        person = self.s.enroll(faces, label=label, person_id=person_id, origin="collected")
        self.s.audit("collection_confirmed", collection_id=cid, query=m["query"], person_id=person["person_id"], selected=len(faces),
                     not_selected=len(m["candidates"]) - len({s_[0] for s_ in seen}),
                     sources=[{"provider": f["provider"], "host": _host(f["source_url"]), "image_sha256": f["image_sha256"]} for f in faces])
        gone = self._remove_dir(cid)                                     # unpicked candidates are not kept — meta is deleted first so the same collection cannot be confirmed again
        if not gone:
            self.confirmed.add(cid)                                      # the list could not be deleted — not shown again for checking · in lists · as thumbnails
            self._save_confirmed()
        return {"person": person, "selected": len(faces), "collection_removed": gone}

    def _remove_dir(self, cid: str) -> bool:
        """Deletes a collection folder → True if the collection is gone (meta deleted). Meta is deleted first — even if the rest cannot be deleted, it does not reappear in lists · checks,
        and cleanup (expire) deletes the remaining leftovers again. False if meta cannot be deleted (the collection stays as it is)."""
        d = self._cdir(cid)
        try:
            (d / "meta.json").unlink(missing_ok=True)
        except OSError:
            pass
        identity._rmtree_ok(d)
        try:
            return not (d / "meta.json").exists()
        except OSError:
            return False

    def _discard(self, cid: str, reason: str) -> str | None:
        """Discards one collection (inside the lock) → None (absent) · "done" (all deleted) · "partial" (removed from the list, leftovers remain — cleanup deletes them again) ·
        "failed" (even the list meta could not be deleted — it stays, audit collection_discard_failed). If it is running, the job stops without writing more."""
        with self.lock:
            m = self._meta(cid)
            if m is None:
                return None
            if cid in self.running and self.running[cid].is_alive():
                self.stopped.add(cid)
            if not self._remove_dir(cid):
                if reason == "user" or cid not in self.reported:             # user discards are always written · automatic cleanup only on the first failure
                    self.s.audit("collection_discard_failed", collection_id=cid, reason=reason)
                self.reported.add(cid)
                return "failed"
            self.reported.discard(cid)
            left = self._cdir(cid).exists()
            self.s.audit("collection_discarded", collection_id=cid, reason=reason, candidates=len(m.get("candidates") or []),
                         **({"removal_incomplete": True} if left else {}))
            if cid in self.confirmed:
                self.confirmed.discard(cid)
                self._save_confirmed()
            return "partial" if left else "done"

    def discard(self, cid: str, reason: str = "user") -> bool:
        """User discard → True if it existed. If even the list (meta) could not be deleted, collection_discard_failed (500) — it does not claim 'discarded'"""
        got = self._discard(cid, reason)
        if got == "failed":
            raise IdentityError("collection_discard_failed", i18n.Msg("collect.error.discard_failed", collection_id=str(cid)), 500)
        return got is not None

    def discard_all(self, reason: str) -> dict:
        """Discards all collections → {collections_removed: number actually deleted}. Leftover folders without meta (remains of deletion) are deleted too."""
        n = 0
        with self.lock:
            if self.root.is_dir():
                for d in list(self.root.iterdir()):
                    if not d.is_dir():
                        continue
                    got = self._discard(d.name, reason)
                    if got is None:                                      # leftovers without meta (remains of deletion)
                        if d.name in self.running and self.running[d.name].is_alive():
                            self.stopped.add(d.name)
                        identity._rmtree_ok(d)
                    n += got in ("done", "partial")                      # collections that are gone as collections (leftovers are counted separately as remaining)
        return {"collections_removed": n}

    def expire(self) -> list:
        """Discards collections past their period (24 hours), and also deletes collection leftovers whose list (meta) is missing or broken (remains of deletion) (even while collection is on).
        Collections whose expiry time cannot be read count as expired. Collections that could not be discarded are counted in the status's retention_incomplete.collections —
        the audit log (collection_discard_failed) only on the first failure. A temporary read error (unknown) does not delete anything."""
        gone, now, failed, err, seen, whole = [], time.time(), set(), None, set(), False
        with self.lock:
            try:
                for d in (sorted(self.root.iterdir()) if self.root.is_dir() else []):   # in a fixed order (so tests are deterministic)
                    if not d.is_dir() or (d.name in self.running and self.running[d.name].is_alive()):
                        continue
                    seen.add(d.name)
                    st, m = self._meta_read(d.name)
                    if st == "garbage":
                        if not identity._rmtree_ok(d):
                            if os.path.lexists(d / "meta.json"):          # only leftovers that still have a list — leftovers without one are counted by cleanup_incomplete (not counted twice)
                                failed.add(d.name)                       # even the leftovers could not be deleted — counted as remaining
                            continue
                        try:
                            self.s.audit("collection_fragment_removed", collection_id=d.name[:40])
                        except OSError as e:                             # the audit log could not be written — move on to the next collection (reported as a stage error at the end)
                            err = err or e
                        continue
                    if st != "ok" or not self._expired(m, now):
                        continue
                    try:
                        got = self._discard(d.name, "expired")
                    except OSError as e:                                 # the audit log could not be written — count it as remaining and move on to the next collection (reported as a stage error at the end)
                        got, err = "failed", err or e
                    if got in ("done", "partial"):
                        gone.append(d.name)
                    elif got == "failed":
                        failed.add(d.name)
                whole = True
            finally:                                                     # even if it stops midway, what was counted so far shows in the status · earlier counts not seen this time are kept
                self.s._overdue["collections"] = failed if whole else failed | (self.s._overdue["collections"] - seen)
        if err is not None:
            raise err
        return gone
