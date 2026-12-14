"""External LLM quick answer.

Sends the input (a photo·video·the current scene of a session) and the question as-is to the external LLM the user registered and receives an answer.
- An option separate from the local path (detection·tracking·evidence). The answer has no evidence such as boxes·segments and is not verified — it is shown as-is.
- A quote (provider·model·what is sent·expected tokens·cost) is shown first, and it runs only when the user consents to the external transfer and sends that quote number along.
- Basis (measured with Gemini 3.6 Flash): 25-second video $0.0021·4.6 s, 9-second video $0.0009, 1080p photo $0.0009. For asking once about a short video,
  the external one was faster and cheaper and got a dog count in a street video more right. Live·long-duration·evidence·personal data belong to the local path.

What is sent:
- Photo: that photo (long side ≤ 1280).
- Video: for Gemini the video file itself (≤ 18MB); otherwise (other providers·large files) up to 16 evenly sampled frames (with their times written).
- Camera·screen session: one image of the current scene.
Face blurring (face_blur.py — images sent out, out_general, on by default): detected faces in photos · frames · the current scene are blurred before sending. Video files cannot be blurred,
so then frames are sent. Whether blurring applies goes into the quote and into the quote number. If blurring is required but the face detection model is missing, nothing is sent.
"""
from __future__ import annotations

import base64
import hashlib
import json
import threading
import time

from . import contract, device, i18n

MAX_FRAMES = 16
INLINE_VIDEO_MAX = 18 * 1024 * 1024
IMG_SIDE = 1280
TEXT_MAX = 500
OUT_TOKENS = 400
# expected tokens (for quotes): Gemini measured (1080p photo 1,100 · video 91 per second), others are rough values
EST = {"gemini": {"image": 1100, "video_per_s": 91, "basis": i18n.Msg("quick.estimate.measured")}, "other": {"image": 1500, "basis": i18n.Msg("quick.estimate.rough")}}
SYSTEM = ("You answer a question about the attached image, video or video frames for a desktop video-analysis tool. "
          "Answer in the language of the question, in at most three sentences. Say only what is visible; if you cannot tell, say so. "
          "When counting, give the number and say whether it is exact or approximate. When frames are given, their times are listed in the question.")
NOTE = i18n.Msg("quick.note")                                     # written in the requested language in the quote, in the source language in records


class QuickError(Exception):
    def __init__(self, code: str, message, status: int = 400, details: dict | None = None, retryable: bool | None = None):
        self.msg, message = i18n.split(message)                    # text or id and values (i18n.Msg)
        super().__init__(message)
        self.code, self.message, self.status, self.details, self.retryable = code, message, status, details, retryable


def _h(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _backend():
    from . import improve
    return improve._vlm_backend()


def _plan(svc, inp: dict, provider: str | None, blur: bool = False) -> dict:
    """What to send and how (shared by quote·run) → {"mode", "frames"?, "seconds"?, "what"}. what is a sentence (i18n.Msg).
    blur: faces are blurred before sending — video files cannot be blurred, so frames are sent."""
    pr = inp.get("probe") or {}
    if inp["kind"] == "image":
        return {"mode": "image", "what": i18n.Msg("quick.send.photo", side=str(IMG_SIDE))}
    if inp["kind"] in ("camera", "screen"):
        own = i18n.kept(inp, "name") if inp.get('name') is not None else str(inp['kind'])
        ko = str(inp.get('name')) if i18n.DEFAULT == i18n.KO else i18n.ko_text(own)                  # the Korean side is Korean on any server
        return {"mode": "session_frame", "what": i18n.Msg("quick.send.session_frame", name=i18n.forms(ko, own))}
    dur = float(pr.get("duration_s") or 0)
    size = int(inp.get("size_bytes") or 0)
    inline = provider == "gemini" and 0 < size <= INLINE_VIDEO_MAX
    if inline and not blur:
        return {"mode": "video", "seconds": dur, "what": i18n.Msg("quick.send.video_file", size_mb=f"{size / 1e6:.1f}", seconds=f"{dur:.0f}")}
    n = int(max(4, min(MAX_FRAMES, round(dur) or MAX_FRAMES)))
    what = (i18n.Msg("quick.send.frames_face_blur", frames=str(n), side=str(IMG_SIDE)) if inline
            else i18n.Msg("quick.send.frames_provider", frames=str(n), side=str(IMG_SIDE)) if provider != "gemini"
            else i18n.Msg("quick.send.frames_too_large", max_mb=str(INLINE_VIDEO_MAX // 1024 ** 2), frames=str(n), side=str(IMG_SIDE)))
    return {"mode": "frames", "frames": n, "seconds": dur, "what": what}


def quote(svc, input_id: str, text: str) -> dict:
    """Quote — sends nothing. Sentences are rendered in the requested language (the quote number is the same regardless of language)."""
    return i18n.resolve(_quote(svc, input_id, text))


def _quote(svc, input_id: str, text: str) -> dict:
    """The inside of quote — returns with sentences held as ids and values (i18n.Msg) (so they can be raised as error details at start or written to records in the source language)."""
    import llm_router
    from . import improve
    inp = svc.store.get_input(input_id or "")
    if inp is None:
        raise QuickError("input_not_found", i18n.Msg("input.not_found", input_id=str(input_id)), 404)
    q = (text or "").strip()
    if not q or len(q) > TEXT_MAX:
        raise QuickError("bad_request", i18n.Msg("quick.text_length", text_max=str(TEXT_MAX)), 400)
    backend, why = _backend()
    base = {"input_id": input_id, "text": q, "server_instance_id": svc.sid, "option": "external_quick_answer", "consent_required": "external_send",
            "sends_external": True, "note": NOTE}
    if not backend:
        return {**base, "available": False, "why_unavailable": why}
    provider, model = llm_router.provider_of(backend[1]), backend[3]
    if not (inp.get("probe") or {}).get("decodable"):
        return {**base, "available": False, "why_unavailable": i18n.Msg("quick.input_unreadable")}
    blur = svc.face_blur_policy()["out_general"]                      # face blurring of images sent out (on by default)
    if blur and not svc.face_blur_ready():
        return {**base, "available": False, "why_unavailable": i18n.Msg("identity.face_blur.models_missing")}
    plan = _plan(svc, inp, provider, blur)
    est = EST["gemini" if provider == "gemini" else "other"]
    tin = 150 + (est["image"] if plan["mode"] in ("image", "session_frame") else
                 int(EST["gemini"]["video_per_s"] * plan["seconds"]) if plan["mode"] == "video" else est["image"] * plan["frames"])
    price = llm_router.price_of(model)
    cost = round((tin * price[0] + OUT_TOKENS * price[2]) / 1e6, 5) if price else None
    estimate = {"input_tokens": tin, "output_tokens_max": OUT_TOKENS, "cost_usd": cost,
                "basis": est["basis"] if price else i18n.Msg("quick.estimate.unpriced", basis=est["basis"])}
    # the quote number is made from the source text — the same quote has the same number even in another request language (so the user can start with the quote they saw even after the app changes language)
    body = {"provider": provider, "model": model, "url_host": backend[1].split("/")[2], "key_fp": improve._key_fp(backend[2]),
            "input": inp.get("sha256") or inp.get("session_id"), "text": q, "mode": plan["mode"], "frames": plan.get("frames"), "estimate": i18n.resolve_source(estimate),
            "face_blur": blur}
    return {**base, "available": True, "provider": provider, "provider_model": model, "mode": plan["mode"], "what_is_sent": i18n.Msg("quick.what_is_sent", what=plan["what"]),
            "estimate": estimate, "quote_id": _h(body), "face_blur": {"applied": blur, "note": i18n.Msg("quick.face_blur_note" if blur else "identity.face_blur.outbound_off")},
            "privacy": i18n.Msg("quick.privacy_blurred" if blur else "quick.privacy")}


def fingerprint(body: dict) -> dict:
    return {"op": "quick_answer.start", "input_id": body.get("input_id"), "text": (body.get("text") or "").strip(),
            "consent_external_send": (body.get("consent") or {}).get("external_send") is True,
            "expected_quote_id": body.get("expected_quote_id"), "sid": body.get("expected_server_instance_id")}


def start(svc, body: dict) -> dict:
    q = _quote(svc, body.get("input_id") or "", body.get("text") or "")
    if not q["available"]:
        raise QuickError("option_unavailable", q.get("why_unavailable") or i18n.Msg("quick.option_unavailable"), 409)
    if (body.get("consent") or {}).get("external_send") is not True:
        raise QuickError("consent_required", i18n.Msg("quick.external_send_consent_required"), 400,
                         details={"quote_id": q["quote_id"], "what_is_sent": q["what_is_sent"], "estimate": q["estimate"]})
    if not body.get("expected_quote_id"):
        raise QuickError("quote_required", i18n.Msg("quick.quote_required"), 400, details={"quote_id": q["quote_id"], "estimate": q["estimate"]})
    if body["expected_quote_id"] != q["quote_id"]:
        raise QuickError("quote_changed", i18n.Msg("quick.quote_changed"), 409,
                         details={"quote_id": q["quote_id"], "estimate": q["estimate"], "what_is_sent": q["what_is_sent"]})
    backend, _ = _backend()
    inp = svc.store.get_input(body["input_id"])
    rec = {"quick_answer_id": svc.new_quick_id(), "input_id": inp["input_id"], "input_kind": inp["kind"], "text": q["text"], "state": "running",
           "created_at": device.now(), "command_id": body.get("command_id"), "server_instance_id": svc.sid, "quote_id": q["quote_id"],
           "provider": q["provider"], "provider_model": q["provider_model"], "mode": q["mode"], "what_was_sent": "", "face_blur": q["face_blur"]["applied"],
           "estimate": i18n.resolve_source(q["estimate"]), "note": ""}        # records get the source text, the id and values go to the side field (rendered in that request's language when read)
    i18n.keep(rec, "what_was_sent", q["what_is_sent"])
    if isinstance(q["estimate"].get("basis"), i18n.Msg):
        i18n.keep(rec, "estimate.basis", q["estimate"]["basis"])
    i18n.keep(rec, "note", NOTE)
    svc.put_quick(rec)
    threading.Thread(target=_run, args=(svc, rec, backend, inp), daemon=True).start()
    return rec


def _jpeg(img, side: int = IMG_SIDE) -> bytes:
    import cv2
    if img is None:                                                     # the image file could not be read (deleted or broken) — the same name as the run error (input_decode_failed); resending gives the same
        raise QuickError("input_decode_failed", i18n.Msg("quick.image_unreadable"))
    h, w = img.shape[:2]
    s = side / max(h, w)
    if s < 1:
        img = cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 88])
    if not ok:
        raise QuickError("frame_encode_failed", i18n.Msg("quick.frame_encode_failed"))      # resending gives the same — not tagged as llm_failed (retry)
    return buf.tobytes()


def _images(svc, inp: dict, plan: dict, blur: bool = False) -> tuple[list, str]:
    """The images to send (JPEG) and the description to attach to the question. blur: detected faces are blurred before sending (an error if the face detection model is missing or blurring fails — the original is not sent)."""
    import cv2
    import numpy as np
    from . import improve

    def out(img):
        if img is not None and blur:
            svc.outbound_blur(img, force=True)                          # blur the image directly (no person boxes, so only detected faces)
        return _jpeg(img)
    if plan["mode"] == "session_frame":
        from .sessions import STALL_S
        data, age = svc.session_frame_age(inp["session_id"])
        if age > STALL_S:                                               # the input has stopped — 'the current scene' is not answered with an old frame, as a run's snapshot
            raise QuickError("session_stalled", i18n.Msg("run.session_stalled", seconds=f"{age:.0f}"), retryable=True)
        img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
        if img is None:                                                 # this scene could not be decoded — retrying with the next scene may work
            raise QuickError("input_decode_failed", i18n.Msg("quick.image_unreadable"), retryable=True)
        return [out(img)], ""
    path = str(svc.store.input_dir(inp["input_id"]) / inp["file"])
    if plan["mode"] == "image":                                       # send only the image the quote bound (sha256 at registration) — decode the measured bytes as-is
        data = contract.read_verified(path, inp.get("sha256"), inp.get("size_bytes"))
        if data is None:
            raise QuickError("input_decode_failed", i18n.Msg("quick.image_unreadable"))   # the code the app knows, as-is (the same guidance as an unreadable image)
        return [out(cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR))], ""
    if not contract.same_file(path, inp.get("sha256")):              # video: samples are taken only from the same file as at registration (a video edited in place is not sent)
        raise QuickError("input_decode_failed", i18n.Msg("quick.video_frames_unreadable"))
    pr = inp["probe"]
    total, fps = int(pr.get("frames") or 0), float(pr.get("fps") or 30.0)
    n = plan["frames"]
    idx = [int(round(i * (total - 1) / (n - 1))) for i in range(n)] if total > n else list(range(max(1, total)))
    sent, times = [], []
    for fi in idx:
        img = improve.video_frame(path, fi)
        if img is not None:
            sent.append(out(img))
            times.append(f"{fi / fps:.1f}s")
    if not sent:
        raise QuickError("input_decode_failed", i18n.Msg("quick.video_frames_unreadable"))
    return sent, f"\n(These are {len(sent)} frames sampled evenly from a {total / fps:.0f}-second video, at: {', '.join(times)}.)"


def _run(svc, rec: dict, backend, inp: dict):
    import llm_router
    t0 = time.time()
    try:
        provider = llm_router.provider_of(backend[1])
        blur = rec.get("face_blur") is True or svc.face_blur_policy()["out_general"]   # per the quote; if blurring was turned on meanwhile, blur
        plan = _plan(svc, inp, provider, blur)
        if plan["mode"] != rec["mode"]:
            raise QuickError("quote_changed", i18n.Msg("quick.send_mode_changed"))
        if plan["mode"] == "video":
            answer, usage, sent = _gemini_video(backend, inp, svc, rec["text"])
        else:
            imgs, extra = _images(svc, inp, plan, blur)
            body = {"messages": [{"role": "system", "content": SYSTEM},
                                 {"role": "user", "content": [{"type": "text", "text": rec["text"] + extra}]
                                  + [{"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(b).decode()}} for b in imgs]}],
                    "max_tokens": OUT_TOKENS, "temperature": 0}
            r, rb = llm_router.post_chat(backend, body, "quick_answer", 180)
            j = r.json()
            answer, usage = (j["choices"][0]["message"]["content"] or "").strip(), j.get("usage") or {}
            sent = {"kind": "images", "count": len(imgs), "bytes": sum(len(b) for b in imgs)}
        if not answer:
            raise QuickError("empty_answer", i18n.Msg("quick.empty_answer"))
        rec.update(state="succeeded", answer=answer[:4000], usage={k: usage.get(k) for k in ("prompt_tokens", "completion_tokens", "total_tokens") if usage.get(k) is not None},
                   cost_usd=llm_router.cost_usd(rec["provider_model"], usage), sent=sent)
    except Exception as e:                                              # noqa: BLE001
        msg = str(getattr(e, "message", None) or e)[:400]
        code = getattr(e, "code", None) or ("llm_quota_exhausted" if "429" in msg and any(k in msg.lower() for k in ("credit", "quota", "billing")) else "llm_failed")
        again = e.retryable if isinstance(e, QuickError) and e.retryable is not None else code == "llm_failed"
        rec.update(state="failed", error={"code": code, "message": "", "retryable": again})
        i18n.keep(rec, "error.message", i18n.clip(i18n.msg_of(e), 400) if i18n.msg_of(e) is not None else str(msg))   # for a sentence, keep it with its id (rendered in that request's language when read)
    rec.update(finished_at=device.now(), seconds=round(time.time() - t0, 1))
    svc.put_quick(rec)


def _gemini_video(backend, inp: dict, svc, text: str) -> tuple[str, dict, dict]:
    """Puts the video file as-is into Gemini's native API (the OpenAI-compatible endpoint does not accept video). Usage is recorded converted to the OpenAI shape."""
    import requests
    import llm_router
    _, url, key, model = backend
    host = url.split("/")[2]
    data = (svc.store.input_dir(inp["input_id"]) / inp["file"]).read_bytes()
    if hashlib.sha256(data).hexdigest() != inp.get("sha256"):           # only the same video as at registration is sent (guards against a video edited in place)
        raise QuickError("input_decode_failed", i18n.Msg("quick.video_frames_unreadable"))
    mime = {".mp4": "video/mp4", ".webm": "video/webm", ".mkv": "video/x-matroska", ".mov": "video/quicktime", ".avi": "video/x-msvideo",
            ".ogv": "video/ogg", ".m4v": "video/mp4"}.get("." + inp["file"].rsplit(".", 1)[-1].lower(), "video/mp4")
    body = {"systemInstruction": {"parts": [{"text": SYSTEM}]},
            "contents": [{"role": "user", "parts": [{"inline_data": {"mime_type": mime, "data": base64.b64encode(data).decode()}}, {"text": text}]}],
            "generationConfig": {"temperature": 0, "maxOutputTokens": OUT_TOKENS * 4, "thinkingConfig": {"thinkingLevel": "low"}}}
    t0 = time.time()
    api = f"https://{host}/v1beta/models/{model}:generateContent"
    r = requests.post(api, json=body, headers={"Content-Type": "application/json", "x-goog-api-key": key}, timeout=300)
    if r.status_code == 400 and "thinking" in (r.text or "").lower():
        body["generationConfig"].pop("thinkingConfig", None)
        r = requests.post(api, json=body, headers={"Content-Type": "application/json", "x-goog-api-key": key}, timeout=300)
    if not r.ok:
        raise requests.HTTPError(f"HTTP {r.status_code}: {llm_router.error_message(r)[:200]}", response=r)
    d = r.json()
    u = d.get("usageMetadata") or {}
    usage = {"prompt_tokens": int(u.get("promptTokenCount") or 0), "completion_tokens": int(u.get("candidatesTokenCount") or 0),
             "total_tokens": int(u.get("totalTokenCount") or 0)}
    llm_router.record_usage("quick_answer", model, usage, (time.time() - t0) * 1000)
    answer = "".join(p.get("text", "") for p in ((d.get("candidates") or [{}])[0].get("content") or {}).get("parts", [])).strip()
    return answer, usage, {"kind": "video", "bytes": len(data), "mime": mime}
