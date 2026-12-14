"""
Terminal UI helpers — the single place that defines ANSI color/gauge output

Before the refactoring, "\033[..." escapes were scattered across three files.
Gathering them here lets the color policy be changed in one place and makes the main code easier to read.
"""
import texts

RESET  = "\033[0m"
DIM    = "\033[90m"
BOLD_GREEN  = "\033[1;32m"
BOLD_YELLOW = "\033[1;33m"
BOLD_RED    = "\033[1;31m"
BOLD_CYAN   = "\033[1;36m"

# colors per alert severity
SEV_COLOR = {"high": BOLD_RED, "medium": BOLD_YELLOW, "low": BOLD_CYAN}


def dim(text: str) -> str:
    return f"{DIM}{text}{RESET}"


def lat_color(ms: float, good: float, warn: float) -> str:
    """Color per latency band: green (good) / yellow (caution) / red (slow)"""
    if ms <= good:
        return BOLD_GREEN
    return BOLD_YELLOW if ms <= warn else BOLD_RED


def latency_line(ms_a: float, ms_b: float, ms_e2e: float, fps: float) -> str:
    """Live latency visualization — color + gauge bar (scale based on 300ms)"""
    bar_w = 12
    filled = min(int(ms_e2e / 300 * bar_w), bar_w)
    col = lat_color(ms_e2e, 160, 250)
    bar = f"{col}{'█' * filled}{'░' * (bar_w - filled)}{RESET}"
    ca = lat_color(ms_a, 80, 120)
    cb = lat_color(ms_b, 80, 120)
    return (f"FPS:{fps:4.1f} {bar} "
            f"E2E {col}{ms_e2e:5.0f}ms{RESET} "
            f"(A {ca}{ms_a:3.0f}{RESET} / B {cb}{ms_b:3.0f}{RESET})")


def alert_box(severity: str, timestamp: str, llm_seconds: float, text: str,
              title: str = texts.t("title.alert")):
    """Prints an alert/report sentence highlighted in a box colored by severity"""
    color = SEV_COLOR.get(severity, "")
    print(f"\n{color}┌─[ {title} | {severity.upper()} | {timestamp} "
          f"| LLM {llm_seconds:.1f}s ]")
    print(f"│ {text}")
    print(f"└{'─' * 50}{RESET}")
