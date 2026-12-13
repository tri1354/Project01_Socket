"""
Console with a protected input line (assignment section 4.3, option b).

The last line of the terminal is always the input line:

    [Minh] ok, which part?          <- messages are printed above
    [slides.pdf 42%] > you can che  <- status + prompt + text being typed

How it works:
  - The main thread reads ONE key at a time (msvcrt on Windows,
    raw/cbreak mode on Linux/macOS) and keeps the typed text in `buffer`.
  - Any thread that wants to print calls Console.print(). Under
    `self.lock` it:
        1. erases the input line   ("\\r" + "\\033[K")
        2. prints the message + newline
        3. redraws status + "> " + buffer  (typed text is not lost)
  - The lock guarantees two threads never write to the screen at once.

If stdin/stdout is not a real terminal (piped input, IDE "Run" window,
automated tests), the console falls back to plain line-based input().
No third-party library is needed.
"""

import codecs
import os
import shutil
import sys
import threading


CLEAR_LINE = "\r\033[K"   # go to start of line + erase to end of line
PROMPT = "> "

if os.name == "nt":
    import msvcrt
else:
    import select
    import termios
    import tty


class Console:
    def __init__(self):
        self.lock = threading.RLock()
        self.buffer = ""                 # text typed so far
        self.statuses = {}               # key -> short status text
        self.interactive = sys.stdin.isatty() and sys.stdout.isatty()
        self._old_term = None
        self._decoder = None

    # --------------------------------------------------
    # Terminal setup / restore
    # --------------------------------------------------

    def start(self):
        if not self.interactive:
            return

        if os.name == "nt":
            os.system("")        # enables ANSI escape codes in Windows console
        else:
            fd = sys.stdin.fileno()
            self._old_term = termios.tcgetattr(fd)
            tty.setcbreak(fd)    # keys arrive one by one, no echo
            self._decoder = codecs.getincrementaldecoder("utf-8")("replace")

        with self.lock:
            self._redraw_input()

    def stop(self):
        if not self.interactive:
            return

        with self.lock:
            sys.stdout.write(CLEAR_LINE)
            sys.stdout.flush()
            self.interactive = False     # later prints are plain lines

        if self._old_term is not None:
            termios.tcsetattr(
                sys.stdin.fileno(),
                termios.TCSADRAIN,
                self._old_term
            )
            self._old_term = None

    # --------------------------------------------------
    # Output (safe to call from any thread)
    # --------------------------------------------------

    def print(self, text):
        with self.lock:
            if not self.interactive:
                print(text, flush=True)
                return

            sys.stdout.write(CLEAR_LINE)       # 1. erase input line
            sys.stdout.write(text + "\n")      # 2. print the message
            self._redraw_input()               # 3. redraw prompt + text

    def set_status(self, key, text):
        """Show a short status (e.g. file progress) in front of the prompt."""

        with self.lock:
            self.statuses[key] = text

            if self.interactive:
                self._redraw_input()

    def clear_status(self, key):
        with self.lock:
            self.statuses.pop(key, None)

            if self.interactive:
                self._redraw_input()

    def _prefix(self):
        if not self.statuses:
            return PROMPT

        return "[" + " | ".join(self.statuses.values()) + "] " + PROMPT

    def _redraw_input(self):
        """Redraw the input line. Caller must hold self.lock."""

        prefix = self._prefix()
        columns = shutil.get_terminal_size((80, 24)).columns
        room = max(10, columns - len(prefix) - 1)

        visible = self.buffer

        # Keep the input on ONE screen line: if the text is longer than
        # the terminal, only show its end (horizontal scrolling).
        if len(visible) > room:
            visible = "<" + visible[-(room - 1):]

        sys.stdout.write(CLEAR_LINE + prefix + visible)
        sys.stdout.flush()

    # --------------------------------------------------
    # Input (main thread only)
    # --------------------------------------------------

    def read_line(self):
        """
        Return one line typed by the user, or None on EOF / Ctrl+C / Ctrl+D.
        """

        if not self.interactive:
            line = sys.stdin.readline()

            if not line:
                return None

            return line.rstrip("\r\n")

        while True:
            key = self._get_key()

            if key is None:
                continue

            with self.lock:
                if key in ("\r", "\n"):             # Enter -> return line
                    line = self.buffer
                    self.buffer = ""
                    self._redraw_input()
                    return line

                if key in ("\x03",):                # Ctrl+C (Windows)
                    return None

                if key == "\x04":                   # Ctrl+D
                    if not self.buffer:
                        return None
                    continue

                if key in ("\b", "\x7f"):           # Backspace
                    self.buffer = self.buffer[:-1]

                elif key == "\x15":                 # Ctrl+U: clear line
                    self.buffer = ""

                elif key.isprintable():
                    self.buffer += key

                else:
                    continue

                self._redraw_input()

    if os.name == "nt":
        def _get_key(self):
            ch = msvcrt.getwch()

            if ch in ("\x00", "\xe0"):   # arrow / function keys: 2 codes
                msvcrt.getwch()          # read and ignore the second one
                return None

            return ch

    else:
        def _get_key(self):
            fd = sys.stdin.fileno()

            # Read raw bytes and decode UTF-8 ourselves, so multi-byte
            # characters (e.g. Vietnamese) arrive as one character.
            while True:
                data = os.read(fd, 1)

                if not data:
                    return "\x04"        # EOF behaves like Ctrl+D

                ch = self._decoder.decode(data)

                if ch:
                    break

            if ch == "\x1b":
                # Escape sequence (arrows, Delete, ...): consume and ignore.
                first = True

                while select.select([fd], [], [], 0.02)[0]:
                    tail = os.read(fd, 1)

                    if first and tail in (b"[", b"O"):
                        first = False
                        continue

                    if not tail or tail.isalpha() or tail == b"~":
                        break

                    first = False

                return None

            return ch
