"""
Mac control for Nexus — "open YouTube", "play lo-fi on YouTube", "open my BRSR PDF",
"volume 30", "remind me to call Ravi at 5", "dark mode on", …

Two layers, fastest first:
  1. route()          — instant pattern matching for common commands (no AI, ~1 ms)
  2. plan_with_llm()  — the quick local model picks a tool when phrasing is unusual

Safety tiers
  • safe     — opens, searches, media, volume, notes/tasks/reminders: run immediately
  • confirm  — quit apps, lock or sleep the Mac: shown to you first, run only after you confirm
  • never    — deleting/moving files, typing into other apps, running arbitrary commands:
               no tool exists for these, so the AI cannot do them
"""

from __future__ import annotations

import asyncio
import difflib
import json
import platform
import re
import subprocess
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import quote_plus

import httpx

from . import files_access, system_info
from .core import get_setting, logger

IS_MAC = platform.system() == "Darwin"

# ------------------------------------------------------------------
# Low-level helpers
# ------------------------------------------------------------------


def _run(args: list[str], timeout: float = 8) -> tuple[bool, str]:
    if not IS_MAC:
        return False, "Mac controls only work on macOS."
    try:
        done = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        return done.returncode == 0, (done.stderr or done.stdout).strip()
    except (OSError, subprocess.SubprocessError) as error:
        return False, str(error)


def _osascript(script: str) -> tuple[bool, str]:
    return _run(["osascript", "-e", script])


def _as_string(text: str) -> str:
    """Quote text for AppleScript."""
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


# ------------------------------------------------------------------
# Knowledge: apps and websites
# ------------------------------------------------------------------

APP_ALIASES = {
    "chrome": "Google Chrome", "google chrome": "Google Chrome", "vscode": "Visual Studio Code",
    "vs code": "Visual Studio Code", "code": "Visual Studio Code", "word": "Microsoft Word",
    "excel": "Microsoft Excel", "powerpoint": "Microsoft PowerPoint", "ppt": "Microsoft PowerPoint",
    "outlook": "Microsoft Outlook", "teams": "Microsoft Teams", "settings": "System Settings",
    "system preferences": "System Settings", "preferences": "System Settings", "app store": "App Store",
    "whatsapp": "WhatsApp", "facetime": "FaceTime", "calculator": "Calculator", "terminal": "Terminal",
    "finder": "Finder", "notes": "Notes", "apple notes": "Notes", "reminders": "Reminders",
    "calendar": "Calendar", "mail": "Mail", "messages": "Messages", "music": "Music", "photos": "Photos",
    "safari": "Safari", "spotify": "Spotify", "zoom": "zoom.us", "notion": "Notion", "slack": "Slack",
    "discord": "Discord", "activity monitor": "Activity Monitor", "preview": "Preview", "pages": "Pages",
    "numbers": "Numbers", "keynote": "Keynote", "xcode": "Xcode", "ollama": "Ollama", "maps": "Maps",
    "weather": "Weather", "clock": "Clock", "telegram": "Telegram", "brave": "Brave Browser",
    "firefox": "Firefox", "arc": "Arc", "obsidian": "Obsidian",
}

SITES = {
    "youtube": "https://www.youtube.com", "yt": "https://www.youtube.com", "gmail": "https://mail.google.com",
    "google": "https://www.google.com", "google drive": "https://drive.google.com", "drive": "https://drive.google.com",
    "google docs": "https://docs.google.com", "docs": "https://docs.google.com", "sheets": "https://sheets.google.com",
    "google calendar": "https://calendar.google.com", "google maps": "https://maps.google.com", "linkedin": "https://www.linkedin.com",
    "github": "https://github.com", "instagram": "https://www.instagram.com", "facebook": "https://www.facebook.com",
    "twitter": "https://x.com", "x": "https://x.com", "reddit": "https://www.reddit.com", "netflix": "https://www.netflix.com",
    "amazon": "https://www.amazon.in", "flipkart": "https://www.flipkart.com", "chatgpt": "https://chatgpt.com",
    "claude": "https://claude.ai", "wikipedia": "https://www.wikipedia.org", "whatsapp web": "https://web.whatsapp.com",
    "hotstar": "https://www.hotstar.com", "prime video": "https://www.primevideo.com", "canva": "https://www.canva.com",
    "coursera": "https://www.coursera.org", "naukri": "https://www.naukri.com", "unstop": "https://unstop.com",
    "moneycontrol": "https://www.moneycontrol.com", "zerodha": "https://kite.zerodha.com", "groww": "https://groww.in",
}

_app_cache: tuple[float, list[str]] = (0.0, [])


def installed_apps() -> list[str]:
    global _app_cache
    if time.time() - _app_cache[0] < 120:
        return _app_cache[1]
    names = set()
    for folder in ("/Applications", "/Applications/Utilities", "/System/Applications",
                   "/System/Applications/Utilities", str(Path.home() / "Applications")):
        try:
            for entry in Path(folder).iterdir():
                if entry.suffix == ".app":
                    names.add(entry.stem)
        except OSError:
            continue
    names.add("Finder")
    _app_cache = (time.time(), sorted(names))
    return _app_cache[1]


def resolve_app(name: str) -> str | None:
    key = name.lower().strip().removesuffix(" app").strip()
    apps = installed_apps()
    lower = {a.lower(): a for a in apps}
    if key in APP_ALIASES and (APP_ALIASES[key].lower() in lower or not apps):
        return APP_ALIASES[key]
    if key in lower:
        return lower[key]
    if len(key) < 3:
        return None
    starts = [a for a in apps if a.lower().startswith(key)]
    if starts:
        return min(starts, key=len)
    contains = [a for a in apps if key in a.lower()]
    if contains:
        return min(contains, key=len)
    close = difflib.get_close_matches(key, list(lower), n=1, cutoff=0.8)
    return lower[close[0]] if close else None


def resolve_site(name: str) -> str | None:
    key = name.lower().strip().removesuffix(".com").strip()
    if key in SITES:
        return SITES[key]
    if re.fullmatch(r"[\w-]+(\.[\w-]+)+(/\S*)?", name.strip()):
        return name if name.startswith("http") else f"https://{name.strip()}"
    return None


# ------------------------------------------------------------------
# Tools
# ------------------------------------------------------------------

TOOLS: dict[str, dict] = {}


def tool(name: str, description: str, parameters: dict, tier: str = "safe"):
    def register(fn):
        TOOLS[name] = {"fn": fn, "description": description, "parameters": parameters, "tier": tier}
        return fn
    return register


def _p(**props) -> dict:
    required = [k for k, v in props.items() if not v.pop("optional", False)]
    return {"type": "object", "properties": props, "required": required}


@tool("open_app", "Open an application on this Mac by name.", _p(name={"type": "string", "description": "App name, e.g. Safari, Spotify, WhatsApp"}))
async def open_app(name: str) -> dict:
    app = resolve_app(name)
    if not app:
        site = resolve_site(name)
        if site:
            return await open_website(name)
        return {"ok": False, "say": f"I couldn't find an app called {name} on this Mac."}
    ok, err = await asyncio.to_thread(_run, ["open", "-a", app])
    return {"ok": ok, "say": f"Opening {app}." if ok else f"I couldn't open {app}: {err}"}


@tool("open_website", "Open a website in the default browser (needs internet).", _p(site={"type": "string", "description": "Site name like YouTube or Gmail, or a web address"}))
async def open_website(site: str) -> dict:
    url = resolve_site(site) or f"https://www.google.com/search?q={quote_plus(site)}"
    ok, err = await asyncio.to_thread(_run, ["open", url])
    pretty = site.strip().removesuffix(".com").title() if resolve_site(site) else site
    return {"ok": ok, "say": f"Opening {pretty}." if ok else f"Couldn't open it: {err}", "url": url}


async def _first_youtube_video(query: str) -> str | None:
    """Find the top result so 'play …' starts the video. Falls back to search results."""
    try:
        async with httpx.AsyncClient(timeout=3.5, headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "en"}) as client:
            page = await client.get("https://www.youtube.com/results", params={"search_query": query})
        match = re.search(r'"videoId":"([\w-]{11})"', page.text)
        return f"https://www.youtube.com/watch?v={match.group(1)}" if match else None
    except httpx.HTTPError:
        return None


@tool("youtube", "Search YouTube, or play the top video for a query (needs internet).",
      _p(query={"type": "string"}, play={"type": "boolean", "description": "true to start the top video", "optional": True}))
async def youtube(query: str, play: bool = True) -> dict:
    url = await _first_youtube_video(query) if play else None
    target = url or f"https://www.youtube.com/results?search_query={quote_plus(query)}"
    ok, err = await asyncio.to_thread(_run, ["open", target])
    if not ok:
        return {"ok": False, "say": f"Couldn't open YouTube: {err}"}
    return {"ok": True, "say": f"Playing {query} on YouTube." if url else f"Here are YouTube results for {query}.", "url": target}


@tool("web_search", "Search the web in the default browser (needs internet).", _p(query={"type": "string"}))
async def web_search(query: str) -> dict:
    url = f"https://www.google.com/search?q={quote_plus(query)}"
    ok, err = await asyncio.to_thread(_run, ["open", url])
    return {"ok": ok, "say": f"Searching the web for {query}." if ok else err, "url": url}


@tool("open_file", "Find and open a file from the folders the user granted Nexus access to.",
      _p(query={"type": "string", "description": "Words from the file name"},
         kind={"type": "string", "description": "pdf, docx, xlsx, pptx, md, txt…", "optional": True},
         latest={"type": "boolean", "description": "true for the most recent match", "optional": True}))
async def open_file(query: str = "", kind: str = "", latest: bool = False) -> dict:
    folders = get_setting("allowed_folders", [])
    if not folders:
        return {"ok": False, "say": "I can't search your files yet. Add folders in Settings → Data access."}
    hits = await asyncio.to_thread(files_access.search, folders, query, [kind] if kind else None,
                                   "recent" if latest or not query else "relevance", 5)
    if not hits:
        return {"ok": False, "say": f"I couldn't find a {kind + ' ' if kind else ''}file matching “{query}” in your granted folders."}
    best = hits[0]
    ok, err = await asyncio.to_thread(_run, ["open", best["path"]])
    return {"ok": ok, "say": f"Opening {best['name']}." if ok else err, "file": best["path"],
            "alternatives": [h["name"] for h in hits[1:4]]}


@tool("media", "Control music playback in Spotify (or Apple Music).",
      _p(action={"type": "string", "enum": ["play", "pause", "next", "previous"]},
         query={"type": "string", "description": "Optional song/artist to search in Spotify", "optional": True}))
async def media(action: str, query: str = "") -> dict:
    if query:
        ok, err = await asyncio.to_thread(_run, ["open", f"spotify:search:{quote_plus(query)}"])
        return {"ok": ok, "say": f"Searching Spotify for {query}." if ok else err}
    command = {"play": "play", "pause": "pause", "next": "next track", "previous": "previous track"}[action]
    ok, err = await asyncio.to_thread(_osascript, f'tell application "Spotify" to {command}')
    if not ok:
        ok, err = await asyncio.to_thread(_osascript, f'tell application "Music" to {command}')
    words = {"play": "Playing.", "pause": "Paused.", "next": "Next track.", "previous": "Previous track."}
    return {"ok": ok, "say": words[action] if ok else "Open Spotify or Music first."}


@tool("set_volume", "Set the Mac's output volume (0–100), or mute/unmute.",
      _p(level={"type": "integer", "description": "0–100", "optional": True},
         change={"type": "string", "enum": ["up", "down", "mute", "unmute"], "optional": True}))
async def set_volume(level: int | None = None, change: str | None = None) -> dict:
    if change == "mute":
        ok, _ = await asyncio.to_thread(_osascript, "set volume output muted true")
        return {"ok": ok, "say": "Muted."}
    if change == "unmute":
        ok, _ = await asyncio.to_thread(_osascript, "set volume output muted false")
        return {"ok": ok, "say": "Sound is back on."}
    if change in ("up", "down"):
        ok, current = await asyncio.to_thread(_osascript, "output volume of (get volume settings)")
        base = int(current) if ok and current.isdigit() else 50
        level = base + (15 if change == "up" else -15)
    level = max(0, min(100, int(level if level is not None else 50)))
    ok, err = await asyncio.to_thread(_osascript, f"set volume output volume {level}")
    return {"ok": ok, "say": f"Volume {level}." if ok else err}


@tool("appearance", "Switch macOS between dark and light mode.", _p(mode={"type": "string", "enum": ["dark", "light", "toggle"]}))
async def appearance(mode: str) -> dict:
    value = {"dark": "true", "light": "false", "toggle": "not dark mode"}[mode]
    ok, err = await asyncio.to_thread(
        _osascript, f'tell application "System Events" to tell appearance preferences to set dark mode to {value}')
    return {"ok": ok, "say": (f"{mode.title()} mode on." if mode != "toggle" else "Switched appearance.") if ok
            else "macOS needs permission: allow Nexus Engine to control System Events when asked."}


def parse_when(text: str, now: datetime | None = None) -> datetime | None:
    """'in 10 minutes', 'at 5', 'at 5:30 pm', 'tomorrow at 9', 'tonight'."""
    now = now or datetime.now()
    t = text.lower()
    m = re.search(r"in (\d+|an?|one) (minute|min|hour|hr)s?", t)
    if m:
        n = 1 if m.group(1) in ("a", "an", "one") else int(m.group(1))
        return now + (timedelta(hours=n) if m.group(2) in ("hour", "hr") else timedelta(minutes=n))
    day = now.date() + timedelta(days=1) if "tomorrow" in t else now.date()
    m = re.search(r"at (\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)?", t)
    if m:
        hour, minute, meridiem = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or "").replace(".", "")
        if meridiem == "pm" and hour < 12:
            hour += 12
        elif meridiem == "am" and hour == 12:
            hour = 0
        elif not meridiem and hour < 8:
            hour += 12  # "at 5" usually means 5 pm
        when = datetime.combine(day, datetime.min.time()).replace(hour=hour % 24, minute=minute)
        if when <= now and "tomorrow" not in t:
            when += timedelta(days=1)
        return when
    if "tonight" in t:
        return datetime.combine(now.date(), datetime.min.time()).replace(hour=20)
    if "tomorrow" in t:
        return datetime.combine(day, datetime.min.time()).replace(hour=9)
    return None


@tool("reminder", "Create a reminder in Apple Reminders, optionally at a time.",
      _p(text={"type": "string"}, when={"type": "string", "description": "e.g. 'at 5 pm', 'in 20 minutes', 'tomorrow at 9'", "optional": True}))
async def reminder(text: str, when: str = "") -> dict:
    due = parse_when(when) if when else None
    props = f"name:{_as_string(text)}"
    script = ""
    if due:
        script = (f"set d to current date\nset day of d to 1\nset year of d to {due.year}\nset month of d to {due.month}\n"
                  f"set day of d to {due.day}\nset hours of d to {due.hour}\nset minutes of d to {due.minute}\nset seconds of d to 0\n")
        props += ", remind me date:d"
    script += f'tell application "Reminders" to make new reminder with properties {{{props}}}'
    ok, err = await asyncio.to_thread(_run, ["osascript", "-e", script])
    if not ok:
        return {"ok": False, "say": "I couldn't reach Reminders. Allow Nexus Engine to control Reminders when macOS asks."}
    at = f" for {due.strftime('%-I:%M %p').lower()}{' tomorrow' if due.date() > datetime.now().date() else ''}" if due else ""
    return {"ok": True, "say": f"Reminder set{at}: {text}."}


_timers: set[asyncio.Task] = set()


@tool("timer", "Start a countdown timer that notifies when done.", _p(minutes={"type": "number"}, label={"type": "string", "optional": True}))
async def timer(minutes: float, label: str = "") -> dict:
    seconds = max(1, int(float(minutes) * 60))

    async def ring():
        await asyncio.sleep(seconds)
        title = label or "Timer"
        await asyncio.to_thread(_osascript, f'display notification {_as_string(title + " is done")} with title "Nexus" sound name "Glass"')

    task = asyncio.create_task(ring())
    _timers.add(task)
    task.add_done_callback(_timers.discard)
    span = f"{int(minutes)} minute{'s' if int(minutes) != 1 else ''}" if minutes >= 1 else f"{seconds} seconds"
    return {"ok": True, "say": f"Timer set for {span}."}


@tool("add_task", "Add a task to the user's Nexus task list.",
      _p(title={"type": "string"}, due={"type": "string", "description": "today, tomorrow or YYYY-MM-DD", "optional": True},
         priority={"type": "string", "enum": ["low", "medium", "high", "urgent"], "optional": True}))
async def add_task(title: str, due: str = "", priority: str = "medium") -> dict:
    from .main import TaskCreate, create_task

    today = datetime.now().date()
    due_date = {"today": today, "tomorrow": today + timedelta(days=1)}.get(due.lower().strip()) if due else None
    if due and not due_date and re.fullmatch(r"\d{4}-\d{2}-\d{2}", due.strip()):
        due_date = datetime.strptime(due.strip(), "%Y-%m-%d").date()
    await create_task(TaskCreate(title=title[:200], priority=priority if priority in ("low", "medium", "high", "urgent") else "medium",
                                 due_date=due_date.isoformat() if due_date else None))
    return {"ok": True, "say": f"Added “{title}” to your tasks{' for ' + due if due_date else ''}."}


@tool("add_note", "Save a note in Nexus.", _p(text={"type": "string"}, title={"type": "string", "optional": True}))
async def add_note(text: str, title: str = "") -> dict:
    from .main import NoteCreate, create_note

    await create_note(NoteCreate(title=title, content=text, workspace="personal"))
    return {"ok": True, "say": "Saved to your notes."}


@tool("mac_status", "Report battery, memory and disk space of this Mac.", _p())
async def mac_status() -> dict:
    info = await asyncio.to_thread(system_info.snapshot)
    parts = []
    b, d, m = info["battery"], info["disk"], info["memory"]
    if b.get("present"):
        parts.append(f"battery {b['percent']} percent, {b['state']}")
    if d.get("free") is not None:
        parts.append(f"{round(d['free'] / 1024**3)} gigabytes free")
    if m.get("percent_used") is not None:
        parts.append(f"memory {round(m['percent_used'])} percent used")
    return {"ok": True, "say": ("Your Mac: " + ", ".join(parts) + ".") if parts else "I couldn't read the Mac's status."}


@tool("lock_screen", "Lock the Mac's screen.", _p(), tier="confirm")
async def lock_screen() -> dict:
    ok, err = await asyncio.to_thread(_run, ["pmset", "displaysleepnow"])
    return {"ok": ok, "say": "Locking your Mac." if ok else err}


@tool("sleep_mac", "Put the Mac to sleep.", _p(), tier="confirm")
async def sleep_mac() -> dict:
    ok, err = await asyncio.to_thread(_run, ["pmset", "sleepnow"])
    return {"ok": ok, "say": "Going to sleep." if ok else err}


@tool("quit_app", "Quit an application (unsaved work may prompt).", _p(name={"type": "string"}), tier="confirm")
async def quit_app(name: str) -> dict:
    app = resolve_app(name) or name
    if app.lower() in ("nexus", "nexus engine", "ollama"):
        return {"ok": False, "say": "I won't quit myself or the AI engine."}
    ok, err = await asyncio.to_thread(_osascript, f"tell application {_as_string(app)} to quit")
    return {"ok": ok, "say": f"Quit {app}." if ok else f"Couldn't quit {app}: {err}"}


# ------------------------------------------------------------------
# Layer 1 — instant router
# ------------------------------------------------------------------

FILE_WORDS = r"(pdf|pdfs|file|files|document|doc|docx|presentation|ppt|pptx|deck|spreadsheet|excel|xlsx|sheet|csv|notes? file)"
KIND_MAP = {"pdf": "pdf", "pdfs": "pdf", "doc": "docx", "docx": "docx", "document": "", "presentation": "pptx", "ppt": "pptx",
            "pptx": "pptx", "deck": "pptx", "spreadsheet": "xlsx", "excel": "xlsx", "xlsx": "xlsx", "sheet": "xlsx", "csv": "csv"}


def _clean(text: str) -> str:
    t = text.strip().rstrip(".!?").strip()
    t = re.sub(r"^(hey |ok |okay )?(nexus|jarvis)[,!]?\s+", "", t, flags=re.I)
    t = re.sub(r"^(please |can you |could you |would you |will you |kindly )+", "", t, flags=re.I)
    t = re.sub(r"\s+(for me|please|now|right now)$", "", t, flags=re.I)
    return t.strip()


def route(message: str) -> list[dict] | None:
    """Recognise common commands instantly. Returns a list of {tool, args} or None."""
    t = _clean(message)
    low = t.lower()
    if len(low) > 160 or "\n" in t:
        return None

    def one(tool_name, /, **args):
        return [{"tool": tool_name, "args": args}]

    # Time & date — answered directly
    if re.fullmatch(r"(what('s| is) the )?(time|date|day)( is it| today)?( now)?", low) or low in ("what time is it", "what day is it", "what's today's date"):
        return one("clock")

    # YouTube
    m = re.fullmatch(r"(play|put on|watch)\s+(.+?)\s+on\s+(youtube|yt)", low) or re.fullmatch(r"(youtube|yt)\s+(play\s+)?(.+)", low)
    if m:
        query = m.group(2) if m.group(1) in ("play", "put on", "watch") else m.group(3)
        return one("youtube", query=query, play=True)
    m = re.fullmatch(r"(search|look up|find)\s+(.+?)\s+on\s+(youtube|yt)", low) or re.fullmatch(r"search (youtube|yt) for (.+)", low)
    if m:
        return one("youtube", query=m.group(2), play=False)

    # Music
    m = re.fullmatch(r"play\s+(.+?)\s+on\s+spotify", low)
    if m:
        return one("media", action="play", query=m.group(1))
    if re.fullmatch(r"(pause|stop)( the)?( music| song| spotify| playback)?", low):
        return one("media", action="pause")
    if re.fullmatch(r"(resume|play|continue)( the)?( music| song| spotify| playback)", low) or low == "resume":
        return one("media", action="play")
    if re.fullmatch(r"(next|skip)( the)?( song| track)?", low) or low in ("skip this song", "play the next song"):
        return one("media", action="next")
    if re.fullmatch(r"(previous|last|go back)( the)?( song| track)", low):
        return one("media", action="previous")

    # Volume
    m = re.fullmatch(r"(set |change )?(the )?volume (to |at )?(\d{1,3})( ?%| percent)?", low)
    if m:
        return one("set_volume", level=int(m.group(4)))
    if re.fullmatch(r"(turn |increase |raise )(the )?volume up|volume up|louder|increase (the )?volume", low):
        return one("set_volume", change="up")
    if re.fullmatch(r"(turn |decrease |lower )(the )?volume down|volume down|quieter|decrease (the )?volume|lower (the )?volume", low):
        return one("set_volume", change="down")
    if re.fullmatch(r"(mute|unmute)( the)?( sound| volume| mac| audio)?", low):
        return one("set_volume", change=low.split()[0])

    # Appearance
    m = re.fullmatch(r"(turn on|enable|switch to|use|go)\s+(dark|light) mode|(dark|light) mode( on)?", low)
    if m:
        return one("appearance", mode=(m.group(2) or m.group(3)))
    if re.fullmatch(r"(turn off|disable) dark mode", low):
        return one("appearance", mode="light")

    # Reminders & timers
    m = re.fullmatch(r"remind me (?:to |about )?(.+?)((?:\s+(?:in (?:\d+|an?|one) |at \d|tomorrow|tonight)\b.*)?)", t, flags=re.I)
    if m:
        return one("reminder", text=m.group(1).strip(), when=m.group(2).strip())
    m = re.fullmatch(r"(set |start )?(a )?timer (for )?(\d+(?:\.\d+)?) ?(minutes?|mins?|seconds?|secs?|hours?|hrs?)", low) \
        or re.fullmatch(r"(\d+(?:\.\d+)?) ?(minute|min|second|sec|hour) timer", low)
    if m:
        groups = [g for g in m.groups() if g]
        number = float(next(g for g in groups if re.fullmatch(r"\d+(?:\.\d+)?", g)))
        unit = next(g for g in groups if re.match(r"(min|sec|hour|hr)", g))
        minutes = number / 60 if unit.startswith("sec") else number * 60 if unit.startswith(("hour", "hr")) else number
        return one("timer", minutes=minutes)

    # Tasks & notes
    m = re.fullmatch(r"(add (a )?task|add to my (tasks|to-?do list)|new task|todo|to do)[:\s]+(.+)", t, flags=re.I)
    if m:
        title, due = m.group(4), ""
        for word in ("tomorrow", "today"):
            if title.lower().endswith(" " + word):
                title, due = title[: -len(word) - 1], word
        return one("add_task", title=title.strip(), due=due)
    m = re.fullmatch(r"(take a note|make a note|note down|note that|save a note|new note)[:\s]+(.+)", t, flags=re.I)
    if m:
        return one("add_note", text=m.group(2).strip())

    # Mac status & system actions
    if re.fullmatch(r"(how much )?battery( left| level| status)?|how('s| is) (my |the )?(mac|battery)( doing)?|mac status|system status", low):
        return one("mac_status")
    # Questions like "what's my battery level?" or "how much disk space do I have left?"
    if len(low) < 80 and re.search(r"\b(battery|charge left|disk space|storage (left|space)|free space|ram usage|memory usage)\b", low) \
            and re.search(r"\b(my|mac|laptop|how much|what'?s|what is|level|left|status|check|percent(age)?)\b", low):
        return one("mac_status")
    if re.fullmatch(r"lock( my| the)? (screen|mac|computer)", low):
        return one("lock_screen")
    if re.fullmatch(r"(put|send) (my |the )?(mac|computer) to sleep|sleep( my| the)? (mac|computer)|go to sleep", low):
        return one("sleep_mac")
    m = re.fullmatch(r"(quit|close)\s+(.+)", low)
    if m and resolve_app(m.group(2)):
        return one("quit_app", name=m.group(2))

    # Web search
    m = re.fullmatch(r"(google|search (the web|google|online) for|search for|look up)\s+(.+)", low)
    if m and not re.search(r"\b(my|notes?|documents?|files?)\b", m.group(3)):
        return one("web_search", query=m.group(3))

    # Files: "open my latest BRSR pdf", "find the marketing deck"
    m = re.fullmatch(rf"(open|find|show|pull up)\s+(me\s+)?(my\s+|the\s+)?(latest\s+|recent\s+|last\s+|newest\s+)?(.*?)\s*{FILE_WORDS}(\s+(on|about|for)\s+(.+))?", low)
    if m and (m.group(3) or m.group(4) or m.group(5) or m.group(9)):
        query = " ".join(x for x in (m.group(5), m.group(9)) if x).strip()
        query = re.sub(r"\b(the|a|an|my)\b", "", query).strip()
        return one("open_file", query=query, kind=KIND_MAP.get(m.group(6), ""), latest=bool(m.group(4)))

    # Open app / website: exact site names first, then installed apps, then web addresses
    m = re.fullmatch(r"(open|launch|start|run|go to|take me to)\s+(the\s+)?(.+?)(\s+app)?", low)
    if m:
        target = m.group(3).strip()
        if target.removesuffix(".com") in SITES:
            return one("open_website", site=target)
        if resolve_app(target):
            return one("open_app", name=target)
        if resolve_site(target):
            return one("open_website", site=target)
    return None


COMMAND_START = re.compile(
    r"^(hey |ok )?(nexus|jarvis)?[, ]*(please |can you |could you )?(open|launch|start|play|pause|resume|skip|search|google|look up|find|show|"
    r"set|turn|switch|mute|unmute|increase|decrease|lower|raise|remind|add|create|make|note|put|lock|quit|close|go to|take me|"
    r"get|bring|pull|fire|load|launch|stop|shut|i want to (watch|listen|open|see)|let'?s (watch|listen|open))\b",
    re.I,
)


def looks_like_command(message: str) -> bool:
    return bool(COMMAND_START.match(message.strip())) and len(message) < 200


# ------------------------------------------------------------------
# Layer 2 — the AI picks a tool (for phrasing the router doesn't know)
# ------------------------------------------------------------------


def tool_schemas() -> list[dict]:
    return [{"type": "function", "function": {"name": name, "description": spec["description"], "parameters": spec["parameters"]}}
            for name, spec in TOOLS.items()]


async def plan_with_llm(message: str, model: str) -> list[dict] | None:
    from . import llm

    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": "You control the user's Mac through the provided tools. If the request is an action "
                                          "a tool can do, call it. If it's a question or conversation, reply with text and no tool."},
            {"role": "user", "content": message},
        ],
        "tools": tool_schemas(),
        "stream": False,
        "think": False,
        "keep_alive": get_setting("keep_alive", "30m"),
        "options": {"temperature": 0, "num_ctx": llm.context_for(model), "num_predict": 200},
    }
    try:
        response = await llm.client().post("/api/chat", json=payload, timeout=httpx.Timeout(30.0))
        if response.status_code >= 400 and "think" in response.text.lower():
            payload.pop("think")
            response = await llm.client().post("/api/chat", json=payload, timeout=httpx.Timeout(30.0))
        response.raise_for_status()
    except httpx.HTTPError as error:
        logger.info("tool planning unavailable: %s", error.__class__.__name__)
        return None
    calls = (response.json().get("message") or {}).get("tool_calls") or []
    plan = []
    for call in calls[:3]:
        fn = call.get("function") or {}
        name, args = fn.get("name"), fn.get("arguments") or {}
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except json.JSONDecodeError:
                args = {}
        if name in TOOLS:
            plan.append({"tool": name, "args": args})
    return plan or None


# ------------------------------------------------------------------
# Execution with confirmation for sensitive tools
# ------------------------------------------------------------------

_pending: dict[str, dict] = {}


async def execute(plan: list[dict]) -> list[dict]:
    results = []
    for step in plan:
        name, args = step["tool"], step.get("args") or {}
        if name == "clock":
            now = datetime.now()
            results.append({"tool": name, "ok": True, "say": now.strftime("It's %-I:%M %p, %A %-d %B.")})
            continue
        spec = TOOLS.get(name)
        if not spec:
            continue
        if spec["tier"] == "confirm":
            action_id = uuid.uuid4().hex[:12]
            _pending[action_id] = {"tool": name, "args": args, "created": time.time()}
            label = {"lock_screen": "Lock your Mac", "sleep_mac": "Put your Mac to sleep",
                     "quit_app": f"Quit {resolve_app(args.get('name', '')) or args.get('name', 'the app')}"}.get(name, name)
            results.append({"tool": name, "ok": True, "needs_confirmation": True, "id": action_id, "label": label,
                            "say": f"{label}? Confirm and I'll do it."})
            continue
        try:
            outcome = await spec["fn"](**args)
        except TypeError as error:
            outcome = {"ok": False, "say": f"I couldn't do that ({error})."}
        except Exception as error:
            logger.warning("action %s failed: %s", name, error.__class__.__name__)
            outcome = {"ok": False, "say": "Something went wrong doing that."}
        results.append({"tool": name, **outcome})
        logger.info("action %s ok=%s", name, outcome.get("ok"))
    return results


async def confirm(action_id: str) -> dict:
    pending = _pending.pop(action_id, None)
    if not pending or time.time() - pending["created"] > 300:
        return {"ok": False, "say": "That request expired. Ask again."}
    outcome = await TOOLS[pending["tool"]]["fn"](**pending["args"])
    return {"tool": pending["tool"], **outcome}


def cancel(action_id: str) -> None:
    _pending.pop(action_id, None)
