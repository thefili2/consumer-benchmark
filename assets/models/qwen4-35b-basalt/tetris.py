#!/usr/bin/env python3
"""Single-file console Tetris (standard library only).

Backends, tried in order:
  1. curses  (Unix/Linux; also works if a curses module exists on any platform)
  2. ANSI terminal + msvcrt non-blocking input (Windows fallback)
  3. ANSI terminal + termios/select cbreak input (POSIX fallback without curses)

Game loop never blocks on input: keys are polled, gravity is driven by a
monotonic clock with an accumulator.

Run `python tetris.py --test` for headless logic self-tests.
"""

import os
import random
import sys
import time

WIDTH, HEIGHT = 10, 20

# Base shapes (spawn orientation), 'X' = filled cell.
SHAPES = {
    'I': ["....",
          "XXXX",
          "....",
          "...."],
    'O': ["XX",
          "XX"],
    'T': [".X.",
          "XXX",
          "..."],
    'S': [".XX",
          "XX.",
          "..."],
    'Z': ["XX.",
          ".XX",
          "..."],
    'J': ["X..",
          "XXX",
          "..."],
    'L': ["..X",
          "XXX",
          "..."],
}

# Color ids shared by all backends (mapped per-backend).
COLOR_IDS = {'I': 1, 'O': 2, 'T': 3, 'S': 4, 'Z': 5, 'J': 6, 'L': 7}
COL_BORDER, COL_TEXT = 8, 9

# Basic wall-kick offsets tried in order when rotating.
KICKS = [(0, 0), (-1, 0), (1, 0), (0, -1), (-2, 0), (2, 0), (0, 1)]

LINES_PER_LEVEL = 10
LINE_SCORES = {1: 40, 2: 100, 3: 300, 4: 1200}

KEYMAP_TEXT = {
    'a': 'left', 'd': 'right', 's': 'down', 'w': 'up',
    'x': 'rotate_cw', 'z': 'rotate_ccw', ' ': 'hard_drop',
    'p': 'pause', 'q': 'quit',
}


def _cells_from_strings(grid):
    return sorted((x, y) for y, row in enumerate(grid)
                  for x, ch in enumerate(row) if ch == 'X')


def _rot_cw(cells, size):
    return sorted((size - 1 - y, x) for x, y in cells)


def _build_rotations():
    rots, sizes = {}, {}
    for name, grid in SHAPES.items():
        size = len(grid)
        sizes[name] = size
        cells = _cells_from_strings(grid)
        states = [cells]
        cur = cells
        for _ in range(3):
            cur = _rot_cw(cur, size)
            if cur == states[0]:
                break
            states.append(cur)
        rots[name] = states
    return rots, sizes


ROTATIONS, SIZES = _build_rotations()


class Piece:
    __slots__ = ('kind', 'x', 'y', 'rot')

    def __init__(self, kind, x, y):
        self.kind = kind
        self.x = x
        self.y = y
        self.rot = 0

    def cells(self, dx=0, dy=0, rot=None):
        r = self.rot if rot is None else rot
        return [(self.x + dx + cx, self.y + dy + cy)
                for cx, cy in ROTATIONS[self.kind][r]]


class Game:
    def __init__(self, rng=None):
        self.rng = rng if rng is not None else random.Random()
        self.board = [[0] * WIDTH for _ in range(HEIGHT)]
        self.bag = []
        self.queue = []
        self.score = 0
        self.lines = 0
        self.level = 1
        self.gravity = 0.0
        self.over = False
        self.quit = False
        self.paused = False
        self._refill()
        self._spawn()

    # -- piece supply (7-bag randomizer) -----------------------------------
    def _refill(self):
        while len(self.queue) < 2:
            if not self.bag:
                self.bag = list(SHAPES)
                self.rng.shuffle(self.bag)
            self.queue.append(self.bag.pop())

    def _spawn(self):
        kind = self.queue.pop(0)
        self._refill()
        size = SIZES[kind]
        self.piece = Piece(kind, (WIDTH - size) // 2, 0)
        if self._collides(self.piece):
            self.over = True

    # -- collision ----------------------------------------------------------
    def _collides(self, piece, dx=0, dy=0, rot=None):
        for x, y in piece.cells(dx, dy, rot):
            if x < 0 or x >= WIDTH or y >= HEIGHT:
                return True
            if y >= 0 and self.board[y][x]:
                return True
        return False

    def try_move(self, dx, dy):
        if not self._collides(self.piece, dx, dy):
            self.piece.x += dx
            self.piece.y += dy
            return True
        return False

    def try_rotate(self, direction):
        states = ROTATIONS[self.piece.kind]
        new_rot = (self.piece.rot + direction) % len(states)
        for dx, dy in KICKS:
            if not self._collides(self.piece, dx, dy, new_rot):
                self.piece.rot = new_rot
                self.piece.x += dx
                self.piece.y += dy
                return True
        return False

    # -- gravity / locking ----------------------------------------------------
    def step_down(self):
        return self.try_move(0, 1)

    def gravity_interval(self):
        return max(0.06, 0.8 * (0.8 ** (self.level - 1)))

    def lock_piece(self):
        color = COLOR_IDS[self.piece.kind]
        for x, y in self.piece.cells():
            if 0 <= y < HEIGHT and 0 <= x < WIDTH:
                self.board[y][x] = color
        self._clear_lines()
        self._spawn()

    def _clear_lines(self):
        full = [y for y in range(HEIGHT) if all(self.board[y])]
        if not full:
            return
        keep = [row for y, row in enumerate(self.board) if y not in full]
        self.board = [[0] * WIDTH] * len(full) + keep
        n = len(full)
        self.lines += n
        self.score += LINE_SCORES[n] * self.level
        self.level = self.lines // LINES_PER_LEVEL + 1

    # -- input ----------------------------------------------------------------
    def handle_key(self, key):
        if key == 'quit':
            self.quit = True
            return
        if self.over:
            return
        if key == 'pause':
            self.paused = not self.paused
            return
        if self.paused:
            return
        if key == 'left':
            self.try_move(-1, 0)
        elif key == 'right':
            self.try_move(1, 0)
        elif key == 'up':
            self.try_rotate(+1)
        elif key == 'rotate_cw':
            self.try_rotate(+1)
        elif key == 'rotate_ccw':
            self.try_rotate(-1)
        elif key == 'down':
            if self.try_move(0, 1):
                self.score += 1
                self.gravity = 0.0
        elif key == 'hard_drop':
            dropped = 0
            while self.try_move(0, 1):
                dropped += 1
            self.score += 2 * dropped
            self.lock_piece()


# ---------------------------------------------------------------------------
# Rendering: build a grid of (char, color-id) cells, backends just paint it.
# ---------------------------------------------------------------------------
BOARD_COLS = WIDTH * 2          # 2 chars per cell
FRAME_W = BOARD_COLS + 2 + 22   # board + walls + side panel
FRAME_H = HEIGHT + 2


def _put(grid, row, col, text, color=COL_TEXT):
    for i, ch in enumerate(text):
        c = col + i
        if 0 <= row < len(grid) and 0 <= c < len(grid[row]):
            grid[row][c] = (ch, color)


def _put_piece(grid, row, col, kind, color):
    for cx, cy in ROTATIONS[kind][0]:
        _put(grid, row + cy, col + cx * 2, '##', color)


def build_frame(game):
    grid = [[(' ', 0) for _ in range(FRAME_W)] for _ in range(FRAME_H)]

    # Board border
    _put(grid, 0, 0, '+' + '-' * BOARD_COLS + '+', COL_BORDER)
    _put(grid, FRAME_H - 1, 0, '+' + '-' * BOARD_COLS + '+', COL_BORDER)
    for r in range(1, FRAME_H - 1):
        _put(grid, r, 0, '|', COL_BORDER)
        _put(grid, r, BOARD_COLS + 1, '|', COL_BORDER)

    # Settled cells
    active = {}
    if not game.over:
        for x, y in game.piece.cells():
            if 0 <= y < HEIGHT:
                active[(x, y)] = COLOR_IDS[game.piece.kind]
    for y in range(HEIGHT):
        for x in range(WIDTH):
            color = None
            if (x, y) in active:
                color = active[(x, y)]
            elif game.board[y][x]:
                color = game.board[y][x]
            if color:
                _put(grid, y + 1, 1 + x * 2, '##', color)

    pc = BOARD_COLS + 4  # panel column
    _put(grid, 1, pc, 'T E T R I S')
    _put(grid, 3, pc, 'NEXT')
    if game.queue:
        _put_piece(grid, 4, pc + 1, game.queue[0],
                   COLOR_IDS[game.queue[0]])
    _put(grid, 8, pc, 'SCORE %d' % game.score)
    _put(grid, 9, pc, 'LEVEL %d' % game.level)
    _put(grid, 10, pc, 'LINES %d' % game.lines)
    _put(grid, 12, pc, 'A/D or <-/->  move')
    _put(grid, 13, pc, 'W/^ or X      rotate')
    _put(grid, 14, pc, 'Z             rotate ccw')
    _put(grid, 15, pc, 'S or v        soft drop')
    _put(grid, 16, pc, 'SPACE         hard drop')
    _put(grid, 17, pc, 'P pause   Q quit')

    if game.over:
        mid = HEIGHT // 2
        _put(grid, mid, 3, ' G A M E  O V E R ')
        _put(grid, mid + 2, 3, 'score: %d' % game.score)
        _put(grid, mid + 3, 3, 'press Q to exit')
    elif game.paused:
        mid = HEIGHT // 2
        _put(grid, mid, 5, ' P A U S E D ')
        _put(grid, mid + 2, 4, 'press P to resume')
    return grid


# ---------------------------------------------------------------------------
# Game loop (backend-agnostic): poll keys, advance gravity on a real clock.
# ---------------------------------------------------------------------------
def _game_loop(backend, game):
    backend.hide_cursor()
    last = time.monotonic()
    try:
        while True:
            now = time.monotonic()
            dt = min(now - last, 0.25)  # clamp after pauses/stalls
            last = now

            for key in backend.poll_keys():
                game.handle_key(key)
            if game.quit:
                break

            if not game.paused and not game.over:
                game.gravity += dt
                interval = game.gravity_interval()
                while game.gravity >= interval:
                    game.gravity -= interval
                    if not game.step_down():
                        game.lock_piece()
                        break

            backend.draw(build_frame(game))

            if game.over:
                # Wait on the quit key without freezing input polling.
                while not game.quit:
                    for key in backend.poll_keys():
                        game.handle_key(key)
                    if not game.quit:
                        time.sleep(0.05)
                break
            time.sleep(0.004)
    finally:
        backend.show_cursor()
        backend.close()


# ---------------------------------------------------------------------------
# curses backend
# ---------------------------------------------------------------------------
def _curses_keymap(curses):
    m = dict(KEYMAP_TEXT)
    m.update({
        curses.KEY_LEFT: 'left', curses.KEY_RIGHT: 'right',
        curses.KEY_DOWN: 'down', curses.KEY_UP: 'up',
    })
    return m


class CursesBackend:
    def __init__(self, scr):
        import curses
        self.scr = scr
        self.keymap = _curses_keymap(curses)
        curses.curs_set(0)
        scr.keypad(True)
        scr.nodelay(True)
        curses.use_default_colors()
        pairs = {1: curses.COLOR_CYAN, 2: curses.COLOR_YELLOW,
                 3: curses.COLOR_MAGENTA, 4: curses.COLOR_GREEN,
                 5: curses.COLOR_RED, 6: curses.COLOR_BLUE,
                 7: curses.COLOR_YELLOW | 0, 8: curses.COLOR_WHITE,
                 9: curses.COLOR_WHITE}
        for pid, fg in pairs.items():
            curses.init_pair(pid, fg, -1)
        self.attr = {pid: curses.color_pair(pid) for pid in pairs}
        # 'L' reuses yellow but bold so it differs from 'O'
        self.attr[7] = curses.color_pair(2) | curses.A_BOLD

    def poll_keys(self):
        keys = []
        while len(keys) < 32:
            ch = self.scr.getch()
            if ch == -1:
                break
            key = self.keymap.get(ch)
            if key:
                keys.append(key)
        return keys

    def draw(self, grid):
        self.scr.erase()
        h, w = self.scr.getmaxyx()
        for r, row in enumerate(grid):
            if r >= h - 1:
                break
            for c, (ch, color) in enumerate(row):
                if c >= w - 1 or ch == ' ':
                    continue
                try:
                    self.scr.addch(r, c, ch, self.attr.get(color, 0))
                except curses.error:
                    pass
        self.scr.refresh()

    def hide_cursor(self):
        pass

    def show_cursor(self):
        pass

    def close(self):
        pass


def _curses_main(scr):
    _game_loop(CursesBackend(scr), Game())


# ---------------------------------------------------------------------------
# ANSI/msvcrt backend (Windows)
# ---------------------------------------------------------------------------
ANSI_COLORS = {1: '36', 2: '33', 3: '35', 4: '32', 5: '31', 6: '34',
               7: '1;33', 8: '90', 9: ''}

ARROW_BY_MSVCRT = {'K': 'left', 'M': 'right', 'H': 'up', 'P': 'down'}


def _enable_vt_processing():
    try:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.GetStdHandle(-11)
        mode = ctypes.c_uint32()
        if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            kernel32.SetConsoleMode(handle, mode.value | 0x0004)
    except Exception:
        pass


class WinBackend:
    def __init__(self):
        import msvcrt  # noqa: F401  (availability check)
        _enable_vt_processing()

    def poll_keys(self):
        import msvcrt
        keys = []
        while msvcrt.kbhit() and len(keys) < 32:
            ch = msvcrt.getwch()
            if ch in ('\x00', '\xe0'):
                if msvcrt.kbhit():
                    ch2 = msvcrt.getwch()
                    key = ARROW_BY_MSVCRT.get(ch2)
                    if key:
                        keys.append(key)
            else:
                key = KEYMAP_TEXT.get(ch.lower())
                if key:
                    keys.append(key)
        return keys

    def draw(self, grid):
        out = ['\x1b[H']
        for row in grid:
            current = None
            for ch, color in row:
                if color != current:
                    out.append('\x1b[%sm' % (ANSI_COLORS.get(color, '') or '0'))
                    current = color
                out.append(ch)
            out.append('\x1b[0m\n')
        sys.stdout.write(''.join(out[:-1]))
        sys.stdout.flush()

    def hide_cursor(self):
        sys.stdout.write('\x1b[?25l')
        sys.stdout.flush()

    def show_cursor(self):
        sys.stdout.write('\x1b[?25h\x1b[0m')
        sys.stdout.flush()

    def close(self):
        pass


# ---------------------------------------------------------------------------
# ANSI/termios backend (POSIX without curses)
# ---------------------------------------------------------------------------
ARROW_BY_POSIX = {'D': 'left', 'C': 'right', 'A': 'up', 'B': 'down'}


class TtyBackend:
    def __init__(self):
        import termios
        import tty
        self._termios = termios
        self._fd = sys.stdin.fileno()
        self._saved = termios.tcgetattr(self._fd)
        tty.setcbreak(self._fd)

    def poll_keys(self):
        import select
        keys = []
        while select.select([self._fd], [], [], 0)[0] and len(keys) < 32:
            ch = sys.stdin.read(1)
            if ch == '\x1b':
                if select.select([self._fd], [], [], 0)[0]:
                    ch2 = sys.stdin.read(1)
                    if ch2 == '[':
                        ch3 = sys.stdin.read(1)
                        key = ARROW_BY_POSIX.get(ch3)
                        if key:
                            keys.append(key)
                continue
            key = KEYMAP_TEXT.get(ch.lower())
            if key:
                keys.append(key)
        return keys

    def draw(self, grid):
        out = ['\x1b[H']
        for row in grid:
            current = None
            for ch, color in row:
                if color != current:
                    out.append('\x1b[%sm' % (ANSI_COLORS.get(color, '') or '0'))
                    current = color
                out.append(ch)
            out.append('\x1b[0m\n')
        sys.stdout.write(''.join(out[:-1]))
        sys.stdout.flush()

    def hide_cursor(self):
        sys.stdout.write('\x1b[?25l')
        sys.stdout.flush()

    def show_cursor(self):
        sys.stdout.write('\x1b[?25h\x1b[0m')
        sys.stdout.flush()

    def close(self):
        self._termios.tcsetattr(self._fd, self._termios.TCSADRAIN,
                                self._saved)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
def main():
    if '--test' in sys.argv:
        _selftest()
        return

    if sys.platform != 'win32':
        try:
            import curses
        except ImportError:
            pass
        else:
            try:
                curses.wrapper(_curses_main)
                return
            except ImportError:
                pass

    if os.name == 'nt':
        try:
            import msvcrt  # noqa: F401
        except ImportError:
            raise SystemExit('No console input backend available.')
        backend = WinBackend()
    else:
        backend = TtyBackend()
    try:
        _game_loop(backend, Game())
    finally:
        backend.close()


# ---------------------------------------------------------------------------
# Headless self-tests: python tetris.py --test
# ---------------------------------------------------------------------------
def _selftest():
    # Rotations: every piece but O has 4 states in its box (180-degree
    # rotations of S/Z/J/L/T are shifted copies, so they stay distinct)
    assert all(len(ROTATIONS[k]) == 4 for k in SHAPES if k != 'O')
    assert len(ROTATIONS['O']) == 1

    # Spawn is legal on an empty board; 7-bag deals all 7 pieces per bag
    g = Game(rng=random.Random(1))
    assert not g.over and g.piece is not None
    g2 = Game(rng=random.Random(2))
    g2.bag, g2.queue = [], []
    g2._refill()
    assert sorted(g2.queue + g2.bag) == sorted(SHAPES)

    # Floor collision stops the piece exactly on the bottom row
    g = Game(rng=random.Random(3))
    g.piece = Piece('O', 4, HEIGHT - 3)
    steps = 0
    while g.step_down():
        steps += 1
    assert steps == 1 and g.piece.y == HEIGHT - 2
    g.lock_piece()
    assert all(g.board[HEIGHT - 1][4:6]) and all(g.board[HEIGHT - 2][4:6])

    # Wall collision
    g = Game(rng=random.Random(4))
    g.piece = Piece('I', 0, 5)
    assert g.try_move(-1, 0) is False

    # Wall kick: vertical I against the left wall rotates with a kick
    g = Game(rng=random.Random(5))
    g.piece = Piece('I', 0, 5)
    g.piece.rot = 1  # vertical I occupies column 2 of its 4x4 box
    assert g.try_rotate(-1)  # back toward horizontal, kicked right

    # Line clear + scoring
    g = Game(rng=random.Random(6))
    g.board[HEIGHT - 1] = [1] * WIDTH
    g.board[HEIGHT - 2] = [1] * WIDTH
    g.lines, g.score = 0, 0
    g._clear_lines()
    assert g.lines == 2 and g.score == 100 and g.level == 1  # 2-line clear
    assert all(row == [0] * WIDTH for row in g.board)

    # Soft drop scores, hard drop locks and scores 2/cell
    g = Game(rng=random.Random(7))
    g.score = 0
    g.handle_key('down')
    assert g.score == 1
    score_before = g.score
    g.handle_key('hard_drop')
    assert g.score >= score_before + 2  # hard drop moved at least one cell
    assert any(g.board[HEIGHT - 1])  # piece locked on the board

    # Game over when spawn is blocked
    g = Game(rng=random.Random(8))
    for y in range(HEIGHT):
        for x in range(WIDTH):
            g.board[y][x] = 1
    g._spawn()
    assert g.over

    print('All self-tests passed.')


if __name__ == '__main__':
    main()