"""
ASTRA — core/extractor.py
Command Extraction Layer — strips preamble and Vosk noise before parsing.

HANDLES:
  "the open chrome the open chrome"  → "open chrome"   (Vosk repeat)
  "okay astra open firefox"          → "open firefox"   (preamble)
  "hey please volume up"             → "volume up"      (preamble)
  "astra stop"                       → "astra stop"     (preserved)
  "open paint"                       → "open paint"     (unchanged)
"""


# Words that appear before commands but carry no meaning.
# Stripped from the LEADING edge only.
PREAMBLE_WORDS = frozenset({
    "okay", "ok", "hey", "hi", "hello", "please", "astra",
    "can", "you", "could", "would", "i", "want", "to", "just",
    "go", "ahead", "and", "now", "also", "then", "will", "shall",
    "the", "a", "an", "my", "for", "me", "right", "yeah", "yep",
    "so", "well", "um", "uh",
})

# When we hit one of these words, slice the transcript from here onward.
COMMAND_ANCHORS = frozenset({
    "open", "launch", "start", "run", "load", "bring", "pull",
    "close", "minimize", "minimise", "maximize", "maximise",
    "switch", "show", "hide", "snap", "move",
    "volume", "mute", "unmute", "louder", "quieter", "silence",
    "brightness", "brighter", "dimmer", "dim",
    "shutdown", "shut", "power", "restart", "reboot",
    "astra",
    "set", "increase", "decrease", "raise", "lower", "turn",
})

# Open verbs used to detect Vosk repetition mid-transcript
_OPEN_VERBS = frozenset({
    "open", "launch", "start", "run", "load",
})


def extract_command(transcript: str) -> str:
    """
    Strip preamble and repeated Vosk patterns, return the clean command.

    Algorithm:
      1. Lowercase + strip.
      2. If a verb appears a SECOND time mid-transcript (Vosk echo repeat),
         cut off everything from the second occurrence onward, then take
         from the first verb. e.g. "open chrome the open chrome" → "open chrome"
      3. Strip leading PREAMBLE_WORDS.
      4. Find first COMMAND_ANCHOR and return from there.
      5. If no anchor, return preamble-stripped string.
    """
    text = transcript.lower().strip()
    if not text:
        return text

    words = text.split()

    # ── Step 1: detect and fix Vosk echo repeat ───────────────────────
    # "the open chrome the open chrome" → find 2nd occurrence of an open verb
    # and cut there, then re-slice from 1st verb.
    first_verb_pos  = None
    second_verb_pos = None
    for idx, w in enumerate(words):
        if w in _OPEN_VERBS:
            if first_verb_pos is None:
                first_verb_pos = idx
            elif second_verb_pos is None:
                second_verb_pos = idx
                break

    if first_verb_pos is not None and second_verb_pos is not None:
        # Everything between the two verbs (exclusive of second) is the command
        words = words[first_verb_pos:second_verb_pos]
        # Remove trailing noise: "the", "a" etc that sit before the repeat
        while words and words[-1] in PREAMBLE_WORDS:
            words = words[:-1]
        if words:
            result = " ".join(words)
            print(f"[Extractor] Repeat-fixed: '{transcript}'  →  '{result}'")
            return result

    # ── Step 2: strip leading preamble ────────────────────────────────
    i = 0
    while i < len(words):
        w = words[i]
        if w not in PREAMBLE_WORDS:
            break
        # Keep "astra" if it's part of a state phrase ("astra stop")
        if w == "astra" and i + 1 < len(words):
            break
        i += 1
    words = words[i:]

    if not words:
        return text

    # ── Step 3: find first command anchor ─────────────────────────────
    for j, w in enumerate(words):
        if w in COMMAND_ANCHORS:
            result = " ".join(words[j:])
            if result != transcript:
                print(f"[Extractor] '{transcript}'  →  '{result}'")
            return result

    # ── Step 4: no anchor — return preamble-stripped string ───────────
    result = " ".join(words)
    if result != transcript:
        print(f"[Extractor] '{transcript}'  →  '{result}'  (no anchor)")
    return result