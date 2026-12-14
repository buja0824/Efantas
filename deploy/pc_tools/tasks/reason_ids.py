"""Message ID table of verdict reasons — the IDs usable for each reason code (reason_code).

The worker process (worker.py · identity.py) composes reasons as sentences (ID and values), and the server compares that ID and those values against this table when it stores them in the side file of the run:
wrapping sentences (WRAPPERS below) carry the inner reason as a value (reason), so the innermost ID reached by peeling them must match the reason code of that item.
Places with a wrongly attached ID (a sentence of another reason · a sentence missing the identification caution) go out in the source text in other languages too — the source text beats a wrong translation.
When adding a new reason, add it here too (the tests compare it place by place)."""
from __future__ import annotations

WRAPPERS = frozenset({"run.reason.ocr_none_read", "run.reason.ocr_unreadable", "run.reason.vote_unknown", "run.reason.vote_unmeasured"})   # carry the inner reason in the value reason
PARTS = frozenset({"run.reason.part.median_of", "run.reason.part.color_ratios", "run.reason.part.tally"})                                  # pieces inside reasons (used only as values)
GENERIC = frozenset({"run.reason.attribute_not_judged", "run.reason.text_not_read"})   # generic fallback sentences used when a received verdict has no reason text — they fit any code (match.parent · video majority vote)
NO_GENERIC = frozenset({"unverified_identity"})                        # codes that cannot use the generic sentences — an identity match always carries the caution sentence (so a missing translation does not erase the caution)

BY_CODE = {
    "face_not_found": {"run.reason.face_not_found"},
    "unverified_identity": {"run.reason.identity_match_unverified"},
    "identity_single_observation": {"run.reason.identity_single_observation"},
    "identity_unsure": {"run.reason.identity_unsure"},
    "face_too_small": {"run.reason.face_too_small"},
    "unmeasured": {"run.reason.example_unmeasured", "run.reason.color_unmeasured", "run.reason.default_threshold_unmeasured"},
    "example_weaker_match": {"run.reason.example_weaker_match"},
    "example_similarity_unsure": {"run.reason.example_similarity_unsure"},
    "selection_not_found": {"run.reason.selection_not_found"},
    "region_missing": {"run.reason.ocr_region_too_small", "run.reason.no_attribute_judgment", "run.reason.color_too_few_pixels",
                       "run.reason.head_out_of_frame", "run.reason.region_not_cropped", "run.reason.no_observation_crops"},
    "ocr_low_confidence": {"run.reason.ocr_low_score", "run.reason.text_not_read"},
    "format_mismatch": {"run.reason.ocr_too_few_chars"},
    "observations_disagree": {"run.reason.ocr_observations_disagree", "run.reason.observations_disagree"},
    "attribute_low_confidence": {"run.reason.attribute_not_judged", "run.reason.color_unsure", "run.reason.below_measured_threshold",
                                 "run.reason.below_default_threshold"},
    "text_not_read": {"run.reason.no_text_line_reading", "run.reason.no_text_judgment"},
    "parent_ambiguous": {"run.reason.text_spans_targets", "run.reason.plate_spans_vehicles", "run.reason.text_in_overlap"},
    "text_not_found": {"run.reason.text_not_found_on_target"},
    "plate_not_found": {"run.reason.plate_not_found_on_vehicle", "run.reason.no_plate_judgment"},
    "insufficient": {"run.reason.insufficient"},
    "needs_confirmation": {"run.reason.phrase_not_ranked", "run.reason.phrase_similarity"},
    "occluded": {"run.reason.head_hidden"},
    "attribute_unreliable": {"run.reason.unreliable_present", "run.reason.unreliable_absent"},
    "majority_vote": {"run.reason.majority_vote"},
}


def innermost(msg_id: str, params: dict) -> tuple:
    """(innermost ID, its values) after peeling the wrapping sentences — (None, None) if the reason value of a wrapping sentence is not a sentence"""
    depth = 0
    while msg_id in WRAPPERS:
        inner = params.get("reason")
        if depth > 8 or not hasattr(inner, "id"):                     # too deep, or the inner reason is plain text (the worker process puts in sentences only)
            return None, None
        msg_id, params, depth = inner.id, inner.params, depth + 1
    return msg_id, params


def fits(code, message) -> bool:
    """Do the reason code and the sentence (Msg) match — the innermost ID after peeling the wrapping sentences must be an ID of that code"""
    if not isinstance(code, str) or not hasattr(message, "id"):
        return False
    mid, _ = innermost(message.id, message.params)
    return mid is not None and (mid in BY_CODE.get(code, ()) or (mid in GENERIC and code not in NO_GENERIC))
