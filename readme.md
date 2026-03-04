# ASTRA — Offline Privacy-First Windows AI Assistant
## Phase 1: State Machine + Microphone Listener

---

### Quick Start

```bash
# 1. Install dependencies (run as Administrator for hotkeys)
pip install -r requirements.txt

# PyAudio on Windows (if pip install fails):
pip install pipwin
pipwin install pyaudio

# 2. Run ASTRA (as Administrator for global hotkeys)
python main.py
```

---

### Controls

| Key     | Action                        |
|---------|-------------------------------|
| `Ctrl+F`| Enter 🟡 LISTENING mode        |
| `F`     | Hard kill → 🔴 OFF (any state) |
| `Ctrl+C`| Clean shutdown from terminal   |

---

### Phase 1 Behaviour

- **OFF (🔴)**: Microphone is fully closed. Zero audio capture.
- **LISTENING (🟡)**: Mic opens, prints real-time RMS level bar to terminal.
- **ACTIVE (🔵)**: Not triggered yet (Phase 2 adds "Astra start" wake phrase).

---

### Project Structure

```
astra/
├── core/
│   ├── listener.py       # Mic stream start/stop + RMS computation
│   ├── snap_detector.py  # (Phase 3 stub)
│   ├── speech.py         # (Phase 2 stub — Vosk STT)
│   ├── intent.py         # (Phase 2 stub — command parsing)
│   └── executor.py       # (Phase 2 stub — OS execution)
├── config/
│   └── settings.yaml     # All local config
├── main.py               # State machine + hotkey control
└── requirements.txt
```

---

### Privacy Guarantees (Phase 1)

- No network calls of any kind.
- Microphone device is released by the OS when in OFF state.
- No audio is written to disk.
- No telemetry, no logging outside the terminal.

************************************************************************************************************
************************************************************************************************************
************************************************************************************************************

# ASTRA — Setup & Installation Guide
## Phase 2: Vosk STT + pyttsx3 TTS + Commands

---

## Prerequisites

- **Windows 10 or 11** (64-bit)
- **Python 3.10+** — https://python.org (check "Add to PATH" during install)
- **A working microphone**
- **Your Vosk model:** `vosk-model-en-us-0.22` (you already have this ✓)

---

## Step 1 — Place the Vosk Model

Create the `models/` folder inside `astra/` and put your model there:

```
astra/
└── models/
    └── vosk-model-en-us-0.22/   ← your model goes here
        ├── am/
        ├── conf/
        ├── graph/
        ├── ivector/
        └── ...
```

The folder must be named **exactly** `vosk-model-en-us-0.22`.

---

## Step 2 — Install Python Dependencies

Open **Command Prompt or PowerShell** in the `astra/` folder and run:

```bash
pip install vosk pyttsx3 keyboard PyYAML
```

### PyAudio (Windows — often needs special handling)

Try this first:
```bash
pip install pyaudio
```

If it fails (common on Windows), use one of these alternatives:

**Option A — pipwin:**
```bash
pip install pipwin
pipwin install pyaudio
```

**Option B — pre-built wheel:**
Download the `.whl` for your Python version from:
https://www.lfd.uci.edu/~gohlke/pythonlibs/#pyaudio

Then install:
```bash
pip install PyAudio-0.2.14-cp311-cp311-win_amd64.whl
```
(replace filename with the one you downloaded)

---

## Step 3 — Run ASTRA

**Important:** Right-click `run.bat` → **"Run as administrator"**

This is required for the global `F` and `Ctrl+F` hotkeys to capture keyboard input system-wide.

Or from an elevated terminal:
```bash
python main.py
```

---

## Step 4 — Using ASTRA

| Action | How |
|--------|-----|
| Enter listening mode | Press **Ctrl+F** |
| Wake ASTRA | Say **"Astra start"** |
| Open an app | Say **"Open Firefox"** / **"Launch Notepad"** |
| Shut down PC | Say **"Shutdown"** or snap your fingers |
| Return to listening | Say **"Astra stop"** |
| Kill everything | Press **F** (from any state) |
| Exit ASTRA | Press **Ctrl+C** in the terminal |

---

## Supported App Commands (examples)

```
"Open Firefox"         "Launch Chrome"        "Open Edge"
"Open Notepad"         "Open Calculator"      "Open Paint"
"Open File Explorer"   "Open Task Manager"    "Open Spotify"
"Open VS Code"         "Open Command Prompt"  "Open PowerShell"
"Open Word"            "Open Excel"           "Open Teams"
```

To add more apps, edit `APP_MAP` in `core/executor.py`.

---

## Troubleshooting

| Problem | Fix |
|---------|-----|
| Hotkeys not working | Run as Administrator |
| `vosk` ImportError | `pip install vosk` |
| `pyaudio` install fails | Use pipwin or pre-built wheel (see Step 2) |
| Model not found error | Check folder name is exactly `vosk-model-en-us-0.22` |
| No TTS audio | `pip install pyttsx3`; check Windows SAPI voices in Control Panel |
| Snap not triggering | Snap louder; or lower `rms_threshold` in `config/settings.yaml` |
| Snap triggering too easily | Raise `rms_threshold` in `config/settings.yaml` |

---

## Tuning the Snap Detector

Edit `config/settings.yaml`:

```yaml
snap_detector:
  rms_threshold: 4000      # Raise if false triggers; lower if not detecting
  transient_window_ms: 80  # Max ms a snap spike may last
  debounce_ms: 800         # Min ms between two snaps
```

---

## Privacy Verification

ASTRA makes **zero network calls**. You can verify this with:

```bash
# Windows — check active connections while ASTRA runs
netstat -b
```

ASTRA's process will show **no established connections**.

---

## Project Structure

```
astra/
├── core/
│   ├── listener.py       ← Mic stream (PyAudio, 16kHz mono int16)
│   ├── speech.py         ← Offline STT (Vosk, queue-based pipeline)
│   ├── tts.py            ← Offline TTS (pyttsx3 / Windows SAPI)
│   ├── intent.py         ← Rule-based command parser
│   ├── executor.py       ← Safe whitelisted OS execution layer
│   └── snap_detector.py  ← Amplitude transient snap detector
├── config/
│   └── settings.yaml     ← All local configuration
├── models/
│   └── vosk-model-en-us-0.22/   ← Your Vosk model (place here)
├── main.py               ← State machine + subsystem hub
├── run.bat               ← Windows launcher (run as Admin)
└── requirements.txt
```

************************************************************************************************************
************************************************************************************************************************************************************************************************************************

# ASTRA — Setup & Installation Guide
## Phase 3: System Control + Tray Icon + Snap Calibrator

---

## Prerequisites

- **Windows 10 or 11** (64-bit)
- **Python 3.10+** — https://python.org (check "Add to PATH")
- **Working microphone**
- **Vosk model:** `vosk-model-en-us-0.22` (place in `astra/models/`)
- **Run as Administrator** (required for global hotkeys)

---

## Step 1 — Place the Vosk Model

```
astra/
└── models/
    └── vosk-model-en-us-0.22/    ← extract your downloaded zip here
        ├── am/
        ├── conf/
        ├── graph/
        └── ivector/
```

---

## Step 2 — Install Dependencies

```bash
# Core (required)
pip install vosk pyttsx3 keyboard PyYAML

# PyAudio (try this first)
pip install pyaudio

# PyAudio (if above fails — common on Windows)
pip install pipwin
pipwin install pyaudio

# Phase 3 extras (install all for full functionality)
pip install pycaw                      # Volume control
pip install screen-brightness-control  # Brightness (laptop only)
pip install pywin32                    # Window management
pip install pystray pillow             # System tray icon

# pywin32 requires one extra post-install step:
python -m pywin32_postinstall -install
```

---

## Step 3 — Calibrate Snap Detector (Recommended)

Run the calibration tool **before** starting ASTRA:

```bash
# Option A: batch file
calibrate.bat

# Option B: direct
python -m core.snap_calibrator
```

This measures your room's ambient noise and your snap strength, then
saves an optimal `rms_threshold` to `config/settings.yaml`.

---

## Step 4 — Run ASTRA

Right-click `run.bat` → **Run as administrator**

Or from an elevated terminal:
```bash
python main.py
```

---

## Controls

| Action | How |
|--------|-----|
| Enter listening mode | Press **Ctrl+F** or tray → "Start Listening" |
| Wake ASTRA | Say **"Astra start"** |
| Return to listening | Say **"Astra stop"** |
| Kill everything | Press **F** |
| Exit ASTRA | Press **Ctrl+C** or tray → "Exit ASTRA" |

---

## Voice Commands — Full Reference

### App Launch
```
"Open Firefox"           "Launch Chrome"         "Open Notepad"
"Open Calculator"        "Open VS Code"          "Open Spotify"
"Open File Explorer"     "Open Task Manager"     "Open PowerShell"
```

### Volume Control
```
"Volume up"              "Volume down"           "Mute"
"Unmute"                 "Volume way up"         "Volume way down"
"Set volume to 70"       "Volume to fifty"       "Louder" / "Quieter"
```

### Brightness Control
```
"Brightness up"          "Brightness down"       "Brighter" / "Dimmer"
"Set brightness to 80"   "Dim the screen"
```
> Note: Brightness works on laptop built-in displays. Desktop PCs may not be supported.

### Window Management
```
"Minimize"               "Maximize"              "Close window"
"Snap left"              "Snap right"            "Switch windows"
"Show desktop"           "Full screen"
```

### System
```
"Shutdown"   → asks for verbal confirmation ("yes" / "no")
*snap*       → triggers same shutdown confirmation
```

---

## System Tray Icon

ASTRA adds a coloured dot to your system tray:

| Colour | State |
|--------|-------|
| 🔴 Red | OFF — microphone closed |
| 🟡 Amber | LISTENING — waiting for "Astra start" |
| 🔵 Blue | ACTIVE — processing commands |

Right-click the tray icon for quick actions including launching the calibrator.

---

## Tuning the Snap Detector

If snaps are mis-detected, edit `config/settings.yaml`:

```yaml
snap_detector:
  rms_threshold: 4000      # Raise if false triggers; lower if not detecting
  transient_window_ms: 80  # Max duration of a valid snap spike in ms
  debounce_ms: 800         # Min gap between two detections
```

Or re-run `calibrate.bat` to let ASTRA measure automatically.

---

## Troubleshooting

| Problem | Fix |
|---------|-----|
| Hotkeys not working | Run as Administrator |
| Tray icon missing | `pip install pystray pillow` |
| Volume control fails | `pip install pycaw` |
| Brightness not supported | Only works on laptop displays |
| Window commands not working | `pip install pywin32` then run post-install |
| Snap triggering on speech | Run calibration or raise `rms_threshold` |
| Snap never triggers | Run calibration or lower `rms_threshold` |

---

## Project Structure

```
astra/
├── core/
│   ├── listener.py          ← Mic stream (PyAudio, 16kHz/mono/int16)
│   ├── speech.py            ← Offline STT (Vosk, queue pipeline)
│   ├── tts.py               ← Offline TTS (pyttsx3 / SAPI)
│   ├── intent.py            ← Rule-based command parser (Phase 3 expanded)
│   ├── executor.py          ← Safe whitelisted OS execution layer
│   ├── snap_detector.py     ← Amplitude transient snap detection
│   ├── snap_calibrator.py   ← Interactive calibration tool  [NEW]
│   ├── system_control.py    ← Volume / brightness / window  [NEW]
│   └── tray.py              ← System tray icon              [NEW]
├── config/
│   └── settings.yaml        ← All local configuration
├── models/
│   └── vosk-model-en-us-0.22/
├── main.py                  ← State machine + integration hub (v0.3)
├── run.bat                  ← Windows launcher (run as Admin)
├── calibrate.bat            ← Snap calibration launcher     [NEW]
└── requirements.txt
```