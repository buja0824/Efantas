"""
Central configuration — the single source of truth for deployment constants

Before the refactoring, paths, thresholds and LLM settings were scattered across three files, gstreamer_inference / llm_alert /
safety_chat, and some (LOG_PATH etc.) were defined twice.
This module is the only place they are defined; other modules import them from here.

.env loading is also done here, exactly once (no python-dotenv needed).
"""
import os
from pathlib import Path
from urllib.parse import urlparse
import texts

# ──────────────────────────── paths ────────────────────────────
HOME = Path.home()
_HERE = Path(__file__).resolve().parent
LOG_PATH     = HOME / "safety_alerts.jsonl"    # alert/activity JSONL (written by llm_alert, read by safety_chat)
SNAPSHOT_DIR = HOME / "safety_snapshots"       # evidence images of the alert moment
LATENCY_LOG  = HOME / "latency_report.txt"     # latency summaries appended at session end

# log timestamp format — shared by llm_alert (strftime) and safety_chat (strptime).
# if only one side changed, the --minutes filter would silently drop everything, so it must be defined only here.
TS_FMT = "%Y-%m-%d %H:%M:%S"

# ─────────────────────── models / engines ──────────────────────────
# absolute paths relative to the script directory — runs regardless of cwd (for systemd/cron)
ENGINE_A = str(_HERE / "rtdetr_warehouse_model_A_fp16.engine")  # NGC 7-class (Person)
ENGINE_B = str(_HERE / "rtdetr_warehouse_fp16.engine")          # fine-tuned 4-class
INPUT_HW = (544, 960)                                            # RT-DETR input (h, w)

# Model A: the original NGC 7-class warehouse safety
# source: https://catalog.ngc.nvidia.com/orgs/nvidia/teams/tao/models/rtdetr_2d_warehouse
CLASSES_A = [
    "Person",
    "Fourier_GR1_T2_Humanoid",
    "Agility_Digit_Humanoid",
    "Nova_Carter",
    "Transporter",
    "Forklift",
    "Pallet",
]
# Model B: fine-tuned 4-class
CLASSES_B = ["Worker", "Safety_Object", "Unsafe_Action", "Unsafe_Condition"]

# ─────────────────── pipeline parameters ───────────────────
CONF_A = 0.5              # Model A (Person) confidence threshold
CONF_B = 0.6              # Model B (Safety/Unsafe) threshold — lowered with CLI --conf-b for demos
TRIGGER_A_CLASS  = "Person"                               # Model A → Model B trigger class
TRIGGER_B_UNSAFE = ("Unsafe_Action", "Unsafe_Condition")  # classes that raise an alert
IGNORE_B_CLASSES = ("Worker",)                            # ignored in Model B (Model A covers it)

ALERT_COOLDOWN    = 15.0  # seconds. CPU sLLM alert generation takes ~12 s, so anything shorter piles up requests
ACTIVITY_INTERVAL = 60.0  # seconds. Interval of informational activity logs (0 or less = disabled)
SAVE_FPS          = 8.0   # fps of the --save video. Must match the measured processing rate (~8 FPS) for normal playback speed

# place context passed to the LLM — set per camera in operation
SCENE_INFO = {
    "location": texts.p("config.default_location"),        # read by the model: in its prompts' language (texts.p)
    "camera":   "CAM_01",
}

# ─────────────────── local sLLM (alert generation only) ──────────────────
# architecture decision: alert sentences must be generated even offline, so this is fixed to the local sLLM.
# the port is defined only here — it must match PORT in start_llm_server.sh.
LLM_PORT = 8080
LOCAL_LLM_URL    = f"http://127.0.0.1:{LLM_PORT}/v1/chat/completions"
LOCAL_LLM_HEALTH = f"http://127.0.0.1:{LLM_PORT}/health"
ALERT_LLM_TIMEOUT = 90.0   # generous, for CPU mode (~5 tok/s while running alongside inference)
ALERT_MAX_TOKENS  = 100    # one short JSON is enough — keeps CPU generation fast
MAX_EVENTS_TO_LLM = 5      # prompt length = CPU inference time. Only the top N by confidence are passed

# ──────────────── chat LLM (external API first / local fallback) ────────────────
CHAT_LLM_TIMEOUT  = 120.0

# external API: plenty of context room, so generous
CHAT_MAX_TOKENS   = 1024   # reasoning models (gpt-5.x etc.) get ×4 in code
MAX_CONTEXT_CHARS = 4000

# local sLLM fallback: within llama-server ctx-size=1536 tokens
# (system prompt + log context + question + answer) must all fit.
# estimated conservatively at Korean ≈ 1.5 characters/token.
LOCAL_CHAT_MAX_TOKENS   = 512
LOCAL_MAX_CONTEXT_CHARS = 1200


# ─────────────────────── .env loading ────────────────────────────
# per-user LLM settings: so the same key is used wherever the server source is installed (workspace or installed copy),
# ~/.config/efantas/llm.env is read **first among the files**. The app's key registration API (POST/PUT /api/llm/credentials) writes here.
# precedence: process environment variables (LLM_API_*) > user file > .env files in the source folder. EFANTAS_CONFIG_DIR changes the folder (tests, isolation).
CONFIG_DIR = Path(os.environ.get("EFANTAS_CONFIG_DIR") or (HOME / ".config" / "efantas"))
USER_LLM_ENV = CONFIG_DIR / "llm.env"
_EXPLICIT_CONFIG_DIR = bool(os.environ.get("EFANTAS_CONFIG_DIR"))   # was a settings folder given explicitly — the only folder read even when files are blocked (EFANTAS_NO_ENV_FILES=1)
KEY_ALIASES = ("LLM_API_KEY", "OPENAI_API_KEY", "OPENAPI_KEY", "OPENAI_KEY")   # key variable names — earlier ones win (including the OPENAPI_KEY typo)
DEFAULT_EXT_URL = "https://api.openai.com/v1/chat/completions"
DEFAULT_EXT_MODEL = "gpt-6-luna"           # the lowest-cost OpenAI model on the compatibility list (docs/llm_compatibility.md)
# external LLM providers: a provider's key/model variables are read **only when LLM_PROVIDER names it explicitly** —
# the existing setting is not changed just because a key exists, and one provider's key/model (LLM_API_MODEL etc.) does not leak to another provider.
# all three are called at an OpenAI-compatible Chat Completions URL (llm_router.post_chat handles the per-provider request differences).
PROVIDERS = {
    "openai": {"keys": KEY_ALIASES, "url": DEFAULT_EXT_URL, "url_var": "LLM_API_URL", "models": ("LLM_API_MODEL", "OPENAI_MODEL"),
               "default_model": DEFAULT_EXT_MODEL},
    "gemini": {"keys": ("GEMINI_API_KEY", "GEMINIAPI_KEY", "GOOGLE_API_KEY"), "url_var": "GEMINI_API_URL",
               "url": "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
               "models": ("GEMINI_MODEL", "GEMINI_API_MODEL"), "default_model": "gemini-3.8-flash"},
    "anthropic": {"keys": ("ANTHROPIC_API_KEY", "CLAUDE_API_KEY", "CLAUDEAPI_KEY"), "url_var": "ANTHROPIC_API_URL",
                  "url": "https://api.anthropic.com/v1/chat/completions",
                  "models": ("ANTHROPIC_MODEL", "CLAUDE_MODEL"), "default_model": "claude-haiku-5-5"},
}
PROVIDER_NAMES = {"claude": "anthropic", "google": "gemini"}
# variables written to the user file (llm.env), for which the process environment beats the file — per provider, only the main name (the first one, not aliases)
PROVIDER_VARS = {"gemini": {"key": "GEMINI_API_KEY", "url": "GEMINI_API_URL", "model": "GEMINI_MODEL"},
                 "anthropic": {"key": "ANTHROPIC_API_KEY", "url": "ANTHROPIC_API_URL", "model": "ANTHROPIC_MODEL"},
                 "openai": {"key": "LLM_API_KEY", "url": "LLM_API_URL", "model": "LLM_API_MODEL"}}
LLM_KEYS = ("LLM_API_URL", "LLM_API_KEY", "LLM_API_MODEL", "LLM_PROVIDER") + tuple(
    v for n in ("gemini", "anthropic") for v in PROVIDER_VARS[n].values())


def env_candidates() -> list:
    here = Path(__file__).resolve().parent
    return [
        USER_LLM_ENV,                                   # per user (shared by all Efantas servers)
        here / ".env",                                  # Jetson: jetson_alpha/.env
        here.parent.parent / ".env",                    # PC: Project_Efantas/.env
        here.parent.parent / "private" / ".env",        # PC: the independent folder (git ignores it, the public export leaves it out)
        HOME / "projects/Efantas/.env",
        HOME / "projects/Efantas/jetson_alpha/.env",
        HOME / ".env",
    ]


def env_files() -> list:
    """The env files to read now. With EFANTAS_NO_ENV_FILES=1 (tests · probes) the real files (user settings folder · source · .env in home) are not read —
    only llm.env in the explicitly given settings folder (EFANTAS_CONFIG_DIR, or the folder moved to with reload_llm(config_dir)) is read (same meaning as secret() in tasks/device.py).
    The production server does not use this value — there it is env_candidates() as is."""
    if os.environ.get("EFANTAS_NO_ENV_FILES") == "1":
        return [USER_LLM_ENV] if _EXPLICIT_CONFIG_DIR else []
    return env_candidates()


def read_env_file(p: Path) -> dict:
    out: dict = {}
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    return out


def _load_env_with_sources() -> tuple:
    """(value dict, source dict{variable name: file path | 'environment'}). The file read first wins. Real environment variables (LLM_API_*) take top priority."""
    cfg: dict = {}; src: dict = {}
    for p in env_files():
        try:
            if not p.exists():
                continue
            for k, v in read_env_file(p).items():
                if k not in cfg:
                    cfg[k] = v; src[k] = str(p)
        except OSError:
            continue
    for k in LLM_KEYS:
        if os.environ.get(k):
            cfg[k] = os.environ[k]; src[k] = "environment"
    return cfg, src


def _load_env() -> dict:
    """Reads the .env files in the project and returns a dict. A real environment variable, if present, takes precedence."""
    return _load_env_with_sources()[0]


def provider_settings(provider: str, cfg: dict | None = None, src: dict | None = None) -> dict:
    """(key · URL · model) of one provider — shared by the server's default connection and the compatibility test (comparing other providers). The key value is returned, but the source holds only the variable name."""
    cfg = ENV if cfg is None else cfg
    src = ENV_SOURCES if src is None else src
    name = PROVIDER_NAMES.get(provider, provider)
    p = PROVIDERS[name]
    key_var = next((k for k in p["keys"] if cfg.get(k)), None)
    model_var = next((k for k in p["models"] if cfg.get(k)), None)
    return {"provider": name, "key": cfg.get(key_var) if key_var else None, "url": cfg.get(p["url_var"]) or p["url"],
            "model": cfg.get(model_var) if model_var else p["default_model"],
            "sources": {"key": ({"var": key_var, "from": src.get(key_var)} if key_var else None),
                        "url": src.get(p["url_var"]) or "default", "model": src.get(model_var) if model_var else "default"}}


def _resolve_llm(cfg: dict, src: dict) -> dict:
    prov = PROVIDER_NAMES.get((cfg.get("LLM_PROVIDER") or "").strip().lower(), (cfg.get("LLM_PROVIDER") or "").strip().lower())
    if prov in ("gemini", "anthropic"):                         # only an explicitly named provider — not switched automatically because a key exists
        ps = provider_settings(prov, cfg, src)
        return {"EXT_KEY": ps["key"], "EXT_URL": ps["url"], "EXT_MODEL": ps["model"], "PROVIDER": prov,
                "sources": {**ps["sources"], "provider": src.get("LLM_PROVIDER")}}
    key_var = next((k for k in KEY_ALIASES if cfg.get(k)), None)
    url = cfg.get("LLM_API_URL") or DEFAULT_EXT_URL
    # the provider label is decided by the URL: the official OpenAI host means openai — so it does not become custom just because a URL was written in.
    # any other host is an OpenAI-compatible custom endpoint (custom). Even with LLM_PROVIDER=openai, an arbitrary host is not called OpenAI
    official = (urlparse(url).hostname or "").lower() == urlparse(DEFAULT_EXT_URL).hostname
    return {"EXT_KEY": cfg.get(key_var) if key_var else None,
            "EXT_URL": url,
            "EXT_MODEL": cfg.get("LLM_API_MODEL") or DEFAULT_EXT_MODEL, "PROVIDER": "openai" if official else "custom",
            "sources": {"key": ({"var": key_var, "from": src.get(key_var)} if key_var else None),
                        "url": src.get("LLM_API_URL") or "default",
                        "model": src.get("LLM_API_MODEL") or "default", "provider": src.get("LLM_PROVIDER")}}


ENV, ENV_SOURCES = _load_env_with_sources()
_LLM = _resolve_llm(ENV, ENV_SOURCES)

# external LLM API — key: the dedicated variable first; common OpenAI variable names (including the OPENAPI_KEY typo) are recognized too
EXT_KEY = _LLM["EXT_KEY"]
EXT_URL = _LLM["EXT_URL"]
EXT_MODEL = _LLM["EXT_MODEL"]
EXT_PROVIDER = _LLM["PROVIDER"]
LLM_SOURCES = _LLM["sources"]


def reload_llm(config_dir: str | os.PathLike | None = None) -> dict:
    """Re-reads the LLM settings and updates this module's EXT_* (after the key registration API). Given config_dir, it also changes the user file folder.
    EXT_* values that other modules copied by value are refreshed by the caller (safety_chat.reload_llm_settings)."""
    global CONFIG_DIR, USER_LLM_ENV, ENV, ENV_SOURCES, _LLM, EXT_KEY, EXT_URL, EXT_MODEL, EXT_PROVIDER, LLM_SOURCES, _EXPLICIT_CONFIG_DIR
    if config_dir is not None:
        CONFIG_DIR = Path(config_dir); USER_LLM_ENV = CONFIG_DIR / "llm.env"
        _EXPLICIT_CONFIG_DIR = True
    ENV, ENV_SOURCES = _load_env_with_sources()
    _LLM = _resolve_llm(ENV, ENV_SOURCES)
    EXT_KEY, EXT_URL, EXT_MODEL, LLM_SOURCES = _LLM["EXT_KEY"], _LLM["EXT_URL"], _LLM["EXT_MODEL"], _LLM["sources"]
    EXT_PROVIDER = _LLM["PROVIDER"]
    return {"EXT_KEY": EXT_KEY, "EXT_URL": EXT_URL, "EXT_MODEL": EXT_MODEL, "PROVIDER": EXT_PROVIDER, "sources": LLM_SOURCES}


# ── deployment manifest (updated by the orchestrator via scp; the active layers of the device = engine files · model IDs) ──
def manifest() -> dict:
    """The whole deploy_manifest.json ({} if absent). layers + chain (execution order)."""
    import json as _json
    import os as _os
    path = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "deploy_manifest.json")
    try:
        with open(path, encoding="utf-8") as f:
            return _json.load(f)
    except (OSError, ValueError):
        return {}


def manifest_layer(name: str) -> dict | None:
    """layers[name] of deploy_manifest.json (None if absent). The runner reads the engine from here when --clip is not given."""
    import json as _json
    import os as _os
    path = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "deploy_manifest.json")
    try:
        with open(path, encoding="utf-8") as f:
            return _json.load(f).get("layers", {}).get(name)
    except (OSError, ValueError):
        return None
