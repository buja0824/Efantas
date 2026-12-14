"""Face-blur categories (blurred by default, switched on and off per category).

Blurs the faces of detected people on the app screen and in outbound pictures. Only the faces of searched targets are left unblurred by default, for verification (terms Article 7(7) — a person must verify).
Turning blurring off is treated like turning on a risky feature: consent to the terms (appendix A-6; for outbound pictures of person-identification runs, A-7 plus the confirmation phrase) · audit log ·
when the terms version changes, blurring returns until consent is given again (on hold). Turning blurring back on always works. The setting lives in IdentityStore — it uses the same gate (loopback + admin token),
setting version · audit log (MCP does not send the admin token, so it cannot turn blurring off).

Categories (name the app sends → storage field · consent needed to turn it off):
  app_others    app screen — faces of people other than the searched target in person-identification runs      face_unblur_others        A-6
  app_target    app screen — faces of the searched target in person-identification runs (not blurred by default)   blur_target (old field)   no consent (covered by A-1)
  app_general   app screen — result pictures · target crops of runs other than person identification · alarms of the old live search · recording-analysis pictures   face_unblur_general   A-6
  out_identity  outbound — pictures of person-identification runs (connected external LLM tools)               face_unblur_out_identity  A-7 + confirmation phrase
  out_general   outbound — all other pictures (connected external LLM tools · external LLM quick answer · external vision model confirmation · unknown improvement ·
                automatic correction of the old live search)                                                  face_unblur_out_general   A-6

Not blurred (stated in the terms): the live view (camera · screen preview, the old live monitor), model processing inside the analysis server (detection · identification · this PC's vision model confirmation),
reference faces and internet-collection candidates (the user must verify them), and the input material the user supplied itself.

Result pictures of person-identification runs are made with the settings at run time — a display copy (<ev>.jpg) and a copy with all faces blurred (<ev>.anon.jpg). If blurring is turned on afterwards, the all-blurred copy is
shown (a copy that cannot honor the setting is not served), and a turned-off setting applies only to later runs — that run's target crops also use whichever of the run-time setting and the current setting blurs more.
Pictures and target crops of runs other than person identification follow the current setting each time they are viewed. A run whose plan cannot be read may or may not be a person-identification run, so all faces are always blurred.
Blurring applies only to detected faces and to the head positions of people whose face was not detected (when there is a person box) — it is not full anonymization.
Without a face-detection model, pictures that need blurring are neither served nor sent (the original is not used instead).
"""
from __future__ import annotations

CATEGORIES = ("app_others", "app_target", "app_general", "out_identity", "out_general")
SWITCH = {"app_others": "face_unblur_others", "app_general": "face_unblur_general",
          "out_identity": "face_unblur_out_identity", "out_general": "face_unblur_out_general"}     # each field stores 'blurring turned off' (same pattern as risky-feature switches — on means 'not blurred')
DEFAULT_BLUR = {"app_others": True, "app_target": False, "app_general": True, "out_identity": True, "out_general": True}
CONSENT_KEY = {"face_unblur_others": "face_unblur", "face_unblur_general": "face_unblur", "face_unblur_out_general": "face_unblur",
               "face_unblur_out_identity": "face_unblur_identity_out"}
MODES = ("app", "strict", "outbound", "original")                # ways evidence pictures · crops are served (original only inside the server — not accepted over HTTP)
KINDS = ("identity", "general", "unknown")                       # run kinds — unknown: the plan cannot be read, so it is unknown whether it is a person-identification run (always blur everything)


def evidence_need(mode: str, kind: str, pol: dict) -> tuple:
    """Blurring needed when serving one evidence picture → (need, rule). need: "all" (every detected face) · "view" (person-identification run — per the app screen setting) · "none" (original).
    rule: the deciding category (app_identity · app_general · out_identity · out_general · strict · unknown_run · internal). An outbound picture of a person-identification run, with blurring turned off,
    is the same picture as on the app screen. For runs whose plan cannot be read (unknown) it is not known which setting applies, so all faces are always blurred."""
    if mode == "original":
        return "none", "internal"
    if mode == "strict":
        return "all", "strict"
    if kind == "unknown":
        return "all", "unknown_run"
    if kind == "identity":
        if mode == "outbound":
            return ("all" if pol["out_identity"] else "view"), "out_identity"
        return "view", "app_identity"
    if mode == "outbound":
        return ("all" if pol["out_general"] else "none"), "out_general"
    return ("all" if pol["app_general"] else "none"), "app_general"


def crop_blur(mode: str, kind: str, pol: dict, run_time: dict | None = None) -> tuple:
    """Target crop (cut from the original input on demand) → (blur_others, blur_target, rule). For the app screen of person-identification runs (and outbound with blurring off), whichever of the current setting and the run-time setting
    blurs more — a turned-off setting applies only to later runs (same as evidence pictures). run_time: {blur_others, blur_target} (both blurred if unknown)."""
    need, rule = evidence_need(mode, kind, pol)
    if need == "all":
        return True, True, rule
    if need == "none":
        return False, False, rule
    rt = run_time if isinstance(run_time, dict) else {}
    return (bool(pol["app_others"]) or rt.get("blur_others") is not False), (bool(pol["app_target"]) or rt.get("blur_target") is not False), rule


def main_view(side) -> dict | None:
    """Content of <ev>.anon.json → what was blurred in the display copy (<ev>.jpg) of a person-identification run {others_blurred, target_blurred, kept_faces, blurred}.
    Only records made at run time (generated == "run") are read — records of copies made on request (runs other than person identification) say nothing about the display copy. None if absent (unknown —
    treated as not blurred). Old records (before the main field existed — non-target faces were always blurred): non-target faces were blurred, and whether the target was covered is unknown. Non-numeric values are unknown (None)."""
    if not isinstance(side, dict) or side.get("generated") != "run":
        return None
    m = side.get("main")
    if not isinstance(m, dict):
        return {"others_blurred": True, "target_blurred": False, "kept_faces": None, "blurred": None}
    num = lambda v: v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None     # noqa: E731
    return {"others_blurred": m.get("others_blurred") is True, "target_blurred": m.get("target_blurred") is True,
            "kept_faces": num(m.get("kept_faces")), "blurred": num(m.get("blurred"))}


def view_ok(view, pol: dict) -> bool:
    """Whether the display copy of a person-identification run honors the current app screen setting — if not, the copy with all faces blurred is served.
    For the target there must be a 'covered' record (target_blurred) — even with 0 kept faces, the head position of an undetected target may be untouched."""
    if view is None:
        return not (pol["app_others"] or pol["app_target"])
    return (view["others_blurred"] or not pol["app_others"]) and (view["target_blurred"] or not pol["app_target"])


def view_label(view) -> str:
    """Value of the response header (X-Efantas-Face-Blur): all · partial · none"""
    if view is None:
        return "none"
    if view["others_blurred"] and view["target_blurred"]:
        return "all"
    if view["others_blurred"] or (view.get("blurred") or 0) > 0:          # if the number blurred is unknown, do not claim it was blurred
        return "partial"
    return "none"


def person_roles(plan) -> set:
    """Roles in the plan that look for people — detection classes include person, or attribute · free-phrase nodes treat it as a person (target_type · about), or the role of a person-identification node.
    Open-vocabulary detection uses the query text as the label ('worker' etc.) — looking only at labels would fail to cover those people's head positions."""
    out = set()
    for n in (plan or {}).get("nodes") or [] if isinstance(plan, dict) else []:
        p = n.get("params") if isinstance(n, dict) else None
        rid = p.get("role_id") if isinstance(p, dict) else None
        if not isinstance(rid, str):
            continue
        cls = p.get("classes")
        if n.get("block") == "identity.face" or p.get("target_type") == "person" or p.get("about") == "person" or (isinstance(cls, list) and "person" in cls):
            out.add(rid)
    return out


ANY_ROLE = frozenset({"*"})                                     # roles unknown (the plan cannot be read) — treat every detection as a person candidate


def person_boxes(items, frame_index: int, roles=()) -> list:
    """Person boxes of that frame — detections labeled person or belonging to a role that looks for people (all detections if roles is ANY_ROLE)"""
    anyr = "*" in roles
    return [[int(v) for v in it["bbox"]] for it in items or [] if isinstance(it, dict) and it.get("kind") == "detection" and isinstance(it.get("bbox"), list)
            and (anyr or str(it.get("label")) == "person" or it.get("role_id") in roles) and int((it.get("frame_ref") or {}).get("frame_index", 0)) == frame_index]


def blur_frame(eng, identity, img, people=(), targets=(), blur_others: bool = True, blur_target: bool = True, faces=None) -> dict:
    """Blur the picture directly. people: the person boxes of this picture (targets included — for people whose face was not detected, the head position is covered),
    targets: among them, the boxes of the searched targets (people judged to be the same person in person identification). → {faces, heads, kept} (blurred faces · covered head positions · number of target faces kept)"""
    faces = (eng.detect(img, upscale=True) if min(img.shape[:2]) >= 16 else []) if faces is None else faces   # very small crops have no faces · small faces are also searched for at double size
    targets = [list(map(int, b)) for b in targets]
    allp = [list(map(int, b)) for b in people]
    allp += [t for t in targets if t not in allp]
    others = [b for b in allp if b not in targets]
    fmap = identity.assign_faces(allp, faces) if targets else {}       # face → person (same rule as identification — so one face does not go to two overlapping people)
    tf = [fmap[i] for i, b in enumerate(allp) if b in targets and i in fmap]
    tboxes = [f["bbox"] for f in tf]
    n = nh = 0
    if blur_others:
        n += eng.blur(img, faces, keep=[] if blur_target else tboxes)
        nh += eng.blur(img, identity.head_boxes(others, faces))
    elif blur_target:
        n += eng.blur(img, tf)
    if blur_target:
        nh += eng.blur(img, identity.head_boxes(targets, faces))
    return {"faces": n, "heads": nh, "kept": 0 if blur_target else len(tf)}       # kept: number of target faces left unblurred (non-target faces are decided by blur_others)
