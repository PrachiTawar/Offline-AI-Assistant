"""
ASTRA — core/tray.py
System tray icon with real-time state indicator.

PURPOSE:
  - Coloured circle icon shows OFF / LISTENING / ACTIVE state
  - Right-click menu: Start Listening, Turn Off, Exit ASTRA
  - No .ico files needed — Pillow generates icons at runtime
  - Degrades gracefully if pystray or Pillow not installed

DESIGN:
  pystray.Icon.run() is blocking. Runs on a dedicated daemon thread
  so it never blocks ASTRA's main loop.
  update_state() is thread-safe — just swaps icon image and tooltip.

ICON COLOURS:
  OFF       → red    #E53935
  LISTENING → amber  #FFB300
  ACTIVE    → blue   #1E88E5
"""

import threading

STATE_OFF       = 0
STATE_LISTENING = 1
STATE_ACTIVE    = 2

_STATE_META = {
    STATE_OFF:       ("#E53935", "ASTRA — OFF"),
    STATE_LISTENING: ("#FFB300", "ASTRA — Listening…"),
    STATE_ACTIVE:    ("#1E88E5", "ASTRA — Active"),
}

_ICON_SIZE = 64


def _make_icon(colour: str):
    """Generate a filled-circle PIL Image. Returns None if Pillow missing."""
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        return None
    img  = Image.new("RGBA", (_ICON_SIZE, _ICON_SIZE), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    pad  = 4
    draw.ellipse(
        [pad, pad, _ICON_SIZE - pad, _ICON_SIZE - pad],
        fill=colour, outline="white", width=3,
    )
    return img


class TrayIcon:
    """
    System tray icon for ASTRA.

    Usage:
        tray = TrayIcon(callbacks={
            "go_listening": manager.go_listening,
            "go_off":       lambda: manager.go_off("tray"),
            "exit":         exit_fn,
        })
        tray.start()
        tray.update_state(STATE_ACTIVE)
        tray.stop()
    """

    def __init__(self, callbacks: dict):
        self._callbacks     = callbacks
        self._icon          = None
        self._thread        = None
        self._available     = False
        self._current_state = STATE_OFF

    def start(self):
        """Launch tray icon on a background daemon thread."""
        if not self._imports_ok():
            print("[Tray] pystray/Pillow not installed — tray disabled.")
            print("       pip install pystray pillow")
            return
        self._thread = threading.Thread(
            target=self._run_tray,
            name="astra-tray",
            daemon=True,
        )
        self._thread.start()

    def stop(self):
        """Remove tray icon."""
        if self._icon:
            try:
                self._icon.stop()
            except Exception:
                pass

    def update_state(self, new_state: int):
        """Update icon colour and tooltip. Thread-safe."""
        self._current_state = new_state
        if not self._available or self._icon is None:
            return
        colour, tooltip = _STATE_META.get(new_state, ("#9E9E9E", "ASTRA"))
        img = _make_icon(colour)
        if img is None:
            return
        try:
            self._icon.icon  = img
            self._icon.title = tooltip
        except Exception:
            pass

    def _imports_ok(self) -> bool:
        try:
            import pystray
            from PIL import Image
            return True
        except ImportError:
            return False

    def _run_tray(self):
        try:
            import pystray
        except ImportError:
            return

        colour, tooltip = _STATE_META[STATE_OFF]
        img = _make_icon(colour)
        if img is None:
            return

        menu = pystray.Menu(
            pystray.MenuItem("▶  Start Listening (Ctrl+F)", self._on_start_listening),
            pystray.MenuItem("⏹  Turn Off (F)",             self._on_go_off),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("✕  Exit ASTRA",               self._on_exit),
        )

        self._icon = pystray.Icon(
            name="ASTRA", icon=img, title=tooltip, menu=menu,
        )
        self._available = True
        print("[Tray] System tray icon active.")
        self._icon.run()   # blocks until stop() called

    def _on_start_listening(self, icon, item):
        fn = self._callbacks.get("go_listening")
        if fn:
            fn()

    def _on_go_off(self, icon, item):
        fn = self._callbacks.get("go_off")
        if fn:
            fn()

    def _on_exit(self, icon, item):
        fn = self._callbacks.get("exit")
        if fn:
            fn()