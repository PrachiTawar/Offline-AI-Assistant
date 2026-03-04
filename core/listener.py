"""
ASTRA — core/listener.py
Microphone stream controller with TTS gate integration.

RESPONSIBILITY:
    Open/close the PyAudio input stream.
    Deliver (rms, raw_chunk) to the state manager on every audio frame.
    DROP frames silently while the TTSGate is closed (ASTRA speaking).

AUDIO PARAMETERS:
    16 kHz / mono / int16  —  matches Vosk model requirements exactly.
    1024 samples / chunk   =  ~64 ms per frame at 16 kHz.

WHY DROP FRAMES IN THE LISTENER (NOT IN THE CALLBACK):
    Dropping here means the audio thread never even calls _on_audio_frame
    during TTS — zero wasted CPU, and RMS is never computed on TTS audio.
"""

import threading
import struct
import math

import pyaudio

from core.tts_gate import TTSGate

SAMPLE_RATE   = 16000
CHANNELS      = 1
FORMAT        = pyaudio.paInt16
CHUNK_SAMPLES = 1024


class MicrophoneListener:
    """
    Manages a single PyAudio input stream.

    Automatically drops audio frames while TTSGate.is_blocked is True
    so ASTRA's own TTS output never reaches the Vosk recognizer.

    audio_callback signature: callable(rms: float, raw_chunk: bytes)
    """

    def __init__(self, gate: TTSGate, audio_callback):
        """
        Args:
            gate:           TTSGate shared with TTSEngine.
            audio_callback: Called with (rms, raw_chunk) on every live frame.
                            Must be fast and non-blocking.
        """
        self._gate     = gate
        self._callback = audio_callback
        self._pa       = pyaudio.PyAudio()
        self._stream   = None
        self._thread   = None
        self._running  = threading.Event()

    def start(self):
        """Open mic and start reader thread."""
        if self._running.is_set():
            print("[Listener] Already running.")
            return

        try:
            self._stream = self._pa.open(
                rate              = SAMPLE_RATE,
                channels          = CHANNELS,
                format            = FORMAT,
                input             = True,
                frames_per_buffer = CHUNK_SAMPLES,
            )
        except OSError as e:
            print(f"[Listener] ERROR: Cannot open mic: {e}")
            print("           Check mic is connected and not in use.")
            return

        self._running.set()
        self._thread = threading.Thread(
            target=self._read_loop,
            name="astra-mic",
            daemon=True,
        )
        self._thread.start()
        print("[Listener] Mic open — 16 kHz / mono / int16.")

    def stop(self):
        """Stop reader thread and release mic to OS."""
        if not self._running.is_set():
            return
        self._running.clear()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        if self._stream:
            try:
                self._stream.stop_stream()
                self._stream.close()
            except Exception:
                pass
            self._stream = None
        print("[Listener] Mic closed — no audio capture.")

    def _read_loop(self):
        """
        Blocking read loop on the mic reader thread.

        Gate check is FIRST — O(1) boolean. If TTS is speaking,
        frame is dropped before RMS is computed. Vosk never sees it.
        """
        while self._running.is_set():
            try:
                raw = self._stream.read(CHUNK_SAMPLES, exception_on_overflow=False)
            except OSError as e:
                print(f"\n[Listener] Stream error: {e}")
                break

            # ── TTS GATE: drop frame if ASTRA is speaking ──────────────
            if self._gate.is_blocked:
                continue

            rms = self._compute_rms(raw)
            self._callback(rms, raw)

    @staticmethod
    def _compute_rms(raw: bytes) -> float:
        """RMS amplitude of int16 PCM buffer. Returns float in [0, ~32768]."""
        count = len(raw) // 2
        if count == 0:
            return 0.0
        samples = struct.unpack(f"{count}h", raw)
        return math.sqrt(sum(s * s for s in samples) / count)

    def __del__(self):
        try:
            self._pa.terminate()
        except Exception:
            pass