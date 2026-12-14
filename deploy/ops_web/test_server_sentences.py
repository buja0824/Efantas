"""test_server_sentences.py — the server's sentences, checked where the server builds them:

- each branch passes the sentence the branch means (the test names the ids; the Korean of those ids is pinned by tasks/test_i18n PINNED_KO, so
  Korean readers keep getting exactly the same text);
- where the record keeps the sentence (command records), an English reader gets English with no Korean inside;
- every search status sentence carries its stable code and the code's values (search.message_code · message_params, the table
  SEARCH_MESSAGE_CODES), so the app can show the state in its own language: checked over the whole server source (each code with its
  sentence and value names), and every code on its path as the app sees it (the state events as strict JSON, the state and GET /api/state).

  python3 deploy/ops_web/test_server_sentences.py
In the same process (FastAPI TestClient), sample mode. No port is opened; no network, device, GPU or real LLM is used — the device calls are
stand-ins, and ssh / scp / curl would fail the test.
"""
import json as _fx_json
from pathlib import Path as _FxPath
KO = _fx_json.loads((_FxPath(__file__).resolve().parent / "fixtures" / "ko" / (_FxPath(__file__).stem + ".json")).read_text(encoding="utf-8"))   # Korean test inputs
import ast
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
home = Path(tempfile.mkdtemp(prefix="efantas_sentences_test_"))
os.environ["EFANTAS_HOME"] = str(home); (home / "ops").mkdir(parents=True, exist_ok=True); (home / "logs").mkdir(exist_ok=True)
os.environ.setdefault("EFANTAS_NO_ENV_FILES", "1")      # never reads the real env files (they hold keys)
sys.argv = ["server.py", "--source", "0", "--port", "8799", "--no-edge", "--pc-ip", "127.0.0.1", "--jetson", "tester@192.0.2.10"]
sys.path.insert(0, str(HERE)); sys.path.insert(0, str(HERE.parent / "pc_tools"))

_real_run, _real_popen = subprocess.run, subprocess.Popen
def _blocked(args):
    cmd = args if isinstance(args, (list, tuple)) else [str(args)]
    if any(str(c).split("/")[-1] in ("ssh", "scp", "curl", "rsync") for c in cmd[:1]):
        raise AssertionError(f"outside call in a test: {cmd[:3]}")
def _guard_run(args, *a, **k):
    _blocked(args)
    return _real_run(args, *a, **k)
class _GuardPopen(_real_popen):
    def __init__(self, args, *a, **k):
        _blocked(args)
        super().__init__(args, *a, **k)
subprocess.run, subprocess.Popen = _guard_run, _GuardPopen

import server  # noqa: E402
REAL_STOP = server.orch.stop_remote_search        # the real stop (and its parser), before sample mode puts a stand-in in its place
server.build_config(sys.argv[1:])
server.QUERY_DIR = home / "queries"              # the query files the paths write go into the temporary home, not the repository
from fastapi.testclient import TestClient  # noqa: E402
from tasks import i18n  # noqa: E402
import numpy as np  # noqa: E402

fails = []
def check(cond, msg, extra=""):
    if not cond:
        fails.append(msg)
    print(("  ok   " if cond else "  FAIL ") + msg + (f"  [{str(extra)[:300]}]" if extra != "" and not cond else ""))

HANGUL = re.compile(KO["<module>.1"])                   # Hangul syllables (U+AC00–U+D7A3)
ko = lambda mid, **v: i18n.t(mid, lang="ko", **v)        # noqa: E731 — the sentence a branch must produce, in the source language
en = lambda mid, **v: i18n.t(mid, lang="en", **v)        # noqa: E731
EN = {"Accept-Language": "en"}
SEEN = set()                                    # the search status codes a path in this test wrote and checked


SETTERS = {"_set_status": 3, "_search_msg": 2, "st": 2}     # where the code sits among the positional arguments (the text is second; the values come right after the code)
# The sentence each code is written with: the ids of the outermost sentences (Msg) in the text a setter writes — a sentence used as a value inside
# another is not counted. RAW_TEXT: codes whose text is the exception's own text, with no sentence.
SENTENCE_OF = {
    "search_starting": {"server._start_search.starting"}, "sample_deploying": {"server._deploy.sample_deploying"},
    "sample_running": {"server._deploy.sample_running"}, "query_compiling": {"server._deploy.compiling"},
    "approved_spec": {"server._deploy.approved_spec"}, "capability_limits": {"server._deploy.capability"},
    "embedding": {"server._deploy.embedding"}, "aux_attached": {"server._attach_aux.attached_status"},
    "runner_starting": {"server._deploy.starting_search"}, "search_running": {"server._deploy.running"},
    "sllm_not_ready": {"server._sllm_for_search.not_ready"},
    "search_restored": {"server._restore_search.running"}, "runner_restart_pending": {"server._restore_search.restart_pending"},
    "runner_restarted": {"server.monitor_device.runner_back"}, "runner_revived": {"server._local_supervise_once.revived"},
    "runner_crashed_recovering": {"server._on_runner_gone.crash_recovering"}, "runner_crashed_repeatedly": {"server._on_runner_gone.crashed_repeatedly"},
    "runner_ended": {"server._on_runner_gone.ended_clean"}, "input_lost": {"server._on_runner_gone.input_lost"},
    "search_stopped": {"server.api_stop.stopped"}, "stop_runners_left": {"server.api_stop.runners_left"}, "stop_unconfirmed": {"server.api_stop.runners_left"},
    "search_stopped_confirmed": {"server._stop_recheck.stopped"}, "search_stopped_device_control": {"server.api_control.search_stopped"},
    "search_stopped_model_swap": {"server._deploy_job.runner_stopped_for_swap"}, "search_stopped_offline": {"server._offline_job.search_stopped"},
    "calibration_applying": {"server._calib_apply.applying", "server._calib_apply.restart_steps"},
    "calibration_reverting": {"server._calib_apply.reverting", "server._calib_apply.restart_steps"},
    "calibration_applied": {"server._calib_apply.running_applied"}, "calibration_reverted": {"server._calib_apply.running_reverted"},
    "calibration_failed": {"server._calib_apply.failed_status"},
    "aux_restarting": {"server.api_aux_set.restarting"}, "aux_restarted": {"server.api_aux_set.restarted"}, "aux_not_restarted": {"server.api_aux_set.not_restarted"},
    "report_policy_applying": {"server.api_policy_set.applying"}, "report_policy_applied": {"server.api_policy_set.applied"},
    "report_policy_not_restarted": {"server.api_policy_set.not_restarted"},
    "edge_prompt_applying": {"server.api_edge.applying"}, "edge_prompt_applied": {"server.api_edge.applied"},
    "edge_prompt_not_restarted": {"server.api_edge.not_restarted"}, "edge_prompt_failed": {"server.api_edge.failed"},
}
RAW_TEXT = {"search_failed", "aux_failed", "report_policy_failed"}
STATE_KEYS = ("status", "message", "message_code", "message_params")
# Records that are not the search state but have a 'message' or 'status' of their own, as (function, record): calibration, workflows, run manifests.
# The search state's status, sentence, code and values are written only in _search_msg (and whole, where a new search state is made); a new place
# that writes one of these keys is reported, to be looked at.
OTHER_RECORDS = {("_calib_set", "c"), ("_calib_apply", "c"), ("_wf_load_all", "w"), ("_workflow_run", "w"), ("_workflow_run", "ph"),
                 ("api_workflow_cancel", "w"), ("_run_end", "m")}


def table_codes(source: str) -> list:
    """The codes as written in the SEARCH_MESSAGE_CODES literal, in order — a code written twice shows up twice (the dict keeps only the last)."""
    node = next(n for n in ast.parse(source).body if isinstance(n, ast.Assign) and any(getattr(t, "id", None) == "SEARCH_MESSAGE_CODES" for t in n.targets))
    return [k.value if isinstance(k, ast.Constant) else ast.unparse(k) for k in node.value.keys]


def code_problems(source: str, table: dict) -> tuple:
    """Every search status sentence the server writes carries a code from the table, with that code's status, its sentence and exactly its value
    names — or passes on its caller's code and values; a new search state carries all of it; nothing else writes the search state's status,
    sentence, code or values. Names are followed to what they are bound to in their scope (a helper's own name, a parameter, a local alias).
    Returns (problems, the codes used)."""
    tree = ast.parse(source)
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    FUNCS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)

    def enclosing(node, kinds):
        while node in parents:
            node = parents[node]
            if isinstance(node, kinds):
                return node
        return None

    def params_of(fn):
        a = fn.args
        return [x.arg for x in a.posonlyargs + a.args], [x.arg for x in a.kwonlyargs]

    def local_bindings(scope):
        """name → every binding of it in a scope, in source order: ("param", fn) · ("value", node or None) · ("def", node) · ("class", node).
        A nested function, lambda or class body is another scope (a class body's methods do not bind names here)."""
        out = {}
        def add(name, b):
            out.setdefault(name, []).append(b)
        if isinstance(scope, FUNCS):
            pos, kwo = params_of(scope)
            for n in pos + kwo + [x.arg for x in (scope.args.vararg, scope.args.kwarg) if x]:
                add(n, ("param", scope))
        body = [scope.body] if isinstance(scope, ast.Lambda) else scope.body
        stack = list(reversed(body))
        while stack:
            n = stack.pop()
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                add(n.name, ("def", n))
                continue
            if isinstance(n, ast.ClassDef):
                add(n.name, ("class", n))
                continue
            if isinstance(n, ast.Lambda):
                continue
            if isinstance(n, ast.Assign):
                for t in n.targets:
                    for x in (t.elts if isinstance(t, (ast.Tuple, ast.List)) else [t]):
                        if isinstance(x, ast.Name):
                            add(x.id, ("value", n.value if not isinstance(t, (ast.Tuple, ast.List)) else None))
            elif isinstance(n, (ast.AnnAssign, ast.AugAssign)) and isinstance(n.target, ast.Name):
                add(n.target.id, ("value", n.value if isinstance(n, ast.AnnAssign) else None))
            elif isinstance(n, ast.NamedExpr) and isinstance(n.target, ast.Name):
                add(n.target.id, ("value", n.value))
            elif isinstance(n, (ast.For, ast.AsyncFor, ast.comprehension)):
                for x in ast.walk(n.target):
                    if isinstance(x, ast.Name):
                        add(x.id, ("value", None))
            elif isinstance(n, (ast.With, ast.AsyncWith)):
                for item in n.items:
                    for x in (ast.walk(item.optional_vars) if item.optional_vars is not None else ()):
                        if isinstance(x, ast.Name):
                            add(x.id, ("value", None))
            elif isinstance(n, ast.ExceptHandler) and n.name:
                add(n.name, ("value", None))
            elif isinstance(n, (ast.Import, ast.ImportFrom)):
                for al in n.names:
                    add((al.asname or al.name).split(".")[0], ("value", None))
            stack.extend(reversed(list(ast.iter_child_nodes(n))))
        return out

    header = {}                                                 # id(node) → the function whose header (defaults, decorators, annotations) holds it
    for fn in ast.walk(tree):
        if isinstance(fn, FUNCS):
            a_ = fn.args
            parts = list(a_.defaults) + [d for d in a_.kw_defaults if d is not None] + list(getattr(fn, "decorator_list", []))
            parts += [x.annotation for x in a_.posonlyargs + a_.args + a_.kwonlyargs + [y for y in (a_.vararg, a_.kwarg) if y] if x.annotation is not None]
            parts += [fn.returns] if getattr(fn, "returns", None) is not None else []
            for part in parts:
                for x in ast.walk(part):
                    header[id(x)] = fn

    bindings_cache = {}
    def bindings_of(name, at):
        """(the bindings of a name where it is used, the scope that binds it): the innermost function (or the module) that binds it. A default value,
        decorator or annotation is read in the scope around its function, as Python does."""
        scope = enclosing(at, FUNCS)
        if scope is not None and header.get(id(at)) is scope:
            scope = enclosing(scope, FUNCS)
        while True:
            key = id(scope) if scope is not None else 0
            if key not in bindings_cache:
                bindings_cache[key] = local_bindings(scope if scope is not None else tree)
            got = bindings_cache[key].get(name)
            if got:
                return got, scope
            if scope is None:
                return [], None
            scope = enclosing(scope, FUNCS)

    def binding(name, at):
        """(kind, node, scope) of the first binding of a name where it is used (see bindings_of)."""
        got, scope = bindings_of(name, at)
        return (got[0][0], got[0][1], scope) if got else (None, None, None)

    def statement_before(node):
        while node in parents and not isinstance(node, ast.stmt):
            node = parents[node]
        block_of = parents.get(node)
        for field in ("body", "orelse", "finalbody"):
            block = getattr(block_of, field, None)
            if isinstance(block, list) and any(x is node for x in block):
                i = next(i for i, x in enumerate(block) if x is node)
                return block[i - 1] if i else None
        return None

    def resolve(expr, at):
        """A name set in the statement just before is read as its value (msg = …; _set_status(…, msg, …))."""
        if isinstance(expr, ast.Name):
            prev = statement_before(at)
            if isinstance(prev, ast.Assign) and len(prev.targets) == 1 and isinstance(prev.targets[0], ast.Name) and prev.targets[0].id == expr.id:
                return resolve(prev.value, prev)
        return expr, at

    def sentence_ids(expr):
        if isinstance(expr, ast.Name):
            return None
        ids = set()
        def walk(n):
            if isinstance(n, ast.Call) and (getattr(n.func, "attr", None) == "Msg" or getattr(n.func, "id", None) == "Msg"):
                ids.add(n.args[0].value if n.args and isinstance(n.args[0], ast.Constant) and isinstance(n.args[0].value, str) else None)
                return                                          # a sentence inside it is a value
            for ch in ast.iter_child_nodes(n):
                walk(ch)
        if expr is not None:
            walk(expr)
        return ids

    ROLES = ("status", "message", "code", "params")
    ALIAS = {"message": ("message", "msg")}
    def role_of(param):
        return next((r for r in ROLES if param in ALIAS.get(r, (r,))), None)

    # The setters, by what a name is bound to: the two functions that write the state, the st parameter the deploy worker hands on, and every
    # helper (a def or a lambda bound to a name) that passes its own code — or its own status — on to a setter; a helper keeps the roles it
    # fixes itself (its status, its text) to be checked where it is called.
    sigs = {}                                                   # id(def/lambda node, or param marker) → {"roles": {role: (index, name)}, "fixed": {role: (node, at)}}
    for n in tree.body:
        if isinstance(n, ast.FunctionDef) and n.name in ("_set_status", "_search_msg"):
            pos, kwo = params_of(n)
            sigs[id(n)] = {"roles": {role_of(p): (i if p in pos else None, p) for i, p in enumerate(pos + kwo) if role_of(p)}, "fixed": {}}
    ST_SIG = {"roles": {"status": (0, "status"), "message": (1, "msg"), "code": (2, "code"), "params": (3, "params")}, "fixed": {}}   # a parameter named st, anywhere

    HANDOFF = {"_sllm_for_search", "_sllm_after_runner"}       # the functions the deploy worker's st is handed to (their st parameter)

    def setter_of(func_name_node):
        """(the setter a name means where it is used — one of the two state writers, a helper, or a parameter named st —, whether it surely is one):
        a parameter named st is taken as a setter where it is called (the deploy worker's st is handed on under that name), but only in the two
        functions it is handed to is it surely one (elsewhere a parameter may merely be named st)."""
        got, scope = bindings_of(func_name_node.id, func_name_node)
        for kind, node in got:
            if kind in ("def", "value") and node is not None and id(node) in sigs:
                return sigs[id(node)], True
        for kind, node in got:
            if kind == "param" and func_name_node.id == "st":
                return ST_SIG, getattr(scope, "name", None) in HANDOFF
        return None, False

    def setter_sig(func_name_node):
        return setter_of(func_name_node)[0]

    def st_shaped(sig):
        return sig is not None and {r: i for r, (i, _) in sig["roles"].items()} == {"status": 0, "message": 1, "code": 2, "params": 3} and not sig["fixed"]

    def call_args(call, sig):
        kw = {k.arg: k.value for k in call.keywords}
        out = {}
        for role in ROLES:
            if role in sig["roles"]:
                i, name = sig["roles"][role]
                node = kw.get(name)
                if node is None and role == "message":
                    node = kw.get("msg", kw.get("message"))
                if node is None and i is not None and i < len(call.args):
                    node = call.args[i]
                out[role] = (node, call)
            elif role in sig["fixed"]:
                out[role] = sig["fixed"][role]
            else:
                out[role] = (None, call)
        return out

    def is_param_of(name_node, fn):
        got, scope = bindings_of(name_node.id, name_node)
        return scope is fn and any(kind == "param" for kind, _ in got)

    named_funcs = []                                            # (name, def/lambda node)
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and id(n) not in sigs:
            named_funcs.append(n)
        elif isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name) and isinstance(n.value, ast.Lambda):
            named_funcs.append(n.value)
        elif isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name) and isinstance(n.value, ast.Lambda):
            named_funcs.append(n.value)
    many = {}                                                   # id(helper) → its line, when it passes its code or status on to more than one setter call
    found = True
    while found:
        found = False
        for fn in named_funcs:
            if id(fn) in sigs:
                continue
            pos, kwo = params_of(fn)
            hits = []
            for inner in ast.walk(fn):
                if not (isinstance(inner, ast.Call) and isinstance(inner.func, ast.Name)):
                    continue
                sig = setter_sig(inner.func)
                if sig is None:
                    continue
                a = call_args(inner, sig)
                code, status = a["code"][0], a["status"][0]
                passes_code = isinstance(code, ast.Name) and is_param_of(code, fn)
                passes_status = isinstance(status, ast.Name) and is_param_of(status, fn)
                if passes_code or passes_status:
                    hits.append(a)
            if not hits:
                continue
            if len(hits) > 1:                                    # its callers could not be checked against one sentence and one status
                many[id(fn)] = fn.lineno
            roles, fixed = {}, {}
            for role in ROLES:
                node, at = hits[0][role]
                if isinstance(node, ast.Name) and is_param_of(node, fn):
                    roles[role] = (pos.index(node.id) if node.id in pos else None, node.id)
                elif node is not None:
                    fixed[role] = (node, at)
            sigs[id(fn)] = {"roles": roles, "fixed": fixed}
            found = True

    problems, used = [], set()
    for line in sorted(many.values()):
        problems.append(f"line {line}: a helper passes its code on to more than one sentence — its callers cannot be checked against one; write each where it is chosen")

    def same_test(*nodes):
        return len({ast.dump(n.test) for n in nodes if isinstance(n, ast.IfExp)}) <= 1

    def fixed_check(code_node, params_node, text_node, status_node, where):
        """code: a name from the table (or 'a if c else b' of two, with its text — and status and values, when two-way — on the same condition); its
        status (when written) is the code's; its text has the code's sentence (or, for RAW_TEXT, the exception's own text); params: a dict of exactly
        its value names (none when it has none). Each node comes with where it stands, so a name set just before is read as its value."""
        code_n, code_at = resolve(*code_node)
        params_n, params_at = resolve(*params_node)
        text_n, text_at = resolve(*text_node)
        status_n, status_at = resolve(*status_node)
        if isinstance(code_n, ast.Constant) and isinstance(code_n.value, str):
            pairs = [(code_n.value, params_n, text_n, status_n)]
        elif isinstance(code_n, ast.IfExp) and all(isinstance(x, ast.Constant) and isinstance(x.value, str) for x in (code_n.body, code_n.orelse)):
            if not isinstance(text_n, ast.IfExp):
                problems.append(f"{where}: an 'a if c else b' code needs its text written 'a if c else b' too")
                return
            if not same_test(code_n, text_n, params_n, status_n):
                problems.append(f"{where}: an 'a if c else b' code and its text, values or status are chosen on different conditions")
                return
            split = lambda n, side: getattr(n, side) if isinstance(n, ast.IfExp) else n   # noqa: E731
            pairs = [(code_n.body.value, split(params_n, "body"), text_n.body, split(status_n, "body")),
                     (code_n.orelse.value, split(params_n, "orelse"), text_n.orelse, split(status_n, "orelse"))]
        else:
            problems.append(f"{where}: no fixed code ({ast.unparse(code_n) if code_n is not None else 'none'})")
            return
        for code, params, text, status in pairs:
            if code not in table:
                problems.append(f"{where}: '{code}' is not in SEARCH_MESSAGE_CODES")
                continue
            used.add(code)
            want_status, want_values = table[code]
            if status is not None and not (isinstance(status, ast.Constant) and status.value == want_status):
                problems.append(f"{where}: '{code}' is written with the status {ast.unparse(status)}, not '{want_status}'")
            ids = sentence_ids(text)
            if ids is None:
                problems.append(f"{where}: the text of '{code}' is not written out (a name not set just before)")
            elif None in ids:
                problems.append(f"{where}: the text of '{code}' has a sentence whose id is not written out")
            elif code in RAW_TEXT and ids:
                problems.append(f"{where}: '{code}' writes the exception's own text, not the sentence(s) {sorted(ids)}")
            elif code not in RAW_TEXT and ids != SENTENCE_OF.get(code):
                problems.append(f"{where}: '{code}' is written with the sentence(s) {sorted(ids)}, not {sorted(SENTENCE_OF.get(code, ()))}")
            if params is None or (isinstance(params, ast.Dict) and not params.keys):
                got = []
            elif isinstance(params, ast.Dict) and all(isinstance(k, ast.Constant) and isinstance(k.value, str) for k in params.keys):
                got = [k.value for k in params.keys]
            else:
                problems.append(f"{where}: the values of '{code}' are not written out as a dict ({ast.unparse(params)[:60]})")
                continue
            if sorted(got) != sorted(want_values) or len(set(got)) != len(got):
                problems.append(f"{where}: '{code}' takes the values {list(want_values)}, not {got}")

    def forwarded(node):
        """A name that is a parameter of a function around it: the caller's own value, checked where that caller is called."""
        return isinstance(node, ast.Name) and any(kind == "param" for kind, _ in bindings_of(node.id, node)[0])

    def receiver(node):
        return getattr(enclosing(node, (ast.FunctionDef, ast.AsyncFunctionDef)), "name", None), ast.unparse(node)

    SEARCH_BASE = {"STATE['search']", "STATE.get('search')"}
    def search_expr(v):
        """The search state, or an 'or' / 'if … else' whose one side is it (STATE["search"] or {})."""
        if v is None:
            return False
        if ast.unparse(v) in SEARCH_BASE:
            return True
        if isinstance(v, ast.BoolOp):
            return any(search_expr(x) for x in v.values)
        if isinstance(v, ast.IfExp):
            return search_expr(v.body) or search_expr(v.orelse)
        return False

    def is_search(node):
        """The search state itself, or a name any of whose bindings (in its scope, or a scope around it) is the search state."""
        if search_expr(node):
            return True
        if isinstance(node, ast.Name):
            return any(kind == "value" and search_expr(value) for kind, value in bindings_of(node.id, node)[0])
        return False

    def state_key(t):
        """For a subscript (or what a method is called on): the state key it is under and the record it belongs to — s["message_params"]["k"] is
        under message_params of s."""
        found_ = None
        while isinstance(t, ast.Subscript):
            if isinstance(t.slice, ast.Constant) and t.slice.value in STATE_KEYS:
                found_ = (t.slice.value, t.value)
            t = t.value
        return found_

    HANDOFF_CALLS = {"_sllm_after_runner", "_sllm_for_search"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            sig = setter_sig(node.func)
            if sig is not None:
                a = call_args(node, sig)
                where = f"line {node.lineno} ({node.func.id})"
                code = a["code"][0]
                if forwarded(code):                                       # passes on its caller's code — then its values too
                    if not forwarded(a["params"][0]):
                        problems.append(f"{where}: passes the code '{code.id}' on without its values")
                    continue
                status = a["status"]
                if forwarded(status[0]):                                  # a forwarded status: checked where the caller writes it
                    status = (None, node)
                fixed_check(a["code"], a["params"], a["message"], status, where)
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and not (isinstance(parents.get(node), ast.Call) and parents[node].func is node):
            sig, sure = setter_of(node)
            par = parents.get(node)
            tested = isinstance(par, (ast.Compare, ast.BoolOp, ast.UnaryOp)) or (isinstance(par, (ast.If, ast.IfExp, ast.While, ast.Assert)) and par.test is node) \
                or (isinstance(par, ast.Call) and getattr(par.func, "id", None) == "callable")
            if sig is not None and sure and not tested:                   # a setter passed around: its calls would not be seen — the one hand-off is an
                call = enclosing(node, (ast.Call,))                       # st-shaped setter given to _sllm_after_runner / _sllm_for_search (directly, as a thread's target, or as any argument)
                names = [getattr(x, "id", None) for x in ([call.func] + list(call.args) + [k.value for k in call.keywords])] if call is not None else []
                handed = st_shaped(sig) and any(n in HANDOFF_CALLS for n in names)
                if not handed:
                    problems.append(f"line {node.lineno}: {node.id} is passed around, not called — its calls would not be seen")
        if isinstance(node, ast.Assign) and any(ast.unparse(t) == "STATE['search']" for t in node.targets):
            where = f"line {node.lineno} (a new search state)"
            if isinstance(node.value, ast.Constant) and node.value.value is None:
                continue                                        # no search
            if not isinstance(node.value, ast.Dict):
                problems.append(f"{where}: not written out as a dict ({ast.unparse(node.value)[:60]})")
                continue
            keys = {k.value: v for k, v in zip(node.value.keys, node.value.values) if isinstance(k, ast.Constant)}
            if None in node.value.keys:
                problems.append(f"{where}: built with ** — its status, sentence, code and values are not written out")
            missing = [k for k in STATE_KEYS if k not in keys]
            if missing:
                problems.append(f"{where}: without {', '.join(missing)}")
            else:
                fixed_check((keys["message_code"], node), (keys["message_params"], node), (keys["message"], node), (keys["status"], node), where)
        if isinstance(node, ast.AugAssign) and is_search(node.target):
            problems.append(f"line {node.lineno}: changes the search state with an augmented assignment instead of _search_msg")
        if isinstance(node, (ast.Assign, ast.AugAssign, ast.AnnAssign, ast.Delete)):        # who writes or removes these keys (also inside them)
            targets = node.targets if isinstance(node, (ast.Assign, ast.Delete)) else [node.target]
            for t in [x for t in targets for x in (t.elts if isinstance(t, (ast.Tuple, ast.List)) else [t])]:
                hit = state_key(t) if isinstance(t, ast.Subscript) else None
                if hit is None:
                    continue
                key, rec_node = hit
                fn, rec = receiver(rec_node)
                top = isinstance(t.slice, ast.Constant) and t.slice.value == key and t.value is rec_node
                if (fn, rec) == ("_search_msg", "s") and top and not isinstance(node, ast.Delete):
                    continue
                if (fn, rec) in OTHER_RECORDS and key in ("message", "status"):
                    continue
                problems.append(f"line {node.lineno}: {'removes' if isinstance(node, ast.Delete) else 'writes'} '{key}' of {rec} in {fn} — "
                                f"the search state goes through _set_status / _search_msg; another record goes into OTHER_RECORDS")
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("update", "setdefault", "pop", "clear", "popitem"):
            keys = [k.value for a in node.args if isinstance(a, ast.Dict) for k in a.keys if isinstance(k, ast.Constant)]
            keys += [a.value for a in node.args[:1] if isinstance(a, ast.Constant)] if node.func.attr in ("setdefault", "pop") else []
            keys += [k.arg for k in node.keywords if k.arg]
            hit = [k for k in keys if k in STATE_KEYS or (k == "search" and ast.unparse(node.func.value) == "STATE")]
            inside = state_key(node.func.value) if isinstance(node.func.value, ast.Subscript) else None
            if inside is not None and not (receiver(inside[1]) in OTHER_RECORDS and inside[0] in ("message", "status")):
                problems.append(f"line {node.lineno}: changes {inside[0]} of {ast.unparse(inside[1])} in place with {node.func.attr}() instead of _search_msg")
            elif hit and not (receiver(node.func.value) in OTHER_RECORDS and set(hit) <= {"message", "status"}):
                problems.append(f"line {node.lineno}: changes {hit} with {node.func.attr}() instead of _search_msg")
            elif node.func.attr in ("clear", "popitem") and is_search(node.func.value):
                problems.append(f"line {node.lineno}: empties the search state with {node.func.attr}() instead of _search_msg")
            elif node.func.attr == "update" and is_search(node.func.value) and \
                    (any(not isinstance(a, ast.Dict) or None in a.keys for a in node.args) or any(k.arg is None for k in node.keywords)):
                problems.append(f"line {node.lineno}: updates the search state with a dict that is not written out — its keys cannot be checked")
    return problems, used


class Swap:
    """Replaces attributes for the length of a block, then puts them back."""
    def __init__(self, obj, **kw):
        self.obj, self.kw, self.old = obj, kw, {}
    def __enter__(self):
        for k, v in self.kw.items():
            self.old[k] = getattr(self.obj, k)
            setattr(self.obj, k, v)
        return self
    def __exit__(self, *exc):
        for k, v in self.old.items():
            setattr(self.obj, k, v)


try:
    c = TestClient(server.app)

    # ── 1. the restored search after a web restart (_restore_search): running, or waiting for the supervisor of this PC / of the device ──
    print("[1] restored search")
    qdir = server.QUERY_DIR
    qdir.mkdir(parents=True, exist_ok=True)
    spec = dict(server.SAMPLE_SPEC, query_id="q_restore")
    (qdir / "query_q_restore.json").write_text(json.dumps(spec), encoding="utf-8")
    auto = {"runner_args": "--query /x/query_q_restore.json", "since": "2026-11-13 10:00:00"}
    for running in (True, False):
        for local in (True, False):
            out = f"{1 if running else 0}\n{json.dumps(auto)}\n"
            with Swap(server.orch, ssh=lambda host, cmd, timeout=20, _o=out: _o, is_local=lambda host, _l=local: _l):
                with server._lock:
                    server.STATE["search"] = None
                server._restore_search()
            s = server.STATE.get("search") or {}
            if running:
                want = ko("server._restore_search.running", since="2026-11-13 10:00:00")
            else:
                want = ko("server._restore_search.restart_pending", who=i18n.Msg("server.top.supervisor_server" if local else "server.top.supervisor_device"))
            check(s.get("message") == want, f"restored search ({'running' if running else 'waiting'}, {'this PC' if local else 'device'}): the sentence of that branch", s.get("message"))
            want_code = ("search_restored", {"since": "2026-11-13 10:00:00"}) if running else ("runner_restart_pending", {"supervisor": "server" if local else "device"})
            check((s.get("message_code"), s.get("message_params")) == want_code and s.get("status") == server.SEARCH_MESSAGE_CODES[want_code[0]][0],
                  "restored search: the code, values and status of that branch", (s.get("status"), s.get("message_code"), s.get("message_params")))
            SEEN.add(want_code[0])

    # ── 2. the runner is gone (_on_runner_gone): a clean exit and its reason, or a crash revived by the supervisor of this PC / of the device ──
    print("[2] runner gone")
    events = []
    base = dict(server.SAMPLE_SPEC, query_id="q_gone")
    def fresh_search(gen):
        with server._lock:
            server.STATE["search"] = {"generation": gen, "status": "running", "message": "", "query_id": "q_gone", "spec_full": base}
            server.SEARCH["generation"] = gen
    quiet = dict(_run_end=lambda *a, **k: None, _after_runner_exit=lambda *a, **k: None, _broadcast=lambda *a, **k: None,
                 _local_supervise_once=lambda: "skip", _recent_input_loss=lambda rid: None)
    reasons = {"eos": "server._on_runner_gone.reason_eos", "signal": "server._on_runner_gone.reason_signal", "input_lost": "server._on_runner_gone.reason_input_lost"}
    for reason in ("eos", "signal", "input_lost", "odd_code", None):
        fresh_search(7)
        with Swap(server, **quiet), Swap(server.orch, read_exit_marker=lambda host, _r=reason: {"reason": _r, "run_id": "r1"}):
            server._on_runner_gone(7, "r1")
        s = server.STATE.get("search") or {}
        why = i18n.Msg(reasons[reason]) if reason in reasons else str(reason)
        want = ko("server._on_runner_gone.ended_clean", why=why)
        check(s.get("message") == want and s.get("status") == "ended", f"clean exit ({reason}): the sentence names the reason of that code", (s.get("status"), s.get("message")))
        check((s.get("message_code"), s.get("message_params")) == ("runner_ended", {"reason": reason}), f"clean exit ({reason}): code runner_ended with the reason as the runner wrote it",
              (s.get("message_code"), s.get("message_params")))
        SEEN.add("runner_ended")
    fresh_search(6)
    lost = {"camera": "cam0", "reason": "reconnect failed (30s)"}       # the runner's own text, as it posts it (not a code)
    with Swap(server, **{**quiet, "_recent_input_loss": lambda rid: dict(lost)}), Swap(server.orch, read_exit_marker=lambda host: None):
        server._on_runner_gone(6, "r0")
    s = server.STATE.get("search") or {}
    check(s.get("message") == ko("server._on_runner_gone.input_lost", camera="cam0", reason="reconnect failed (30s)") and s.get("status") == "ended"
          and (s.get("message_code"), s.get("message_params")) == ("input_lost", lost), "input lost: the sentence, code input_lost and the camera and reason",
          (s.get("status"), s.get("message_code"), s.get("message_params")))
    SEEN.add("input_lost")
    fresh_search(5)                                    # a value JSON cannot carry (a number that is not finite) does not break GET /api/state
    with Swap(server, **{**quiet, "_recent_input_loss": lambda rid: {"camera": "cam0", "reason": float("inf")}}), Swap(server.orch, read_exit_marker=lambda host: None):
        server._on_runner_gone(5, "r0")
    try:
        pub = c.get("/api/state")
        answer = (pub.status_code, (pub.json().get("search") or {}).get("message_params") if pub.status_code == 200 else pub.text[:200])
    except ValueError as e:                            # the response could not be written (as on the server before the values were made plain)
        answer = (500, f"{type(e).__name__}: {e}")
    check(answer == (200, {"camera": "cam0", "reason": "inf"}), "input lost with a reason JSON cannot carry: the state still answers, the value as text", answer)
    for local in (True, False):
        server.CRASHES.clear()
        fresh_search(8)
        with Swap(server, **quiet), Swap(server.orch, read_exit_marker=lambda host: None, is_local=lambda host, _l=local: _l):
            server._on_runner_gone(8, "r2")
        s = server.STATE.get("search") or {}
        want = ko("server._on_runner_gone.crash_recovering", who=i18n.Msg("server.top.supervisor_this_pc" if local else "server.top.supervisor_device"),
                  n="1", limit=str(server.CRASH_LIMIT))
        check(s.get("message") == want and s.get("message_code") == "runner_crashed_recovering",
              f"crash revived by {'this PC' if local else 'the device'}: the sentence names that supervisor", (s.get("message_code"), s.get("message")))
        check(s.get("message_params") == {"supervisor": "server" if local else "device", "count": 1, "limit": server.CRASH_LIMIT}
              and s.get("status") == server.SEARCH_MESSAGE_CODES["runner_crashed_recovering"][0],
              f"crash revived by {'this PC' if local else 'the device'}: the values name the supervisor and the count; the status is the code's", s.get("message_params"))
        SEEN.add("runner_crashed_recovering")
    server.CRASHES.clear()                             # the runner vanished while another step of the search had changed the state (a calibration restart)
    fresh_search(9)
    with server._lock:
        server._search_msg(server.STATE["search"], ko("server._calib_apply.applying"), code="calibration_applying", status="deploying")
    with Swap(server, **quiet), Swap(server.orch, read_exit_marker=lambda host: None, is_local=lambda host: False):
        server._on_runner_gone(9, "r9")
    s = server.STATE.get("search") or {}
    check((s.get("status"), s.get("message_code")) == ("deploying", "calibration_applying") and s.get("grace_until", 0) > time.time(),
          "a crash while the state is not 'running': that step's own state stays (the grace period still starts)", (s.get("status"), s.get("message_code")))
    server.CRASHES.clear()
    fresh_search(8)
    with Swap(server, **quiet), Swap(server.orch, read_exit_marker=lambda host: None, is_local=lambda host: False):
        server._on_runner_gone(8, "r2")
    with Swap(server, **quiet), Swap(server.orch, read_exit_marker=lambda host: None, is_local=lambda host: False):
        for _ in range(server.CRASH_LIMIT - 1):                # the same run crashes up to the limit — restarting stops
            server._on_runner_gone(8, "r2")
    s = server.STATE.get("search") or {}
    minutes, log = int(server.CRASH_WINDOW_S // 60), str(server.orch.runner_log(server.CFG.jetson))
    check(s.get("status") == "error" and s.get("message") == ko("server._on_runner_gone.crashed_repeatedly", minutes=str(minutes), count=str(server.CRASH_LIMIT), log=log)
          and (s.get("message_code"), s.get("message_params")) == ("runner_crashed_repeatedly", {"minutes": minutes, "count": server.CRASH_LIMIT, "log": log}),
          "repeated crashes: the recovering code does not stay — code runner_crashed_repeatedly with its values", (s.get("status"), s.get("message_code"), s.get("message_params")))
    SEEN.add("runner_crashed_repeatedly")
    server.CRASHES.clear()

    # ── 3. a search worker that is no longer current (_deploy → superseded): the refusal is kept as a sentence in the command record ──
    print("[3] stale search worker")
    for bump, why_id in (("stop", "server.api_stop.cancelled_by_stop"), ("start", "server._deploy.superseded_by_new")):
        cid = f"cmd_stale_{bump}"
        server._cmd_begin("search_start", {"command_id": cid, "request": "find a person"})
        with server._lock:
            server.STATE["search"] = None
            server.SEARCH["last_bump"] = bump
        server._deploy("find a person", None, 4242, cid, {})
        rec = server.COMMANDS[cid]
        where_id = "server._deploy.where_after_sample_compile"
        check(rec.get("state") == "rejected" and rec.get("error") == f"{ko(why_id)} ({ko(where_id)})",
              f"stale worker ({bump}): the record keeps the Korean of that cause and step", rec.get("error"))
        try:
            json.dumps(rec, ensure_ascii=False)
            serial = True
        except (TypeError, ValueError):
            serial = False
        check(serial and "error" in (rec.get("_msgs") or {}), f"stale worker ({bump}): the record is JSON and keeps the sentence beside the text", sorted(rec.get("_msgs") or {}))
        got_ko = c.get(f"/api/device/command/{cid}").json().get("error")
        got_en = c.get(f"/api/device/command/{cid}", headers=EN).json().get("error")
        check(got_ko == rec.get("error"), f"stale worker ({bump}): a Korean lookup is the record's text", got_ko)
        check(got_en == f"{en(why_id)} ({en(where_id)})" and not HANGUL.search(got_en or ""), f"stale worker ({bump}): an English lookup is English throughout", got_en)

    # ── 4. the local LLM install job when the request server cannot be switched (remote device mode) ──
    print("[4] request-server switch failure")
    class FakeSLLM:
        target_rt = {"request_server": "rt1"}
        def observe(self, rid, refresh=False):
            return {"pid": 123, "state": "running"}
        def stop(self, rid):
            return {"stopped": False, "reason": "not_owner"}
    L = server.LLMH
    model = {"id": "m1", "title": "M1", "file": "m1.gguf", "size_mb": 1, "license": "apache-2.0", "hf_id": "x/y", "revision": "r"}
    with Swap(L, load_catalog=lambda: {"models": [{"id": "m1"}], "runtime": {"tag": "b1", "variants": {}}}, hardware=lambda: {},
              get_model=lambda cat, mid, msgs=False: dict(model), runtime_for=lambda cat, m: {"build": "b1", "tag": "b1", "variant": "cpu", "server": "/x/llama-server"},
              mmproj_path=lambda m: None, install_model=lambda cat, mid, **k: {"path": "/x/m1.gguf"},
              fit=lambda m, hw, extra, msgs=False: {"verdict": "fits", "label": "fits", "disk_ok": True, "need_vram_mb": 1, "need_ram_mb": 1, "disk_need_mb": 1}), \
         Swap(server, _local_llm_target=lambda: "remote_device", _local_llm_observed=lambda: {"configured": None, "running": None, "runtime_state": None},
              _sllm_policy=lambda: {"request_server": {"model_path": "/x/old.gguf"}, "analysis_device": {"mode": "manual"}},
              _sllm_policy_write=lambda pol: None, _request_llm_config=lambda: None, _request_llm_model=lambda: ("/x/old.gguf", []),
              _job_cancel_check=lambda stage: False, SLLM=FakeSLLM()):
        server.JOB.update({"lines": [], "_line_msgs": [], "_msgs": {}})
        failure = None
        try:
            server._local_llm_job_locked({"model": "m1"})
        except Exception as e:                                # noqa: BLE001 — the failure is what is checked
            failure = e
    reason = ko("server._request_switch.switch_failed", reason="not_owner")
    check(failure is not None and str(failure).startswith(f"RuntimeError: {reason}"),
          "switch failure: the job's failure text keeps 'RuntimeError: ' and the Korean reason, as before", str(failure))
    check(getattr(failure, "detail", {}).get("error_code") == "RuntimeError", "switch failure: the receipt's error_code stays RuntimeError",
          getattr(failure, "detail", {}).get("error_code"))
    lines = [(ln.get("msg"), (ent or {}).get("msg")) for ln, ent in zip(server.JOB["lines"], server.JOB["_line_msgs"])]
    applied = [(text, i18n.stored(m)) for text, m in lines if m and getattr(i18n.stored(m), "id", "") == "server._local_llm_job_locked.apply_failed_reverting"]
    check(applied and reason in applied[0][0] and not HANGUL.search(applied[0][1].text("en")),
          "switch failure: the job line names the reason; in English the whole line is English", lines[-3:])

    # ── 5. the training job title (_train_task) ──
    print("[5] training job title")
    for spec_t, want in (({"query_id": "q_7"}, ko("server._train_task.title", query_id="q_7")), ({}, ko("server._train_task.title", query_id="").strip())):
        t = server._train_task({"job_id": "j1", "state": "collecting", "spec": spec_t})
        check(t.get("title") == want, f"training job title ({spec_t or 'no query'})", t.get("title"))

    # ── 5b. the domain list within what the app reads (api_domains · domains.fit_list): user packs that would pass it are named among the excluded ──
    print("[5b] domain list size")
    D = server.domain_defs
    user_dir = D.USER_DOMAIN_DIR
    user_dir.mkdir(parents=True, exist_ok=True)
    def user_pack(i, words):                                    # a valid user pack whose summary is large: many short aliases, named before the built-ins
        return {"domain": f"a{i:03d}", "version": "1", "targets": {"plate": {"kind": "object", "detector_classes": ["license_plate"],
                "regions": {"full": 1.0}, "groups": {}, "aliases": [f"w{j}" for j in range(words)]}}}
    try:
        # ids that start with "_sa": FastAPI's encoder would drop them, and the app refuses a whole list in which a relation names a target it does not send
        sa = {"domain": "sa_pack", "version": "1",
              "targets": {"_salt_truck": {"kind": "object", "detector_classes": ["truck"], "regions": {"full": 1.0}, "groups": {}},
                          "person": {"kind": "object", "detector_classes": ["person"], "regions": {"full": 1.0}, "groups": {}}},
              "relations": {"near": {"subject": "person", "object": "_salt_truck", "impl": "spatial.near", "description": "a person near the truck"}}}
        (user_dir / "sa_pack.json").write_text(json.dumps(sa), encoding="utf-8")
        r = c.get("/api/domains")
        listed = {e.get("domain"): e for e in r.json().get("domains") or []}
        def named(e):                                           # every target a pack's relations and aux groups name (what the app checks)
            return [v.get(k) for v in (e.get("relations") or {}).values() for k in ("subject", "object")] + \
                   [v.get("subject") for v in (e.get("aux_groups") or {}).values()]
        unknown = [(d, x) for d, e in listed.items() for x in named(e) if x not in (e.get("targets") or {})]
        sa_sent = sorted((listed.get("sa_pack") or {}).get("targets") or {})
        check(r.status_code == 200 and sa_sent == ["_salt_truck", "person"] and not unknown,
              "domain list: ids that start with '_sa' are sent, and every relation names a target the list sends", (r.status_code, sa_sent, unknown[:3]))
        (user_dir / "sa_pack.json").unlink()
        for words, cut in ((50000, False), (95000, True)):      # about 0.4 MB and 0.95 MB of summary per pack: 1.6 MB fits, 3.8 MB does not
            for i in range(4):
                (user_dir / f"a{i:03d}.json").write_text(json.dumps(user_pack(i, words)), encoding="utf-8")
            r = c.get("/api/domains")
            body = r.json()
            names = [e.get("domain") for e in body.get("domains") or []]
            builtin = [e.get("domain") for e in body.get("domains") or [] if e.get("origin") == "builtin"]
            check(r.status_code == 200 and len(r.content) <= D.APP_READ_MAX, f"domain list ({'cut' if cut else 'whole'}): within what the app reads", (r.status_code, len(r.content)))
            check(D.DEFAULT_DOMAIN in builtin and len(builtin) >= 4, f"domain list ({'cut' if cut else 'whole'}): the default and the built-in packs are listed", names)
            left = [b for b in body.get("invalid") or [] if b.get("file", "").startswith("a0")]
            if cut:
                gone = sorted({f"a{i:03d}" for i in range(4)} - set(names))
                want = [{"file": f"{n}.json", "error": i18n.source_text(i18n.Msg("domains.list.left_out", name=n, n=str(D.APP_READ_MAX)))} for n in gone]
                check(gone and left == want, "domain list (cut): each user pack left out is named among the excluded with the reason", (gone, left[:1]))
            else:
                check(names[:4] == ["a000", "a001", "a002", "a003"] and left == [], "domain list (whole): sent unchanged", (names, left[:1]))
        with server._lock:                                      # the current pack, last of the user packs, and a large version in the rest of the response
            server.STATE["search"] = {"spec_full": {"query_id": "q_big", "domain": "a003", "domain_version": "v" * 600000}}
        r = c.get("/api/domains")
        names = [e.get("domain") for e in r.json().get("domains") or []]
        check(r.status_code == 200 and len(r.content) <= D.APP_READ_MAX and "a003" in names and D.DEFAULT_DOMAIN in names,
              "domain list (cut, with a current pack and a large version): within what the app reads, the current pack kept", (r.status_code, len(r.content), names))
    finally:
        with server._lock:
            server.STATE["search"] = None
        for i in range(4):
            (user_dir / f"a{i:03d}.json").unlink(missing_ok=True)
        (user_dir / "sa_pack.json").unlink(missing_ok=True)

    # ── 6. every code on its path, as the app sees it: the state events (strict JSON), the state and GET /api/state ──
    print("[6] search status codes on their paths")
    sent = []
    def capture(kind, payload):
        try:                                           # what a stream watcher gets — strict JSON; anything else is kept as a failure of that step
            sent.append((kind, json.loads(json.dumps(payload, ensure_ascii=False, allow_nan=False))))
        except (TypeError, ValueError) as e:
            sent.append((kind, {"search": {"message_code": f"<not JSON: {type(e).__name__}: {e}>"}}))
    def events(since):
        return [p.get("search") or {} for k, p in sent[since:] if k == "state"]
    def set_search(**kw):
        with server._lock:
            server.STATE["search"] = dict(kw)
            if isinstance(kw.get("generation"), int):
                server.SEARCH["generation"] = kw["generation"]
    def wait_for(pred, timeout=15.0):
        t_end = time.time() + timeout
        while time.time() < t_end and not pred():
            time.sleep(0.02)
    def expect(what, steps, since):
        """steps: the (code, values, sentence) the path writes, in order — each in a state event with the code's status from the table; the last also
        in the state and GET /api/state."""
        steps = [(server.SEARCH_MESSAGE_CODES[code][0], code, values, sentence) for code, values, sentence in steps]
        wait_for(lambda: len(events(since)) >= len(steps))
        time.sleep(0.2)                                        # nothing more may follow
        got = [(d.get("status"), d.get("message_code"), d.get("message_params"), d.get("message")) for d in events(since)]
        try:
            pub = c.get("/api/state")
            code_, last = pub.status_code, ((pub.json().get("search") or {}) if pub.status_code == 200 else {})
        except ValueError:                             # the response could not be written
            code_, last = 500, {}
        SEEN.update(code for _, code, _, _ in steps)
        check(got == steps and code_ == 200 and (last.get("status"), last.get("message_code"), last.get("message_params"), last.get("message")) == steps[-1],
              f"{what}: {' → '.join(code for _, code, _, _ in steps)}", (got[-3:], code_))
    COMPOUND = {"query_id": "q_live", "description": "test query", "request": "a person in red", "target_type": "compound",
                "targets": [{"type": "person", "groups": [{"name": "red_top", "target": "red top"}], "match_rule": {"min_groups": 1}}],
                "relation": {"type": "riding", "description": "a person riding"},
                "groups": [{"name": "red_top", "type": "person", "target": "red top", "region": "upper", "prompts": ["a red top"]}],
                "match_rule": {"min_groups": 1, "min_prob": 0.5}, "reference_only": [], "note": "", "edge": {}}
    CHANNELS = [{"id": "cam1", "source": "0", "kind": "camera", "loop": False}]
    AG = {"enabled": True, "group": "riding", "subject": "person", "candidate_id": "clip_riding_v2", "source": "prompt", "variant": "c0.5_0.8",
          "tau": 0.5, "delta": 0.0, "combine_policy": "geo_priority", "valid_s": 5.0, "labels": ["riding", "not_riding"],
          "approved_by": "reviewer — checked 2026-11-13, with a note long enough to be cut", "attached_at": "2026-11-13 10:00:00"}
    fake_embeddings = lambda spec: {"meta": np.array(json.dumps({"query_id": spec.get("query_id")}))}   # noqa: E731
    aux_stand_ins = dict(load_candidate=lambda p: {"candidate_id": "clip_riding_v2"}, attach_file=lambda npz, cand, **k: (None, dict(AG)))
    aux_values = {"candidate": "clip_riding_v2", "approved_by": AG["approved_by"][:40]}
    with Swap(server, _broadcast=capture):
        # accepted: the state the worker starts from (the worker itself does nothing here)
        with server._lock:
            server.STATE["search"] = None
        with Swap(server, _deploy=lambda *a, **k: None):
            server._start_search("find a person", None, {}, None)
        s = server.STATE["search"]
        check((s.get("status"), s.get("message_code"), s.get("message_params"), s.get("message")) == ("deploying", "search_starting", {}, ko("server._start_search.starting")),
              "accepted: search_starting", (s.get("status"), s.get("message_code"), s.get("message_params")))
        SEEN.add("search_starting")
        # sample mode: start to running, then stop
        since = len(sent)
        with server._lock:
            server.STATE["search"] = None
        server._start_search("find a person", None, {}, None)
        expect("sample search", [("sample_deploying", {}, ko("server._deploy.sample_deploying")), ("sample_running", {}, ko("server._deploy.sample_running"))], since)
        since = len(sent)
        stop = c.post("/api/search/stop", json={})
        expect("stop", [("search_stopped", {}, ko("server.api_stop.stopped"))], since)
        time.sleep(0.3)                                        # the stop's sLLM clean-up thread (nothing to clean in sample mode)
        # a stop that leaves runners, and one the device does not answer (the real parser, with an ssh that cannot reach the device)
        set_search(generation=40, status="running", message="x", query_id="q_left")
        since = len(sent)
        with Swap(server.orch, stop_remote_search=lambda *a, **k: ["1234", "5678"]), Swap(server, _stop_recheck=lambda *a, **k: None):
            c.post("/api/search/stop", json={})
        expect("stop with runners left", [("stop_runners_left", {"runners": ["1234", "5678"]}, ko("server.api_stop.runners_left", runners="1234 5678"))], since)
        set_search(generation=42, status="running", message="x", query_id="q_unconfirmed")
        since = len(sent)
        no_route = lambda host, cmd, timeout=60: "ssh: connect to host 192.0.2.10 port 22: No route to host"   # noqa: E731
        with Swap(server.orch, ssh=no_route, stop_remote_search=REAL_STOP), Swap(server, _stop_recheck=lambda *a, **k: None):
            r = c.post("/api/search/stop", json={})
        unknown = ko("orchestrator._stop_remote_search_locked.unknown")
        expect("stop the device does not answer", [("stop_unconfirmed", {}, ko("server.api_stop.runners_left", runners=unknown))], since)
        check(r.json().get("runners_left") == [unknown], "stop the device does not answer: the response's runners_left as before", r.json().get("runners_left"))
        # the second check after a stop finds the runner gone
        gen = server.SEARCH["generation"]
        set_search(generation=gen, status="error", message="x", query_id="q_unconfirmed")
        since = len(sent)
        with Swap(server.orch, ssh=lambda *a, **k: "0"), Swap(server, _sllm_after_search_end=lambda *a, **k: None, _run_end=lambda *a, **k: None):
            server._stop_recheck("r_prev", gen, None, delay=0)
        expect("second check after a stop", [("search_stopped_confirmed", {}, ko("server._stop_recheck.stopped"))], since)
        # device control · the model swap stop the runner too
        set_search(generation=70, status="running", message="x", query_id="q_ctl")
        since = len(sent)
        c.post("/api/device/control", json={"action": "runner_stop"})
        expect("device control: runner stop", [("search_stopped_device_control", {}, ko("server.api_control.search_stopped"))], since)
        set_search(generation=71, status="running", message="x", query_id="q_swap")
        since = len(sent)
        class Halt(Exception):
            pass
        def halt(*a, **k):
            raise Halt()
        with Swap(server.orch, stop_remote_search=lambda *a, **k: []), Swap(server, _job_line=halt):
            try:
                server._deploy_job({"layer": "matcher"})
            except Halt:                                        # the job's first line after the stop — the rest of the job is not run
                pass
        expect("model swap", [("search_stopped_model_swap", {}, ko("server._deploy_job.runner_stopped_for_swap"))], since)
        # the runner comes back while the supervisor was reviving it (POST /monitor/device), and the server's supervisor on this PC revives it
        set_search(generation=31, status="running", message="x", message_code="runner_crashed_recovering", message_params={"supervisor": "device", "count": 1, "limit": 3},
                   query_id="q_back", deployed_ts=time.time() - 60, grace_until=time.time() + 100,
                   _deployed_mono=time.monotonic() - 60, _grace_mono=time.monotonic() + 100)
        since = len(sent)
        c.post("/monitor/device", json={"kind": "device", "device": "samp", "ts": time.time(), "ram_used_mb": 1, "runner": "search_inference.py (cam1)", "stats_source": "pc"})
        expect("runner back", [("runner_restarted", {}, ko("server.monitor_device.runner_back"))], since)
        set_search(generation=33, status="running", message="calibrated", message_code="calibration_reverted", message_params={"outputs": ["cam1:x"]},
                   query_id="q_cal", deployed_ts=time.time() - 60, grace_until=time.time() + 100,    # a step of the same search wrote its outcome meanwhile
                   _deployed_mono=time.monotonic() - 60, _grace_mono=time.monotonic() + 100)
        since = len(sent)
        c.post("/monitor/device", json={"kind": "device", "device": "samp", "ts": time.time(), "ram_used_mb": 1, "runner": "search_inference.py (cam1)", "stats_source": "pc"})
        s = server.STATE["search"]
        check((s.get("message_code"), s.get("message"), s.get("grace_until"), events(since)) == ("calibration_reverted", "calibrated", 0, []),
              "runner back after another step's outcome: that outcome stays, only the grace ends", (s.get("message_code"), s.get("grace_until"), events(since)))
        set_search(generation=32, status="running", message="x", message_code="runner_crashed_recovering", message_params={"supervisor": "server", "count": 1, "limit": 3},
                   query_id="q_revive")
        since = len(sent)
        with Swap(server.CFG, no_edge=False), Swap(server.orch, is_local=lambda host: True, restart_from_autostart=lambda host: "started"), \
             Swap(server, _local_agent_start=lambda: None):
            r_sup = server._local_supervise_once()
        check(r_sup == "started", "revived: the supervisor restarted the runner", r_sup)
        expect("revived by the server's supervisor", [("runner_revived", {}, ko("server._local_supervise_once.revived"))], since)

        # a live (not sample) search, with stand-ins for the device: approved spec, capability limits, aux group, running — and failures
        def live(fail=None, cap=None):
            def emb(spec):
                if fail is not None:
                    raise fail
                return fake_embeddings(spec)
            since = len(sent)
            with Swap(server.CFG, no_edge=False, aux_candidate="cand.json"), Swap(server, build_embeddings=emb, _capability=lambda spec: cap, SLLM=None,
                                                                                   SLLM_AFTER_RUNNER_WAIT_S=0.0), \
                 Swap(server.attach_aux, **aux_stand_ins), Swap(server.orch, start_remote_channels=lambda *a, **k: ["cam1,cam2:started pid 4242"]):
                with server._lock:
                    server.STATE["search"] = None
                server._start_search("a person in red", None, {"approved_spec": dict(COMPOUND), "options": {"source": "0,1"}}, None)
                wait_for(lambda: (server.STATE["search"] or {}).get("status") in ("running", "error"))
                time.sleep(0.3)
            return since
        head = [("query_compiling", {}, ko("server._deploy.compiling")), ("approved_spec", {}, ko("server._deploy.approved_spec"))]
        tail = [("embedding", {}, ko("server._deploy.embedding")),
                ("aux_attached", aux_values, ko("server._attach_aux.attached_status", **aux_values)),
                ("runner_starting", {}, ko("server._deploy.starting_search")),
                ("search_running", {"channel_count": 2, "outputs": ["cam1,cam2:started pid 4242"]}, ko("server._deploy.running", n="2", out="cam1,cam2:started pid 4242"))]
        expect("live search", head + tail, live())
        summary = "weak group: " + "too far to tell " * 20
        cap = {"tags": [{"tag": "weak_group"}], "verdict": "degraded", "summary": summary}
        expect("live search with capability limits",
               head + [("capability_limits", {"verdict": "degraded", "summary": summary[:160]}, ko("server._deploy.capability", verdict="degraded", summary=summary[:160]))] + tail,
               live(cap=cap))
        for exc in (RuntimeError("embedding failed: no model file /models/clip.onnx (résumé)"), SystemExit("LLM backend unreachable")):
            expect(f"live search fails ({type(exc).__name__})",
                   head + [("embedding", {}, ko("server._deploy.embedding")),
                           ("search_failed", {"error_type": type(exc).__name__, "error": str(exc)}, f"{type(exc).__name__}: {exc}")], live(fail=exc))

        # calibration: apply, revert, and a failure of each
        def calib(revert=False, why=None, start_fail=None, gen=50):
            if not revert:
                set_search(generation=gen, status="running", message="x", query_id="q_live", spec_full=dict(COMPOUND), request_context={"options": {}}, channels=CHANNELS)
                server.CALIB[gen] = {"generation": gen, "orig_spec": dict(COMPOUND), "new_spec": {**COMPOUND, "note": "calibrated"},
                                     "changes": ["red_top: label 'orange' added", "red_top: min_prob 0.5→0.55"], "option_changes": {},
                                     "verification": {"current": {"tp": 5, "fp": 3}, "proposed": {"tp": 4, "fp": 1}}, "applied_at": None}
            def start(*a, **k):
                if start_fail is not None:
                    raise start_fail
                return ["cam1:started pid 77"]
            since = len(sent)
            with Swap(server.CFG, aux_candidate=None), Swap(server, build_embeddings=fake_embeddings, query_detector_mismatch=lambda npz: why, SLLM=None,
                                                             SLLM_AFTER_RUNNER_WAIT_S=0.0), Swap(server.orch, start_remote_channels=start):
                server._calib_apply(gen, by="api", revert=revert)
                time.sleep(0.2)
            return since
        applying = ko("server._calib_apply.applying") + ko("server._calib_apply.restart_steps")
        reverting = ko("server._calib_apply.reverting") + ko("server._calib_apply.restart_steps")
        outs = ["cam1:started pid 77"]
        expect("calibration applied", [("calibration_applying", {}, applying),
                                       ("calibration_applied", {"change_count": 2, "fp_before": 3, "fp_after": 1, "tp_before": 5, "tp_after": 4, "outputs": outs},
                                        ko("server._calib_apply.running_applied", n="2", fp_before="3", fp_after="1", tp_before="5", tp_after="4", outs=outs[0]))], calib())
        expect("calibration reverted", [("calibration_reverting", {}, reverting),
                                        ("calibration_reverted", {"outputs": outs}, ko("server._calib_apply.running_reverted", outs=outs[0]))], calib(revert=True))
        why = "the detector changed (open vocabulary): compile the query again"
        expect("calibration fails", [("calibration_applying", {}, applying),
                                     ("calibration_failed", {"action": "apply", "error_type": "RuntimeError", "error": why},
                                      ko("server._calib_apply.failed_status", action=i18n.Msg("server._calib_apply.action_apply"), etype="RuntimeError", error=why))], calib(why=why))
        with server._lock:
            server.STATE["search"]["status"] = "running"
        server.CALIB[50]["applied_at"] = "2026-11-13 10:00:00"
        expect("calibration revert fails", [("calibration_reverting", {}, reverting),
                                            ("calibration_failed", {"action": "revert", "error_type": "OSError", "error": "the device did not answer"},
                                             ko("server._calib_apply.failed_status", action=i18n.Msg("server._calib_apply.action_revert"), etype="OSError",
                                                error="the device did not answer"))],
               calib(revert=True, start_fail=OSError("the device did not answer")))

        # restarting the runner for a changed setting: aux groups · report priority · edge prompt — ok, the detector changed, the start fails
        def restart(path, body, why=None, fail=None):
            np.savez(qdir / "query_q_live.npz", meta=np.array(json.dumps({"query_id": "q_live"})))
            set_search(generation=60, status="running", message="x", query_id="q_live", spec_full=dict(COMPOUND), channels=CHANNELS)
            def start(*a, **k):
                if fail is not None:
                    raise fail
                return ["cam1:started pid 99"]
            prev_aux, since = server.CFG.riding_aux, len(sent)
            with Swap(server.CFG, no_edge=False), Swap(server, query_detector_mismatch=lambda npz: why), Swap(server.orch, start_remote_channels=start):
                r = c.post(path, json=body)
                check(r.status_code == 200, f"{path}: accepted", r.status_code)
                wait_for(lambda: len(events(since)) >= 2)
                time.sleep(0.2)
            server.CFG.riding_aux = prev_aux
            return since
        outs = ["cam1:started pid 99"]
        why = "the detector changed (open vocabulary): make the query again"
        fail = RuntimeError("runner start failed: the port is in use")
        raw = f"RuntimeError: {fail}"
        failed = {"error_type": "RuntimeError", "error": str(fail)}
        for on in (False, True):
            mode, mode_now = ("on", "ON") if on else ("off", i18n.Msg("server.api_aux_set.mode_off"))
            first = ("aux_restarting", {"mode": mode}, ko("server.api_aux_set.restarting", mode=mode_now))
            done_mode = "ON" if on else i18n.Msg("server.api_aux_set.mode_off_rollback")
            expect(f"aux groups {mode}", [first, ("aux_restarted", {"mode": mode, "outputs": outs}, ko("server.api_aux_set.restarted", mode=done_mode, outputs=outs[0]))],
                   restart("/api/search/aux", {"enabled": on}))
            expect(f"aux groups {mode}, the detector changed", [first, ("aux_not_restarted", {"why": why}, ko("server.api_aux_set.not_restarted", why=why))],
                   restart("/api/search/aux", {"enabled": on}, why=why))
            expect(f"aux groups {mode}, the start fails", [first, ("aux_failed", failed, raw)], restart("/api/search/aux", {"enabled": on}, fail=fail))
        policy = {"priority": ["recent_match", "size"]}
        first = ("report_policy_applying", {}, ko("server.api_policy_set.applying"))
        expect("report priority", [first, ("report_policy_applied", {"outputs": outs}, ko("server.api_policy_set.applied", outputs=outs[0]))],
               restart("/api/search/policy", policy))
        expect("report priority, the detector changed", [first, ("report_policy_not_restarted", {"why": why}, ko("server.api_policy_set.not_restarted", why=why))],
               restart("/api/search/policy", policy, why=why))
        expect("report priority, the start fails", [first, ("report_policy_failed", failed, raw)], restart("/api/search/policy", policy, fail=fail))
        edge = {"scene": "a road scene", "report_style": "short"}
        first = ("edge_prompt_applying", {}, ko("server.api_edge.applying"))
        expect("edge prompt", [first, ("edge_prompt_applied", {"outputs": outs}, ko("server.api_edge.applied", outputs=outs[0]))], restart("/api/search/edge", edge))
        expect("edge prompt, the detector changed", [first, ("edge_prompt_not_restarted", {"why": why}, ko("server.api_edge.not_restarted", why=why))],
               restart("/api/search/edge", edge, why=why))
        expect("edge prompt, the start fails", [first, ("edge_prompt_failed", failed, ko("server.api_edge.failed", error_type="RuntimeError", error=str(fail)))],
               restart("/api/search/edge", edge, fail=fail))

        # an offline analysis job stops the live search; its aux line is a sentence now (the Korean line as before, English for an English reader)
        set_search(generation=80, status="running", message="x", query_id="q_old")
        server.JOB.update({"lines": [], "_line_msgs": [], "_msgs": {}})
        def fetch(host, remote, local):
            Path(local).mkdir(parents=True, exist_ok=True)
            return {"n_matches": 0, "elapsed_s": 1.0, "speed_x": 2.0, "matches": []}
        since = len(sent)
        with Swap(server.CFG, no_edge=False, aux_candidate="cand.json"), \
             Swap(server, _compile=lambda request, dom, backend, purpose="query_compile": dict(COMPOUND), build_embeddings=fake_embeddings), \
             Swap(server.attach_aux, **aux_stand_ins), \
             Swap(server.orch, start_offline=lambda *a, **k: ("/r", "/r.log"), offline_progress=lambda *a, **k: {"line": "", "alive": False}, fetch_offline=fetch,
                  compose_offline_summary=lambda *a, **k: "summary"):
            server._offline_job({"request": "a person in red", "source": "/x/video.mp4"})
        expect("offline job", [("search_stopped_offline", {}, ko("server._offline_job.search_stopped"))], since)
        ko_lines = [ln.get("msg") for ln in c.get("/api/device/job").json().get("lines") or []]
        en_lines = [ln.get("msg") for ln in c.get("/api/device/job", headers=EN).json().get("lines") or []]
        check(ko("server._attach_aux.attached_status", **aux_values) in ko_lines and en("server._attach_aux.attached_status", **aux_values) in en_lines,
              "offline job: the aux line is the Korean sentence, and English for an English reader", (ko_lines[:4], en_lines[:4]))

    # the sLLM preparation failure: the sentence carries sllm_not_ready, but after the runner start it is only logged, as before (nothing reaches the state)
    class NotReady:
        target_rt = {"analysis_device": "rt"}
        tried = 0
        def acquire(self, *a, **k):
            pass
        def ensure_ready(self, *a, **k):
            NotReady.tried += 1
            raise server.SL.SllmError("model_missing")
    calls, dropped = [], []
    with Swap(server, SLLM=NotReady(), SLLM_AFTER_RUNNER_WAIT_S=0.0,
              _sllm_policy=lambda: {"analysis_device": {"mode": "auto"}, "request_server": {"mode": "auto"}}):
        server._sllm_for_search(lambda *a, **k: calls.append((a, k)))
        server._sllm_after_runner("rid_x", None, lambda *a, **k: dropped.append((a, k)))
    want = ko("server._sllm_for_search.not_ready", code="model_missing", action=str(server.SL.ACTIONS.get("model_missing", "")))
    check(calls == [(("deploying", want), {"code": "sllm_not_ready", "params": {"code": "model_missing"}})] and dropped == [] and NotReady.tried == 2,
          "sLLM not ready: code sllm_not_ready on the sentence; after the runner start it is tried, and only the log keeps it", (calls, dropped, NotReady.tried))
    SEEN.add("sllm_not_ready")
    # values are made plain, so no value can break the state or its event
    probe = {}
    server._search_msg(probe, "x", "aux_not_restarted", {"why": i18n.Msg("server.query_detector_mismatch.no_detection_sentences")})
    nan_probe = {}
    server._search_msg(nan_probe, "x", "input_lost", {"camera": np.int64(1), "reason": float("nan"), "extra": [float("inf"), {"k": (1, None)}]})
    check(probe["message_params"] == {"why": ko("server.query_detector_mismatch.no_detection_sentences")}
          and nan_probe["message_params"] == {"camera": 1, "reason": "nan", "extra": ["inf", {"k": [1, None]}]}
          and bool(json.dumps([probe, nan_probe], allow_nan=False)), "values are made plain: a sentence → its text, numbers JSON cannot carry → text",
          (probe.get("message_params"), nan_probe.get("message_params")))
    deep = []
    for _ in range(3000):                                      # deeper than _plain can go
        deep = [deep]
    class BadStr:
        def __str__(self):
            raise RuntimeError("no text")
    torn = {"status": "running", "message": "x", "message_code": "search_running", "message_params": {"channel_count": 1, "outputs": []}}
    server._search_msg(torn, "y", "input_lost", {"camera": BadStr(), "reason": deep}, status="ended")
    check((torn["status"], torn["message"], torn["message_code"]) == ("ended", "y", "input_lost") and torn["message_params"]["camera"] is None
          and isinstance(torn["message_params"]["reason"], (str, type(None))) and bool(json.dumps(torn, allow_nan=False)),   # str() of it may fail on another Python: null then
          "a value that cannot be made plain: the state is written whole (the value as text, or null)", {k: str(v)[:60] for k, v in torn.items()})
    check(SEEN == set(server.SEARCH_MESSAGE_CODES), "every code was seen on its path", sorted(set(server.SEARCH_MESSAGE_CODES) - SEEN))

    # ── 7. every search status sentence in the server source has a code from the table, with its sentence and its value names ──
    print("[7] search status codes in the whole server source")
    table = server.SEARCH_MESSAGE_CODES
    source = (HERE / "server.py").read_text(encoding="utf-8")
    problems, used = code_problems(source, table)
    check(problems == [], "every status sentence carries a code from SEARCH_MESSAGE_CODES, with its sentence and exactly its value names", problems[:5])
    check(used == set(table), "every code in the table is used", sorted(set(table) - used))
    written = table_codes(source)
    STATUSES = {"deploying", "running", "stopped", "ended", "error"}
    check(len(written) == len(set(written)) == len(table)
          and all(isinstance(v, tuple) and len(v) == 2 and v[0] in STATUSES and isinstance(v[1], tuple) and all(isinstance(n, str) for n in v[1]) for v in table.values()),
          "the table names each code once, with its status and its value names", sorted({x for x in written if written.count(x) > 1}))
    check(set(SENTENCE_OF) | RAW_TEXT == set(table) and not set(SENTENCE_OF) & RAW_TEXT, "this test knows the sentence of every code",
          sorted(set(table) ^ (set(SENTENCE_OF) | RAW_TEXT)))
    # not vacuous: each kind of slip is reported
    slips = {
        "a sentence without its code": ('code="search_stopped")', ")"),
        "a code missing from the table": ('code="search_stopped"', 'code="search_halted"'),
        "another sentence's code": ('code="report_policy_applied"', 'code="edge_prompt_applied"'),
        "a missing value": ('params={"runners": list(left)}', "params={}"),
        "an extra value": ('code="search_stopped")', 'code="search_stopped", params={"who": "x"})'),
        "values that are not written out": ('params={"outputs": list(outs)})', "params=dict(outputs=outs))"),
        "a text that is not written out": ('        _set_status("running", msg, gen, code="calibration_reverted"', '        pass\n        _set_status("running", msg, gen, code="calibration_reverted"'),
        "a code passed on without its values": ("_set_status(st_, m, gen, code, params)", "_set_status(st_, m, gen, code)"),
        "a new search state without its code": ('"message_code": "search_starting", "message_params": {},', ""),
        "a new search state without its sentence": ('"message": _i18n.source_text(_i18n.Msg("server._start_search.starting")),', ""),
        "a new search state built another way": ('            STATE["search"]["aux"] = _aux_public(ag)', '            STATE["search"] = dict(STATE["search"], aux=_aux_public(ag))'),
        "a code written outside _search_msg": ('s["grace_until"] = now + RUNNER_GRACE_S; s["gone_check"] = False', 's["grace_until"] = now + RUNNER_GRACE_S; s["message_code"] = None'),
        "a code removed with pop()": ('STATE["search"]["aux"] = _aux_public(ag)', 'STATE["search"].pop("message_code", None)'),
        "a sentence changed with update()": ('STATE["search"]["aux"] = _aux_public(ag)', 'STATE["search"].update({"message": "x"})'),
        "a sentence changed with update(message=…)": ('STATE["search"]["aux"] = _aux_public(ag)', 'STATE["search"].update(message="x")'),
        "a status changed with update()": ('STATE["search"]["aux"] = _aux_public(ag)', 'STATE["search"].update({"status": "ended"})'),
        "a sentence written directly": ('_search_msg(s_, _i18n.source_text(_i18n.Msg("server.monitor_device.runner_back")), code="runner_restarted")',
                                        's_["message"] = _i18n.source_text(_i18n.Msg("server.monitor_device.runner_back"))'),
        "a state written without its sentence": ('STATE["search"]["aux"] = _aux_public(ag)', 'STATE["search"]["status"] = "running"'),
        "a second status write in the offline job": ('_search_msg(STATE["search"], _i18n.source_text(_i18n.Msg("server._offline_job.search_stopped")), code="search_stopped_offline", status="stopped")',
                                                     'STATE["search"]["status"] = "stopped"'),
        "a code under another status": ("""_set_status("error", _i18n.source_text(_i18n.Msg("server.api_stop.runners_left", runners=' '.join(left))), code="stop_unconfirmed")""",
                                        """_set_status("stopped", _i18n.source_text(_i18n.Msg("server.api_stop.runners_left", runners=' '.join(left))), code="stop_unconfirmed")"""),
        "a two-way code on another condition": ('"message_code": "search_restored" if running else "runner_restart_pending",',
                                                '"message_code": "search_restored" if not running else "runner_restart_pending",'),
        "a helper that drops the code": ('                _search_msg(s_, _i18n.source_text(_i18n.Msg("server.monitor_device.runner_back")), code="runner_restarted")',
                                         '                mark = lambda m, code=None, params=None: _search_msg(s_, m, code, params)\n'
                                         '                mark(_i18n.source_text(_i18n.Msg("server.monitor_device.runner_back")))'),
        "a setter passed around": ('_set_status("stopped", _i18n.source_text(_i18n.Msg("server.api_control.search_stopped")), code="search_stopped_device_control")',
                                   'functools.partial(_set_status, "stopped")(_i18n.source_text(_i18n.Msg("server.api_control.search_stopped")), code="search_stopped_device_control")'),
        "the search state changed with |=": ('            STATE["search"]["aux"] = _aux_public(ag)', '            STATE["search"] |= {"aux": _aux_public(ag)}'),
        "an update() with a dict not written out": ('            STATE["search"]["aux"] = _aux_public(ag)', '            STATE["search"].update(dict(status="ended"))'),
        "a keyword-only helper that drops the code": ('                _search_msg(s_, _i18n.source_text(_i18n.Msg("server.monitor_device.runner_back")), code="runner_restarted")',
                                                      '                mark = lambda m, *, code=None, params=None: _search_msg(s_, m, code, params)\n'
                                                      '                mark(_i18n.source_text(_i18n.Msg("server.monitor_device.runner_back")))'),
        "a helper that fixes a wrong status": ('                _search_msg(s_, _i18n.source_text(_i18n.Msg("server.monitor_device.runner_back")), code="runner_restarted")',
                                               '                mark = lambda m, code=None, params=None: _search_msg(s_, m, code, params, "ended")\n'
                                               '                mark(_i18n.source_text(_i18n.Msg("server.monitor_device.runner_back")), code="runner_restarted")'),
        "a status handed to a helper that fixes the code": ('        _set_status("stopped", _i18n.source_text(_i18n.Msg("server.api_stop.stopped")), code="search_stopped")',
                                                            '        def _mark_stopped(status_):\n'
                                                            '            _set_status(status_, _i18n.source_text(_i18n.Msg("server.api_stop.stopped")), code="search_stopped")\n'
                                                            '        _mark_stopped("error")'),
        "st handed to another helper": ('        st("deploying", _i18n.source_text(_i18n.Msg("server._deploy.embedding")), code="embedding")', '        _say_embedding(st)',
                                        ("\n\ndef _start_search(", '\n\ndef _say_embedding(report):\n    report("deploying", _i18n.source_text(_i18n.Msg("server._deploy.embedding")))\n')),
        "a function the deploy worker's st reaches through a lambda writes a code not in the table": (
            '        finish_ok(spec, channels)\n', '        finish_ok(spec, channels)\n        _prepare_edge(lambda status, msg, code=None, params=None: st(status, msg, code, params))\n',
            ("\n\ndef _start_search(", '\n\ndef _prepare_edge(st) -> None:\n    st("running", "edge ready", code="edge_ready")\n')),
        "a state writer handed to the sLLM path as it is": ('args=(rid, gen, lambda st_, m, code=None, params=None: _set_status(st_, m, gen, code, params)),', 'args=(rid, gen, _set_status),'),
        "a state writer kept as a default value": (None, None, ("\n\ndef _start_search(", '\n\ndef _say_halted(_set_status=_set_status):\n    _set_status("stopped", "halted", code="search_halted")\n')),
        "an alias set after a first None, changed with |=": ('        changed = False\n        with _lock:\n            s = STATE["search"]\n            if s and s.get("status") == "running":\n',
                                                              '        changed = False\n        s = None\n        with _lock:\n            s = STATE["search"]\n            s |= {"status": "running"}\n            if s and s.get("status") == "running":\n'),
        "an 'if … else' alias changed with |=": ('        s_ = STATE["search"]\n        if s_ and s_.get("status") == "running" and body.get("runner") is None:\n',
                                                  '        s_ = STATE["search"] if STATE["search"] is not None else {}\n        s_ |= {"status": "running"}\n        if s_ and s_.get("status") == "running" and body.get("runner") is None:\n'),
        "the search state emptied": ('            STATE["search"]["aux"] = _aux_public(ag)', '            STATE["search"].clear()'),
        "a helper that writes two sentences": ('        _set_status("stopped", _i18n.source_text(_i18n.Msg("server.api_stop.stopped")), code="search_stopped")',
                                              '        def _say(code, params=None):\n            if code == "search_stopped":\n                _set_status("stopped", _i18n.source_text(_i18n.Msg("server.api_stop.stopped")), code=code, params=params)\n'
                                              '            else:\n                _set_status("error", _i18n.source_text(_i18n.Msg("server.api_stop.stopped")), code=code, params=params)\n        _say("search_stopped")'),
        "a value changed in place inside message_params": ('s["grace_until"] = now + RUNNER_GRACE_S; s["gone_check"] = False',
                                                           's["grace_until"] = now + RUNNER_GRACE_S; s["gone_check"] = False; s["message_params"]["count"] = 0'),
        "a nested worker's update() of the search state it closes over": ('                s["edge"], s["channels"] = edge, channels',
                                                                          '                s.update(dict(edge=edge, channels=channels, status="running"))'),
    }
    # and correct code that a reasonable edit could write is not reported
    quiet_edits = {
        "naming the calibration's sLLM callback": ('    threading.Thread(target=_sllm_after_runner, args=(rid, gen, lambda st_, m, code=None, params=None: _set_status(st_, m, gen, code, params)),',
                                                   '    status = lambda st_, m, code=None, params=None: _set_status(st_, m, gen, code, params)   # noqa: E731\n'
                                                   '    threading.Thread(target=_sllm_after_runner, args=(rid, gen, status),'),
        "a helper that hands its code to a nested worker": ('        _set_status("stopped", _i18n.source_text(_i18n.Msg("server.api_stop.stopped")), code="search_stopped")',
                                                            '        def _say_stopped(code, params=None):\n'
                                                            '            def work():\n'
                                                            '                _set_status("stopped", _i18n.source_text(_i18n.Msg("server.api_stop.stopped")), code=code, params=params)\n'
                                                            '            work()\n'
                                                            '        _say_stopped("search_stopped")'),
        "a status kept in a name first": ('        _set_status("stopped", _i18n.source_text(_i18n.Msg("server.api_stop.stopped")), code="search_stopped")',
                                          '        new_status = "stopped"\n'
                                          '        _set_status(new_status, _i18n.source_text(_i18n.Msg("server.api_stop.stopped")), code="search_stopped")'),
        "a record that only reads the search state, updated": ('        opts = dict(((s.get("request_context") or {}).get("options") or {}))',
                                                               '        opts = dict(((STATE["search"].get("request_context") or {}).get("options") or {}))'),
        "a class with a method named like a state writer": (None, None, ("\n\nclass _LocalLLMJobFailed(", '\n\nclass _JobRecord:\n    def _set_status(self, status):\n        self.status = status\n')),
        "the deploy worker's st handed through a timer": ('threading.Thread(target=_sllm_after_runner, args=(run_id, gen, st), daemon=True, name="sllm-after-runner").start()',
                                                           'threading.Timer(0.0, _sllm_after_runner, args=(run_id, gen, st)).start()'),
        "the deploy worker's st handed through functools.partial": ('threading.Thread(target=_sllm_after_runner, args=(run_id, gen, st), daemon=True, name="sllm-after-runner").start()',
                                                                    'threading.Thread(target=functools.partial(_sllm_after_runner, run_id, gen, st), daemon=True, name="sllm-after-runner").start()'),
        "a keyword-only helper used correctly": ('                _search_msg(s_, _i18n.source_text(_i18n.Msg("server.monitor_device.runner_back")), code="runner_restarted")',
                                                 '                mark = lambda m, *, code, params=None: _search_msg(s_, m, code, params)\n                mark(_i18n.source_text(_i18n.Msg("server.monitor_device.runner_back")), code="runner_restarted")'),
        "a code kept in a name first": ('        _set_status("stopped", _i18n.source_text(_i18n.Msg("server.api_stop.stopped")), code="search_stopped")',
                                        '        code_ = "search_stopped"\n        _set_status("stopped", _i18n.source_text(_i18n.Msg("server.api_stop.stopped")), code=code_)'),
        "a dict parameter that happens to be named st": (None, None, ("\n\ndef _start_search(", '\n\ndef _brief(st: dict) -> dict:\n    return {"seen": st.get("observed_at"), "same": st}\n')),
    }
    def mutated(spec):
        """(text to change, its replacement[, (anchor, text put before the anchor)]) → the changed source, or None when a place is not found."""
        old, new, *extra = spec
        out = source
        if old is not None:
            if out.count(old) < 1:
                return None
            out = out.replace(old, new, 1)
        for anchor, text in extra:
            if out.count(anchor) < 1:
                return None
            out = out.replace(anchor, text + anchor, 1)
        try:
            ast.parse(out)
        except SyntaxError:                                    # a change that no longer fits the source (its indentation moved) is a broken case, not a crash
            return None
        return out
    for what, spec in slips.items():
        src_ = mutated(spec)
        check(src_ is not None, f"slip '{what}': the place to change is in the source", spec[0])
        check(src_ is not None and bool(code_problems(src_, table)[0]), f"slip '{what}' is reported")
    for what, spec in quiet_edits.items():
        src_ = mutated(spec)
        check(src_ is not None, f"correct edit '{what}': the place to change is in the source", spec[0])
        got, used_ = code_problems(src_, table) if src_ is not None else (["no source"], set())
        check(got == [] and used_ == set(table), f"correct edit '{what}' is not reported", got[:2])
    stop_old = ('''    elif getattr(left, "unconfirmed", False):                   # the device's answer said nothing about its runners — what the list holds is not runner ids\n'''
                '''        _set_status("error", _i18n.source_text(_i18n.Msg("server.api_stop.runners_left", runners=' '.join(left))), code="stop_unconfirmed")\n'''
                '''    else:\n'''
                '''        _set_status("error", _i18n.source_text(_i18n.Msg("server.api_stop.runners_left", runners=' '.join(left))), code="stop_runners_left", params={"runners": list(left)})\n''')
    stop_helper = ('''    else:\n'''
                   '''        def left_status(code, params=None):                    # the two codes share the sentence and the status\n'''
                   '''            _set_status("{status}", _i18n.source_text(_i18n.Msg("server.api_stop.runners_left", runners=' '.join(left))), code=code, params=params)\n'''
                   '''        if getattr(left, "unconfirmed", False):\n'''
                   '''            left_status("stop_unconfirmed")\n'''
                   '''        else:\n'''
                   '''            left_status("stop_runners_left", {{"runners": list(left)}})\n''')
    check(source.count(stop_old) == 1, "a helper for the two stop codes: the place to change is in the source")
    for status, want_reported in (("error", False), ("stopped", True)):
        got = code_problems(source.replace(stop_old, stop_helper.format(status=status), 1), table)[0]
        check(bool(got) == want_reported, f"a helper for the two stop codes with status '{status}': {'reported' if want_reported else 'not reported'}", got[:2])
    twice = source.replace('    "runner_restarted": ("running", ()),', '    "runner_restarted": ("running", ("who",)),\n    "runner_restarted": ("running", ()),', 1)
    check(twice != source and len(table_codes(twice)) != len(set(table_codes(twice))), "slip 'a code written twice in the table' is reported")
    base = subprocess.run(["git", "-C", str(HERE), "show", "cad4b8b:deploy/ops_web/server.py"], capture_output=True, text=True)
    if base.returncode == 0:                                   # the server before the codes (a copy without the git history skips this)
        check(len(code_problems(base.stdout, table)[0]) >= 30, "the server before the codes is reported (one problem per sentence without a code)", len(code_problems(base.stdout, table)[0]))
finally:
    shutil.rmtree(home, ignore_errors=True)

print("\nRESULT:", "FAIL — " + " / ".join(fails) if fails else "PASS (server sentences)")
sys.exit(1 if fails else 0)
