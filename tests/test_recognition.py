"""Synthetic end-to-end recognition tests. Run: python -m pytest tests (needs cairosvg)."""
import random
import sys
from pathlib import Path

import chess
import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
from chess_reader import vision  # noqa: E402
from chess_reader.cli import rows_to_board  # noqa: E402
from render import embed, render_board  # noqa: E402

THEMES = [
    {},  # python-chess default (lichess-like brown)
    {"square light": "#ebecd0", "square dark": "#779556"},  # green
    {"square light": "#dee3e6", "square dark": "#8ca2ad"},  # blue
]


def random_position(rng: random.Random) -> chess.Board:
    b = chess.Board()
    for _ in range(rng.randint(10, 70)):
        moves = list(b.legal_moves)
        if not moves or b.is_game_over():
            break
        b.push(rng.choice(moves))
    return b


def recognise(img, templates, flipped_hint=None):
    box = vision.find_board(img)
    board_img = vision.crop_board(img, box)
    rows, _ = vision.classify_board(board_img, templates)
    flipped = vision.looks_flipped(rows) if flipped_hint is None else flipped_hint
    return box, rows_to_board(rows, flipped, chess.WHITE)


def run_case(seed, templates):
    rng = random.Random(seed)
    nrng = np.random.default_rng(seed)
    b = random_position(rng)
    flipped = rng.random() < 0.3
    size = rng.choice([360, 403, 517, 640, 777])
    lastmove = b.peek() if b.move_stack else None
    img = render_board(b, size=size, flipped=flipped, colors=rng.choice(THEMES), lastmove=lastmove)
    scale = rng.uniform(0.85, 1.25)  # non-integer square size
    img = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    h, w = img.shape[:2]
    canvas = (h + 300, w + 500)
    at = (int(nrng.integers(20, 280)), int(nrng.integers(20, 480)))
    shot = embed(img, canvas=canvas, at=at, rng=nrng)
    ok, enc = cv2.imencode(".jpg", shot, [cv2.IMWRITE_JPEG_QUALITY, rng.choice([75, 90, 100])])
    shot = cv2.imdecode(enc, cv2.IMREAD_COLOR)
    box, got = recognise(shot, templates, flipped_hint=flipped)
    return b.board_fen(), got.board_fen(), box, (at[1], at[0], w), flipped


def test_start_position_readback():
    t = vision.Templates.load(ROOT / "templates" / "default.npz")
    img = render_board(chess.Board(), size=480)
    rows, _ = vision.classify_board(img, t)
    assert rows == vision.START_ROWS


def test_random_screenshots():
    t = vision.Templates.load(ROOT / "templates" / "default.npz")
    fails = []
    for seed in range(60):
        want, got, box, truth, fl = run_case(seed, t)
        if want != got:
            fails.append((seed, want, got, box, truth, fl))
    for f in fails:
        print(f)
    assert len(fails) <= 1, f"{len(fails)} failures"


def test_flip_detection():
    t = vision.Templates.load(ROOT / "templates" / "default.npz")
    img = render_board(chess.Board(), size=480, flipped=True)
    _, got = recognise(img, t)
    assert got.board_fen() == chess.Board().board_fen()
    # mid-game positions: orientation is a guess, but it should usually be right
    right = 0
    for seed in range(20):
        b = random_position(random.Random(seed))
        for flipped in (False, True):
            _, got = recognise(render_board(b, size=480, flipped=flipped), t)
            right += got.board_fen() == b.board_fen()
    assert right >= 36, f"orientation right in {right}/40"


def test_king_in_check_highlight():
    t = vision.Templates.load(ROOT / "templates" / "default.npz")
    checks = []
    seed = 0
    while len(checks) < 10:
        b = random_position(random.Random(1000 + seed))
        seed += 1
        if b.is_check():
            checks.append(b)
    wrong = [b.fen() for b in checks
             if recognise(render_board(b, size=480), t, flipped_hint=False)[1].board_fen() != b.board_fen()]
    assert not wrong, wrong
