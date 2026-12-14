"""Three-valued logic (contracts/v0/README §3). Observed values are the strings "true"/"false"/"unknown" — not JSON booleans, so 'unconfirmed' is not lost.

  all      false if any is false, else unknown if any is unknown, otherwise true
  any      true if any is true, else unknown if any is unknown, otherwise false
  not      flips true/false; unknown stays unknown
  at_least true if the count of true ≥ k, false if true+unknown < k, otherwise unknown

Old queries (legacy_min_groups) use at_least(min_true) over the listed conditions — not automatically swapped for the new all.
Expressions are not executed as code but evaluated by walking the tree, with limits on depth · node count.
"""
from __future__ import annotations

from . import i18n, langdata

TRUE, FALSE, UNKNOWN = "true", "false", "unknown"
TRUTHS = (TRUE, FALSE, UNKNOWN)
MAX_DEPTH = 16
MAX_NODES = 256


class LogicError(ValueError):
    pass


def t_not(v: str) -> str:
    return {TRUE: FALSE, FALSE: TRUE, UNKNOWN: UNKNOWN}[v]


def t_all(vals) -> str:
    vals = list(vals)
    if FALSE in vals:
        return FALSE
    return UNKNOWN if UNKNOWN in vals else TRUE


def t_any(vals) -> str:
    vals = list(vals)
    if TRUE in vals:
        return TRUE
    return UNKNOWN if UNKNOWN in vals else FALSE


def t_at_least(k: int, vals) -> str:
    vals = list(vals)
    t, u = vals.count(TRUE), vals.count(UNKNOWN)
    if t >= k:
        return TRUE
    return FALSE if t + u < k else UNKNOWN


KO = langdata.load("ko", "logic")["texts"]   # Korean texts kept verbatim


def expr_issue_pairs(expr, condition_ids: set) -> list[tuple]:
    """Before evaluation, checks the expression's references · k limit · depth · size (the Schema checks only the shape) → [(current text (Korean), user-facing message (Msg))]"""
    from . import i18n
    issues, count = [], [0]

    def walk(e, depth):
        count[0] += 1
        if depth > MAX_DEPTH:
            issues.append((f"{KO['expr_issue_pairs.walk.1']}{MAX_DEPTH}{KO['expr_issue_pairs.walk.2']}", i18n.Msg("issue.expr_too_deep", max=str(MAX_DEPTH)))); return
        op = e.get("op")
        if op == "condition":
            if e.get("condition_id") not in condition_ids:
                issues.append((f"{KO['expr_issue_pairs.walk.3']}{e.get('condition_id')}", i18n.Msg("issue.expr_unknown_condition", condition_id=str(e.get('condition_id')))))
        elif op in ("all", "any"):
            for a in e.get("args") or []:
                walk(a, depth + 1)
        elif op == "not":
            walk(e.get("arg") or {}, depth + 1)
        elif op == "at_least":
            args = e.get("args") or []
            if int(e.get("k") or 0) > len(args):
                issues.append((f"at_least k={e.get('k')}{KO['expr_issue_pairs.walk.4']}{len(args)}{KO['expr_issue_pairs.walk.5']}", i18n.Msg("issue.expr_at_least", k=str(e.get('k')), count=str(len(args)))))
            for a in args:
                walk(a, depth + 1)
        else:
            issues.append((f"{KO['expr_issue_pairs.walk.6']}{op}", i18n.Msg("issue.expr_unknown_op", op=str(op))))

    walk(expr, 1)
    if count[0] > MAX_NODES:
        issues.append((f"{KO['expr_issue_pairs.1']}{MAX_NODES}{KO['expr_issue_pairs.2']}", i18n.Msg("issue.expr_too_many_nodes", max=str(MAX_NODES))))
    return issues


def expr_issues(expr, condition_ids: set) -> list[str]:
    """Only the texts of expr_issue_pairs (the old form)"""
    return [t for t, _ in expr_issue_pairs(expr, condition_ids)]


def evaluate(expr, leaf: dict) -> str:
    """leaf: condition_id → truth. A missing condition is not evaluated as unknown but raised as an error (never silently dropped)."""
    op = expr["op"]
    if op == "condition":
        cid = expr["condition_id"]
        if cid not in leaf:
            raise LogicError(i18n.t("logic.evaluate.no_result", condition_id=str(cid)))
        v = leaf[cid]
        if v not in TRUTHS:
            raise LogicError(i18n.t("logic.evaluate.not_three_valued", condition_id=str(cid), value=repr(v)))
        return v
    if op == "all":
        return t_all(evaluate(a, leaf) for a in expr["args"])
    if op == "any":
        return t_any(evaluate(a, leaf) for a in expr["args"])
    if op == "not":
        return t_not(evaluate(expr["arg"], leaf))
    if op == "at_least":
        return t_at_least(int(expr["k"]), [evaluate(a, leaf) for a in expr["args"]])
    raise LogicError(i18n.t("issue.expr_unknown_op", op=str(op)))


def evaluate_match(match: dict, leaf: dict) -> str:
    if match["semantics"] == "strict":
        return evaluate(match["expr"], leaf)
    if match["semantics"] == "legacy_min_groups":
        ids = match["condition_ids"]
        missing = [c for c in ids if c not in leaf]
        if missing:
            raise LogicError(i18n.t("logic.evaluate_match.no_result", conditions=str(missing)))
        return t_at_least(int(match["min_true"]), [leaf[c] for c in ids])
    raise LogicError(i18n.t("logic.evaluate_match.unknown_semantics", semantics=str(match.get('semantics'))))
