"""
ASTRA — core/executor.py
Safe OS execution layer — carries out parsed intents.

APP LAUNCH STRATEGY:
  Each app has a list of full install paths tried in order.
  First path that exists on disk wins.
  Falls back to bare .exe name (PATH lookup) if nothing found.
  This makes Firefox, Chrome, WhatsApp etc. work even when NOT on PATH.

SECURITY:
  - Whitelist only — raw transcript never reaches subprocess
  - No shell=True anywhere
  - Shutdown requires verbal confirmation
  - Volume/brightness clamped 0-100
"""

import subprocess
import os
import threading


# ── App install path map ───────────────────────────────────────────────
# {user} is replaced with the actual Windows username at runtime.
# Paths are tried in order — first existing file wins.
APP_MAP = {
    # ── Browsers ──────────────────────────────────────────────────────
    "firefox": [
        r"C:\ProgramData\Microsoft\Windows\Start Menu\Programs\Firefox.lnk",
        r"C:\Program Files (x86)\Mozilla Firefox\firefox.exe",
        "firefox.exe",
    ],
    "chrome": [
        r"C:\ProgramData\Microsoft\Windows\Start Menu\Programs\Google Chrome.lnk",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"C:\Users\{user}\AppData\Local\Google\Chrome\Application\chrome.exe",
        "chrome.exe",
    ],
    "edge": [
        r"C:\ProgramData\Microsoft\Windows\Start Menu\Programs\Microsoft Edge.lnk",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        "msedge.exe",
    ],
    "brave": [
        r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe",
        r"C:\Users\{user}\AppData\Local\BraveSoftware\Brave-Browser\Application\brave.exe",
        "brave.exe",
    ],
    "opera": [
        r"C:\Users\{user}\AppData\Local\Programs\Opera\opera.exe",
        "opera.exe",
    ],

    # ── Communication ─────────────────────────────────────────────────
    "whatsapp": [
        r"C:\Users\{user}\AppData\Local\WhatsApp\WhatsApp.exe",
        r"C:\Users\{user}\AppData\Local\Programs\WhatsApp\WhatsApp.exe",
        r"C:\Users\{user}\AppData\Roaming\WhatsApp\WhatsApp.exe",
        "WhatsApp.exe",
    ],
    "telegram": [
        r"C:\Users\{user}\AppData\Roaming\Telegram Desktop\Telegram.exe",
        r"C:\Users\{user}\AppData\Local\Telegram Desktop\Telegram.exe",
        "Telegram.exe",
    ],
    "discord": [
        r"C:\Users\{user}\AppData\Local\Discord\app-current\Discord.exe",
        r"C:\Users\{user}\AppData\Roaming\Discord\Discord.exe",
        "discord.exe",
    ],
    "zoom": [
        r"C:\Users\{user}\AppData\Roaming\Zoom\bin\Zoom.exe",
        r"C:\Program Files\Zoom\bin\Zoom.exe",
        r"C:\Program Files (x86)\Zoom\bin\Zoom.exe",
        "zoom.exe",
    ],
    "skype": [
        r"C:\Program Files (x86)\Microsoft\Skype for Desktop\Skype.exe",
        r"C:\Users\{user}\AppData\Local\Microsoft\Skype\Skype.exe",
        "skype.exe",
    ],
    "slack": [
        r"C:\Users\{user}\AppData\Local\slack\slack.exe",
        "slack.exe",
    ],
    "teams": [
        r"C:\Users\{user}\AppData\Local\Microsoft\Teams\current\Teams.exe",
        r"C:\Program Files\Microsoft\Teams\current\Teams.exe",
        "teams.exe",
    ],

    # ── Microsoft Office ──────────────────────────────────────────────
    "word": [
        r"C:\ProgramData\Microsoft\Windows\Start Menu\Programs\Word 2016.lnk",
        r"C:\Program Files (x86)\Microsoft Office\root\Office16\WINWORD.EXE",
        r"C:\Program Files\Microsoft Office 15\root\Office15\WINWORD.EXE",
        "winword.exe",
    ],
    "excel": [
        r"C:\ProgramData\Microsoft\Windows\Start Menu\Programs\Excel 2016.lnk",
        r"C:\Program Files (x86)\Microsoft Office\root\Office16\EXCEL.EXE",
        "excel.exe",
    ],
    "powerpoint": [
        r"C:\ProgramData\Microsoft\Windows\Start Menu\Programs\PowerPoint 2016.lnk",
        r"C:\Program Files (x86)\Microsoft Office\root\Office16\POWERPNT.EXE",
        "powerpnt.exe",
    ],
    "outlook": [
        r"C:\Program Files\Microsoft Office\root\Office16\OUTLOOK.EXE",
        r"C:\Program Files (x86)\Microsoft Office\root\Office16\OUTLOOK.EXE",
        "outlook.exe",
    ],
    "onenote": [
        r"C:\Program Files\Microsoft Office\root\Office16\ONENOTE.EXE",
        "onenote.exe",
    ],
    "access": [
        r"C:\Program Files\Microsoft Office\root\Office16\MSACCESS.EXE",
        "msaccess.exe",
    ],

    # ── Windows built-ins (on PATH — single entry) ────────────────────
    "notepad":              ["notepad.exe"],
    "calculator":           ["calc.exe"],
    "paint":                ["mspaint.exe"],
    "file explorer":        ["explorer.exe"],
    "explorer":             ["explorer.exe"],
    "task manager":         ["taskmgr.exe"],
    "control panel":        ["control.exe"],
    "settings":             ["ms-settings:"],
    "terminal":             ["wt.exe", "cmd.exe"],
    "command prompt":       ["cmd.exe"],
    "powershell":           ["powershell.exe"],
    "snipping tool":        ["SnippingTool.exe"],
    "wordpad":              ["wordpad.exe"],
    "registry editor":      ["regedit.exe"],
    "device manager":       ["devmgmt.msc"],
    "task scheduler":       ["taskschd.msc"],

    # ── Media ─────────────────────────────────────────────────────────
    "spotify": [
        r"C:\Users\{user}\AppData\Roaming\Spotify\Spotify.exe",
        r"C:\Users\{user}\AppData\Local\Microsoft\WindowsApps\Spotify.exe",
        "spotify.exe",
    ],
    "vlc": [
        r"C:\Program Files\VideoLAN\VLC\vlc.exe",
        r"C:\Program Files (x86)\VideoLAN\VLC\vlc.exe",
        "vlc.exe",
    ],
    "windows media player": ["wmplayer.exe"],

    # ── Developer ─────────────────────────────────────────────────────
    "vscode": [
        r"C:\Users\{user}\AppData\Local\Programs\Microsoft VS Code\Code.exe",
        r"C:\Program Files\Microsoft VS Code\Code.exe",
        "code.exe",
    ],
    "visual studio code": [
        r"C:\Users\{user}\AppData\Local\Programs\Microsoft VS Code\Code.exe",
        r"C:\Program Files\Microsoft VS Code\Code.exe",
        "code.exe",
    ],
    "visual studio": ["devenv.exe"],
    "git bash": [
        r"C:\Program Files\Git\git-bash.exe",
        r"C:\Program Files (x86)\Git\git-bash.exe",
        "git-bash.exe",
    ],
    "putty": [
        r"C:\Program Files\PuTTY\putty.exe",
        r"C:\Program Files (x86)\PuTTY\putty.exe",
        "putty.exe",
    ],
    "wsl": ["wsl.exe"],

    # ── Utilities ─────────────────────────────────────────────────────
    "7zip": [
        r"C:\Program Files\7-Zip\7zFM.exe",
        r"C:\Program Files (x86)\7-Zip\7zFM.exe",
        "7zFM.exe",
    ],
    "winrar": [
        r"C:\Program Files\WinRAR\WinRAR.exe",
        r"C:\Program Files (x86)\WinRAR\WinRAR.exe",
        "WinRAR.exe",
    ],
}

SHUTDOWN_TIMEOUT = 15.0

# ── Noise words Vosk injects around app names ─────────────────────────
_NOISE = frozenset({
    "the", "a", "an", "please", "now", "for", "me", "my",
    "up", "application", "app", "program", "browser", "window",
    "desktop", "software",
})

# ── Open verbs — detect Vosk repeat in target string ──────────────────
_VERBS = frozenset({
    "open", "launch", "start", "run", "load", "bring", "pull",
})


def _resolve_exe(paths: list) -> str:
    """
    Return the first path that exists on disk.
    Falls back to the last entry (bare .exe name) if none found.
    Replaces {user} with current Windows username.
    """
    user = os.environ.get("USERNAME", os.environ.get("USER", "user"))
    for raw in paths:
        path = raw.replace("{user}", user)
        # ms-settings: protocol and .msc admin tools — pass through as-is
        if path.startswith("ms-") or path.endswith(".msc"):
            return path
        # Bare filename (no backslash/slash) — use PATH lookup
        if "\\" not in path and "/" not in path:
            return path
        # Full path — check it actually exists
        if os.path.isfile(path):
            print(f"[Executor] Found at: {path}")
            return path
    # Nothing matched — last entry is the PATH fallback
    return paths[-1].replace("{user}", user)


def _clean_target(target: str) -> str:
    """
    Strip Vosk noise from a parsed app target name.

    Handles:
      "chrome the open chrome"   → "chrome"    (repeated verb mid-target)
      "personal edge"            → "edge"       (adjective prefix)
      "firefox browser"          → "firefox"    (trailing noise)
      "the whatsapp"             → "whatsapp"   (leading 'the')
      "control panel"            → "control panel"  (preserved multi-word key)
    """
    words = target.lower().strip().split()
    if not words:
        return target

    # Cut at any verb that appears AFTER the first word
    # "chrome the open chrome" → cut at "open" (pos 2) → ["chrome", "the"]
    for idx in range(1, len(words)):
        if words[idx] in _VERBS:
            words = words[:idx]
            break

    # Strip leading noise words
    while words and words[0] in _NOISE:
        words = words[1:]

    # Strip trailing noise words
    while words and words[-1] in _NOISE:
        words = words[:-1]

    if not words:
        return target

    cleaned = " ".join(words)

    # If not a known APP_MAP key, try progressively shorter suffixes
    # "personal edge" → not found → try "edge" → found ✓
    if cleaned not in APP_MAP:
        parts = cleaned.split()
        for start in range(1, len(parts)):
            candidate = " ".join(parts[start:])
            if candidate in APP_MAP:
                cleaned = candidate
                break

    if cleaned != target:
        print(f"[Executor] Target cleaned: '{target}'  →  '{cleaned}'")
    return cleaned


class CommandExecutor:
    """Executes ASTRA intents as safe, whitelisted OS operations."""

    def __init__(self, speak, on_shutdown_confirmed, system_controller=None):
        self._speak                 = speak
        self._on_shutdown_confirmed = on_shutdown_confirmed
        self._sc                    = system_controller
        self._pending_shutdown      = False
        self._confirm_timer         = None

    def execute(self, intent: dict):
        action = intent.get("action", "unknown")
        if   action == "open":        self._handle_open(intent.get("target", ""))
        elif action == "shutdown":    self._handle_shutdown_request()
        elif action == "volume":      self._handle_volume(intent)
        elif action == "brightness":  self._handle_brightness(intent)
        elif action == "window":      self._handle_window(intent)
        elif action in ("wake", "deactivate"):
            pass
        elif action == "unknown":
            print(f"[Executor] Unknown: '{intent.get('text', '')}'")
            self._speak("I didn't catch that. Please try again.")

    def confirm_shutdown(self):
        if not self._pending_shutdown:
            return
        self._cancel_timer()
        self._pending_shutdown = False
        self._speak("Shutting down. Goodbye.")
        t = threading.Timer(3.0, self._on_shutdown_confirmed)
        t.daemon = True
        t.start()

    def cancel_shutdown(self):
        if not self._pending_shutdown:
            return
        self._cancel_timer()
        self._pending_shutdown = False
        self._speak("Shutdown cancelled.")

    @property
    def pending_shutdown(self) -> bool:
        return self._pending_shutdown

    # ── Open App ──────────────────────────────────────────────────────

    def _handle_open(self, target: str):
        if not target:
            self._speak("Which application would you like to open?")
            return

        target = _clean_target(target.lower().strip())

        paths = APP_MAP.get(target)
        if not paths:
            self._speak(f"I don't know how to open {target}.")
            print(f"[Executor] No APP_MAP entry for '{target}'.")
            print("           Add it to APP_MAP in core/executor.py")
            return

        exe = _resolve_exe(paths)
        print(f"[Executor] Launching '{target}': {exe}")

        try:
            if exe.startswith("ms-"):
                os.startfile(exe)
            elif exe.endswith(".msc"):
                subprocess.Popen(
                    ["mmc", exe], shell=False,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
            else:
                subprocess.Popen(
                    [exe], shell=False,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
            self._speak(f"Opening {target}.")
        except FileNotFoundError:
            self._speak(f"{target} doesn't seem to be installed.")
            print(f"[Executor] NOT FOUND: '{exe}'")
            print("           Check the app is installed, or add its full")
            print("           path to APP_MAP in core/executor.py")
        except PermissionError:
            self._speak(f"Permission denied opening {target}.")
        except Exception as e:
            self._speak(f"Failed to open {target}.")
            print(f"[Executor] Error launching '{target}': {e}")

    # ── Volume ────────────────────────────────────────────────────────

    def _handle_volume(self, intent: dict):
        if self._sc is None:
            self._speak("Volume control is not available.")
            return
        op = intent.get("operation", "")
        am = intent.get("amount", 10)
        v  = self._sc.volume
        if   op == "up":     ok, msg = v.adjust_volume(+am)
        elif op == "down":   ok, msg = v.adjust_volume(-am)
        elif op == "mute":   ok, msg = self._ensure_muted(v)
        elif op == "unmute": ok, msg = self._ensure_unmuted(v)
        elif op == "set":    ok, msg = v.set_volume(am)
        else:                ok, msg = False, "Unknown volume operation."
        print(f"[Executor] Volume {op}: {'OK' if ok else 'FAIL'} — {msg}")
        self._speak(msg if ok else f"Sorry, {msg.lower()}")

    def _ensure_muted(self, v):
        try:
            if hasattr(v, "_volume_interface") and v._volume_interface:
                if not v._volume_interface.GetMute():
                    v._volume_interface.SetMute(True, None)
                return True, "Muted."
        except Exception:
            pass
        return v.toggle_mute()

    def _ensure_unmuted(self, v):
        try:
            if hasattr(v, "_volume_interface") and v._volume_interface:
                if v._volume_interface.GetMute():
                    v._volume_interface.SetMute(False, None)
                return True, "Unmuted."
        except Exception:
            pass
        return v.toggle_mute()

    # ── Brightness ────────────────────────────────────────────────────

    def _handle_brightness(self, intent: dict):
        if self._sc is None:
            self._speak("Brightness control is not available.")
            return
        op = intent.get("operation", "")
        am = intent.get("amount", 10)
        b  = self._sc.brightness
        if   op == "up":   ok, msg = b.adjust_brightness(+am)
        elif op == "down": ok, msg = b.adjust_brightness(-am)
        elif op == "set":  ok, msg = b.set_brightness(am)
        else:              ok, msg = False, "Unknown brightness operation."
        print(f"[Executor] Brightness {op}: {'OK' if ok else 'FAIL'} — {msg}")
        self._speak(msg if ok else f"Sorry, {msg.lower()}")

    # ── Window ────────────────────────────────────────────────────────

    def _handle_window(self, intent: dict):
        if self._sc is None:
            self._speak("Window control is not available.")
            return
        op  = intent.get("operation", "")
        win = self._sc.window
        dispatch = {
            "minimize":     win.minimize_window,
            "maximize":     win.maximize_window,
            "close":        win.close_window,
            "switch":       win.switch_window,
            "snap_left":    win.snap_left,
            "snap_right":   win.snap_right,
            "show_desktop": win.show_desktop,
        }
        fn = dispatch.get(op)
        if fn is None:
            self._speak("I don't know that window command.")
            return
        ok, msg = fn()
        print(f"[Executor] Window {op}: {'OK' if ok else 'FAIL'} — {msg}")
        self._speak(msg if ok else f"Sorry, {msg.lower()}")

    # ── Shutdown ──────────────────────────────────────────────────────

    def _handle_shutdown_request(self):
        if self._pending_shutdown:
            self._speak("Already waiting. Say yes or no.")
            return
        self._pending_shutdown = True
        self._speak(
            "Are you sure you want to shut down? "
            "Say yes to confirm, or no to cancel."
        )
        print(f"[Executor] Shutdown requested — {SHUTDOWN_TIMEOUT:.0f}s to confirm.")
        self._confirm_timer = threading.Timer(SHUTDOWN_TIMEOUT, self._timeout_shutdown)
        self._confirm_timer.daemon = True
        self._confirm_timer.start()

    def _timeout_shutdown(self):
        if self._pending_shutdown:
            self._pending_shutdown = False
            self._speak("Shutdown timed out. Cancelled.")
            print("[Executor] Shutdown timed out.")

    def _cancel_timer(self):
        if self._confirm_timer and self._confirm_timer.is_alive():
            self._confirm_timer.cancel()
        self._confirm_timer = None