#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Tetris CLI — single file, standard library only.
- curses on Unix/Linux; clean fallback (ANSI + msvcrt/termios) elsewhere.
- 7 shapes with correct rotation and basic wall-kick.
- Collisions, locking, complete rows, score/level.
- Non-blocking input + precise time tick (no sleep that freezes key reading).
"""

import os
import sys
import time
import random
import ctypes

# ---------------------------------------------------------------------------
# Constants and piece definitions
# ---------------------------------------------------------------------------

BOARD_W, BOARD_H = 10, 20

# Spawn matrices (X = block, . = empty)
SHAPES = {
    'I': ["....", "XXXX", "....", "...."],
    'O': ["XX", "XX"],
    'T': [".X.", "XXX", "..."],
    'S': [".XX", "XX.", "..."],
    'Z': ["XX.", ".XX", "..."],
    'J': ["X..", "XXX", "..."],
    'L': ["..X", "XXX", "..."],
}

# Colors: curses index (1-7) and ANSI code
CURSES_COLORS = {'I': 6, 'O': 3, 'T': 5, 'S': 2, 'Z': 1, 'J': 4, 'L': 7}
ANSI_COLORS   = {'I': 36, 'O': 33, 'T': 35, 'S': 32, 'Z': 31, 'J': 34, 'L': 37}

SCORE_TABLE = {1: 100, 2: 300, 3: 500, 4: 800}

# Basic wall-kick: offsets (dx, dy) tried in order on rotation
WALL_KICKS = [(0, 0), (-1, 0), (1, 0), (0, -1), (-2, 0), (2, 0)]

BLOCK = '█'  # full block (modern terminal); fallback '#' if unsupported


def _rotate_cw(mat):
    n = len(mat)
    return [''.join(mat[n - 1 - j][i] for j in range(n)) for i in range(n)]


def _build_rotations(mat):
    states = [mat]
    for _ in range(3):
        states.append(_rotate_cw(states[-1]))
    return states


def _blocks(mat):
    return [(x, y) for y, row in enumerate(mat) for x, c in enumerate(row) if c == 'X']


ROTATIONS = {name: _build_rotations(mat) for name, mat in SHAPES.items()}
BLOCKS = {name: [_blocks(m) for m in rots] for name, rots in ROTATIONS.items()}


# ---------------------------------------------------------------------------
# Game logic
# ---------------------------------------------------------------------------

class Game:
    def __init__(self):
        self.grid = [[None] * BOARD_W for _ in range(BOARD_H)]
        self.bag = []
        self.score = 0
        self.lines = 0
        self.level = 1
        self.current = None
        self.next_type = None
        self.game_over = False
        self._spawn()

    def _take_from_bag(self):
        if not self.bag:
            self.bag = list(SHAPES.keys())
            random.shuffle(self.bag)
        return self.bag.pop()

    def _spawn(self):
        t = self.next_type if self.next_type else self._take_from_bag()
        self.next_type = self._take_from_bag()
        width = len(SHAPES[t][0])
        self.current = {'type': t, 'rot': 0, 'x': (BOARD_W - width) // 2, 'y': 0}
        if self._collides(self.current):
            self.game_over = True

    def _collides(self, piece, dx=0, dy=0, rot=None):
        r = piece['rot'] if rot is None else rot
        for bx, by in BLOCKS[piece['type']][r]:
            x = piece['x'] + bx + dx
            y = piece['y'] + by + dy
            if x < 0 or x >= BOARD_W or y >= BOARD_H:
                return True
            if y >= 0 and self.grid[y][x] is not None:
                return True
        return False

    def move(self, dx):
        if not self._collides(self.current, dx=dx):
            self.current['x'] += dx
            return True
        return False

    def rotate(self):
        new_rot = (self.current['rot'] + 1) % 4
        for dx, dy in WALL_KICKS:
            if not self._collides(self.current, dx=dx, dy=dy, rot=new_rot):
                self.current['rot'] = new_rot
                self.current['x'] += dx
                self.current['y'] += dy
                return True
        return False

    def soft_drop(self):
        if not self._collides(self.current, dy=1):
            self.current['y'] += 1
            self.score += 1
            return False
        return True

    def hard_drop(self):
        dist = 0
        while not self._collides(self.current, dy=1):
            self.current['y'] += 1
            dist += 1
        self.score += dist * 2
        return True

    def gravity_step(self):
        """Move down one row; returns True if the piece locked."""
        if not self._collides(self.current, dy=1):
            self.current['y'] += 1
            return False
        self._lock()
        return True

    def _lock(self):
        for bx, by in BLOCKS[self.current['type']][self.current['rot']]:
            x = self.current['x'] + bx
            y = self.current['y'] + by
            if 0 <= y < BOARD_H and 0 <= x < BOARD_W:
                self.grid[y][x] = self.current['type']
        self._clear_lines()
        self._spawn()

    def _clear_lines(self):
        kept = [row for row in self.grid if not all(row)]
        cleared = BOARD_H - len(kept)
        if cleared:
            self.grid = [[None] * BOARD_W for _ in range(cleared)] + kept
            self.lines += cleared
            self.level = self.lines // 10 + 1
            self.score += SCORE_TABLE[cleared] * self.level

    def drop_interval(self):
        return max(0.05, 0.8 * (0.85 ** (self.level - 1)))


def handle_key(game, key):
    if key == 'left':
        game.move(-1)
    elif key == 'right':
        game.move(1)
    elif key == 'down':
        game.soft_drop()
    elif key == 'rotate':
        game.rotate()
    elif key == 'hard_drop':
        game.hard_drop()


# ---------------------------------------------------------------------------
# Game loop (shared)
# ---------------------------------------------------------------------------

def run_game(renderer, get_key):
    game = Game()
    last_drop = time.monotonic()
    paused = False
    state = 'playing'  # 'playing' | 'over'

    while True:
        now = time.monotonic()

        # Drain non-blocking input
        while True:
            k = get_key()
            if k is None:
                break
            if k == 'quit':
                return
            if state == 'over':
                if k == 'restart':
                    game = Game()
                    last_drop = time.monotonic()
                    paused = False
                    state = 'playing'
                continue
            if k == 'pause':
                paused = not paused
                continue
            if not paused:
                handle_key(game, k)

        if state == 'playing':
            if game.game_over:
                state = 'over'
            elif not paused:
                if now - last_drop >= game.drop_interval():
                    game.gravity_step()
                    last_drop = now

        renderer.draw(game, state, paused)

        # Very short sleep: input is non-blocking, so keys stay responsive
        time.sleep(0.01)


# ---------------------------------------------------------------------------
# Curses renderer (Unix/Linux)
# ---------------------------------------------------------------------------

def _safe_addstr(scr, y, x, text, attr=0):
    h, w = scr.getmaxyx()
    if y < 0 or y >= h or x < 0 or x >= w:
        return
    text = text[:max(0, w - x - 1)]
    try:
        scr.addstr(y, x, text, attr)
    except Exception:
        pass


class CursesRenderer:
    def __init__(self, scr):
        import curses
        self.scr = scr
        self.curses = curses
        curses.start_color()
        curses.use_default_colors()
        self.pair = {}
        for i, name in enumerate(SHAPES.keys(), start=1):
            curses.init_pair(i, CURSES_COLORS[name], -1)
            self.pair[name] = curses.color_pair(i)

    def draw(self, game, state='playing', paused=False):
        import curses
        scr = self.scr
        scr.erase()
        ox, oy = 1, 1
        cw = 2  # cell width in columns

        # Border
        border = '+' + '-' * (BOARD_W * cw) + '+'
        _safe_addstr(scr, oy - 1, ox - 1, border)
        _safe_addstr(scr, oy + BOARD_H, ox - 1, border)
        for y in range(BOARD_H):
            _safe_addstr(scr, oy + y, ox - 1, '|')
            _safe_addstr(scr, oy + y, ox + BOARD_W * cw, '|')

        # Current piece cells (overlay)
        cur_cells = {}
        if game.current and not game.game_over:
            for bx, by in BLOCKS[game.current['type']][game.current['rot']]:
                x = game.current['x'] + bx
                y = game.current['y'] + by
                if 0 <= y < BOARD_H and 0 <= x < BOARD_W:
                    cur_cells[(y, x)] = game.current['type']

        # Locked grid + current piece
        for y in range(BOARD_H):
            for x in range(BOARD_W):
                cell = game.grid[y][x]
                if (y, x) in cur_cells:
                    cell = cur_cells[(y, x)]
                sx = ox + x * cw
                sy = oy + y
                if cell:
                    _safe_addstr(scr, sy, sx, BLOCK * cw, self.pair[cell] | curses.A_BOLD)
                else:
                    _safe_addstr(scr, sy, sx, '  ')

        # Side panel
        px = ox + BOARD_W * cw + 2
        py = oy
        _safe_addstr(scr, py, px, f"SCORE: {game.score}", curses.A_BOLD)
        _safe_addstr(scr, py + 1, px, f"LEVEL: {game.level}")
        _safe_addstr(scr, py + 2, px, f"LINES: {game.lines}")
        _safe_addstr(scr, py + 4, px, "NEXT:", curses.A_BOLD)
        # Next piece preview
        if game.next_type:
            blocks = BLOCKS[game.next_type][0]
            minx = min(b[0] for b in blocks)
            miny = min(b[1] for b in blocks)
            maxx = max(b[0] for b in blocks)
            maxy = max(b[1] for b in blocks)
            w = maxx - minx + 1
            h = maxy - miny + 1
            g = [[' '] * w for _ in range(h)]
            for bx, by in blocks:
                g[by - miny][bx - minx] = 'X'
            for ry, row in enumerate(g):
                line = ''
                for c in row:
                    line += (BLOCK * cw) if c == 'X' else ('  ')
                _safe_addstr(scr, py + 5 + ry, px, line, self.pair[game.next_type])

        _safe_addstr(scr, py + 10, px, "CONTROLS:", curses.A_BOLD)
        _safe_addstr(scr, py + 11, px, "Left/Right  move")
        _safe_addstr(scr, py + 12, px, "Down       soft drop")
        _safe_addstr(scr, py + 13, px, "Up         rotate")
        _safe_addstr(scr, py + 14, px, "Space      hard drop")
        _safe_addstr(scr, py + 15, px, "p          pause")
        _safe_addstr(scr, py + 16, px, "q          quit")

        if paused:
            _safe_addstr(scr, oy + BOARD_H // 2, ox + 2, " PAUSED ", curses.A_REVERSE | curses.A_BOLD)
        if state == 'over':
            msg = " GAME OVER — r: restart, q: quit "
            _safe_addstr(scr, oy + BOARD_H // 2, ox + 1, msg, curses.A_REVERSE | curses.A_BOLD)

        scr.refresh()


def play_curses():
    import curses
    import locale
    locale.setlocale(locale.LC_ALL, '')

    def _main(scr):
        curses.curs_set(0)
        scr.nodelay(True)
        scr.keypad(True)
        renderer = CursesRenderer(scr)

        def get_key():
            k = scr.getch()
            if k == -1:
                return None
            c = curses
            if k in (ord('q'), ord('Q')):
                return 'quit'
            if k in (ord('p'), ord('P')):
                return 'pause'
            if k in (ord('r'), ord('R')):
                return 'restart'
            if k == c.KEY_LEFT or k in (ord('a'), ord('A')):
                return 'left'
            if k == c.KEY_RIGHT or k in (ord('d'), ord('D')):
                return 'right'
            if k == c.KEY_DOWN or k in (ord('s'), ord('S')):
                return 'down'
            if k == c.KEY_UP or k in (ord('w'), ord('W')):
                return 'rotate'
            if k == ord(' '):
                return 'hard_drop'
            return None

        run_game(renderer, get_key)

    curses.wrapper(_main)


# ---------------------------------------------------------------------------
# Clean fallback (ANSI + platform input)
# ---------------------------------------------------------------------------

def _enable_vt():
    """Enable ANSI/VT sequences on Windows console (stdlib ctypes)."""
    if os.name != 'nt':
        return
    try:
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
        mode = ctypes.c_uint()
        kernel32.GetConsoleMode(handle, ctypes.byref(mode))
        kernel32.SetConsoleMode(handle, mode.value | 0x0004)  # ENABLE_VIRTUAL_TERMINAL_PROCESSING
    except Exception:
        pass


class FallbackRenderer:
    def __init__(self):
        _enable_vt()
        self.out = sys.stdout

    def _color(self, name):
        return f"\033[{ANSI_COLORS[name]}m"

    def draw(self, game, state='playing', paused=False):
        cw = 2
        lines = []
        border = '+' + '-' * (BOARD_W * cw) + '+'
        lines.append(border)

        cur_cells = {}
        if game.current and not game.game_over:
            for bx, by in BLOCKS[game.current['type']][game.current['rot']]:
                x = game.current['x'] + bx
                y = game.current['y'] + by
                if 0 <= y < BOARD_H and 0 <= x < BOARD_W:
                    cur_cells[(y, x)] = game.current['type']

        for y in range(BOARD_H):
            row = '|'
            for x in range(BOARD_W):
                cell = game.grid[y][x]
                if (y, x) in cur_cells:
                    cell = cur_cells[(y, x)]
                if cell:
                    row += self._color(cell) + BLOCK * cw + '\033[0m'
                else:
                    row += '  '
            row += '|'
            lines.append(row)
        lines.append(border)

        # Side panel
        side = []
        side.append(f" SCORE: {game.score}")
        side.append(f" LEVEL: {game.level}")
        side.append(f" LINES: {game.lines}")
        side.append("")
        side.append(" NEXT:")
        if game.next_type:
            blocks = BLOCKS[game.next_type][0]
            minx = min(b[0] for b in blocks)
            miny = min(b[1] for b in blocks)
            maxx = max(b[0] for b in blocks)
            maxy = max(b[1] for b in blocks)
            w = maxx - minx + 1
            h = maxy - miny + 1
            g = [[' '] * w for _ in range(h)]
            for bx, by in blocks:
                g[by - miny][bx - minx] = 'X'
            for row in g:
                ln = ' '
                for c in row:
                    ln += (self._color(game.next_type) + BLOCK * cw + '\033[0m') if c == 'X' else '  '
                side.append(ln)
        side.append("")
        side.append(" CONTROLS:")
        side.append(" Left/Right move   Down soft")
        side.append(" Up rotate         Space hard")
        side.append(" p pause           q quit")

        for i, ln in enumerate(lines):
            tail = side[i] if i < len(side) else ''
            lines[i] = ln + '  ' + tail

        if paused:
            mid = BOARD_H // 2
            lines[mid] = lines[mid][:6] + ' PAUSED ' + lines[mid][6 + 8:]
        if state == 'over':
            lines.append("")
            lines.append("  GAME OVER — press r to restart, q to quit")

        out = '\033[H'
        for ln in lines:
            out += ln + '\033[K\n'
        out += '\033[J'
        self.out.write(out)
        self.out.flush()


def _fallback_get_key():
    if os.name == 'nt':
        import msvcrt
        if not msvcrt.kbhit():
            return None
        b = msvcrt.getch()
        if b == b'\xe0':
            b2 = msvcrt.getch()
            return {b'\x48': 'rotate', b'\x50': 'down',
                    b'\x4b': 'left', b'\x4d': 'right'}.get(b2)
        if b == b'\x1b':
            if msvcrt.kbhit():
                b2 = msvcrt.getch()
                if b2 == b'[':
                    b3 = msvcrt.getch()
                    return {b'A': 'rotate', b'B': 'down',
                            b'C': 'right', b'D': 'left'}.get(b3)
            return 'quit'
        ch = b.decode('latin-1', errors='ignore').lower()
        return {'q': 'quit', 'p': 'pause', 'r': 'restart',
                'a': 'left', 'd': 'right', 's': 'down', 'w': 'rotate',
                ' ': 'hard_drop'}.get(ch)
    else:
        # Unix without curses: termios + select for non-blocking input
        import termios
        import tty
        import select
        global _STDIN_OLD
        try:
            _STDIN_OLD
        except NameError:
            _STDIN_OLD = termios.tcgetattr(sys.stdin.fileno())
            tty.setcbreak(sys.stdin.fileno())
        if not select.select([sys.stdin], [], [], 0)[0]:
            return None
        ch = sys.stdin.read(1)
        if ch == '\x1b':
            # Possible escape sequence; try to read the rest
            if select.select([sys.stdin], [], [], 0)[0]:
                ch2 = sys.stdin.read(1)
                if ch2 == '[':
                    ch3 = sys.stdin.read(1)
                    return {'A': 'rotate', 'B': 'down',
                            'C': 'right', 'D': 'left'}.get(ch3)
            return 'quit'
        return {'q': 'quit', 'p': 'pause', 'r': 'restart',
                'a': 'left', 'd': 'right', 's': 'down', 'w': 'rotate',
                ' ': 'hard_drop'}.get(ch.lower())


_STDIN_OLD = None


def play_fallback():
    renderer = FallbackRenderer()
    try:
        run_game(renderer, _fallback_get_key)
    finally:
        if os.name != 'nt' and _STDIN_OLD is not None:
            import termios
            termios.tcsetattr(sys.stdin.fileno(), termios.TCSADRAIN, _STDIN_OLD)
        sys.stdout.write('\033[0m\033[H\033[J')
        sys.stdout.flush()


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main():
    use_curses = False
    if os.name == 'posix' and sys.stdin.isatty() and sys.stdout.isatty():
        try:
            import curses  # noqa: F401
            use_curses = True
        except ImportError:
            use_curses = False

    if use_curses:
        play_curses()
    else:
        play_fallback()


if __name__ == '__main__':
    main()