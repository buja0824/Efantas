"""Blocks this executor actually implements (BlockSpec, contracts/v0/block.schema.json).

implemented=True means worker.py has code to run it. Whether models·devices are ready is judged separately by the planner's readiness.
Raising the version means params_schema·port meanings changed — if it differs from a saved plan's block_version, the pre-run check rejects it.
"""
from __future__ import annotations

from . import contract, i18n

V = "0.1.0"


def _spec(block_id, description, inputs, outputs, params_schema, model_required, limitations):
    return {"spec_version": contract.SPEC_VERSION["block"], "block_id": block_id, "block_version": V, "description": description,
            "inputs": inputs, "outputs": outputs, "params_schema": params_schema, "model_required": model_required,
            "implemented": True, "limitations": limitations}


def _obj(props: dict, required: list) -> dict:
    return {"type": "object", "properties": props, "required": required, "additionalProperties": False}


BLOCKS = {b["block_id"]: b for b in (
    _spec("source.image", "Reads one registered image input as a frame at its original resolution (frame_index 0, pts_s 0).",
          [], [{"name": "frame", "type": "frame"}],
          _obj({"input_id": {"type": "string", "minLength": 1}}, ["input_id"]), False,
          ["One image only (jpg, png, bmp, webp). Video, camera and screen inputs are handled by other blocks (source.video, source.session, source.session_frame)",
           "Coordinates are original pixels with the EXIF orientation applied, exactly as the image appears on screen",
           "Right before the run, the file is checked again against the sha256 recorded at registration; if it differs, the run fails with input_changed"]),
    _spec("detect", "Finds objects of the given classes in the frame (the current PC detector).",
          [{"name": "frame", "type": "frame", "required": True}], [{"name": "objects", "type": "objects"}],
          _obj({"role_id": {"type": "string", "minLength": 1},
                "classes": {"type": "array", "items": {"type": "string"}, "minItems": 1},
                "score_min": {"type": "number", "minimum": 0, "maximum": 1}}, ["role_id", "classes", "score_min"]), True,
          ["Finds only classes the detector knows (currently RT-DETR with the 80 COCO classes)",
           "Scores are per-class sigmoid values; they are labeled score_kind=probability but are not calibrated probabilities",
           "Small targets (under about 20 px tall) and heavily occluded targets can be missed"]),
    # ── video ── the frame port is the 'processed range' — one photo or a video's stream of sample frames (contracts/v0 README: count keeps which range a 0 refers to)
    _spec("source.video", "Opens a frame stream that reads a registered video input at the sample fps (sha256 checked right before the run). The frame port is the "
                          "processed range of this video.",
          [], [{"name": "frame", "type": "frame"}],
          _obj({"input_id": {"type": "string", "minLength": 1}, "sample_fps": {"type": "number", "minimum": 0.5, "maximum": 30},
                "max_samples": {"type": "integer", "minimum": 10, "maximum": 20000}}, ["input_id", "sample_fps"]), False,
          ["Video files only (mp4, webm, mkv, avi, mov, ogv, m4v). Camera and screen use source.session",
           "If the number of samples would exceed max_samples, the sampling interval is widened to cover the whole video (fast motion can be missed)",
           "frame_index and pts_s refer to the original video"]),
    # ── live session ──
    _spec("source.session", "Follows and reads the frames of an active camera or screen session for a set time. The frame port is that session's processed range (read by "
                            "track.video).",
          [], [{"name": "frame", "type": "frame"}],
          _obj({"input_id": {"type": "string", "minLength": 1}, "session_id": {"type": "string", "minLength": 1},
                "duration_s": {"type": "number", "minimum": 1, "maximum": 3600}, "from_seq": {"type": "integer", "minimum": 0}},
               ["input_id", "session_id", "duration_s"]), False,
          ["The session must be one the user agreed to and turned on in the app; if it is off, the run fails with session_not_active",
           "Frames are read from the session's memory buffer (not from disk). frame_index = the session's frame number (seq); pts_s = seconds since the session started",
           "With from_seq (a chosen target), reading starts from that frame if it is still in the buffer, catches up, and then continues in real time",
           "Ends when duration_s has passed. If the input stops for more than 5 seconds, it stops there and reports a partial result (session_stalled)"]),
    _spec("source.session_frame", "Gives one 'now' scene of an active camera or screen session as a frame. The photo-path blocks use it exactly like a photo (detection, "
                                  "attributes, text, counting). frame_index = the session's frame number; pts_s = seconds since the session started.",
          [], [{"name": "frame", "type": "frame"}],
          _obj({"input_id": {"type": "string", "minLength": 1}, "session_id": {"type": "string", "minLength": 1},
                "max_age_s": {"type": "number", "minimum": 0.5, "maximum": 60}}, ["input_id", "session_id", "max_age_s"]), False,
          ["The session must be one the user agreed to and turned on in the app; if it is off, the run fails with session_not_active",
           "'Now' is when the run started: the server takes the buffered frame closest to that time (if the run waited for an earlier run and that scene "
           "has left the buffer, the newest frame)",
           "If the captured scene is older than max_age_s (the input stopped), the run fails with session_stalled; an old scene is not used to answer 'now'",
           "Looks at one scene only; later changes, hidden targets and targets outside the view are not counted. To count while watching, use "
           "source.session + track.video",
           "The captured scene is kept only as evidence of a successful run (one original image + the box image). Scenes of failed or cancelled runs are deleted"]),
    _spec("track.video", "Detects targets in each sampled video frame (registered detector or open vocabulary) and links them by IoU into tracks. Each output object "
                         "is one track (representative = the highest-scoring observation).",
          [{"name": "frame", "type": "frame", "required": True}], [{"name": "objects", "type": "objects"}],
          _obj({"role_id": {"type": "string", "minLength": 1}, "detector": {"enum": ["coco", "open", "hf", "example"]}, "label": {"type": "string", "minLength": 1, "maxLength": 64},
                "top_k": {"type": "integer", "minimum": 1, "maximum": 100},
                "example": _obj({"input_id": {"type": "string", "minLength": 1}, "sha256": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
                                 "bbox": {"type": "array", "items": {"type": "integer"}, "minItems": 4, "maxItems": 4}}, ["input_id", "sha256"]),
                "concepts": {"type": "array", "items": {"type": "string", "pattern": "^[a-z][a-z \\-]{0,40}$"}, "minItems": 1, "maxItems": 8},
                "classes": {"type": "array", "items": {"type": "string"}, "minItems": 1},
                "queries": {"type": "array", "items": {"type": "string", "pattern": "^[a-z][a-z \\-]{0,40}$"}, "minItems": 1, "maxItems": 4},
                "score_min": {"type": "number", "minimum": 0, "maximum": 1}, "iou_min": {"type": "number", "minimum": 0.05, "maximum": 0.95},
                "max_gap_s": {"type": "number", "minimum": 0, "maximum": 30}, "min_frames": {"type": "integer", "minimum": 1, "maximum": 1000},
                "link": {"enum": ["none", "appearance"]}, "link_short_gap_s": {"type": "number", "minimum": 0, "maximum": 30},
                "link_by": {"enum": ["color_clip", "person_reid"]}, "link_reid_cos": {"type": "number", "minimum": 0, "maximum": 1},
                "link_reid_min_h": {"type": "integer", "minimum": 0, "maximum": 4000},
                "link_short_cos": {"type": "number", "minimum": 0, "maximum": 1}, "link_long_cos": {"type": "number", "minimum": 0, "maximum": 1},
                "link_short_color": {"type": "number", "minimum": 0, "maximum": 1}, "link_long_color": {"type": "number", "minimum": 0, "maximum": 1},
                "link_max_gap_s": {"type": "number", "minimum": 0, "maximum": 86400}, "appearance_gap_s": {"type": "number", "minimum": 0, "maximum": 3600},
                "link_model": _obj({"card_id": {"type": "string", "minLength": 1}, "revision": {"type": "string", "minLength": 1},
                                    "runtime": {"type": "string", "minLength": 1}, "artifact_sha256": {"type": "string", "pattern": "^[0-9a-f]{64}$"}},
                                   ["card_id", "revision", "runtime"]),
                "obs_max_side": {"type": "integer", "minimum": 128, "maximum": 2048},
                "faces": _obj({"min_px": {"type": "integer", "minimum": 8, "maximum": 512}, "keep": {"type": "integer", "minimum": 1, "maximum": 16}}, ["min_px", "keep"]),
                "select": _obj({"frame_index": {"type": "integer", "minimum": 0},
                                "bbox": {"type": "array", "items": {"type": "integer"}, "minItems": 4, "maxItems": 4}}, ["frame_index", "bbox"])},
               ["role_id", "detector", "score_min", "iou_min", "max_gap_s", "min_frames"]), True,
          ["Tracks are linked by box overlap (IoU); fast motion or occlusion longer than max_gap_s splits them into fragments",
           "With link=appearance, fragments are joined by appearance: the color distribution in the middle of the box of the sharpest observation (main "
           "criterion) and CLIP image features (secondary). For a short gap (up to link_short_gap_s) at a nearby position the thresholds are "
           "link_short_color and link_short_cos; otherwise (a reappearance, up to link_max_gap_s) at least link_long_color and link_long_cos. Fragments "
           "seen at the same time are not joined. A different target with similar colors may be joined, and the same target under changed lighting may "
           "not be",
           "With link_by=person_reid (the target is a person and the person re-identification model is ready), fragments are joined when the cosine of "
           "their re-identification features is at least link_reid_cos, instead of using color and CLIP; with several candidates, a fragment is attached "
           "to the most similar target. People captured smaller than link_reid_min_h pixels tall in the original are not joined (features of small crops "
           "are unreliable). It is not used for targets that are not people. In crowded scenes, different people are still sometimes joined",
           "One output object = one joined target. Each target has appearance intervals (segments, split at gaps longer than appearance_gap_s) and "
           "observation crops (for attribute judgments)",
           "Tracks captured in fewer than min_frames frames (momentary false detections) are dropped, and the number dropped is kept in the run information",
           "With select, that frame is added to the samples, and the tracked target that overlaps the box the most (IoU 0.3 or more) is marked as the "
           "chosen target (it is kept even if short); the judgment comes from select.track",
           "On reaching max_samples or the fragment limit (2000), it stops there and reports the processed range (processed) and that the result is partial",
           "For each track, the frame of the highest-scoring observation is kept as the evidence image"]),
    # ── D: open-vocabulary detection ──
    _spec("detect.open", "Finds things not in the detector's list by an English name (phrase) (OWLv2 open-vocabulary detection).",
          [{"name": "frame", "type": "frame", "required": True}], [{"name": "objects", "type": "objects"}],
          _obj({"role_id": {"type": "string", "minLength": 1},
                "queries": {"type": "array", "items": {"type": "string", "pattern": "^[a-z][a-z \\-]{0,40}$"}, "minItems": 1, "maxItems": 4},
                "score_min": {"type": "number", "minimum": 0, "maximum": 1}}, ["role_id", "queries", "score_min"]), True,
          ["OWLv2 B/16 (960 px, one pass over the whole photo). Names must be English common nouns (the interpreting LLM translates; the name written in "
           "the plan is shown as is)",
           "Scores are per-phrase sigmoid values and run lower than the COCO detector's (real targets 0.3–0.6). They are not calibrated probabilities, "
           "and accuracy has not been measured",
           "Boxes on part of the same thing (a lid, the bottom) are dropped when at least 80% of the box lies inside a larger box. Similar-looking other "
           "things can be caught; check with conditions such as color and with the evidence image"]),
    _spec("objects.deduplicate", "When boxes with the same label have an IoU at or above the threshold, only the highest-scoring one is kept (NMS).",
          [{"name": "objects", "type": "objects", "required": True}], [{"name": "objects", "type": "objects"}],
          _obj({"iou_threshold": {"type": "number", "minimum": 0, "maximum": 1}}, ["iou_threshold"]), False,
          ["Different objects that overlap a lot can be merged into one"]),
    _spec("aggregate.count", "Counts the objects of the role per frame. Even when detection is empty, the frame is kept and a valid 0 is given.",
          [{"name": "objects", "type": "objects", "required": True}, {"name": "frame", "type": "frame", "required": True}],
          [{"name": "count", "type": "count"}],
          _obj({"role_id": {"type": "string", "minLength": 1}, "scope": {"enum": ["frame", "unique_tracks", "appearances"]},
                "same_identity": {"type": "boolean"}, "appearance_gap_s": {"type": "number", "minimum": 0, "maximum": 3600}}, ["role_id", "scope"]), False,
          ["scope=frame (photo) · unique_tracks (number of distinct targets in a video; each incoming object is one target joined by appearance) · "
           "appearances (total number of appearance intervals)",
           "same_identity (with a person identification condition): all incoming targets are the same one person. unique_tracks is 1 (0 if none); "
           "appearances is the number of intervals after joining the fragments' spans in time and splitting at gaps longer than appearance_gap_s. "
           "Staying on screen across a scene change counts as one appearance",
           "unique_tracks is not the number of unique individuals in the real world; a target that leaves the view and comes back, or is occluded for "
           "long, can be counted twice",
           "complete means the processed range was finished, not a guarantee that no object was missed"]),
    _spec("output.answer", "Bundles counts, objects and frames into result data and evidence images. When it receives text readings (texts), the text read is included "
                           "for each object.",
          [{"name": "count", "type": "count", "required": True}, {"name": "objects", "type": "objects", "required": False},
           {"name": "frame", "type": "frame", "required": False}, {"name": "texts", "type": "texts", "required": False},
           {"name": "parents", "type": "objects", "required": False}, {"name": "predicates", "type": "predicates", "required": False},
           {"name": "attributes", "type": "attributes", "required": False}],
          [{"name": "result", "type": "result"}], _obj({}, []), False,
          ["The evidence image is one original frame with boxes drawn on it (crop evidence comes in a later stage)",
           "predicates and attributes are the per-target judgments in plans that choose the targets bearing the text (parents) by attribute conditions; "
           "targets judged no or unknown are also included in the result"]),
    # ── 2-3·2-4: plates·OCR·string conditions ──
    _spec("detect.within", "Finds child objects (e.g. license plates) inside parent objects (e.g. vehicles) and links them with parent_ref.",
          [{"name": "frame", "type": "frame", "required": True}, {"name": "parents", "type": "objects", "required": True}],
          [{"name": "objects", "type": "objects"}],
          _obj({"role_id": {"type": "string", "minLength": 1}, "parent_role_id": {"type": "string", "minLength": 1},
                "score_min": {"type": "number", "minimum": 0, "maximum": 1}}, ["role_id", "parent_role_id", "score_min"]), True,
          ["The current plate detector is Garon16 RT-DETR r50vd (trained on Russian plates); it also catches Korean and Taiwanese plates, but recall has "
           "not been measured",
           "A child box counts as a parent's child only when its center lies inside the parent box (signs and route numbers outside the parent are discarded)",
           "If the center lies in two or more parents of similar size, it is not linked and is left as parent_ambiguous"]),
    _spec("detect.text", "Finds where text lines are. One object = one text line (label text). When parents are given (signs, screens, vehicles and so on), each line "
                         "is linked with parent_ref to the parent that contains its center.",
          [{"name": "frame", "type": "frame", "required": True}, {"name": "parents", "type": "objects", "required": False}],
          [{"name": "objects", "type": "objects"}],
          _obj({"role_id": {"type": "string", "minLength": 1}, "parent_role_id": {"type": "string", "minLength": 1},
                "score_min": {"type": "number", "minimum": 0, "maximum": 1}, "max_regions": {"type": "integer", "minimum": 1, "maximum": 1000}},
               ["role_id", "score_min"]), True,
          ["Only finds positions; reading is done by ocr.text. The position model is PP-OCRv6 det small (a model tuned for documents and clear printed text)",
           "Clear text such as screens, labels and plates is found, but heavily styled sign lettering, strongly tilted or curved text, and text only a "
           "few pixels high are missed; text that is not found is not in the result",
           "A tilted line is captured by the four corners of a quadrilateral, and the result's bbox is the upright box around it (it may appear to "
           "overlap neighboring lines)",
           "Searches the whole frame once. When parents are given, a line is a parent's child only when its center is inside the parent box (text in "
           "margins or on other things is discarded)",
           "If a line's center lies in two or more parents of similar size, it is not linked and is left as parent_ambiguous (the text condition is judged unknown)",
           "A parent that got no text at all from the full-frame pass is looked at again with only its box enlarged (for small text). The same line "
           "captured twice is merged into one",
           "Used only for photos and the live 'now' scene; not yet available in video tracking"]),
    _spec("ocr.text", "Reads the text in an object's region (recognition only). If it cannot read, it records unreadable and the reason; it does not turn this into "
                      "an empty string.",
          [{"name": "frame", "type": "frame", "required": True}, {"name": "objects", "type": "objects", "required": True}],
          [{"name": "texts", "type": "texts"}],
          _obj({"score_min": {"type": "number", "minimum": 0, "maximum": 1}, "min_chars": {"type": "integer", "minimum": 1, "maximum": 32}},
               ["score_min", "min_chars"]), True,
          ["Recognition only, without finding text positions; for already-cropped regions such as plate boxes or text lines found by detect.text (tilted "
           "lines are straightened before reading)",
           "Scripts read: Latin, digits, Hangul, Han characters and kana. Cyrillic, Arabic, Thai and other scripts are not read (misread or unreadable)",
           "Styled fonts and small text can be misread with a high score; accuracy has been measured only for one plate judgment",
           "PP-OCRv6 multilingual (Latin letters and digits) and PP-OCRv5 Korean run together; if the Korean result contains Hangul and its score meets "
           "the threshold, the Korean result is used",
           "3↔5 and D↔O can be confused. A score below the threshold or too few characters gives unreadable (ocr_low_confidence/format_mismatch)"]),
    _spec("predicate.text", "Applies string conditions (contains/equals) to the read strings. If unreadable, the result is unknown; it is not taken as false.",
          [{"name": "texts", "type": "texts", "required": True}, {"name": "objects", "type": "objects", "required": False}],
          [{"name": "predicates", "type": "predicates"}],
          _obj({"conditions": {"type": "array", "minItems": 1, "maxItems": 16, "items": _obj(
              {"condition_id": {"type": "string", "minLength": 1}, "operator": {"enum": ["contains", "equals"]},
               "value": {"type": "string", "minLength": 1}, "case_sensitive": {"type": "boolean"}},
              ["condition_id", "operator", "value", "case_sensitive"])}, "join_by_parent": {"type": "boolean"}}, ["conditions"]), False,
          ["Before comparing, spaces and symbols are removed (and letters are uppercased when case-insensitive); 'AB 1234' and 'AB1234' are the same",
           "join_by_parent: also compares against the lines of one target (the objects' parent) joined in reading order; only for multi-word values "
           "(single-word values do not join lines)"]),
    _spec("match.parent", "For each output target (e.g. a person or vehicle), gathers its own attribute judgments and its children's (plates and so on) condition "
                          "results and evaluates the expression (strict/legacy) in three-valued logic. Only observations of the same object are combined (another "
                          "person's hat or jacket is not merged in).",
          [{"name": "objects", "type": "objects", "required": True}, {"name": "children", "type": "objects", "required": False},
           {"name": "predicates", "type": "predicates", "required": False}, {"name": "attributes", "type": "attributes", "required": False}],
          [{"name": "predicates", "type": "predicates"}],
          _obj({"role_id": {"type": "string", "minLength": 1}, "child_role_id": {"type": "string", "minLength": 1},
                "child_conditions": {"type": "array", "items": {"type": "string", "minLength": 1}}, "child_kind": {"enum": ["plate", "text"]},
                "self_conditions": {"type": "array", "items": {"type": "string", "minLength": 1}},
                "self_text_conditions": {"type": "array", "items": {"type": "string", "minLength": 1}},
                "match": {"type": "object"}}, ["role_id", "child_conditions", "match"]), False,
          ["With several children, each condition is combined with any (true if at least one is true)",
           "self_text_conditions: when the output target is a text line, that line's own text conditions (the same object's results are read from the predicates input)",
           "With no child, that condition is unknown (plate_not_found and so on); no fake child is made",
           "The target's own attribute conditions use only attribute.clip observations of the same object"]),
    _spec("attribute.phrase", "Conditions in words not in the attribute vocabulary (free phrases) — **not judged**. It only measures each target's CLIP similarity to the "
                              "phrase to set an order, and gives every target as 'unknown (needs_confirmation)'. Whether it matches is settled after the run by the "
                              "confirmation step (a person or a model).",
          [{"name": "frame", "type": "frame", "required": True}, {"name": "objects", "type": "objects", "required": True},
           {"name": "attributes", "type": "attributes", "required": False}],
          [{"name": "attributes", "type": "attributes"}],
          _obj({"role_id": {"type": "string", "minLength": 1}, "about": {"enum": ["person", "object"]}, "object_noun": {"type": "string", "minLength": 1},
                "terms_version": {"type": "string", "minLength": 1},
                "conditions": {"type": "array", "minItems": 1, "maxItems": 16, "items": _obj(
                    {"condition_id": {"type": "string", "minLength": 1}, "attribute": {"type": "string", "minLength": 1},
                     "operator": {"enum": ["equals", "not_equals"]}, "value": {"type": ["string", "number", "boolean"]},
                     "text": {"type": "string", "minLength": 1}, "claim": {"type": "string", "minLength": 1}, "negate": {"type": "boolean"}},
                    ["condition_id", "attribute", "operator", "value", "text", "claim"])}},
               ["role_id", "about", "object_noun", "conditions"]), True,
          ["Not judged: the result's score is the similarity to the phrase (a value for ordering), not an accuracy",
           "This rests on a measurement showing that judging free phrases with CLIP is mostly wrong (10,000 person crops; of 15 phrases, 1 exceeded the "
           "target precision); the order can be wrong too",
           "Phrases must be in English (text is the sentence for measuring similarity, claim is the sentence asked at confirmation; both are written in the plan as is)",
           "When about is person, the plan can be made only while the 'free-phrase conditions about a person' setting (off by default, requires agreeing "
           "to the terms) is on, and this is checked again right before the run",
           "Confirmation: GET/POST /api/v1/runs/{run_id}/confirmation. Candidates are not counted before confirmation (the count item has complete=false)",
           "For video, the median similarity over up to 5 observation crops per target. Not used in plans that watch a live input or to choose the "
           "targets whose text is read"]),
    _spec("attribute.clip", "Crops an object's region (head, upper body, whole body), judges attribute labels with CLIP zero-shot, and gives true/false/unknown for each "
                            "condition.",
          [{"name": "frame", "type": "frame", "required": True}, {"name": "objects", "type": "objects", "required": True}],
          [{"name": "attributes", "type": "attributes"}],
          _obj({"role_id": {"type": "string", "minLength": 1}, "target_type": {"type": "string", "pattern": "^[a-z][a-z0-9_]{0,40}$"},
                "domain": {"type": "string", "pattern": "^[a-z][a-z0-9_]{0,63}$"}, "domain_version": {"type": "string", "minLength": 1, "maxLength": 32},
                "conditions": {"type": "array", "minItems": 1, "maxItems": 16, "items": _obj(
                    {"condition_id": {"type": "string", "minLength": 1}, "attribute": {"type": "string", "minLength": 1},
                     "operator": {"enum": ["equals", "not_equals"]}, "value": {"type": ["string", "number", "boolean"]},
                     "parts": {"type": "array", "minItems": 1, "items": _obj({"group": {"type": "string"}, "label": {"type": "string"},
                                                                             "negate": {"type": "boolean"}}, ["group", "label", "negate"])}},
                    ["condition_id", "attribute", "operator", "value", "parts"])},
                "object_noun": {"type": "string", "pattern": "^[a-z][a-z \\-]{0,40}$"},
                "config_sha256": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
                "calibration_sha256": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
                "verifier": _obj({"card_id": {"type": "string"}, "hf_id": {"type": "string"}, "revision": {"type": "string"},
                                  "runtime": {"type": "string"}, "groups": {"type": "array", "items": {"type": "string"}}},
                                 ["card_id", "hf_id", "revision", "runtime", "groups"])}, ["role_id", "target_type", "conditions"]), True,
          ["The vocabulary is the groups and labels of the urban_street domain (same templates, regions and head gate as the search runner); values "
           "outside the vocabulary are refused at the plan stage",
           "true if the top label is the target with probability ≥ the threshold; false if another label is top at or above the threshold; otherwise "
           "unknown (attribute_low_confidence)",
           "If the head is hidden or out of view, head attributes are unknown (occluded, region_missing)",
           "Outerwear color = wearing a jacket or coat AND upper-body color; hat color = wearing a hat AND hat color",
           "With a verifier, its groups (gender, hat, hair color) are overwritten by the ViT-L/14 judgment; the same policy as the search chain",
           "The color of things that are not people or vehicles is handled by attribute.color (pixel color ratio); old plans (target_type object) run "
           "with the template 'a photo of a <color> {object_noun}'",
           "Hat type (beanie, brimmed hat) = wearing a hat AND that type; outerwear material (leather, denim, padded, fleece) = wearing a jacket or coat "
           "AND that material",
           "With config_sha256 and calibration_sha256, right before the run they are checked against the current domain group definitions and "
           "calibration table; if different, config_changed (a new plan is needed)",
           "With domain, judgments use the groups of that domain's target (target_type) (e.g. helmet of warehouse_demo.person). The calibration table "
           "was measured only with urban_street templates; other domains have no measurement",
           "For video (frame from source.video), several observation crops (up to 5) per target are judged and decided by majority; if split, unknown "
           "(observations_disagree)"]),
    # ── example-based detection ── finds targets unknown by name (characters etc.) from one reference image
    _spec("detect.example", "Finds targets that look like one reference image: for each unnamed object candidate box (OWLv2 objectness), the CLIP image similarity to the "
                            "reference image is measured.",
          [{"name": "frame", "type": "frame", "required": True}], [{"name": "objects", "type": "objects"}],
          _obj({"role_id": {"type": "string", "minLength": 1}, "label": {"type": "string", "minLength": 1, "maxLength": 64},
                "example": _obj({"input_id": {"type": "string", "minLength": 1}, "sha256": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
                                 "bbox": {"type": "array", "items": {"type": "integer"}, "minItems": 4, "maxItems": 4}}, ["input_id", "sha256"]),
                "sim_min": {"type": "number", "minimum": 0, "maximum": 1}, "top_k": {"type": "integer", "minimum": 1, "maximum": 100},
                "sim_model": _obj({"card_id": {"type": "string"}, "revision": {"type": "string"}, "runtime": {"type": "string"},
                                   "artifact_sha256": {"type": "string", "pattern": "^[0-9a-f]{64}$"}}, ["card_id", "revision", "runtime"])},
               ["role_id", "example", "sim_min"]), True,
          ["score is the CLIP image similarity to the reference image (cosine, score_kind similarity); it is not a probability",
           "Only candidates with similarity of at least sim_min are output. True, false and unknown are decided by attribute.example",
           "The thresholds were set from 11 test images of 2 characters (Tux, the Android robot): targets 0.58–0.90, the highest in scenes without the "
           "target 0.39–0.51. No measurement behind them",
           "When drawing style or material differ a lot (logo ↔ paper craft), similarity is low and the result is unknown. Related other targets (a sign "
           "of the same company, a similar sculpture) were caught at 0.57–0.65",
           "A candidate whose overlap with a more similar box covers at least 1/4 of either box's area is treated as the same target; two of the same "
           "target next to each other can become one. Boxes can be loose (larger than the target)",
           "The reference image is a registered photo input (checked against the sha256 recorded at registration). With a region (bbox), only that part is used"]),
    _spec("attribute.example", "Judges example conditions: true if the similarity to the reference picture is at least true_min, false if below false_max, unknown in "
                               "between.",
          [{"name": "objects", "type": "objects", "required": True}, {"name": "attributes", "type": "attributes", "required": False}],
          [{"name": "attributes", "type": "attributes"}],
          _obj({"role_id": {"type": "string", "minLength": 1}, "condition_id": {"type": "string", "minLength": 1}, "attribute": {"type": "string", "minLength": 1},
                "operator": {"enum": ["equals", "not_equals"]}, "true_min": {"type": "number", "minimum": 0, "maximum": 1},
                "false_max": {"type": "number", "minimum": 0, "maximum": 1}, "margin": {"type": "number", "minimum": 0, "maximum": 1}},
               ["role_id", "condition_id", "attribute", "operator", "true_min", "false_max"]), True,
          ["Similarity is the value measured by detect.example (or by the tracked observations in video). For video, the median of the observations per target",
           "True = similarity ≥ true_min and within margin of the most similar target in the same scene (the same video for video). If it passes the "
           "threshold but a much more similar target exists elsewhere, unknown (example_weaker_match)",
           "In a scene without a clear target, false_max to true_min is unknown (example_similarity_unsure). In a scene with a clear target, weak candidates are false",
           "Even true judgments carry 'no measurement behind it'. When the same character appears in one scene in different materials (a doll + a "
           "drawing), the less similar one can become unknown"]),
    # ── real-person identification ── whether it is the same person as the face in the reference photos the user added. Must be turned on in settings (off by default) and comes with safeguards (tasks/identity.py)
    _spec("identity.face", "Finds the face of each person and compares it with the reference person's face features (YuNet face detection + SFace features, cosine "
                           "similarity). Processed only on this PC.",
          [{"name": "frame", "type": "frame", "required": True}, {"name": "objects", "type": "objects", "required": True},
           {"name": "attributes", "type": "attributes", "required": False}],
          [{"name": "attributes", "type": "attributes"}],
          _obj({"role_id": {"type": "string", "minLength": 1}, "condition_id": {"type": "string", "minLength": 1}, "attribute": {"type": "string", "minLength": 1},
                "operator": {"enum": ["equals", "not_equals"]}, "person_id": {"type": "string", "pattern": "^person_[0-9a-f]{12}$"},
                "references": {"type": "array", "minItems": 1, "maxItems": 10, "items": _obj(
                    {"ref_id": {"type": "string", "minLength": 1}, "image_sha256": {"type": "string", "pattern": "^[0-9a-f]{64}$"}}, ["ref_id", "image_sha256"])},
                "true_min": {"type": "number", "minimum": 0, "maximum": 1}, "false_max": {"type": "number", "minimum": 0, "maximum": 1},
                "face_min_px": {"type": "integer", "minimum": 8, "maximum": 512}, "terms_version": {"type": "string", "minLength": 1},
                "reference_rule": {"enum": ["max", "centroid"]},
                "face_detector": _obj({"card_id": {"type": "string"}, "revision": {"type": "string"}, "runtime": {"type": "string"},
                                       "artifact_sha256": {"type": "string", "pattern": "^[0-9a-f]{64}$"}}, ["card_id", "revision", "runtime"])},
               ["role_id", "condition_id", "attribute", "operator", "person_id", "references", "true_min", "false_max", "face_min_px"]), True,
          ["Off by default: a plan can be made only after the user agrees to the terms and turns it on in the app settings (when off: unsupported, "
           "reason code policy_identity_disabled). Live (camera or screen) face identification is turned on separately",
           "References are faces in photos the user added (a source note is required). The plan records only an anonymous ID and the content hashes of "
           "the reference photos; face images, features and name labels are not written",
           "True = 2 or more face observations at or above the threshold (true_min) (if there is only 1 observation, that one). False = all observations "
           "below false_max. Otherwise unknown",
           "reference_rule: centroid with 2 or more references (compare with the average of the reference features), max with 1. Comparing with the "
           "single most similar reference adds chance resemblances in proportion to the number of references; on a test video (5 references), centroid "
           "lowered the median similarity of other people from 0.19 to 0.14 and caught the person more often (true 13 → 14)",
           "Unknown reason codes: face_not_found (seen from behind, occluded) · face_too_small (short side under face_min_px, or cut off at the edge of "
           "the view) · identity_unsure · identity_single_observation",
           "The thresholds were measured on a public face verification set (LFW). That set is mostly clear frontal faces, so with small faces, side "
           "views and poor lighting there are more misses (unknown), and look-alikes can be caught",
           "Faces other than the target are blurred in evidence images by default (turning this off needs separate consent in the app settings and "
           "applies to later runs). A copy with all faces blurred is kept as well, for external tools. Blurring applies to detected faces and to the "
           "head areas of people whose faces were not detected (when there is a person box); faces that were not detected (side faces close to the back "
           "of the head, very small faces) may not be blurred",
           "Results can be wrong — do not disadvantage anyone on the basis of the result alone. Complying with the laws on processing face information "
           "is the user's responsibility"]),
    # ── fetched detection models ── Hugging Face detection models registered in the model library (model_library)
    _spec("detect.hf", "Finds targets with a detection model registered (found and brought in) in the model library. Model labels map to target names by the mapping "
                       "written at registration.",
          [{"name": "frame", "type": "frame", "required": True}], [{"name": "objects", "type": "objects"}],
          _obj({"role_id": {"type": "string", "minLength": 1},
                "concepts": {"type": "array", "items": {"type": "string", "pattern": "^[a-z][a-z \\-]{0,40}$"}, "minItems": 1, "maxItems": 8},
                "score_min": {"type": "number", "minimum": 0, "maximum": 1}}, ["role_id", "concepts", "score_min"]), True,
          ["Two accepted formats: a transformers config + safetensors weights (model.runtime = transformers-torch), and a single YOLO-style ONNX file "
           "(model.runtime = onnxruntime; checked at registration, and run only when the file matches the fingerprint artifact_sha256 written in the "
           "plan). Formats that can run code when opened (.pt and so on) are not accepted. The model is read at the revision fixed in the plan",
           "Model quality has not been measured; after registering, try a test run on your own input. For models whose class mapping is estimated, the "
           "plan's quality note says so",
           "The license is shown as the model card's tag. Without a tag it is 'unknown', and no judgment on commercial use is made"]),
    # ── object color: pixel color ratios — because whole-crop CLIP verdicts went wrong on grass·ball·fallen-leaf backgrounds and two-colored fur (top-1 blue·pink on the shepherd video) ──
    _spec("attribute.color", "Judges the color of things that are not people or vehicles from pixels: the share of each basic color name among the pixels inside the box, "
                             "after removing pixels with the same color as the border band (background).",
          [{"name": "frame", "type": "frame", "required": True}, {"name": "objects", "type": "objects", "required": True}],
          [{"name": "attributes", "type": "attributes"}],
          _obj({"role_id": {"type": "string", "minLength": 1}, "target_type": {"const": "object"},
                "object_noun": {"type": "string", "pattern": "^[a-z][a-z \\-]{0,40}$"},
                "conditions": {"type": "array", "minItems": 1, "maxItems": 16, "items": _obj(
                    {"condition_id": {"type": "string", "minLength": 1}, "attribute": {"type": "string", "minLength": 1},
                     "operator": {"enum": ["equals", "not_equals"]}, "value": {"type": ["string", "number", "boolean"]},
                     "parts": {"type": "array", "minItems": 1, "items": _obj({"group": {"const": "color"}, "label": {"type": "string"},
                                                                             "negate": {"type": "boolean"}}, ["group", "label", "negate"])}},
                    ["condition_id", "attribute", "operator", "value", "parts"])},
                "present_min": {"type": "number", "minimum": 0.01, "maximum": 1}, "absent_max": {"type": "number", "minimum": 0, "maximum": 1},
                "rule": {"const": "hsv-1"}}, ["role_id", "target_type", "conditions", "present_min", "absent_max", "rule"]), True,
          ["Color names follow HSV rules (black, white, gray, red, orange, brown, yellow, green, blue, purple, pink; silver is gray) and change with "
           "lighting, shadows and white balance",
           "True = the requested color is at least present_min of the target's pixels and among the top 2 colors; false = below absent_max; unknown in "
           "between. Two-colored fur (black + brown) can be true for both colors",
           "Background removal uses the color distribution of the box's border band; parts of the target with the same color as the background are "
           "removed too, which can increase unknowns",
           "The result item's score is the pixel ratio of the requested color (score_kind heuristic), and the reason states the color ratios. No measurement behind it",
           "For video (frame from source.video), several observation crops (up to 5) per target are judged and decided by majority; if split, unknown "
           "(observations_disagree)"]),
    # ── selected target ── "track No. 3": binds an object selected in a capture·earlier run to a tracked target of this video
    _spec("select.track", "Judges the chosen-target condition: the target marked by track.video is true, the rest are false. If that target could not be found again in "
                          "the chosen scene, all are unknown.",
          [{"name": "objects", "type": "objects", "required": True}, {"name": "attributes", "type": "attributes", "required": False}],
          [{"name": "attributes", "type": "attributes"}],
          _obj({"role_id": {"type": "string", "minLength": 1}, "condition_id": {"type": "string", "minLength": 1}, "attribute": {"type": "string", "minLength": 1},
                "operator": {"enum": ["equals", "not_equals"]},
                "selection": _obj({"frame_index": {"type": "integer", "minimum": 0}, "pts_s": {"type": "number", "minimum": 0},
                                   "bbox": {"type": "array", "items": {"type": "integer"}, "minItems": 4, "maxItems": 4},
                                   "label": {"type": "string"}, "value": {"type": "string"},
                                   "from": _obj({"run_id": {"type": "string"}, "object_id": {"type": "string"}, "input_id": {"type": "string"}}, [])},
                                  ["frame_index", "pts_s", "bbox"])},
               ["role_id", "condition_id", "attribute", "operator", "selection"]), True,
          ["Chosen target = the tracked target that overlaps the chosen box the most in that frame (IoU 0.3 or more; score is the degree of overlap, "
           "score_kind heuristic)",
           "Incoming attributes (attribute judgments) are merged and passed on as they are; match.parent accepts only one bundle",
           "Spans where tracking broke and split into another target are not followed (fragments that appearance linking could not join); appearance "
           "intervals and events cover only the joined range"]),
    _spec("objects.filter", "Keeps only objects whose condition result is true. unknown and false are dropped (keeping the denominator of counting tasks honest).",
          [{"name": "objects", "type": "objects", "required": True}, {"name": "predicates", "type": "predicates", "required": True}],
          [{"name": "objects", "type": "objects"}], _obj({"keep": {"const": "true"}}, ["keep"]), False,
          ["The number of objects dropped as unknown is stated separately in the result summary"]),
    _spec("output.matches", "Bundles the list of objects with condition judgments into result data and evidence (a full view + child crops).",
          [{"name": "objects", "type": "objects", "required": True}, {"name": "predicates", "type": "predicates", "required": True},
           {"name": "frame", "type": "frame", "required": False}, {"name": "children", "type": "objects", "required": False},
           {"name": "texts", "type": "texts", "required": False}, {"name": "attributes", "type": "attributes", "required": False},
           {"name": "count", "type": "count", "required": False}, {"name": "parents", "type": "objects", "required": False},
           {"name": "parent_predicates", "type": "predicates", "required": False}],
          [{"name": "result", "type": "result"}], _obj({}, []), False,
          ["The evidence is 1 full view and crops of the children (plates and so on). Crops keep the original coordinates"]),
)}


def check_registry() -> None:
    """Once at startup·in tests: whether the registered blocks fit the contract, and whether params_schema is a valid Schema"""
    for b in BLOCKS.values():
        contract.validate("block", b)
        contract.check_params_schema(b["params_schema"])
        names = [p["name"] for p in b["inputs"]] + [p["name"] for p in b["outputs"]]
        if len({p["name"] for p in b["inputs"]}) != len(b["inputs"]) or len({p["name"] for p in b["outputs"]}) != len(b["outputs"]):
            raise ValueError(i18n.t("blocks.check_registry.duplicate_port", block_id=str(b['block_id']), names=str(names)))


def get(block_id: str):
    return BLOCKS.get(block_id)


def port_type(block: dict, port: str, direction: str):
    ports = block["inputs"] if direction == "in" else block["outputs"]
    return next((p["type"] for p in ports if p["name"] == port), None)


def public() -> list:
    """Block specs for the capability list — descriptions · limitations are given in the requested language (ids block.<block>.description · block.<block>.limitations.<n>).
    The table above holds the English source text, word for word the sentences of en.json (a test compares the two — change both together); every language, Korean
    included, renders from the language files, so a Korean request gets the Korean sentences of ko.json (the Korean text this table used to hold). The table itself is not modified."""
    return [{**b, "description": i18n.text_of(i18n.Msg(f"block.{bid}.description")),
             "limitations": [i18n.text_of(i18n.Msg(f"block.{bid}.limitations.{i}")) for i in range(len(b["limitations"]))]}
            for bid, b in BLOCKS.items()]
