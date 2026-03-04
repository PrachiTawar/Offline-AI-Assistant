"""
ASTRA — main.py
State Machine + Subsystem Integration Hub

Version: 1.0 — Voice-Command Only (no snap gesture)

═══════════════════════════════════════════════════════
AUDIO PIPELINE
═══════════════════════════════════════════════════════

    Microphone (PyAudio, 16 kHz)
          │
          ▼
    TTSGate.is_blocked?
    ├── YES → drop frame  (ASTRA is speaking — echo prevention)
    └── NO  ──────────────────────────────────────────┐
                                                       ▼
                                                [AudioQueue]
                                                       │
                                                Vosk worker thread
                                                       │
                                         AcceptWaveform() → final text only
                                                       │
                                              _on_transcript(text)
                                                       │
                                      ┌────────────────┴──────────────────┐
                                 LISTENING                              ACTIVE
                             wake phrase?                    extract_command(text)
                                  │                                    │
                             go_active()                     IntentParser.parse()
                             stt.reset()                               │
                             tts.speak()                    CommandExecutor.execute()

═══════════════════════════════════════════════════════
ECHO PREVENTION (TTS feedback loop fix)
═══════════════════════════════════════════════════════

    TTSGate is shared between TTSEngine and MicrophoneListener.
    TTSEngine closes it before speaking, opens it after cooldown.
    MicrophoneListener drops every frame while it is closed.
    Vosk never sees ASTRA's own voice. Loop impossible.

═══════════════════════════════════════════════════════
STATES
═══════════════════════════════════════════════════════

    OFF       — mic closed, Vosk idle, zero capture
    LISTENING — mic open, Vosk running, wake phrase only
    ACTIVE    — mic open, Vosk running, all commands accepted

═══════════════════════════════════════════════════════
THREAD SAFETY
═══════════════════════════════════════════════════════

    _state is a plain Python int.
    GIL makes int reads atomic — safe to read on the hot audio path.
    Writes always inside _lock (state transition methods only).
    _on_audio_frame never acquires _lock.
"""

import threading
import time
import sys
import subprocess

import keyboard
import yaml

from core.tts_gate       import TTSGate
from core.listener       import MicrophoneListener
from core.speech         import SpeechRecognizer
from core.tts            import TTSEngine
from core.intent         import IntentParser
from core.extractor      import extract_command
from core.executor       import CommandExecutor
from core.system_control import SystemController
from core.tray           import TrayIcon


# ── State constants ────────────────────────────────────────────────────
STATE_OFF       = 0
STATE_LISTENING = 1
STATE_ACTIVE    = 2

STATE_LABELS = {
    STATE_OFF:       "🔴 OFF",
    STATE_LISTENING: "🟡 LISTENING",
    STATE_ACTIVE:    "🔵 ACTIVE",
}


# ── Config loader ──────────────────────────────────────────────────────
def load_config(path: str = "config/settings.yaml") -> dict:
    """Load YAML config with safe built-in defaults for every key."""
    defaults = {
        "vosk":           {"model_path": "models/vosk-model-en-us-0.22"},
        "tts":            {"rate": 175, "volume": 1.0, "voice_index": 0},
        "tts_gate":       {"cooldown_ms": 400},
        "wake_phrase":    "astra start",
        "stop_phrase":    "astra stop",
        "system_control": {"enabled": True},
        "tray":           {"enabled": True},
    }
    try:
        with open(path, "r") as f:
            cfg = yaml.safe_load(f) or {}
        for key, val in defaults.items():
            if key not in cfg:
                cfg[key] = val
        return cfg
    except FileNotFoundError:
        print(f"[Config] '{path}' not found — using defaults.")
        return defaults
    except Exception as e:
        print(f"[Config] Read error: {e} — using defaults.")
        return defaults


# ── Utility ────────────────────────────────────────────────────────────
def _level_bar(rms: float, width: int = 22) -> str:
    """ASCII RMS level bar for terminal display."""
    filled = int(min(rms / 1200 * width, width))
    return "[" + "█" * filled + "░" * (width - filled) + "]"


# ══════════════════════════════════════════════════════════════════════
#  State Manager
# ══════════════════════════════════════════════════════════════════════

class AstraStateManager:
    """
    Central authority for ASTRA's operational state.
    Owns all subsystems. All state writes go through go_*() methods.
    """

    def __init__(self, config: dict):
        self._state  = STATE_OFF
        self._lock   = threading.Lock()
        self._config = config

        self._wake_phrase = config.get("wake_phrase", "astra start").lower().strip()
        self._stop_phrase = config.get("stop_phrase", "astra stop").lower().strip()

        # ── TTS Gate (MUST be created first — shared by TTS + listener) ─
        gate_cfg = config.get("tts_gate", {})
        self._gate = TTSGate(cooldown_ms=gate_cfg.get("cooldown_ms", 400))

        # ── Microphone listener (receives gate so it can drop frames) ────
        self._listener = MicrophoneListener(
            gate=self._gate,
            audio_callback=self._on_audio_frame,
        )

        # ── Offline STT ──────────────────────────────────────────────────
        vosk_cfg = config.get("vosk", {})
        self._stt = SpeechRecognizer(
            model_path    = vosk_cfg.get("model_path", "models/vosk-model-en-us-0.22"),
            on_transcript = self._on_transcript,
        )

        # ── Offline TTS (receives gate so it can close/open it) ──────────
        tts_cfg = config.get("tts", {})
        self._tts = TTSEngine(
            gate        = self._gate,
            rate        = tts_cfg.get("rate",        175),
            volume      = tts_cfg.get("volume",      1.0),
            voice_index = tts_cfg.get("voice_index", 0),
        )
        self._tts.start()

        # ── System Controller ────────────────────────────────────────────
        sc_cfg = config.get("system_control", {})
        if sc_cfg.get("enabled", True):
            self._sc = SystemController()
            print(self._sc.status())
        else:
            self._sc = None
            print("[SystemControl] Disabled in config.")

        # ── Intent parser (stateless, thread-safe) ───────────────────────
        self._intent = IntentParser()

        # ── Command executor ─────────────────────────────────────────────
        self._executor = CommandExecutor(
            speak                = self._tts.speak,
            on_shutdown_confirmed= self._do_shutdown,
            system_controller    = self._sc,
        )

        # ── System tray icon ─────────────────────────────────────────────
        tray_cfg = config.get("tray", {})
        if tray_cfg.get("enabled", True):
            self._tray = TrayIcon(callbacks={
                "go_listening": self.go_listening,
                "go_off":       lambda: self.go_off("tray menu"),
                "exit":         self._request_exit,
            })
            self._tray.start()
        else:
            self._tray = None
            print("[Tray] Disabled in config.")

        self._exit_requested = threading.Event()
        print("[ASTRA] All subsystems initialized.")

    # ══════════════════════════════════════════
    #  State Transitions
    # ══════════════════════════════════════════

    def go_off(self, reason: str = "hotkey"):
        """OFF: stop mic and Vosk, interrupt TTS, force-open gate."""
        with self._lock:
            if self._state == STATE_OFF:
                return
            self._stt.stop()
            self._listener.stop()
            self._tts.interrupt()          # also force-opens gate
            self._executor.cancel_shutdown()
            self._state = STATE_OFF
        self._banner(f"→ {STATE_LABELS[STATE_OFF]}  [{reason}]")
        if self._tray:
            self._tray.update_state(STATE_OFF)

    def go_listening(self):
        """OFF → LISTENING: open mic + start Vosk."""
        with self._lock:
            if self._state == STATE_LISTENING:
                print("[ASTRA] Already LISTENING.")
                return
            if self._state == STATE_ACTIVE:
                print(f"[ASTRA] Already ACTIVE — say '{self._stop_phrase}' first.")
                return
            self._listener.start()
            self._stt.start()
            self._stt.reset()
            self._state = STATE_LISTENING
        self._banner(f"→ {STATE_LABELS[STATE_LISTENING]}")
        if self._tray:
            self._tray.update_state(STATE_LISTENING)
        self._tts.speak(f"Listening. Say '{self._wake_phrase}' to activate.")

    def go_active(self):
        """LISTENING → ACTIVE: wake phrase detected."""
        with self._lock:
            if self._state != STATE_LISTENING:
                return
            self._stt.reset()      # flush "astra start" from Vosk buffer
            self._state = STATE_ACTIVE
        self._banner(f"→ {STATE_LABELS[STATE_ACTIVE]}")
        if self._tray:
            self._tray.update_state(STATE_ACTIVE)
        self._tts.speak("Activated. Ready for commands.")

    def go_listening_from_active(self):
        """ACTIVE → LISTENING: stop phrase spoken."""
        with self._lock:
            if self._state != STATE_ACTIVE:
                return
            self._executor.cancel_shutdown()
            self._stt.reset()
            self._state = STATE_LISTENING
        self._banner(f"→ {STATE_LABELS[STATE_LISTENING]}")
        if self._tray:
            self._tray.update_state(STATE_LISTENING)
        self._tts.speak("Going back to listening mode.")

    # ══════════════════════════════════════════
    #  Audio Frame Callback  (hot path, mic thread)
    # ══════════════════════════════════════════

    def _on_audio_frame(self, rms: float, raw_chunk: bytes):
        """
        Called ~15x/sec from MicrophoneListener's reader thread.
        Gate check already done in MicrophoneListener — frames that
        arrive here have passed the gate. Must be fast, no locking.
        """
        current_state = self._state   # GIL-safe atomic int read

        if current_state == STATE_OFF:
            return

        self._stt.feed(raw_chunk)

        bar = _level_bar(rms)
        if current_state == STATE_LISTENING:
            print(f"\r[LISTENING] {bar} RMS={rms:6.0f}", end="", flush=True)
        elif current_state == STATE_ACTIVE:
            print(f"\r[ACTIVE]    {bar} RMS={rms:6.0f}", end="", flush=True)

    # ══════════════════════════════════════════
    #  Transcript Callback  (Vosk worker thread)
    # ══════════════════════════════════════════

    def _on_transcript(self, text: str):
        """
        Called by SpeechRecognizer on every final Vosk result.

        Processing pipeline in ACTIVE mode:
            raw text
              → extract_command()     strips preamble / TTS echo residue
              → IntentParser.parse()  maps text to intent dict
              → CommandExecutor       executes the intent
        """
        text = text.lower().strip()
        if not text:
            return

        current_state = self._state
        print(f"\n[STT] '{text}'")

        if current_state == STATE_LISTENING:
            if self._wake_phrase in text:
                self.go_active()

        elif current_state == STATE_ACTIVE:
            # Priority 1: stop phrase (checked before extraction)
            if self._stop_phrase in text:
                self.go_listening_from_active()
                return

            # Priority 2: pending shutdown confirmation
            if self._executor.pending_shutdown:
                self._route_shutdown_confirm(text)
                return

            # Priority 3: extract command then parse + execute
            command = extract_command(text)
            intent  = self._intent.parse(command)
            print(f"[Intent] {intent}")
            self._executor.execute(intent)

    # ══════════════════════════════════════════
    #  Shutdown Helpers
    # ══════════════════════════════════════════

    def _route_shutdown_confirm(self, text: str):
        """Route yes/no verbal confirmation for pending shutdown."""
        YES = {"yes", "yeah", "yep", "confirm", "do it", "proceed", "sure", "ok", "okay"}
        NO  = {"no",  "nope", "cancel", "abort", "stop", "never", "negative"}
        words = set(text.split())
        if words & YES:
            self._executor.confirm_shutdown()
        elif words & NO:
            self._executor.cancel_shutdown()
        else:
            self._tts.speak("Please say yes to confirm shutdown, or no to cancel.")

    def _do_shutdown(self):
        """Execute Windows shutdown after confirmed."""
        print("[ASTRA] Executing: shutdown /s /t 5")
        try:
            subprocess.run(["shutdown", "/s", "/t", "5"], check=True, shell=False)
        except FileNotFoundError:
            self._tts.speak("Shutdown failed. Are you on Windows?")
        except Exception as e:
            print(f"[ASTRA] Shutdown error: {e}")
            self._tts.speak("Shutdown failed. Please shut down manually.")

    # ══════════════════════════════════════════
    #  Exit + Cleanup
    # ══════════════════════════════════════════

    def _request_exit(self):
        """Signal main loop to exit (called from tray menu)."""
        self._exit_requested.set()

    def cleanup(self):
        """Gracefully stop all subsystems."""
        self.go_off(reason="process exit")
        self._tts.stop()
        if self._tray:
            self._tray.stop()

    @property
    def exit_requested(self) -> bool:
        return self._exit_requested.is_set()

    @staticmethod
    def _banner(msg: str):
        print(f"\n{'═' * 54}")
        print(f"  ASTRA  {msg}")
        print(f"{'═' * 54}")


# ── Hotkey registration ────────────────────────────────────────────────
def register_hotkeys(manager: AstraStateManager):
    """
    Ctrl+F → LISTENING
    F      → OFF (hard kill)
    Requires Administrator on Windows for global capture.
    """
    def on_f(event):
        if not keyboard.is_pressed("ctrl"):
            manager.go_off(reason="F key — hard kill")

    keyboard.add_hotkey("ctrl+f", manager.go_listening, suppress=True)
    keyboard.on_press_key("f", on_f, suppress=False)

    print("[ASTRA] Hotkeys:  Ctrl+F → LISTENING   |   F → OFF")


# ── Entry point ────────────────────────────────────────────────────────
def main():
    print()
    print("╔══════════════════════════════════════════════╗")
    print("║   ASTRA — Offline AI Assistant  v1.0        ║")
    print("║   100% voice command. No cloud. No snap.    ║")
    print("╚══════════════════════════════════════════════╝")
    print()
    print("  🔒 Offline only.  No cloud.  No telemetry.")
    print("  📦 Model: vosk-model-en-us-0.22")
    print()

    config  = load_config("config/settings.yaml")
    manager = AstraStateManager(config)
    register_hotkeys(manager)

    print()
    print("  ┌─ CONTROLS ──────────────────────────────────────┐")
    print("  │  Ctrl+F            → Start listening            │")
    print("  │  F                 → Hard kill to OFF           │")
    print("  │  Ctrl+C            → Exit ASTRA                 │")
    print("  │  Right-click tray  → Tray menu                  │")
    print("  └─────────────────────────────────────────────────┘")
    print()
    print("  ┌─ VOICE COMMANDS ────────────────────────────────┐")
    print("  │  'Open Firefox / Chrome / Notepad / ...'        │")
    print("  │  'Volume up / down / mute / set to 70'          │")
    print("  │  'Brightness up / down / set to 80'             │")
    print("  │  'Minimize / Maximize / Close window'           │")
    print("  │  'Snap left / right'  'Switch windows'          │")
    print("  │  'Show desktop'                                  │")
    print("  │  'Shutdown'  (asks for yes/no confirmation)      │")
    print("  └─────────────────────────────────────────────────┘")
    print()
    print(f"  Wake : '{config.get('wake_phrase')}'")
    print(f"  Stop : '{config.get('stop_phrase')}'")
    print()
    print("[ASTRA] Ready.  State: 🔴 OFF")
    print()

    try:
        while not manager.exit_requested:
            time.sleep(0.5)
        print("\n[ASTRA] Exit from tray — shutting down...")
    except KeyboardInterrupt:
        print("\n[ASTRA] Ctrl+C — shutting down cleanly...")

    manager.cleanup()
    keyboard.unhook_all()
    print("[ASTRA] Goodbye.")
    sys.exit(0)


if __name__ == "__main__":
    main()