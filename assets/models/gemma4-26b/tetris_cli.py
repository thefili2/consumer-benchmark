import curses
import time
import random
import sys

# --- Configuration & Constants ---
BOARD_WIDTH = 10
BOARD_HEIGHT = 20
GAME_SPEED_START = 0.5
SPEED_INCREMENT = 0.05

# Tetromino definitions
SHAPES = {
    'I': [[(0, 0), (0, 1), (0, 2), (0, 3)], [(0, 0), (1, 0), (2, 0), (3, 0)]],
    'O': [[(0, 0), (0, 1), (1, 0), (1, 1)]],
    'T': [
        [(0, 1), (1, 0), (1, 1), (1, 2)],
        [(0, 0), (1, 0), (1, 1), (2, 0)],
        [(0, 0), (0, 1), (0, 2), (1, 1)],
        [(0, 1), (1, 0), (1, 1), (2, 1)]
    ],
    'S': [
        [(0, 1), (0, 2), (1, 0), (1, 1)],
        [(0, 0), (1, 0), (1, 1), (2, 1)]
    ],
    'Z': [
        [(0, 0), (0, 1), (1, 1), (1, 2)],
        [(0, 1), (1, 0), (1, 1), (2, 0)]
    ],
    'J': [
        [(0, 0), (1, 0), (1, 1), (1, 2)],
        [(0, 0), (0, 1), (1, 0), (2, 0)],
        [(0, 0), (0, 1), (0, 2), (1, 2)],
        [(1, 0), (1, 1), (0, 1), (2, 1)]
    ],
    'L': [
        [(0, 2), (1, 0), (1, 1), (1, 2)],
        [(0, 0), (1, 0), (2, 0), (1, 1)],
        [(0, 0), (0, 1), (0, 2), (1, 0)],
        [(0, 1), (1, 1), (2, 1), (1, 0)]
    ]
}

PIECE_TYPES = list(SHAPES.keys())

# --- Core Classes ---

class Tetromino:
    def __init__(self, p_type):
        self.type = p_type
        self.rotations = SHAPES[p_type]
        self.rot_idx = 0
        self.y, self.x = 0, BOARD_WIDTH // 2 - 1
        self.rot_idx %= len(self.rotations)

    def get_coords(self, y_offset=0, x_offset=0):
        coords = []
        for dy, dx in self.rotations[self.rot_idx]:
            coords.append((self.y + dy + y_offset, self.x + dx + x_offset))
        return coords

class TetrisGame:
    def __init__(self):
        self.board = [[0 for _ in range(BOARD_WIDTH)] for _ in range(BOARD_HEIGHT)]
        self.score = 0
        self.level = 1
        self.lines_cleared = 0
        self.current_piece = Tetromino(random.choice(PIECE_TYPES))
        self.game_over = False
        self.last_update = time.time()
        self.speed = GAME_SPEED_START

    def check_collision(self, piece, y_off=0, x_off=0):
        for ry, rx in piece.get_coords(y_off, x_off):
            if not (0 <= ry < BOARD_HEIGHT and 0 <= rx < BOARD_WIDTH):
                return True
            if self.board[ry][rx] != 0:
                return True
        return False

    def rotate_piece(self, piece):
        old_rot = piece.rot_idx
        piece.rot_idx = (piece.rot_idx + 1) % len(piece.rotations)
        if self.check_collision(piece):
            for dy, dx in [(0, 1), (0, -1), (1, 0), (-1, 0)]:
                if not self.check_collision(piece, dy, dx):
                    piece.y += dy
                    piece.x += dx
                    break
            else:
                piece.rot_idx = old_rot

    def move_piece(self, piece, dy, dx):
        if not self.check_collision(piece, dy, dx):
            piece.y += dy
            piece.x += dx
            return True
        return False

    def lock_piece(self):
        for ry, rx in self.current_piece.get_coords():
            if 0 <= ry < BOARD_HEIGHT:
                self.board[ry][rx] = 1
        self.clear_lines()
        self.spawn_piece()

    def clear_lines(self):
        lines = [r for r in range(BOARD_HEIGHT) if all(self.board[r][c] != 0 for c in range(BOARD_WIDTH))]
        for r in lines:
            del self.board[r]
            self.board.insert(0, [0 for _ in range(BOARD_WIDTH)])
            self.lines_cleared += 1
        
        if lines:
            self.score += (len(lines) ** 2) * 100 * self.level
            self.level = (self.lines_cleared // 10) + 1
            self.speed = max(0.05, GAME_SPEED_START - (self.level - 1) * SPEED_INCREMENT)

    def spawn_piece(self):
        self.current_piece = Tetromino(random.choice(PIECE_TYPES))
        if self.check_collision(self.current_piece):
            self.game_over = True

    def update(self):
        if not self.move_piece(self.current_piece, 1, 0):
            self.lock_piece()

# --- UI Logic ---

def draw_board(stdscr, game):
    stdscr.clear()
    try:
        max_y, max_x = stdscr.getmaxyx()
    except curses.error:
        return

    # Ensure minimum terminal size
    if max_y < BOARD_HEIGHT + 6 or max_x < BOARD_WIDTH + 6:
        stdscr.addstr(0, 0, "Terminal too small! Resize window.")
        stdscr.refresh()
        return

    # Centering calculations
    start_y = (max_y - (BOARD_HEIGHT + 2)) // 2
    start_x = (max_x - (BOARD_WIDTH + 2)) // 2

    # Info header
    stdscr.addstr(start_y - 2, start_x, f"Score: {game.score} | Level: {game.level}")
    stdscr.addstr(start_y - 1, start_x, f"Lines: {game.lines_cleared}")

    # Draw Board Boundary
    for r in range(BOARD_HEIGHT + 2):
        for c in range(BOARD_WIDTH + 2):
            if r == 0 or r == BOARD_HEIGHT + 1 or c == 0 or c == BOARD_WIDTH + 1:
                try: stdscr.addch(start_y + r, start_x + c, '#')
                except: pass
            else:
                try: stdscr.addch(start_y + r, start_x + c, ' ')
                except: pass

    # Draw settled blocks
    for r in range(BOARD_HEIGHT):
        for c in range(BOARD_WIDTH):
            if game.board[r][c] != 0:
                try: stdscr.addch(start_y + r + 1, start_x + c + 1, '█')
                except: pass

    # Draw current piece
    if not game.game_over:
        for ry, rx in game.current_piece.get_coords():
            if 0 <= ry < BOARD_HEIGHT and 0 <= rx < BOARD_WIDTH:
                try: stdscr.addch(start_y + ry + 1, start_x + rx + 1, '▒')
                except: pass

    if game.game_over:
        msg = " GAME OVER! "
        try: stdscr.addstr(start_y + BOARD_HEIGHT + 2, start_x, msg, curses.A_BOLD)
        except: pass

    stdscr.refresh()

def main(stdscr):
    curses.curs_set(0)
    stdscr.nodelay(True)
    stdscr.keypad(True)
    
    game = TetrisGame()
    last_tick = time.time()

    while not game.game_over:
        try:
            key = stdscr.getch()
        except:
            key = -1

        if key == ord('q') or key == ord('Q') or key == 27:
            break
        elif key == curses.KEY_LEFT:
            game.move_piece(game.current_piece, 0, -1)
        elif key == curses.KEY_RIGHT:
            game.move_piece(game.current_piece, 0, 1)
        elif key == curses.KEY_DOWN:
            game.move_piece(game.current_piece, 1, 0)
        elif key == curses.KEY_UP:
            game.rotate_piece(game.current_piece)

        now = time.time()
        if now - last_tick > game.speed:
            game.update()
            last_tick = now

        draw_board(stdscr, game)
        time.sleep(0.03)

    draw_board(stdscr, game)
    stdscr.nodelay(False)
    stdscr.getch()

if __name__ == "__main__":
    try:
        curses.wrapper(main)
    except ImportError:
        print("Error: 'curses' module not found. If on Windows, run: pip install windows-curses")
        sys.exit(1)

# Fragile parts of this implementation:
# 1. Platform dependency: Requires 'windows-curses' on Windows as it's not in the standard library.
# 2. Wall-kick complexity: Uses a basic 4-step offset kick, not the full SRS standard.
# 3. Terminal Resizing: Static layout; resizing the window during play may cause visual breaks.
# 4. Unicode Rendering: Uses block characters (█, ▒) which may render poorly in some terminal fonts.
# 5. Input Latency: Relies on a sleep-based loop which can feel jittery on some systems.