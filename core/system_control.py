"""
ASTRA — core/system_control.py
Windows system controls: volume, brightness, window management.

GRACEFUL DEGRADATION per capability:
  Volume:     pycaw (COM) → nircmd.exe fallback → disabled
  Brightness: screen-brightness-control → wmic/PowerShell → disabled
  Window:     pywin32 (win32gui) → keyboard shortcuts → disabled

Each method returns (success: bool, message: str) so the executor
can give the user meaningful TTS feedback regardless of backend.

SECURITY:
  - No user-supplied strings reach subprocess
  - Volume/brightness clamped to 0-100 before use
  - Window ops act only on the foreground window
  - subprocess uses shell=False throughout
"""

import subprocess
import os


# ═══════════════════════════════════════════════════════
#  Volume Control
# ═══════════════════════════════════════════════════════

class VolumeController:
    """
    Controls Windows master volume.
    Backend priority: pycaw (COM API) → nircmd.exe → disabled.
    """

    def __init__(self):
        self._volume_interface = None
        self._backend          = "none"
        self._nircmd_path      = None
        self._init_backend()

    def _init_backend(self):
        # Try pycaw first
        try:
            from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
            from comtypes import CLSCTX_ALL
            devices = AudioUtilities.GetSpeakers()
            iface   = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            self._volume_interface = iface.QueryInterface(IAudioEndpointVolume)
            self._backend = "pycaw"
            print("[Volume] Backend: pycaw (COM)")
            return
        except Exception:
            pass

        # Try nircmd
        for path in ["nircmd.exe",
                     r"C:\Program Files\NirSoft\nircmd.exe",
                     r"C:\nircmd\nircmd.exe"]:
            if _cmd_exists(path):
                self._backend    = "nircmd"
                self._nircmd_path = path
                print(f"[Volume] Backend: nircmd ({path})")
                return

        print("[Volume] WARNING: no volume backend. pip install pycaw")
        self._backend = "none"

    # ── Public API ─────────────────────────────────────────────────────

    def get_volume(self):
        """Returns (success, percent 0-100)."""
        if self._backend == "pycaw":
            try:
                return True, round(self._volume_interface.GetMasterVolumeLevelScalar() * 100)
            except Exception:
                pass
        return False, 0

    def set_volume(self, percent):
        """Set master volume to absolute percent (0-100)."""
        percent = max(0, min(100, percent))
        if self._backend == "pycaw":
            try:
                self._volume_interface.SetMasterVolumeLevelScalar(percent / 100, None)
                return True, f"Volume set to {int(percent)} percent."
            except Exception as e:
                return False, f"Volume error: {e}"
        if self._backend == "nircmd":
            val = int(percent / 100 * 65535)
            try:
                subprocess.run([self._nircmd_path, "setsysvolume", str(val)],
                               shell=False, check=True,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return True, f"Volume set to {int(percent)} percent."
            except Exception as e:
                return False, f"nircmd error: {e}"
        return False, "Volume control not available. Install pycaw."

    def adjust_volume(self, delta):
        """Adjust volume by delta percent (positive = up, negative = down)."""
        if self._backend == "pycaw":
            ok, current = self.get_volume()
            if not ok:
                return False, "Could not read current volume."
            return self.set_volume(current + delta)
        if self._backend == "nircmd":
            val = int(abs(delta) / 100 * 65535)
            if delta < 0:
                val = -val
            try:
                subprocess.run([self._nircmd_path, "changesysvolume", str(val)],
                               shell=False, check=True,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                direction = "up" if delta > 0 else "down"
                return True, f"Volume {direction}."
            except Exception as e:
                return False, f"nircmd error: {e}"
        return False, "Volume control not available."

    def toggle_mute(self):
        """Toggle system mute on/off."""
        if self._backend == "pycaw":
            try:
                muted = self._volume_interface.GetMute()
                self._volume_interface.SetMute(not muted, None)
                return True, "Muted." if not muted else "Unmuted."
            except Exception as e:
                return False, f"Mute error: {e}"
        if self._backend == "nircmd":
            try:
                subprocess.run([self._nircmd_path, "mutesysvolume", "2"],
                               shell=False, check=True,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return True, "Volume mute toggled."
            except Exception as e:
                return False, f"nircmd error: {e}"
        return False, "Volume control not available."

    @property
    def available(self):
        return self._backend != "none"


# ═══════════════════════════════════════════════════════
#  Brightness Control
# ═══════════════════════════════════════════════════════

class BrightnessController:
    """
    Controls display brightness.
    Backend priority: screen-brightness-control → wmic/PowerShell → disabled.
    Note: Only works on laptop built-in displays and DDC/CI monitors.
    """

    def __init__(self):
        self._backend = "none"
        self._init_backend()

    def _init_backend(self):
        try:
            import screen_brightness_control as sbc
            self._sbc     = sbc
            self._backend = "sbc"
            print("[Brightness] Backend: screen-brightness-control")
        except ImportError:
            self._backend = "wmic"
            print("[Brightness] Backend: wmic/PowerShell (sbc not installed)")

    def get_brightness(self):
        """Returns (success, percent 0-100)."""
        if self._backend == "sbc":
            try:
                val = self._sbc.get_brightness(display=0)
                return True, val[0] if isinstance(val, list) else val
            except Exception:
                pass
        return False, 50

    def set_brightness(self, percent):
        """Set brightness to absolute percent (0-100)."""
        percent = max(0, min(100, int(percent)))
        if self._backend == "sbc":
            try:
                self._sbc.set_brightness(percent, display=0)
                return True, f"Brightness set to {percent} percent."
            except Exception as e:
                return False, f"Brightness error: {e}"
        if self._backend == "wmic":
            try:
                subprocess.run(
                    ["powershell", "-NoProfile", "-Command",
                     f"(Get-WmiObject -Namespace root/WMI "
                     f"-Class WmiMonitorBrightnessMethods).WmiSetBrightness(1,{percent})"],
                    shell=False, check=True,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
                return True, f"Brightness set to {percent} percent."
            except Exception:
                return False, "Brightness not supported on this display."
        return False, "Brightness control not supported on this system."

    def adjust_brightness(self, delta):
        """Adjust brightness by delta percent."""
        ok, current = self.get_brightness()
        if not ok:
            current = 50
        return self.set_brightness(current + delta)

    @property
    def available(self):
        return self._backend != "none"


# ═══════════════════════════════════════════════════════
#  Window Management
# ═══════════════════════════════════════════════════════

class WindowController:
    """
    Controls the currently focused foreground window.
    Backend priority: pywin32 (win32gui) → keyboard shortcuts.
    Only operates on the foreground window — no fuzzy title matching.
    """

    def __init__(self):
        self._backend  = "none"
        self._win32gui = None
        self._win32con = None
        self._init_backend()

    def _init_backend(self):
        try:
            import win32gui
            import win32con
            self._win32gui = win32gui
            self._win32con = win32con
            self._backend  = "win32"
            print("[Window] Backend: win32gui (pywin32)")
        except ImportError:
            self._backend = "keyboard"
            print("[Window] Backend: keyboard shortcuts (install pywin32 for better control)")

    # ── Public API ─────────────────────────────────────────────────────

    def minimize_window(self):
        if self._backend == "win32":
            try:
                hwnd = self._win32gui.GetForegroundWindow()
                if hwnd:
                    self._win32gui.ShowWindow(hwnd, self._win32con.SW_MINIMIZE)
                    return True, "Window minimized."
                return False, "No foreground window."
            except Exception as e:
                return False, f"Window error: {e}"
        _send_keys("win", "down")
        return True, "Window minimized."

    def maximize_window(self):
        if self._backend == "win32":
            try:
                import win32con
                hwnd = self._win32gui.GetForegroundWindow()
                if hwnd:
                    placement = self._win32gui.GetWindowPlacement(hwnd)
                    if placement[1] == win32con.SW_SHOWMAXIMIZED:
                        self._win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
                        return True, "Window restored."
                    else:
                        self._win32gui.ShowWindow(hwnd, win32con.SW_MAXIMIZE)
                        return True, "Window maximized."
                return False, "No foreground window."
            except Exception as e:
                return False, f"Window error: {e}"
        _send_keys("win", "up")
        return True, "Window maximized."

    def close_window(self):
        """Sends WM_CLOSE — lets the app handle save dialogs safely."""
        if self._backend == "win32":
            try:
                hwnd = self._win32gui.GetForegroundWindow()
                if hwnd:
                    self._win32gui.PostMessage(hwnd, self._win32con.WM_CLOSE, 0, 0)
                    return True, "Window closed."
                return False, "No foreground window."
            except Exception as e:
                return False, f"Window error: {e}"
        _send_keys("alt", "f4")
        return True, "Window closed."

    def switch_window(self):
        """Open the Alt+Tab switcher."""
        _send_keys("alt", "tab")
        return True, "Switching windows."

    def snap_left(self):
        """Snap foreground window to left half (Win+Left)."""
        _send_keys("win", "left")
        return True, "Window snapped left."

    def snap_right(self):
        """Snap foreground window to right half (Win+Right)."""
        _send_keys("win", "right")
        return True, "Window snapped right."

    def show_desktop(self):
        """Minimize all windows to show desktop (Win+D)."""
        _send_keys("win", "d")
        return True, "Showing desktop."

    @property
    def available(self):
        return self._backend != "none"


# ═══════════════════════════════════════════════════════
#  Unified Facade
# ═══════════════════════════════════════════════════════

class SystemController:
    """
    Single entry point for all system control.
    Instantiate once; pass to CommandExecutor.

    Usage:
        sc = SystemController()
        sc.volume.adjust_volume(+10)
        sc.brightness.set_brightness(70)
        sc.window.minimize_window()
    """

    def __init__(self):
        print("[SystemControl] Initializing...")
        self.volume     = VolumeController()
        self.brightness = BrightnessController()
        self.window     = WindowController()
        print("[SystemControl] Ready.")

    def status(self) -> str:
        v = "OK" if self.volume.available     else "unavailable (pip install pycaw)"
        b = "OK" if self.brightness.available else "unavailable (laptop/DDC only)"
        w = "OK" if self.window.available     else "unavailable"
        return (
            f"  Volume     : {v}\n"
            f"  Brightness : {b}\n"
            f"  Window     : {w}"
        )


# ═══════════════════════════════════════════════════════
#  Helpers
# ═══════════════════════════════════════════════════════

def _cmd_exists(cmd: str) -> bool:
    try:
        subprocess.run([cmd], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except (FileNotFoundError, OSError):
        return False


def _send_keys(*keys):
    """Send keyboard shortcut via the keyboard library (fallback for window ops)."""
    try:
        import keyboard as kb
        kb.send("+".join(keys))
    except Exception as e:
        print(f"[Window] Keyboard shortcut failed: {e}")