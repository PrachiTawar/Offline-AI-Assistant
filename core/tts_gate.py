"""
ASTRA — core/tts_gate.py
TTS Echo Gate — prevents ASTRA from hearing its own voice.

THE PROBLEM:
    ASTRA speaks "Activated. Ready for commands."
    Mic is open → Vosk hears it → transcribes it → hits intent parser
    Parser returns unknown → "I didn't catch that." → Vosk hears that too
    → infinite feedback loop.  This is the #1 production bug in voice
    assistants and 100% preventable with a gate.

THE FIX:
    A shared threading.Event flag. TTS worker closes it before speaking,
    opens it after speaking + cooldown. Mic reader drops every frame
    while closed. Vosk never sees TTS audio.

    TTS worker thread         Mic reader thread  (~15 frames/sec)
    ─────────────────         ──────────────────────────────────
    gate.close()  ─────────▶  is_blocked = True
    engine.say()              frames DROPPED silently
    runAndWait()              (Vosk never receives them)
    sleep(cooldown)
    gate.open()   ─────────▶  is_blocked = False
                              frames flow to Vosk again

THREAD SAFETY:
    threading.Event.set/clear/is_set are atomic under the GIL.
    No additional locking needed. Gate check on hot audio path is O(1).
"""

import threading


class TTSGate:
    """
    Shared boolean gate between the TTS worker and mic reader threads.

    TTS worker usage:
        gate.close()
        engine.say(text)
        engine.runAndWait()
        time.sleep(gate.cooldown_seconds)
        gate.open()

    Mic reader usage:
        if gate.is_blocked:
            continue   # drop frame, Vosk never sees it
    """

    def __init__(self, cooldown_ms: int = 400):
        """
        Args:
            cooldown_ms: Extra ms of silence to discard AFTER TTS stops.
                         Absorbs room reverb / echo tail.
                         400 ms works for most indoor rooms.
                         Raise to 600 ms in echoey spaces.
        """
        self._speaking   = threading.Event()   # set = gate CLOSED
        self.cooldown_ms = cooldown_ms

    def close(self):
        """Close gate. Call immediately BEFORE TTS speaks."""
        self._speaking.set()

    def open(self):
        """Open gate. Call AFTER TTS finishes + cooldown sleep."""
        self._speaking.clear()

    def force_open(self):
        """Force gate open unconditionally. Use on hard kill / cleanup."""
        self._speaking.clear()

    @property
    def is_blocked(self) -> bool:
        """True → drop this audio frame. O(1), safe on hot path."""
        return self._speaking.is_set()

    @property
    def cooldown_seconds(self) -> float:
        """Cooldown as seconds for time.sleep()."""
        return self.cooldown_ms / 1000.0