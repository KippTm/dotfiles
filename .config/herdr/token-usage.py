#!/usr/bin/env python3
"""Herdr Token Usage Tracker — local TUI popup for Antigravity & Gemini CLI.

Tracks total token usage, breakdown by project/folder, and color-coded model
splits across:
  - Antigravity (~/.gemini/antigravity-cli/brain & ~/.gemini/antigravity/brain)
  - Gemini CLI (~/.gemini/tmp/*/chats/session-*.{json,jsonl})
Both sources store exact API token counts.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import select
import shutil
import signal
import sys
import termios
import tty
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

HOME = os.path.expanduser("~")
GEMINI_DIR = os.path.join(HOME, ".gemini")
ANTIGRAVITY_BRAIN_DIRS = [
    os.path.join(GEMINI_DIR, "antigravity-cli", "brain"),
    os.path.join(GEMINI_DIR, "antigravity", "brain"),
]
GEMINI_TMP_DIR = os.path.join(GEMINI_DIR, "tmp")
GEMINI_PROJECTS_JSON = os.path.join(GEMINI_DIR, "projects.json")

# ── ANSI / Gruvbox Truecolor Palette ──────────────────────────────────────────

RESET = "\x1b[0m"
BOLD = "\x1b[1m"
DIM = "\x1b[2m"


def fg(hex_color: str) -> str:
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return f"\x1b[38;2;{r};{g};{b}m"


def bg(hex_color: str) -> str:
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return f"\x1b[48;2;{r};{g};{b}m"


C_FG = fg("#ebdbb2")
C_MUTED = fg("#928374")
C_SUBTLE = fg("#665c54")
C_BORDER = fg("#504945")
C_ACCENT = fg("#fabd2f")
C_HEADER = fg("#fbf1c7")
C_BG_SEL = bg("#3c3836")
C_BG_BADGE = bg("#504945")

# Family-based Gruvbox model palette (multiple distinct shades per family so
# sibling Gemini / Antigravity models stay visually distinct).
FAMILY_PALETTES = {
    "gemini": ["#83a598", "#8ec07c", "#fabd2f", "#fe8019", "#d3869b", "#b8bb26", "#458588"],
    "claude": ["#d3869b", "#b16286", "#fb4934"],
    "gpt": ["#b8bb26", "#98971a", "#8ec07c"],
    "grok": ["#fe8019", "#d65d0e", "#fabd2f"],
    "kimi": ["#fabd2f", "#d79921", "#fe8019"],
    "deepseek": ["#8ec07c", "#689d6a", "#83a598"],
    "other": ["#fb4934", "#fabd2f", "#8ec07c", "#83a598", "#d3869b", "#fe8019"],
}


def model_family(model: str) -> str:
    m = model.lower()
    if (
        "gemini" in m
        or "neon" in m
        or "carbon" in m
        or "helium" in m
        or "hydrogen" in m
        or "orchestrator" in m
    ):
        return "gemini"
    if "claude" in m or "sonnet" in m or "opus" in m or "haiku" in m:
        return "claude"
    if "gpt" in m or re.match(r"^o[1-9]", m) or "codex" in m:
        return "gpt"
    if "grok" in m:
        return "grok"
    if "kimi" in m:
        return "kimi"
    if "deepseek" in m:
        return "deepseek"
    return "other"


def assign_model_colors(models: List[str]) -> Dict[str, str]:
    """Assign deterministic, family-grouped Gruvbox colors to models."""
    by_family: Dict[str, List[str]] = defaultdict(list)
    for m in sorted(set(models)):
        by_family[model_family(m)].append(m)
    colors: Dict[str, str] = {}
    for fam, names in by_family.items():
        palette = FAMILY_PALETTES.get(fam, FAMILY_PALETTES["other"])
        for i, name in enumerate(names):
            colors[name] = palette[i % len(palette)]
    return colors


# ── Data Structures ───────────────────────────────────────────────────────────


@dataclass
class UsageBucket:
    input_tokens: int = 0
    output_tokens: int = 0
    cached_read: int = 0
    cache_creation: int = 0
    reasoning: int = 0
    total_tokens: int = 0
    calls: int = 0
    sessions: int = 0
    estimated: bool = False
    sources: set = field(default_factory=set)

    def add(
        self,
        *,
        inp: int = 0,
        out: int = 0,
        cached: int = 0,
        cache_create: int = 0,
        reasoning: int = 0,
        total: Optional[int] = None,
        calls: int = 0,
        sessions: int = 0,
        estimated: bool = False,
        source: str = "",
    ) -> None:
        self.input_tokens += inp
        self.output_tokens += out
        self.cached_read += cached
        self.cache_creation += cache_create
        self.reasoning += reasoning
        self.total_tokens += total if total is not None else (inp + out)
        self.calls += calls
        self.sessions += sessions
        if estimated:
            self.estimated = True
        if source:
            self.sources.add(source)


@dataclass
class UsageEvent:
    source: str          # "antigravity" | "gemini"
    project: str         # normalized folder path
    model: str
    timestamp: Optional[datetime.datetime]
    input_tokens: int
    output_tokens: int
    cached_read: int
    cache_creation: int
    reasoning: int
    total_tokens: int
    calls: int
    estimated: bool
    session_id: str


# ── Helpers ───────────────────────────────────────────────────────────────────


def parse_iso_ts(value: Optional[str]) -> Optional[datetime.datetime]:
    if not value or not isinstance(value, str):
        return None
    # Trim nanoseconds (>6 fractional digits) for universal fromisoformat support.
    cleaned = re.sub(r"(\.\d{6})\d+", r"\1", value.strip())
    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1] + "+00:00"
    try:
        dt = datetime.datetime.fromisoformat(cleaned)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.astimezone(datetime.timezone.utc)
    except ValueError:
        return None


def short_path(path: str) -> str:
    if not path:
        return "(unknown)"
    norm = os.path.normpath(path)
    if norm == HOME:
        return "~"
    if norm.startswith(HOME + os.sep):
        return "~" + norm[len(HOME):]
    return norm


def fmt_tokens(n: int, estimated: bool = False) -> str:
    prefix = "~" if estimated else ""
    if n >= 1_000_000_000:
        return f"{prefix}{n / 1_000_000_000:.2f}B"
    if n >= 1_000_000:
        return f"{prefix}{n / 1_000_000:.2f}M"
    if n >= 1_000:
        return f"{prefix}{n / 1_000:.1f}K"
    return f"{prefix}{n}"


ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def visible_len(s: str) -> int:
    return len(ANSI_RE.sub("", s))


def truncate_plain(s: str, max_len: int) -> str:
    if max_len <= 0:
        return ""
    if len(s) <= max_len:
        return s
    if max_len <= 1:
        return s[:max_len]
    return s[: max_len - 1] + "…"


# ── Project Path Inference (Antigravity) ──────────────────────────────────────

_GIT_ROOT_CACHE: Dict[str, Optional[str]] = {}
_IGNORED_PREFIXES = (
    os.path.join(HOME, ".gemini"),
    os.path.join(HOME, ".cache"),
    "/usr/",
    "/etc/",
    "/tmp/",
    "/var/",
    "/proc/",
    "/sys/",
    "/dev/",
)
_SECONDARY_PROJECTS = {
    os.path.normpath(os.path.join(HOME, "brain-replacement")),
}
_ABS_HOME_RE = re.compile(re.escape(HOME) + r"/[^\s'\"`<>|;,)\]}]+")


def _find_git_root(path: str) -> Optional[str]:
    cur = path if os.path.isdir(path) else os.path.dirname(path)
    cur = os.path.normpath(cur)
    checked: List[str] = []
    while cur and cur != os.path.dirname(cur):
        if cur in _GIT_ROOT_CACHE:
            res = _GIT_ROOT_CACHE[cur]
            for c in checked:
                _GIT_ROOT_CACHE[c] = res
            return res
        checked.append(cur)
        if os.path.exists(os.path.join(cur, ".git")):
            for c in checked:
                _GIT_ROOT_CACHE[c] = cur
            return cur
        if cur == HOME:
            break
        cur = os.path.dirname(cur)
    for c in checked:
        _GIT_ROOT_CACHE[c] = None
    return None


def _normalize_project_candidate(raw_path: str) -> Optional[str]:
    if not raw_path or not isinstance(raw_path, str):
        return None
    p = raw_path.strip().rstrip("/:,.;")
    if p.startswith("file://"):
        p = p[7:]
    if not os.path.isabs(p):
        return None
    p = os.path.normpath(p)
    for pref in _IGNORED_PREFIXES:
        if p == pref or p.startswith(pref.rstrip(os.sep) + os.sep):
            return None
    if p == HOME:
        return HOME

    git_root = _find_git_root(p)
    if git_root:
        return git_root

    # Outside a git repo: collapse paths under ~/.config/<app>/... to ~/.config
    # or top-level ~/dir so subdirectories of the same workspace group cleanly.
    if p.startswith(HOME + os.sep):
        rel = p[len(HOME) + 1 :]
        parts = rel.split(os.sep)
        if parts[0] == ".config":
            return os.path.join(HOME, ".config")
        if len(parts) >= 2 and os.path.isdir(os.path.join(HOME, parts[0], parts[1])):
            return os.path.join(HOME, parts[0], parts[1])
        return os.path.join(HOME, parts[0])

    return p if os.path.isdir(p) else os.path.dirname(p)


def _extract_paths_from_tool_call(tc: dict) -> List[str]:
    found: List[str] = []
    args = tc.get("args")
    if not isinstance(args, dict):
        return found
    for key in ("Path", "TargetFile", "AbsolutePath", "Directory", "SearchPath", "Cwd", "cwd", "path", "file"):
        val = args.get(key)
        if isinstance(val, str) and val.startswith("/"):
            found.append(val)
    cmd = args.get("CommandLine")
    if isinstance(cmd, str) and HOME in cmd:
        found.extend(_ABS_HOME_RE.findall(cmd))
    return found


def _infer_project(path_counts: Counter) -> str:
    if not path_counts:
        return "(unknown)"
    primary = Counter({k: v for k, v in path_counts.items() if k not in _SECONDARY_PROJECTS})
    if primary:
        return primary.most_common(1)[0][0]
    return path_counts.most_common(1)[0][0]


# ── Parsers ───────────────────────────────────────────────────────────────────


def load_antigravity_events() -> List[UsageEvent]:
    """Read exact API token usage from Antigravity brain transcript.jsonl logs."""
    events: List[UsageEvent] = []
    seen_conv_ids = set()

    for brain_dir in ANTIGRAVITY_BRAIN_DIRS:
        if not os.path.isdir(brain_dir):
            continue
        for conv_id in sorted(os.listdir(brain_dir)):
            if conv_id in seen_conv_ids:
                continue
            conv_dir = os.path.join(brain_dir, conv_id)
            transcript_path = os.path.join(conv_dir, ".system_generated", "logs", "transcript.jsonl")
            if not os.path.isfile(transcript_path):
                continue
            seen_conv_ids.add(conv_id)

            raw_turns: List[Tuple[str, Optional[datetime.datetime], int, int, int, int]] = []
            path_counts: Counter = Counter()

            try:
                with open(transcript_path, "r", encoding="utf-8", errors="replace") as fh:
                    for line in fh:
                        line = line.strip()
                        if not line or line[0] != "{":
                            continue
                        try:
                            obj = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        if not isinstance(obj, dict):
                            continue

                        if obj.get("type") != "PLANNER_RESPONSE":
                            continue

                        tool_calls = obj.get("tool_calls")
                        if isinstance(tool_calls, list):
                            for tc in tool_calls:
                                if not isinstance(tc, dict):
                                    continue
                                for raw_p in _extract_paths_from_tool_call(tc):
                                    cand = _normalize_project_candidate(raw_p)
                                    if cand:
                                        path_counts[cand] += 1

                        uncached_in = int(obj.get("input_tokens") or 0)
                        cached = int(obj.get("cache_read_tokens") or 0)
                        out = int(obj.get("output_tokens") or 0)
                        reasoning = int(obj.get("reasoning_tokens") or obj.get("thinking_tokens") or 0)
                        inp = uncached_in + cached
                        tot = inp + out + reasoning
                        if tot <= 0:
                            continue

                        model = obj.get("model") or "antigravity-unknown"
                        ts = parse_iso_ts(obj.get("created_at"))
                        raw_turns.append((model, ts, inp, out, cached, reasoning))
            except OSError:
                continue

            if not raw_turns:
                continue

            project = _infer_project(path_counts)
            fallback_ts: Optional[datetime.datetime] = None
            try:
                fallback_ts = datetime.datetime.fromtimestamp(
                    os.path.getmtime(transcript_path), tz=datetime.timezone.utc
                )
            except OSError:
                pass

            for model, ts, inp, out, cached, reasoning in raw_turns:
                events.append(
                    UsageEvent(
                        source="antigravity",
                        project=project,
                        model=model,
                        timestamp=ts or fallback_ts,
                        input_tokens=inp,
                        output_tokens=out,
                        cached_read=cached,
                        cache_creation=0,
                        reasoning=reasoning,
                        total_tokens=inp + out + reasoning,
                        calls=1,
                        estimated=False,
                        session_id=conv_id,
                    )
                )

    return events


def _load_gemini_project_map() -> Dict[str, str]:
    """Map Gemini CLI project short IDs (in ~/.gemini/tmp/<id>) to real paths."""
    id_to_path: Dict[str, str] = {}
    if os.path.isfile(GEMINI_PROJECTS_JSON):
        try:
            with open(GEMINI_PROJECTS_JSON, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            projects = data.get("projects") if isinstance(data, dict) else None
            if isinstance(projects, dict):
                for abs_path, short_id in projects.items():
                    if isinstance(abs_path, str) and isinstance(short_id, str):
                        id_to_path[short_id] = abs_path
        except (OSError, json.JSONDecodeError):
            pass
    return id_to_path


def _parse_gemini_session_file(fpath: str) -> Tuple[str, Optional[datetime.datetime], List[dict]]:
    """Parse both legacy .json and current .jsonl Gemini CLI session files."""
    session_id = os.path.basename(fpath)
    session_ts: Optional[datetime.datetime] = None
    messages: List[dict] = []

    if fpath.endswith(".json"):
        try:
            with open(fpath, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict):
                session_id = str(data.get("sessionId") or session_id)
                session_ts = parse_iso_ts(data.get("lastUpdated") or data.get("startTime"))
                msgs = data.get("messages")
                if isinstance(msgs, list):
                    messages = [m for m in msgs if isinstance(m, dict)]
        except (OSError, json.JSONDecodeError):
            pass
        return session_id, session_ts, messages

    # .jsonl format (replays $rewindTo, $set.messages, and per-id message updates)
    msg_order: List[str] = []
    msg_map: Dict[str, dict] = {}
    try:
        with open(fpath, "r", encoding="utf-8", errors="replace") as fh:
            for idx, line in enumerate(fh):
                line = line.strip()
                if not line or line[0] != "{":
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(rec, dict):
                    continue

                if "$rewindTo" in rec:
                    rewind_id = rec.get("$rewindTo")
                    if rewind_id in msg_map:
                        pos = msg_order.index(rewind_id)
                        for removed in msg_order[pos:]:
                            msg_map.pop(removed, None)
                        msg_order = msg_order[:pos]
                    else:
                        msg_map.clear()
                        msg_order.clear()
                elif "$set" in rec and isinstance(rec["$set"], dict):
                    upd = rec["$set"]
                    if isinstance(upd.get("lastUpdated"), str):
                        session_ts = parse_iso_ts(upd["lastUpdated"]) or session_ts
                    if isinstance(upd.get("messages"), list):
                        msg_map.clear()
                        msg_order.clear()
                        for m in upd["messages"]:
                            if isinstance(m, dict) and "id" in m:
                                mid = str(m["id"])
                                msg_order.append(mid)
                                msg_map[mid] = m
                elif "id" in rec and "type" in rec:
                    mid = str(rec["id"])
                    if mid not in msg_map:
                        msg_order.append(mid)
                    msg_map[mid] = rec
                else:
                    if isinstance(rec.get("sessionId"), str):
                        session_id = rec["sessionId"]
                    ts_cand = parse_iso_ts(rec.get("lastUpdated") or rec.get("startTime"))
                    if ts_cand:
                        session_ts = ts_cand
    except OSError:
        pass

    messages = [msg_map[mid] for mid in msg_order if mid in msg_map]
    return session_id, session_ts, messages


def load_gemini_cli_events() -> List[UsageEvent]:
    """Read exact API token usage from Gemini CLI (~/.gemini/tmp/*/chats/)."""
    events: List[UsageEvent] = []
    if not os.path.isdir(GEMINI_TMP_DIR):
        return events

    id_to_path = _load_gemini_project_map()

    for proj_id in sorted(os.listdir(GEMINI_TMP_DIR)):
        proj_dir = os.path.join(GEMINI_TMP_DIR, proj_id)
        chats_dir = os.path.join(proj_dir, "chats")
        if not os.path.isdir(chats_dir):
            continue

        project = id_to_path.get(proj_id, proj_id)
        root_marker = os.path.join(proj_dir, ".project_root")
        if os.path.isfile(root_marker):
            try:
                txt = open(root_marker, "r", encoding="utf-8").read().strip()
                if txt:
                    project = txt
            except OSError:
                pass

        # Avoid double-counting if both session-X.json and session-X.jsonl exist
        by_stem: Dict[str, str] = {}
        for fname in sorted(os.listdir(chats_dir)):
            if not fname.startswith("session-"):
                continue
            if fname.endswith(".jsonl"):
                stem = fname[:-6]
                by_stem[stem] = os.path.join(chats_dir, fname)
            elif fname.endswith(".json"):
                stem = fname[:-5]
                by_stem.setdefault(stem, os.path.join(chats_dir, fname))

        for fpath in sorted(by_stem.values()):
            session_id, session_ts, messages = _parse_gemini_session_file(fpath)
            if session_ts is None:
                try:
                    session_ts = datetime.datetime.fromtimestamp(
                        os.path.getmtime(fpath), tz=datetime.timezone.utc
                    )
                except OSError:
                    pass

            for msg in messages:
                if msg.get("type") != "gemini":
                    continue
                toks = msg.get("tokens")
                if not isinstance(toks, dict):
                    continue
                inp = int(toks.get("input") or 0)
                out = int(toks.get("output") or 0)
                cached = int(toks.get("cached") or 0)
                reasoning = int(toks.get("thoughts") or 0)
                tot = int(toks.get("total") or (inp + out + reasoning))
                if tot <= 0:
                    continue

                model = msg.get("model") or "gemini-unknown"
                ts = parse_iso_ts(msg.get("timestamp")) or session_ts
                events.append(
                    UsageEvent(
                        source="gemini",
                        project=project,
                        model=model,
                        timestamp=ts,
                        input_tokens=inp,
                        output_tokens=out,
                        cached_read=cached,
                        cache_creation=0,
                        reasoning=reasoning,
                        total_tokens=tot,
                        calls=1,
                        estimated=False,
                        session_id=session_id,
                    )
                )

    return events


def load_all_events() -> List[UsageEvent]:
    return load_antigravity_events() + load_gemini_cli_events()


# ── Aggregation ───────────────────────────────────────────────────────────────

TIME_RANGES = [
    ("today", "Today"),
    ("7d", "7 Days"),
    ("30d", "30 Days"),
    ("all", "All Time"),
]

SOURCE_FILTERS = [
    ("all", "Antigravity + Gemini"),
    ("antigravity", "Antigravity only"),
    ("gemini", "Gemini CLI only"),
]


def filter_events(
    events: List[UsageEvent], time_key: str, source_key: str
) -> List[UsageEvent]:
    now_local = datetime.datetime.now().astimezone()
    cutoff: Optional[datetime.datetime] = None
    if time_key == "today":
        start_today = now_local.replace(hour=0, minute=0, second=0, microsecond=0)
        cutoff = start_today.astimezone(datetime.timezone.utc)
    elif time_key == "7d":
        cutoff = (now_local - datetime.timedelta(days=7)).astimezone(datetime.timezone.utc)
    elif time_key == "30d":
        cutoff = (now_local - datetime.timedelta(days=30)).astimezone(datetime.timezone.utc)

    out: List[UsageEvent] = []
    for ev in events:
        if source_key != "all" and ev.source != source_key:
            continue
        if cutoff is not None:
            if ev.timestamp is None or ev.timestamp < cutoff:
                continue
        out.append(ev)
    return out


def aggregate(events: List[UsageEvent]):
    total = UsageBucket()
    by_model: Dict[str, UsageBucket] = defaultdict(UsageBucket)
    by_project: Dict[str, UsageBucket] = defaultdict(UsageBucket)
    by_project_model: Dict[str, Dict[str, UsageBucket]] = defaultdict(lambda: defaultdict(UsageBucket))

    seen_total_sessions = set()
    seen_model_sessions: Dict[str, set] = defaultdict(set)
    seen_proj_sessions: Dict[str, set] = defaultdict(set)

    for ev in events:
        skey = (ev.source, ev.session_id)
        is_new_total = skey not in seen_total_sessions
        seen_total_sessions.add(skey)

        is_new_model = skey not in seen_model_sessions[ev.model]
        seen_model_sessions[ev.model].add(skey)

        is_new_proj = skey not in seen_proj_sessions[ev.project]
        seen_proj_sessions[ev.project].add(skey)

        kwargs = dict(
            inp=ev.input_tokens,
            out=ev.output_tokens,
            cached=ev.cached_read,
            cache_create=ev.cache_creation,
            reasoning=ev.reasoning,
            total=ev.total_tokens,
            calls=ev.calls,
            estimated=ev.estimated,
            source=ev.source,
        )
        total.add(sessions=1 if is_new_total else 0, **kwargs)
        by_model[ev.model].add(sessions=1 if is_new_model else 0, **kwargs)
        by_project[ev.project].add(sessions=1 if is_new_proj else 0, **kwargs)
        by_project_model[ev.project][ev.model].add(sessions=0, **kwargs)

    return total, by_model, by_project, by_project_model


# ── Rendering ─────────────────────────────────────────────────────────────────


def stacked_bar(
    model_totals: List[Tuple[str, int]],
    colors: Dict[str, str],
    width: int,
    scale_max: Optional[int] = None,
) -> str:
    if width <= 0:
        return ""
    grand = sum(v for _, v in model_totals)
    if grand <= 0:
        return f"{C_SUBTLE}{'░' * width}{RESET}"

    denom = max(scale_max or grand, grand, 1)
    filled_total = max(1, round((grand / denom) * width))
    filled_total = min(width, filled_total)

    # Largest-remainder allocation across models within filled_total cells
    raw = [(m, (v / grand) * filled_total) for m, v in model_totals if v > 0]
    alloc = {m: int(x) for m, x in raw}
    # Ensure every non-zero model gets at least 1 cell when space permits
    for m, _ in raw:
        if alloc[m] == 0 and sum(alloc.values()) < filled_total:
            alloc[m] = 1
    rem = filled_total - sum(alloc.values())
    if rem > 0:
        for m, _ in sorted(raw, key=lambda kv: kv[1] - int(kv[1]), reverse=True)[:rem]:
            alloc[m] += 1
    elif rem < 0:
        for m, _ in sorted(raw, key=lambda kv: alloc[kv[0]], reverse=True):
            if rem == 0:
                break
            if alloc[m] > 1:
                alloc[m] -= 1
                rem += 1

    parts = []
    for m, _ in raw:
        cnt = alloc.get(m, 0)
        if cnt > 0:
            parts.append(f"{fg(colors[m])}{'█' * cnt}{RESET}")
    empty = width - sum(alloc.values())
    if empty > 0:
        parts.append(f"{C_SUBTLE}{'░' * empty}{RESET}")
    return "".join(parts)


def render_lines(
    events: List[UsageEvent],
    time_idx: int,
    source_idx: int,
    expanded: bool,
    cols: int,
) -> List[str]:
    w = max(56, cols)
    inner = w - 4
    time_key, time_label = TIME_RANGES[time_idx]
    source_key, source_label = SOURCE_FILTERS[source_idx]

    filtered = filter_events(events, time_key, source_key)
    total, by_model, by_project, by_project_model = aggregate(filtered)

    all_models = sorted(by_model.keys(), key=lambda m: by_model[m].total_tokens, reverse=True)
    colors = assign_model_colors(list({e.model for e in events}) or all_models)

    lines: List[str] = []

    # ── Top Summary Box ───────────────────────────────────────────────────────
    title_left = " Token Usage "
    title_right = f" {time_label} · {source_label} "
    dash_count = max(2, w - 2 - len(title_left) - len(title_right) - 2)
    lines.append(
        f"{C_BORDER}╭─{BOLD}{C_ACCENT}{title_left}{RESET}"
        f"{C_BORDER}{'─' * dash_count}"
        f"{C_HEADER}{title_right}{C_BORDER}─╮{RESET}"
    )

    def box_line(content: str) -> str:
        pad = max(0, (w - 4) - visible_len(content))
        return f"{C_BORDER}│{RESET} {content}{' ' * pad} {C_BORDER}│{RESET}"

    if total.total_tokens == 0:
        lines.append(box_line(f"{C_MUTED}No token usage recorded for {time_label} ({source_label}).{RESET}"))
    else:
        tot_str = fmt_tokens(total.total_tokens, total.estimated and len(total.sources) == 1)
        stats_bits = [
            f"In {fmt_tokens(total.input_tokens)}",
            f"Out {fmt_tokens(total.output_tokens)}",
        ]
        if total.cached_read > 0:
            cache_pct = (total.cached_read / max(1, total.input_tokens)) * 100
            stats_bits.append(f"Cached {fmt_tokens(total.cached_read)} ({cache_pct:.0f}%)")
        if total.reasoning > 0:
            stats_bits.append(f"Reason {fmt_tokens(total.reasoning)}")
        summary = (
            f"{BOLD}{C_HEADER}Total: {tot_str} tokens{RESET}   "
            f"{C_MUTED}({' · '.join(stats_bits)}){RESET}"
        )
        lines.append(box_line(summary))

        # Stacked total bar
        model_pairs = [(m, by_model[m].total_tokens) for m in all_models]
        bar = stacked_bar(model_pairs, colors, inner)
        lines.append(box_line(bar))

        # Legend (wrap across lines cleanly)
        legend_items = []
        for m in all_models:
            b = by_model[m]
            pct = (b.total_tokens / max(1, total.total_tokens)) * 100
            item = (
                f"{fg(colors[m])}■{RESET} {C_FG}{m}{RESET} "
                f"{C_MUTED}{fmt_tokens(b.total_tokens, b.estimated)} ({pct:.0f}%){RESET}"
            )
            legend_items.append(item)

        cur_line = ""
        for item in legend_items:
            sep = "   " if cur_line else ""
            if cur_line and visible_len(cur_line) + len(sep) + visible_len(item) > inner:
                lines.append(box_line(cur_line))
                cur_line = item
            else:
                cur_line += sep + item
        if cur_line:
            lines.append(box_line(cur_line))

    lines.append(f"{C_BORDER}╰{'─' * (w - 2)}╯{RESET}")
    lines.append("")

    if total.total_tokens == 0:
        return lines

    # ── By Model Table ────────────────────────────────────────────────────────
    lines.append(f" {BOLD}{C_ACCENT}BY MODEL{RESET}")
    m_col = max(18, min(28, w - 58))
    hdr = (
        f"  {C_MUTED}{'Model':<{m_col}}  {'Source':<12}  {'Total':>9}  "
        f"{'Input':>9}  {'Output':>8}  {'Cached':>9}  {'Calls':>6}{RESET}"
    )
    lines.append(hdr)
    lines.append(f"  {C_SUBTLE}{'─' * min(w - 4, m_col + 65)}{RESET}")

    for m in all_models:
        b = by_model[m]
        src_str = "+".join(sorted(b.sources))
        dot = f"{fg(colors[m])}■{RESET}"
        name_txt = truncate_plain(m, m_col - 2)
        cached_txt = fmt_tokens(b.cached_read) if b.cached_read > 0 else "—"
        row = (
            f"  {dot} {C_FG}{name_txt:<{m_col - 2}}{RESET}  "
            f"{C_MUTED}{truncate_plain(src_str, 12):<12}{RESET}  "
            f"{BOLD}{C_HEADER}{fmt_tokens(b.total_tokens, b.estimated):>9}{RESET}  "
            f"{C_FG}{fmt_tokens(b.input_tokens, b.estimated):>9}{RESET}  "
            f"{C_FG}{fmt_tokens(b.output_tokens, b.estimated):>8}{RESET}  "
            f"{C_MUTED}{cached_txt:>9}{RESET}  "
            f"{C_MUTED}{b.calls:>6}{RESET}"
        )
        lines.append(row)

    lines.append("")

    # ── By Project / Folder ───────────────────────────────────────────────────
    mode_hint = "expanded" if expanded else "compact"
    lines.append(f" {BOLD}{C_ACCENT}BY PROJECT / FOLDER{RESET}  {C_MUTED}({mode_hint}){RESET}")

    sorted_projects = sorted(
        by_project.keys(), key=lambda p: by_project[p].total_tokens, reverse=True
    )
    max_proj_tokens = max(by_project[p].total_tokens for p in sorted_projects)

    path_col = max(20, min(34, w // 3))
    tot_col = 10
    bar_w = max(12, w - path_col - tot_col - 8)

    for proj in sorted_projects:
        pb = by_project[proj]
        p_models = sorted(
            by_project_model[proj].keys(),
            key=lambda m: by_project_model[proj][m].total_tokens,
            reverse=True,
        )
        pairs = [(m, by_project_model[proj][m].total_tokens) for m in p_models]
        pbar = stacked_bar(pairs, colors, bar_w, scale_max=max_proj_tokens)
        disp_path = truncate_plain(short_path(proj), path_col)
        proj_est = pb.estimated and len(pb.sources) == 1
        lines.append(
            f"  {BOLD}{C_HEADER}{disp_path:<{path_col}}{RESET}  "
            f"{BOLD}{C_FG}{fmt_tokens(pb.total_tokens, proj_est):>{tot_col}}{RESET}  "
            f"{pbar}"
        )
        if expanded:
            for m in p_models:
                mb = by_project_model[proj][m]
                pct = (mb.total_tokens / max(1, pb.total_tokens)) * 100
                dot = f"{fg(colors[m])}■{RESET}"
                bits = [f"in {fmt_tokens(mb.input_tokens)}", f"out {fmt_tokens(mb.output_tokens)}"]
                if mb.cached_read > 0:
                    cpct = (mb.cached_read / max(1, mb.input_tokens)) * 100
                    bits.append(f"cache {cpct:.0f}%")
                if mb.reasoning > 0:
                    bits.append(f"reason {fmt_tokens(mb.reasoning)}")
                detail = " · ".join(bits)
                mname = truncate_plain(m, path_col - 4)
                lines.append(
                    f"    {dot} {C_FG}{mname:<{path_col - 4}}{RESET}  "
                    f"{C_FG}{fmt_tokens(mb.total_tokens, mb.estimated):>{tot_col}}{RESET}  "
                    f"{C_MUTED}{pct:4.0f}%  ({detail}){RESET}"
                )
            lines.append("")

    return lines


def draw_screen(
    events: List[UsageEvent],
    time_idx: int,
    source_idx: int,
    expanded: bool,
    scroll: int,
) -> int:
    tsize = shutil.get_terminal_size((100, 32))
    cols, rows = tsize.columns, tsize.lines

    body = render_lines(events, time_idx, source_idx, expanded, cols)

    footer_rows = 2
    viewport_h = max(4, rows - footer_rows)
    max_scroll = max(0, len(body) - viewport_h)
    scroll = max(0, min(scroll, max_scroll))

    visible = body[scroll : scroll + viewport_h]

    out = ["\x1b[?25l\x1b[H\x1b[2J"]
    for line in visible:
        out.append(line + "\x1b[K\r\n")
    for _ in range(viewport_h - len(visible)):
        out.append("\x1b[K\r\n")

    # Footer separator + controls
    scroll_hint = f"  [{scroll + 1}-{min(len(body), scroll + viewport_h)}/{len(body)}]" if max_scroll > 0 else ""
    out.append(f"{C_BORDER}{'─' * cols}{RESET}\r\n")
    controls = (
        f" {C_ACCENT}[1]{RESET}{C_MUTED}Today "
        f"{C_ACCENT}[2]{RESET}{C_MUTED}7d "
        f"{C_ACCENT}[3]{RESET}{C_MUTED}30d "
        f"{C_ACCENT}[4]{RESET}{C_MUTED}All   "
        f"{C_ACCENT}[s]{RESET}{C_MUTED}Source   "
        f"{C_ACCENT}[e]{RESET}{C_MUTED}Expand   "
        f"{C_ACCENT}[j/k]{RESET}{C_MUTED}Scroll   "
        f"{C_ACCENT}[r]{RESET}{C_MUTED}Refresh   "
        f"{C_ACCENT}[q/Esc]{RESET}{C_MUTED}Close{scroll_hint}{RESET}"
    )
    out.append(controls + "\x1b[K")

    sys.stdout.write("".join(out))
    sys.stdout.flush()
    return scroll


def read_key(fd: int) -> str:
    b = os.read(fd, 1)
    if not b:
        return "q"
    if b == b"\x1b":
        # Distinguish bare Esc from arrow-key escape sequences
        r, _, _ = select.select([fd], [], [], 0.03)
        if not r:
            return "esc"
        seq = os.read(fd, 2)
        if seq == b"[A":
            return "up"
        if seq == b"[B":
            return "down"
        return "esc"
    if b == b"\x03":  # Ctrl-C
        return "q"
    return b.decode("utf-8", "ignore")


def run_interactive(initial_time: int = 3) -> None:
    events = load_all_events()
    time_idx = initial_time
    source_idx = 0
    expanded = True
    scroll = 0
    needs_redraw = True

    def on_resize(_signum, _frame):
        nonlocal needs_redraw
        needs_redraw = True

    signal.signal(signal.SIGWINCH, on_resize)

    fd = sys.stdin.fileno()
    old_settings = termios.tcgetattr(fd)
    try:
        tty.setraw(fd)
        sys.stdout.write("\x1b[?1049h\x1b[?25l")
        sys.stdout.flush()

        while True:
            if needs_redraw:
                scroll = draw_screen(events, time_idx, source_idx, expanded, scroll)
                needs_redraw = False

            r, _, _ = select.select([fd], [], [], 0.25)
            if not r:
                continue

            key = read_key(fd)
            if key in ("q", "Q", "esc"):
                break
            elif key == "1":
                time_idx, scroll, needs_redraw = 0, 0, True
            elif key == "2":
                time_idx, scroll, needs_redraw = 1, 0, True
            elif key == "3":
                time_idx, scroll, needs_redraw = 2, 0, True
            elif key == "4":
                time_idx, scroll, needs_redraw = 3, 0, True
            elif key in ("t", "T"):
                time_idx = (time_idx + 1) % len(TIME_RANGES)
                scroll, needs_redraw = 0, True
            elif key in ("s", "S"):
                source_idx = (source_idx + 1) % len(SOURCE_FILTERS)
                scroll, needs_redraw = 0, True
            elif key in ("e", "E", "\r", "\n"):
                expanded = not expanded
                scroll, needs_redraw = 0, True
            elif key in ("r", "R"):
                events = load_all_events()
                needs_redraw = True
            elif key in ("j", "down"):
                scroll += 1
                needs_redraw = True
            elif key in ("k", "up"):
                scroll = max(0, scroll - 1)
                needs_redraw = True
            elif key == "d":
                scroll += 10
                needs_redraw = True
            elif key == "u":
                scroll = max(0, scroll - 10)
                needs_redraw = True
            elif key == "g":
                scroll = 0
                needs_redraw = True
            elif key == "G":
                scroll = 999999
                needs_redraw = True
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old_settings)
        sys.stdout.write("\x1b[?25h\x1b[?1049l")
        sys.stdout.flush()


def main() -> None:
    parser = argparse.ArgumentParser(description="Herdr Token Usage Tracker")
    parser.add_argument(
        "--once",
        action="store_true",
        help="Print the dashboard once and exit (non-interactive)",
    )
    parser.add_argument(
        "--range",
        choices=["today", "7d", "30d", "all"],
        default="all",
        help="Initial time range (default: all)",
    )
    args = parser.parse_args()
    range_map = {"today": 0, "7d": 1, "30d": 2, "all": 3}
    t_idx = range_map[args.range]

    if args.once or not sys.stdin.isatty():
        events = load_all_events()
        cols = shutil.get_terminal_size((100, 32)).columns
        for line in render_lines(events, t_idx, 0, True, cols):
            print(line)
        return

    run_interactive(initial_time=t_idx)


if __name__ == "__main__":
    main()
