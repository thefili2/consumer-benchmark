#!/usr/bin/env python3
"""Console Tetris (standard library only).

Usage:
    python tetris.py

Controls:
    Left / Right  Move piece laterally
    Down          Soft drop (faster fall, +1 point per cell)
    Up or X       Rotate clockwise
    Z             Rotate counter-clockwise
    Space         Hard drop (+2 points per cell), locks immediately
    C             Hold / swap held piece
    P             Pause / resume
    R             Restart
    Q or Esc      Quit

Rendering: uses `curses` when available and attached to a terminal.
Otherwise it falls back to a raw-mode ANSI renderer (termios on POSIX,
msvcrt on Windows).  Input is always polled non-blocking; gravity and the
lock delay are driven by a monotonic clock, never by ``time.sleep`` for
timing -- the only sleep in the program is a 2 ms poll pause in the
Windows fallback, where there is no select() on stdin.

Game rules: 10x20 board, all seven tetrominoes dealt in shuffled
7-bags, SRS-style matrix rotation with basic wall-kicks, ghost piece,
500 ms lock delay (max 15 move/rotate resets), guideline-style line
scores multiplied by level, one level per 10 lines.
"""

import os
import random
import sys
import time
from collections import deque

WIDTH = 10
HEIGHT = 20
LOCK_DELAY = 0.5          # seconds a grounded piece may rest before locking
MAX_LOCK_RESETS = 15      # move/rotate resets allowed per grounding
SOFT_DROP_INTERVAL = 0.03 # seconds between gravity steps while soft-dropping
LINE_POINTS = {1: 100, 2: 300, 3: 500, 4: 800}

PIECE_NAMES = ["I", "O", "T", "S", "Z", "J", "L"]
PIECE_INDEX = {name: i + 1 for i, name in enumerate(PIECE_NAMES)}

# Base orientations as ASCII art ('#' = filled).  The trailing empty row
# on the 3x3 pieces keeps rotation about the bounding-box centre sane.
SHAPES = {
    "I": ("....", "####", "....", "...."),
    "O": ("##", "##"),
    "T": (".#.", "###", "..."),
    "S": (".##", "##.", "..."),
    "Z": ("##.", ".##", "..."),
    "J": ("#..", "###", "..."),
    "L": ("..#", "###", "..."),
}


def _rotate_cw(cells, size):
    """Rotate a set of (x, y) cells 90 degrees clockwise in a size x size box."""
    return frozenset((size - 1 - y, x) for x, y in cells)


def _build_rotations():
    rotations = {}
    for name, rows in SHAPES.items():
        size = len(rows)
        current = frozenset(
            (x, y) for y, row in enumerate(rows) for x, ch in enumerate(row) if ch == "#"
        )
        states = []
        for _ in range(4):
            states.append(current)
            current = _rotate_cw(current, size)
        rotations[name] = states
    return rotations


ROTATIONS = _build_rotations()

# Basic wall-kicks: try the rotation in place first, then slide sideways
# or up.  The I piece gets wider kicks because its 4-wide box makes
# one-cell kicks often insufficient.
GENERAL_KICKS = [(0, 0), (-1, 0), (1, 0), (0, -1),
                 (-2, 0), (2, 0), (-1, -1), (1, -1)]
I_KICKS = [(0, 0), (-2, 0), (2, 0), (-1, 0), (1, 0),
           (0, -1), (-2, -1), (2, -1), (-1, -1), (1, -1)]


class Game:
    """Pure game logic: board, pieces, collision, scoring. No I/O."""

    def __init__(self):
        self.board = [[0] * WIDTH for _ in range(HEIGHT)]
        self.queue = deque()
        self.hold_type = None
        self.hold_used = False
        self.score = 0
        self.lines = 0
        self.level = 1
        self.pieces = 0
        self.game_over = False
        # Active piece state.
        self.current_type = None
        self.rotation = 0
        self.x = 0
        self.y = 0
        self.lock_deadline = None   # monotonic timestamp or None
        self.lock_resets = 0
        self._refill_queue()
        self._spawn_next()

    # -- queue ---------------------------------------------------------
    def _refill_queue(self):
        while len(self.queue) < 7:
            bag = list(SHAPES)
            random.shuffle(bag)
            self.queue.extend(bag)

    def _spawn_next(self):
        self._refill_queue()
        self._place(self.queue.popleft())

    def _place(self, piece_type):
        """Put `piece_type` at the top centre; sets game_over on collision."""
        self.current_type = piece_type
        self.rotation = 0
        width = max(x for x, _y in ROTATIONS[piece_type][0]) + 1
        self.x = (WIDTH - width) // 2
        self.y = 0
        self.lock_deadline = None
        self.lock_resets = 0
        if self._collides(piece_type, 0, self.x, self.y):
            self.game_over = True

    # -- collision -----------------------------------------------------
    def _collides(self, piece_type, rotation, x, y):
        for dx, dy in ROTATIONS[piece_type][rotation]:
            bx, by = x + dx, y + dy
            if bx < 0 or bx >= WIDTH or by >= HEIGHT:
                return True
            if by >= 0 and self.board[by][bx]:
                return True
        return False

    def _grounded(self):
        return self._collides(self.current_type, self.rotation, self.x, self.y + 1)

    def current_cells(self):
        return [(self.x + dx, self.y + dy)
                for dx, dy in ROTATIONS[self.current_type][self.rotation]]

    def ghost_y(self):
        y = self.y
        while not self._collides(self.current_type, self.rotation, self.x, y + 1):
            y += 1
        return y

    # -- actions -------------------------------------------------------
    def move(self, dx, dy, now=None):
        """Move laterally (dy is always 0 here). Returns True on success."""
        if self.game_over or self._collides(
                self.current_type, self.rotation, self.x + dx, self.y + dy):
            return False
        self.x += dx
        self.y += dy
        if dx != 0 and now is not None:
            self._maybe_reset_lock(now)
        return True

    def rotate(self, direction, now=None):
        """Rotate CW (+1) or CCW (-1), trying wall-kick offsets in order."""
        if self.game_over:
            return False
        new_rotation = (self.rotation + direction) % 4
        kicks = I_KICKS if self.current_type == "I" else GENERAL_KICKS
        for kx, ky in kicks:
            if not self._collides(self.current_type, new_rotation,
                                  self.x + kx, self.y + ky):
                self.rotation = new_rotation
                self.x += kx
                self.y += ky
                if now is not None:
                    self._maybe_reset_lock(now)
                return True
        return False

    def _maybe_reset_lock(self, now):
        """Extend the lock delay after a successful move/rotate on the floor."""
        if (self.lock_deadline is not None and self._grounded()
                and self.lock_resets < MAX_LOCK_RESETS):
            self.lock_deadline = now + LOCK_DELAY
            self.lock_resets += 1

    def gravity_step(self, now, soft=False):
        """Drop one cell. Returns True if the piece moved down."""
        if self.game_over:
            return False
        if not self._collides(self.current_type, self.rotation, self.x, self.y + 1):
            self.y += 1
            if soft:
                self.score += 1
            if not self._grounded():
                self.lock_deadline = None
                self.lock_resets = 0
            return True
        # Blocked: start the lock delay once.
        if self.lock_deadline is None:
            self.lock_deadline = now + LOCK_DELAY
            self.lock_resets = 0
        return False

    def hard_drop(self, now):
        """Drop straight to the floor and lock immediately."""
        distance = 0
        while not self._collides(self.current_type, self.rotation,
                                 self.x, self.y + 1):
            self.y += 1
            distance += 1
        self.score += 2 * distance
        self.lock_piece(now)
        return distance

    def hold(self, now):
        if self.game_over or self.hold_used:
            return False
        self.hold_used = True
        if self.hold_type is None:
            self.hold_type = self.current_type
            self._spawn_next()
        else:
            swapped = self.current_type
            self._place(self.hold_type)
            self.hold_type = swapped
        return True

    # -- locking / scoring ---------------------------------------------
    def lock_piece(self, now):
        if self.game_over or self.current_type is None:
            return
        above_board = False
        for bx, by in self.current_cells():
            if by < 0:
                above_board = True
            elif 0 <= by < HEIGHT and 0 <= bx < WIDTH:
                self.board[by][bx] = PIECE_INDEX[self.current_type]
        self.pieces += 1
        self.hold_used = False
        self.lock_deadline = None
        self.lock_resets = 0
        if above_board:
            # Locked with part of the piece above the visible board.
            self.game_over = True
            return
        remaining = [row for row in self.board if not all(row)]
        cleared = HEIGHT - len(remaining)
        for _ in range(cleared):
            remaining.insert(0, [0] * WIDTH)
        self.board = remaining
        if cleared:
            # Score with the level in effect before this clear.
            self.score += LINE_POINTS[cleared] * self.level
            self.lines += cleared
            self.level = self.lines // 10 + 1
        self._spawn_next()

    def interval(self):
        """Gravity interval in seconds for the current level."""
        return max(0.05, 0.8 * (0.85 ** (self.level - 1)))


def render_grid(game):
    """Return HEIGHT x WIDTH grid of (kind, piece_index).

    kind is 'locked', 'ghost' or 'active'; empty cells are ('', 0).
    """
    grid = [[("", 0)] * WIDTH for _ in range(HEIGHT)]
    for y, row in enumerate(game.board):
        for x, value in enumerate(row):
            if value:
                grid[y][x] = ("locked", value)
    if not game.game_over and game.current_type:
        gy = game.ghost_y()
        for dx, dy in ROTATIONS[game.current_type][game.rotation]:
            bx, by = game.x + dx, gy + dy
            if 0 <= by < HEIGHT and grid[by][bx][0] == "":
                grid[by][bx] = ("ghost", PIECE_INDEX[game.current_type])
        for bx, by in game.current_cells():
            if 0 <= by < HEIGHT:
                grid[by][bx] = ("active", PIECE_INDEX[game.current_type])
    return grid


def preview_rows(piece_type):
    """Normalised rotation-0 shape as a list of '█' / ' ' strings."""
    cells = ROTATIONS[piece_type][0]
    min_x, min_y = min(x for x, _ in cells), min(y for _, y in cells)
    max_x, max_y = max(x for x, _ in cells), max(y for _, y in cells)
    return [
        "".join("█" if (x + min_x, y + min_y) in cells else " "
                for x in range(max_x - min_x + 1))
        for y in range(min_y, max_y + 1)
    ]


# ----------------------------------------------------------------------
# Input normalisation
# ----------------------------------------------------------------------

def _normalize_byte(byte):
    if byte == 3:  # Ctrl-C delivered as a byte in raw mode.
        return "q"
    if byte == 32:
        return "space"
    ch = chr(byte).lower()
    return ch if ch in ("q", "p", "r", "c", "x", "z") else None


def _normalize_curses_key(ch):
    try:
        import curses
    except ImportError:
        return None
    if ch == curses.KEY_LEFT:
        return "left"
    if ch == curses.KEY_RIGHT:
        return "right"
    if ch == curses.KEY_DOWN:
        return "down"
    if ch == curses.KEY_UP:
        return "up"
    if ch in (27,):
        return "esc"
    if isinstance(ch, int) and 0 <= ch < 256:
        return _normalize_byte(ch)
    return None


# ----------------------------------------------------------------------
# Backends
# ----------------------------------------------------------------------

class CursesBackend:
    """curses renderer with non-blocking key polling."""

    def __init__(self, stdscr):
        import curses
        self.stdscr = stdscr
        self._pending = deque()
        self.piece_pairs = {}
        if curses.has_colors():
            try:
                curses.start_color()
                try:
                    curses.use_default_colors()
                except Exception:
                    pass
                colour_map = {
                    "I": curses.COLOR_CYAN, "O": curses.COLOR_YELLOW,
                    "T": curses.COLOR_MAGENTA, "S": curses.COLOR_GREEN,
                    "Z": curses.COLOR_RED, "J": curses.COLOR_BLUE,
                    "L": curses.COLOR_WHITE,
                }
                for name in PIECE_NAMES:
                    try:
                        curses.init_pair(PIECE_INDEX[name], colour_map[name], -1)
                        self.piece_pairs[name] = curses.color_pair(PIECE_INDEX[name])
                    except Exception:
                        pass
                try:
                    curses.init_pair(8, curses.COLOR_WHITE, -1)
                    self.ghost_pair = curses.color_pair(8)
                except Exception:
                    self.ghost_pair = 0
            except Exception:
                pass
        else:
            self.ghost_pair = 0
        stdscr.keypad(True)
        try:
            curses.curs_set(0)
        except Exception:
            pass

    def _attr_for(self, kind, index):
        if kind == "ghost":
            return self.ghost_pair
        name = PIECE_NAMES[index - 1]
        attr = self.piece_pairs.get(name, 0)
        return attr | (self._bold() if kind == "active" else 0)

    @staticmethod
    def _bold():
        try:
            import curses
            return curses.A_BOLD
        except Exception:
            return 0

    def wait(self, timeout_s):
        """Block until a key arrives or `timeout_s` elapses (no busy loop)."""
        self.stdscr.timeout(int(max(0.0, timeout_s) * 1000))
        ch = self.stdscr.getch()
        if ch != -1:
            key = _normalize_curses_key(ch)
            if key:
                self._pending.append(key)

    def read_available(self):
        """Drain every pending key without blocking."""
        keys = list(self._pending)
        self._pending.clear()
        self.stdscr.timeout(0)
        while True:
            ch = self.stdscr.getch()
            if ch == -1:
                break
            key = _normalize_curses_key(ch)
            if key:
                keys.append(key)
        return keys

    def draw(self, game, paused):
        stdscr = self.stdscr
        rows, cols = stdscr.getmaxyx()
        stdscr.clear()
        if rows < HEIGHT + 3 or cols < WIDTH * 2 + 26:
            try:
                stdscr.addstr(0, 0,
                              f"Terminal too small: need {WIDTH * 2 + 26}x{HEIGHT + 3}, "
                              f"have {cols}x{rows}. Resize and restart.")
            except Exception:
                pass
            stdscr.refresh()
            return

        def put(y, x, text, attr=0):
            try:
                stdscr.addstr(y, x, text, attr)
            except Exception:
                pass

        grid = render_grid(game)
        put(0, 0, "┌" + "─" * (WIDTH * 2) + "┐")
        for y in range(HEIGHT):
            line = "│"
            for x in range(WIDTH):
                kind, index = grid[y][x]
                if kind == "":
                    line += "  "
                elif kind == "ghost":
                    line += "░░"
                else:
                    line += "██"
            put(y + 1, 0, line)
            # Colour per cell: redraw filled cells with their pair.
            for x in range(WIDTH):
                kind, index = grid[y][x]
                if kind:
                    try:
                        stdscr.addstr(y + 1, 2 + x * 2,
                                      "░░" if kind == "ghost" else "██",
                                      self._attr_for(kind, index))
                    except Exception:
                        pass
            put(y + 1, WIDTH * 2 + 1, "│")
        put(HEIGHT + 1, 0, "└" + "─" * (WIDTH * 2) + "┘")

        panel_x = WIDTH * 2 + 4
        put(0, panel_x, "TETRIS", self._bold())
        put(2, panel_x, f"Score: {game.score}")
        put(3, panel_x, f"Level: {game.level}")
        put(4, panel_x, f"Lines: {game.lines}")
        put(5, panel_x, f"Pieces: {game.pieces}")

        def draw_preview(label, piece_type, start_y):
            put(start_y, panel_x, label)
            if piece_type:
                for offset, row in enumerate(preview_rows(piece_type)):
                    put(start_y + 1 + offset, panel_x + 1, row,
                        self.piece_pairs.get(piece_type, 0))
            else:
                put(start_y + 1, panel_x + 1, "(empty)")

        draw_preview("Hold:", game.hold_type, 7)
        draw_preview("Next:", game.queue[0] if game.queue else None, 11)

        controls = ["←→ move      ↓ soft drop", "↑/X CW       Z CCW",
                    "SPACE drop   C hold", "P pause      R restart",
                    "Q quit"]
        for i, text in enumerate(controls):
            put(16 + i, panel_x, text)

        if paused:
            put(HEIGHT // 2, 3, "--- PAUSED ---")
            put(HEIGHT // 2 + 1, 3, "P resume   Q quit")
        elif game.game_over:
            put(HEIGHT // 2, 3, "=== GAME OVER ===")
            put(HEIGHT // 2 + 1, 3, f"Score: {game.score}")
            put(HEIGHT // 2 + 2, 3, "R restart   Q quit")
        stdscr.refresh()


ANSI_COLOURS = {
    "I": "\033[96m", "O": "\033[93m", "T": "\033[95m",
    "S": "\033[92m", "Z": "\033[91m", "J": "\033[94m",
    "L": "\033[38;5;208m",
}
ANSI_RESET = "\033[0m"


class AnsiBackend:
    """Raw-mode ANSI fallback for terminals without curses (e.g. Windows)."""

    def __init__(self):
        self._pending = deque()
        self._in_buf = bytearray()
        self._last_output = None
        self._is_windows = os.name == "nt"
        self._old_termios = None
        if self._is_windows:
            try:
                import ctypes
                kernel32 = ctypes.windll.kernel32
                handle = kernel32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
                mode = ctypes.c_uint32()
                if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
                    kernel32.SetConsoleMode(
                        handle, mode.value | 0x0004)  # ENABLE_VIRTUAL_TERMINAL_PROCESSING
            except Exception:
                pass
        else:
            import termios, tty
            fd = sys.stdin.fileno()
            self._old_termios = termios.tcgetattr(fd)
            tty.setraw(fd)
        sys.stdout.write("\033[?25l")  # hide cursor
        sys.stdout.flush()

    def close(self):
        try:
            sys.stdout.write("\033[?25h\033[0m\n")
            sys.stdout.flush()
        except Exception:
            pass
        if self._old_termios is not None:
            try:
                import termios
                termios.tcsetattr(sys.stdin.fileno(), termios.TCSADRAIN,
                                  self._old_termios)
            except Exception:
                pass
            self._old_termios = None

    # -- input ---------------------------------------------------------
    def wait(self, timeout_s):
        """Wait for a key or `timeout_s`; returns immediately on a key."""
        if self._is_windows:
            import msvcrt
            deadline = time.monotonic() + max(0.0, timeout_s)
            while True:
                if msvcrt.kbhit():
                    key = self._read_windows_key()
                    if key:
                        self._pending.append(key)
                    return
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return
                # Polling pause only: gravity uses the monotonic clock.
                time.sleep(min(0.002, remaining))
        else:
            import select
            ready, _, _ = select.select([sys.stdin], [], [],
                                        max(0.0, timeout_s))
            if ready:
                try:
                    data = os.read(sys.stdin.fileno(), 256)
                except OSError:
                    return
                self._parse_ansi_bytes(data)

    def read_available(self):
        keys = list(self._pending)
        self._pending.clear()
        if not self._is_windows:
            import select
            while select.select([sys.stdin], [], [], 0)[0]:
                try:
                    data = os.read(sys.stdin.fileno(), 256)
                except OSError:
                    break
                if not data:
                    break
                self._parse_ansi_bytes(data)
        return keys

    def _read_windows_key(self):
        import msvcrt
        first = msvcrt.getch()
        if first in (b"\xe0", b"\x00"):
            if not msvcrt.kbhit():
                return None
            second = msvcrt.getch()[0]
            return {75: "left", 77: "right", 80: "down",
                    72: "up"}.get(second)
        return _normalize_byte(first[0])

    def _parse_ansi_bytes(self, data):
        self._in_buf.extend(data)
        while self._in_buf:
            first = self._in_buf[0]
            if first == 27:  # ESC: arrow sequence or standalone Esc.
                if len(self._in_buf) == 1:
                    self._pending.append("esc")
                    self._in_buf.clear()
                    break
                if self._in_buf[1:2] in (b"[", b"O"):
                    end = None
                    for i in range(2, len(self._in_buf)):
                        if 64 <= self._in_buf[i] <= 126:
                            end = i
                            break
                    if end is None:  # incomplete sequence; wait for more
                        return
                    final = chr(self._in_buf[end])
                    del self._in_buf[:end + 1]
                    key = {"D": "left", "C": "right", "B": "down",
                           "A": "up"}.get(final)
                    if key:
                        self._pending.append(key)
                else:  # Alt+key: drop the ESC, process the next byte.
                    del self._in_buf[0]
            elif first in (10, 13):
                del self._in_buf[0]
            else:
                key = _normalize_byte(first)
                del self._in_buf[0]
                if key:
                    self._pending.append(key)

    # -- output --------------------------------------------------------
    def draw(self, game, paused):
        grid = render_grid(game)
        board_lines = ["┌" + "─" * (WIDTH * 2) + "┐"]
        for y in range(HEIGHT):
            cells = []
            for x in range(WIDTH):
                kind, index = grid[y][x]
                if kind == "":
                    cells.append("  ")
                elif kind == "ghost":
                    cells.append("\033[90m░░" + ANSI_RESET)
                else:
                    cells.append(ANSI_COLOURS[PIECE_NAMES[index - 1]]
                                 + "██" + ANSI_RESET)
            board_lines.append("│" + "".join(cells) + "│")
        board_lines.append("└" + "─" * (WIDTH * 2) + "┘")

        side = ["TETRIS", "", f"Score: {game.score}", f"Level: {game.level}",
                f"Lines: {game.lines}", f"Pieces: {game.pieces}", "",
                "Hold:"]
        if game.hold_type:
            for row in preview_rows(game.hold_type):
                side.append(" " + ANSI_COLOURS[game.hold_type] + row
                            + ANSI_RESET)
        else:
            side.append(" (empty)")
        side.append("")
        side.append("Next:")
        if game.queue:
            for row in preview_rows(game.queue[0]):
                side.append(" " + ANSI_COLOURS[game.queue[0]] + row
                            + ANSI_RESET)
        else:
            side.append(" (empty)")
        side.append("")
        side.extend(["←→ move      ↓ soft drop", "↑/X CW       Z CCW",
                     "SPACE drop   C hold", "P pause      R restart",
                     "Q quit"])
        while len(side) < len(board_lines):
            side.append("")

        combined = [board + "  " + side[i]
                    for i, board in enumerate(board_lines)]
        if paused:
            combined.append("--- PAUSED --- P resume   Q quit")
        elif game.game_over:
            combined.append(f"=== GAME OVER === Score: {game.score}   "
                            "R restart   Q quit")

        output = "\033[H" + "\r\n".join(combined) + "\033[J"
        if output != self._last_output:
            sys.stdout.write(output)
            sys.stdout.flush()
            self._last_output = output


# ----------------------------------------------------------------------
# Main loop (backend-agnostic)
# ----------------------------------------------------------------------

def run_loop(backend):
    game = Game()
    next_drop = time.monotonic() + game.interval()
    soft_until = 0.0
    paused = False

    while True:
        if paused or game.game_over:
            timeout = 1.0
        else:
            deadlines = [next_drop]
            if game.lock_deadline is not None:
                deadlines.append(game.lock_deadline)
            timeout = max(0.0, min(deadlines) - time.monotonic())

        backend.wait(timeout)

        # Process every available key before checking timers.
        reset = False
        for key in backend.read_available():
            now = time.monotonic()
            if game.game_over:
                if key == "r":
                    game = Game()
                    next_drop = time.monotonic() + game.interval()
                    soft_until = 0.0
                    paused = False
                    reset = True
                elif key in ("q", "esc"):
                    return
                continue
            if paused:
                if key == "p":
                    paused = False
                    next_drop = time.monotonic() + game.interval()
                elif key == "r":
                    game = Game()
                    next_drop = time.monotonic() + game.interval()
                    soft_until = 0.0
                    paused = False
                    reset = True
                elif key in ("q", "esc"):
                    return
                continue
            if key in ("q", "esc"):
                return
            elif key == "p":
                paused = True
                game.lock_deadline = None
            elif key == "r":
                game = Game()
                next_drop = time.monotonic() + game.interval()
                soft_until = 0.0
                reset = True
            elif key == "left":
                game.move(-1, 0, now)
            elif key == "right":
                game.move(1, 0, now)
            elif key == "down":
                game.gravity_step(now, soft=True)
                next_drop = now + SOFT_DROP_INTERVAL
                soft_until = now + 0.2
            elif key in ("up", "x"):
                game.rotate(1, now)
            elif key == "z":
                game.rotate(-1, now)
            elif key == "space":
                game.hard_drop(now)
                next_drop = time.monotonic() + game.interval()
            elif key == "c":
                if game.hold(now):
                    next_drop = time.monotonic() + game.interval()
            if reset:
                break

        # Timers: lock delay takes priority over gravity.
        if not paused and not game.game_over:
            now = time.monotonic()
            soft = now < soft_until
            interval = SOFT_DROP_INTERVAL if soft else game.interval()
            if game.lock_deadline is not None and now >= game.lock_deadline:
                game.lock_piece(now)
                next_drop = time.monotonic() + game.interval()
            elif now >= next_drop:
                game.gravity_step(now, soft=soft)
                next_drop += interval
                if next_drop < now - interval:  # fell behind; resync
                    next_drop = now + interval

        backend.draw(game, paused)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if any(arg in ("-h", "--help") for arg in argv):
        print(__doc__)
        return 0

    interactive = sys.stdin.isatty() and sys.stdout.isatty()
    if not interactive:
        print("tetris.py needs an interactive terminal.", file=sys.stderr)
        return 2

    try:
        import curses
    except ImportError:
        curses = None

    if curses is not None:
        try:
            curses.wrapper(lambda stdscr: run_loop(CursesBackend(stdscr)))
            return 0
        except KeyboardInterrupt:
            return 0
        except Exception:
            # curses imported but unusable (e.g. no TERM): use the fallback.
            pass

    backend = AnsiBackend()
    try:
        run_loop(backend)
    except KeyboardInterrupt:
        pass
    finally:
        backend.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
