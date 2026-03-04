"""
ASTRA — core/tts.py
Offline Text-to-Speech (pyttsx3 / Windows SAPI) with echo prevention.

KEY DESIGN DECISIONS:
  1. DEDICATED WORKER THREAD — pyttsx3.runAndWait() blocks until done.
     Never call it from the audio callback or state manager thread.
  2. GATE INTEGRATION — gate.close() before speaking, gate.open() after
     cooldown. This is the ONLY place gate state is written.
  3. ENGINE ON WORKER THREAD — pyttsx3 + SAPI not thread-safe.
     Engine created inside _tts_worker(), never in __init__.
  4. NON-BLOCKING speak() — enqueues and returns immediately.
  5. GRACEFUL DEGRADATION — if pyttsx3 fails, prints to terminal.
  6. INTERRUPT ON KILL — drains queue + force-opens gate instantly.
"""

import threading
import queue
import time

from core.tts_gate import TTSGate

_STOP  = "__STOP__"    # sentinel: exit worker thread
_CLEAR = "__CLEAR__"   # sentinel: drain queue + open gate, stay alive


class TTSEngine:
    """
    Non-blocking offline TTS engine with built-in echo prevention gate.

    Usage:
        gate = TTSGate(cooldown_ms=400)
        tts  = TTSEngine(gate=gate, rate=175, volume=1.0)
        tts.start()
        tts.speak("Hello, I am ASTRA.")
        tts.stop()
    """

    def __init__(
        self,
        gate:        TTSGate,
        rate:        int   = 175,
        volume:      float = 1.0,
        voice_index: int   = 0,
    ):
        """
        Args:
            gate:        TTSGate shared with MicrophoneListener.
            rate:        Words per minute (pyttsx3 default ~200).
            volume:      0.0 – 1.0.
            voice_index: Index into SAPI5 voice list (0 = first English).
        """
        self._gate        = gate
        self._rate        = rate
        self._volume      = volume
        self._voice_index = voice_index
        self._queue       = queue.Queue()
        self._thread      = None
        self._running     = threading.Event()
        self._available   = False

    # ── Public interface ───────────────────────────────────────────────

    def start(self):
        """Start TTS worker thread. Safe to call multiple times."""
        if self._running.is_set():
            return
        self._running.set()
        self._thread = threading.Thread(
            target=self._tts_worker,
            name="astra-tts",
            daemon=True,
        )
        self._thread.start()

    def stop(self):
        """Stop TTS worker and discard pending speech."""
        if not self._running.is_set():
            return
        self._running.clear()
        self._gate.force_open()
        self._queue.put(_STOP)
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=4.0)

    def speak(self, text: str):
        """
        Queue text for speech. Non-blocking — returns immediately.
        Also echoes to terminal for debug visibility.
        """
        if not text:
            return
        print(f"\n[ASTRA] {text}")
        self._queue.put(text)

    def interrupt(self):
        """
        Stop speaking immediately. Clear queue. Force-open gate.
        Called by go_off() — the hard kill path.
        Gate is never left stuck closed after this call.
        """
        while not self._queue.empty():
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break
        self._queue.put(_CLEAR)
        self._gate.force_open()

    @property
    def available(self) -> bool:
        """True if pyttsx3 initialized successfully."""
        return self._available

    # ── Worker thread ──────────────────────────────────────────────────

    def _tts_worker(self):
        """
        Owns the pyttsx3 engine. Speaks queued items one by one.

        Gate lifecycle per utterance:
            gate.close()        — mic frames blocked
            engine.say(text)
            engine.runAndWait() — blocks until audio finishes
            sleep(cooldown)     — absorb room echo
            gate.open()         — mic frames unblocked
        """
        engine = self._init_engine()

        while self._running.is_set():
            try:
                item = self._queue.get(timeout=0.5)
            except queue.Empty:
                continue

            if item == _STOP:
                break

            if item == _CLEAR:
                while not self._queue.empty():
                    try:
                        self._queue.get_nowait()
                    except queue.Empty:
                        break
                self._gate.open()
                continue

            # Text item — speak it with gate protection
            if engine is None:
                continue  # no audio; text already printed in speak()

            self._gate.close()
            try:
                engine.say(item)
                engine.runAndWait()
            except Exception as e:
                print(f"[TTS] Speech error: {e}")
            finally:
                # Always re-open gate even if speech threw an exception.
                time.sleep(self._gate.cooldown_seconds)
                self._gate.open()

        # Cleanup
        self._gate.force_open()
        if engine:
            try:
                engine.stop()
            except Exception:
                pass

    def _init_engine(self):
        """
        Initialize pyttsx3 on the worker thread.
        Returns engine on success, None on failure (graceful degradation).
        """
        try:
            import pyttsx3
        except ImportError:
            print("[TTS] 'pyttsx3' not installed. Run: pip install pyttsx3")
            print("      Speech will be text-only.")
            return None

        try:
            engine = pyttsx3.init()
            engine.setProperty("rate",   self._rate)
            engine.setProperty("volume", self._volume)

            voices = engine.getProperty("voices")
            if voices and self._voice_index < len(voices):
                engine.setProperty("voice", voices[self._voice_index].id)
                print(f"[TTS] Voice: {voices[self._voice_index].name}")
            else:
                print("[TTS] Using default system voice.")

            self._available = True
            print(f"[TTS] Ready — {self._rate} wpm, vol {self._volume}")
            return engine

        except Exception as e:
            print(f"[TTS] Failed to initialize pyttsx3: {e}")
            print("      Speech will be text-only.")
            return None