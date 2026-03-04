"""
ASTRA — core/intent.py
Command intent parser — maps voice transcript to structured intent dicts.

KEY IMPROVEMENTS:
  - Bare app names work without "open": "firefox", "chrome", "edge" etc.
  - "close [anything]" → window close (not treated as app name)
  - "microsoft edge" / "google chrome" recognised as aliases
  - Substring matching so extra words never break a match
"""

import re


# ── Wake / stop / shutdown ────────────────────────────────────────────
WAKE_PHRASES = frozenset({
    "astra start", "astra wake", "hey astra", "wake up astra", "activate astra",
})
STOP_PHRASES = frozenset({
    "astra stop", "astra sleep", "stop astra", "deactivate",
    "go to sleep", "sleep mode",
})
SHUTDOWN_PHRASES = frozenset({
    "shutdown", "shut down", "power off", "turn off",
    "turn off the computer", "shut down the computer",
    "shut the computer down", "power down", "switch off",
})

# ── Open app ──────────────────────────────────────────────────────────
OPEN_VERBS = frozenset({
    "open", "launch", "start", "run", "load", "bring up", "pull up",
})

# APP_ALIASES: what Vosk says → canonical APP_MAP key
# Also includes bare name recognition ("microsoft edge" → "edge")
APP_ALIASES = {
    # Browsers
    "fire fox":                "firefox",
    "fire fox browser":        "firefox",
    "mozilla firefox":         "firefox",
    "mozilla":                 "firefox",
    "google chrome":           "chrome",
    "google":                  "chrome",
    "microsoft edge":          "edge",
    "ms edge":                 "edge",
    "personal edge":           "edge",      # Vosk mishear fix
    "fun microsoft edge":      "edge",      # Vosk mishear fix
    # Office
    "ms word":                 "word",
    "microsoft word":          "word",
    "ms excel":                "excel",
    "microsoft excel":         "excel",
    "ms powerpoint":           "powerpoint",
    "microsoft powerpoint":    "powerpoint",
    # Misc spellings
    "vs code":                 "vscode",
    "vs studio code":          "vscode",
    "visual studio code":      "vscode",
    "file manager":            "file explorer",
    "files":                   "file explorer",
    "my files":                "file explorer",
    "notepad plus plus":       "notepad",
    "notepad++":               "notepad",
    "word processor":          "word",
    "spread sheet":            "excel",
    "spread sheets":           "excel",
    "power point":             "powerpoint",
    "command line":            "command prompt",
    "cmd":                     "command prompt",
    "power shell":             "powershell",
    "windows terminal":        "terminal",
    "task man":                "task manager",
    "whats app":               "whatsapp",
    "what's app":              "whatsapp",
    "what sapp":               "whatsapp",
    "you tube":                "youtube",
}

# App names that Vosk may return without a verb — treated as "open X"
# These are single-word or known multi-word bare app names
BARE_APP_NAMES = frozenset({
    "firefox", "chrome", "edge", "brave", "opera",
    "whatsapp", "telegram", "discord", "zoom", "skype", "slack", "teams",
    "notepad", "calculator", "paint", "explorer", "spotify", "vlc",
    "word", "excel", "powerpoint", "outlook", "onenote",
    "vscode", "putty", "wsl",
    "control panel", "task manager", "file explorer",
    "settings", "terminal", "powershell",
    "snipping tool", "wordpad",
})

# ── Volume ────────────────────────────────────────────────────────────
VOLUME_UP = frozenset({
    "volume up", "turn up the volume", "increase volume", "louder",
    "turn it up", "raise volume", "raise the volume", "sound up",
    "turn up volume", "volume higher", "make it louder",
})
VOLUME_UP_BIG = frozenset({
    "volume way up", "volume up a lot", "much louder", "a lot louder", "way louder",
})
VOLUME_DOWN = frozenset({
    "volume down", "turn down the volume", "decrease volume", "quieter",
    "turn it down", "lower volume", "lower the volume", "sound down",
    "turn down volume", "volume lower", "make it quieter", "softer",
})
VOLUME_DOWN_BIG = frozenset({
    "volume way down", "volume down a lot", "much quieter",
    "a lot quieter", "way quieter",
})
VOLUME_MUTE = frozenset({
    "mute", "mute the volume", "mute sound", "silence",
    "be quiet", "no sound",
})
VOLUME_UNMUTE = frozenset({
    "unmute", "unmute the volume", "restore sound", "sound on", "turn sound on",
})

# ── Brightness ────────────────────────────────────────────────────────
BRIGHTNESS_UP = frozenset({
    "brightness up", "increase brightness", "brighter",
    "turn up brightness", "more brightness", "screen brighter", "raise brightness",
})
BRIGHTNESS_DOWN = frozenset({
    "brightness down", "decrease brightness", "dimmer",
    "turn down brightness", "less brightness", "screen dimmer",
    "lower brightness", "dim screen", "dim the screen",
})

# ── Window ────────────────────────────────────────────────────────────
WIN_MINIMIZE = frozenset({
    "minimize", "minimize window", "minimise", "minimise window", "hide window",
})
WIN_MAXIMIZE = frozenset({
    "maximize", "maximize window", "maximise", "maximise window",
    "full screen", "fullscreen", "make it full screen",
})
WIN_CLOSE = frozenset({
    "close window", "close this window", "close app", "close application",
    "close this", "close it",
})
WIN_SWITCH = frozenset({
    "switch window", "switch windows", "switch apps",
    "next window", "alt tab",
})
WIN_SNAP_LEFT = frozenset({
    "snap left", "window left", "snap window left", "move window left",
})
WIN_SNAP_RIGHT = frozenset({
    "snap right", "window right", "snap window right", "move window right",
})
WIN_DESKTOP = frozenset({
    "show desktop", "go to desktop", "desktop",
    "minimize all", "hide all windows",
})

# ── Word → number ─────────────────────────────────────────────────────
_WORD_NUM = {
    "zero": 0, "ten": 10, "twenty": 20, "thirty": 30, "forty": 40,
    "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
    "hundred": 100, "full": 100, "max": 100, "maximum": 100,
    "half": 50, "minimum": 0, "min": 0,
}


def _extract_number(text: str):
    m = re.search(r"\b(\d{1,3})\b", text)
    if m:
        return max(0, min(100, int(m.group(1))))
    for word, val in _WORD_NUM.items():
        if word in text:
            return val
    return None


def _matches(text: str, phrase_set: frozenset) -> bool:
    """True if text equals or contains any phrase from the set."""
    return text in phrase_set or any(p in text for p in phrase_set)


class IntentParser:
    """Stateless, thread-safe intent parser."""

    def parse(self, text: str) -> dict:
        text = text.lower().strip()

        # 1. Wake / stop
        if _matches(text, WAKE_PHRASES):
            return {"action": "wake"}
        if _matches(text, STOP_PHRASES):
            return {"action": "deactivate"}

        # 2. Shutdown
        if _matches(text, SHUTDOWN_PHRASES):
            return {"action": "shutdown"}

        # 3. Volume
        r = self._parse_volume(text)
        if r:
            return r

        # 4. Brightness
        r = self._parse_brightness(text)
        if r:
            return r

        # 5. Window management
        r = self._parse_window(text)
        if r:
            return r

        # 6. Open application (with verb or bare name)
        r = self._parse_open(text)
        if r:
            return r

        # 7. Unknown
        return {"action": "unknown", "text": text}

    # ── Volume ────────────────────────────────────────────────────────

    def _parse_volume(self, text):
        if re.search(r"\bset.{0,10}volume\b", text) or re.search(r"\bvolume.{0,6}to\b", text):
            amt = _extract_number(text)
            if amt is not None:
                return {"action": "volume", "operation": "set", "amount": amt}
        if _matches(text, VOLUME_MUTE):
            return {"action": "volume", "operation": "mute"}
        if _matches(text, VOLUME_UNMUTE):
            return {"action": "volume", "operation": "unmute"}
        if _matches(text, VOLUME_UP_BIG):
            return {"action": "volume", "operation": "up", "amount": 25}
        if _matches(text, VOLUME_DOWN_BIG):
            return {"action": "volume", "operation": "down", "amount": 25}
        if _matches(text, VOLUME_UP):
            return {"action": "volume", "operation": "up", "amount": 10}
        if _matches(text, VOLUME_DOWN):
            return {"action": "volume", "operation": "down", "amount": 10}
        if "volume" in text:
            amt = _extract_number(text)
            if amt is not None:
                return {"action": "volume", "operation": "set", "amount": amt}
        return None

    # ── Brightness ────────────────────────────────────────────────────

    def _parse_brightness(self, text):
        if re.search(r"\bset.{0,15}bright", text) or re.search(r"\bbright.{0,10}to\b", text):
            amt = _extract_number(text)
            if amt is not None:
                return {"action": "brightness", "operation": "set", "amount": amt}
        if _matches(text, BRIGHTNESS_UP):
            return {"action": "brightness", "operation": "up", "amount": 10}
        if _matches(text, BRIGHTNESS_DOWN):
            return {"action": "brightness", "operation": "down", "amount": 10}
        if "brightness" in text:
            amt = _extract_number(text)
            if amt is not None:
                return {"action": "brightness", "operation": "set", "amount": amt}
        return None

    # ── Window ────────────────────────────────────────────────────────

    def _parse_window(self, text):
        if _matches(text, WIN_MINIMIZE):
            return {"action": "window", "operation": "minimize"}
        if _matches(text, WIN_MAXIMIZE):
            return {"action": "window", "operation": "maximize"}
        if _matches(text, WIN_CLOSE):
            return {"action": "window", "operation": "close"}
        if _matches(text, WIN_SWITCH):
            return {"action": "window", "operation": "switch"}
        if _matches(text, WIN_SNAP_LEFT):
            return {"action": "window", "operation": "snap_left"}
        if _matches(text, WIN_SNAP_RIGHT):
            return {"action": "window", "operation": "snap_right"}
        if _matches(text, WIN_DESKTOP):
            return {"action": "window", "operation": "show_desktop"}

        # "close [appname]" — treat as close window, not open app
        # e.g. "close control panel", "close chrome", "close firefox"
        words = text.split()
        if words and words[0] == "close":
            return {"action": "window", "operation": "close"}

        return None

    # ── Open app ──────────────────────────────────────────────────────

    def _parse_open(self, text):
        """
        Handles two forms:
          1. Verb form:  "open firefox", "launch chrome", "run notepad"
          2. Bare name:  "firefox", "chrome", "whatsapp" (no verb needed)
        Also resolves aliases: "microsoft edge" → "edge"
        """
        # Step 1: try verb + target
        words = text.split()
        for i, word in enumerate(words):
            if word in OPEN_VERBS and i < len(words) - 1:
                target = " ".join(words[i + 1:])
                return {"action": "open", "target": self._resolve(target)}

        # Step 2: check if text (after alias resolution) is a known bare app name
        resolved = self._resolve(text)
        if resolved in BARE_APP_NAMES:
            return {"action": "open", "target": resolved}

        # Step 3: check if text contains a known alias phrase
        for alias, canonical in APP_ALIASES.items():
            if alias in text:
                return {"action": "open", "target": canonical}

        return None

    def _resolve(self, target: str) -> str:
        """Apply alias table, then return canonical name."""
        t = target.lower().strip()
        return APP_ALIASES.get(t, t)