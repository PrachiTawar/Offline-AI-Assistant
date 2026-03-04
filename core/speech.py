"""
ASTRA — core/speech.py
Offline Speech-to-Text via Vosk / KaldiRecognizer.

PIPELINE — QUEUE-BASED DECOUPLING:
    MicListener thread → [AudioQueue] → Vosk worker thread → on_transcript()

    - Mic reader never blocks on STT computation
    - KaldiRecognizer is NOT thread-safe; lives exclusively on worker thread
    - Queue absorbs bursts; overflow evicts oldest frame

VOSK RESULT HANDLING:
    AcceptWaveform() → True  = speech pause, final result → fire callback
                    → False = ongoing speech, partial → IGNORED
    Partials ignored to prevent mid-word false triggers.

RESET:
    Call reset() on every state transition to flush Vosk's internal buffer.
    Prevents "astra start" audio bleeding into ACTIVE command parsing.
    reset() is async — posts sentinel so Reset() runs on the worker thread.

MODEL:
    vosk-model-en-us-0.22 (~1.8 GB, high accuracy)
    Place at: astra/models/vosk-model-en-us-0.22/
    Download: https://alphacephei.com/vosk/models
"""

import threading
import queue
import json
import os

QUEUE_MAXSIZE    = 60       # ~3.8 seconds of audio buffering
VOSK_SAMPLE_RATE = 16000    # Must match MicrophoneListener.SAMPLE_RATE

_SENTINEL_STOP  = None      # Exit worker thread
_SENTINEL_RESET = "RESET"   # Call KaldiRecognizer.Reset() on worker thread


class SpeechRecognizer:
    """
    Continuous offline speech recognizer using Vosk.

    Usage:
        stt = SpeechRecognizer("models/vosk-model-en-us-0.22", callback)
        stt.start()
        stt.feed(raw_bytes)   # from mic reader, ~15x/sec
        stt.reset()           # on every state transition
        stt.stop()
    """

    def __init__(self, model_path: str, on_transcript):
        self._model_path    = model_path
        self._on_transcript = on_transcript
        self._audio_queue   = queue.Queue(maxsize=QUEUE_MAXSIZE)
        self._running       = threading.Event()
        self._worker_thread = None
        self._available     = False
        self._model         = None
        self._recognizer    = None
        self._load_model()

    def feed(self, raw_chunk: bytes):
        """Enqueue raw PCM audio. Non-blocking. Called from mic reader thread."""
        if not self._available or not self._running.is_set():
            return
        try:
            self._audio_queue.put_nowait(raw_chunk)
        except queue.Full:
            try:
                self._audio_queue.get_nowait()
                self._audio_queue.put_nowait(raw_chunk)
            except queue.Empty:
                pass

    def start(self):
        """Start Vosk worker thread."""
        if not self._available:
            print("[Speech] Cannot start — model not loaded.")
            return
        if self._running.is_set():
            return
        self._running.set()
        self._worker_thread = threading.Thread(
            target=self._vosk_worker,
            name="astra-vosk",
            daemon=True,
        )
        self._worker_thread.start()
        print("[Speech] Vosk STT worker started.")

    def stop(self):
        """Stop Vosk worker thread cleanly."""
        if not self._running.is_set():
            return
        self._running.clear()
        self._audio_queue.put(_SENTINEL_STOP)
        if self._worker_thread and self._worker_thread.is_alive():
            self._worker_thread.join(timeout=3.0)
        self._drain()
        print("[Speech] Vosk STT worker stopped.")

    def reset(self):
        """
        Flush Vosk's audio buffer asynchronously.
        Always call on state transitions (LISTENING→ACTIVE, ACTIVE→LISTENING).
        """
        if self._available and self._running.is_set():
            try:
                self._audio_queue.put_nowait(_SENTINEL_RESET)
            except queue.Full:
                pass

    @property
    def available(self) -> bool:
        return self._available

    def _load_model(self):
        try:
            from vosk import Model, KaldiRecognizer, SetLogLevel
        except ImportError:
            print("[Speech] 'vosk' not installed. Run: pip install vosk")
            return

        if not os.path.isdir(self._model_path):
            print(f"[Speech] Model not found: '{self._model_path}'")
            print("         Download: https://alphacephei.com/vosk/models")
            print("         Extract to: astra/models/vosk-model-en-us-0.22/")
            return

        try:
            SetLogLevel(-1)
            print(f"[Speech] Loading Vosk model '{self._model_path}' ...")
            self._model      = Model(self._model_path)
            self._recognizer = KaldiRecognizer(self._model, float(VOSK_SAMPLE_RATE))
            self._available  = True
            print("[Speech] Vosk model ready.")
        except Exception as e:
            print(f"[Speech] Model load failed: {e}")

    def _vosk_worker(self):
        """
        Processes audio queue on dedicated thread.
        KaldiRecognizer ONLY accessed here — never from other threads.
        """
        rec = self._recognizer

        while self._running.is_set():
            try:
                chunk = self._audio_queue.get(timeout=0.5)
            except queue.Empty:
                continue

            if chunk is _SENTINEL_STOP:
                break

            if chunk == _SENTINEL_RESET:
                rec.Reset()
                continue

            if rec.AcceptWaveform(chunk):
                result = json.loads(rec.Result())
                text   = result.get("text", "").strip()
                if text:
                    self._on_transcript(text)
            # Partials (False branch) intentionally ignored

        # Emit any buffered audio remaining at shutdown
        try:
            final = json.loads(rec.FinalResult())
            text  = final.get("text", "").strip()
            if text:
                self._on_transcript(text)
        except Exception:
            pass

    def _drain(self):
        while not self._audio_queue.empty():
            try:
                self._audio_queue.get_nowait()
            except queue.Empty:
                break