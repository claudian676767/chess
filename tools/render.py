"""Render synthetic board screenshots with python-chess (dev/test only, needs cairosvg)."""
from __future__ import annotations

import io

import cairosvg
import chess
import chess.svg
import cv2
import numpy as np


def render_board(board: chess.Board, size: int = 480, flipped: bool = False,
                 colors: dict | None = None, lastmove=None, coordinates: bool = False) -> np.ndarray:
    check = board.king(board.turn) if board.is_check() else None
    svg = chess.svg.board(board, size=size, flipped=flipped, coordinates=coordinates,
                          colors=colors or {}, lastmove=lastmove, check=check)
    png = cairosvg.svg2png(bytestring=svg.encode(), output_width=size, output_height=size)
    arr = np.frombuffer(png, np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_UNCHANGED)
    if img.shape[2] == 4:
        alpha = img[:, :, 3:4].astype(np.float32) / 255
        img = (img[:, :, :3] * alpha + 255 * (1 - alpha)).astype(np.uint8)
    return img


def embed(board_img: np.ndarray, canvas=(900, 1400), at=(120, 200), bg=(40, 38, 36),
          rng: np.random.Generator | None = None) -> np.ndarray:
    """Place the board in a larger 'screenshot' with some UI-ish clutter."""
    h, w = canvas
    img = np.full((h, w, 3), bg, np.uint8)
    rng = rng or np.random.default_rng(0)
    for _ in range(12):  # fake buttons / text blocks
        x, y = int(rng.integers(0, w - 120)), int(rng.integers(0, h - 40))
        col = tuple(int(v) for v in rng.integers(60, 200, 3))
        cv2.rectangle(img, (x, y), (x + int(rng.integers(40, 200)), y + int(rng.integers(10, 40))), col, -1)
        cv2.putText(img, "Player 1500", (x, y + 60), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (220, 220, 220), 1)
    y, x = at
    bh, bw = board_img.shape[:2]
    img[y:y + bh, x:x + bw] = board_img
    return img


def render_with_pieceset(board: chess.Board, pieces_dir: str, size: int = 480, flipped: bool = False,
                         light=(181, 217, 240), dark=(99, 136, 181), highlight=None,
                         labels: bool = False) -> np.ndarray:
    """Render a board using a folder of wP.svg ... bK.svg files (BGR colours)."""
    q = size / 8
    img = np.zeros((size, size, 3), np.uint8)
    cache = {}
    for r in range(8):
        for c in range(8):
            sq = chess.square(7 - c, r) if flipped else chess.square(c, 7 - r)
            y0, y1, x0, x1 = round(r * q), round((r + 1) * q), round(c * q), round((c + 1) * q)
            col = light if (r + c) % 2 == 0 else dark
            if highlight and sq in highlight:
                col = (100, 220, 220)
            img[y0:y1, x0:x1] = col
            p = board.piece_at(sq)
            if not p:
                continue
            name = ("w" if p.color else "b") + p.symbol().upper()
            key = (name, y1 - y0, x1 - x0)
            if key not in cache:
                with open(f"{pieces_dir}/{name}.svg", "rb") as fh:
                    png = cairosvg.svg2png(bytestring=fh.read(), output_width=x1 - x0, output_height=y1 - y0)
                cache[key] = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_UNCHANGED)
            pi = cache[key]
            a = pi[:, :, 3:4].astype(np.float32) / 255
            img[y0:y1, x0:x1] = (pi[:, :, :3] * a + img[y0:y1, x0:x1] * (1 - a)).astype(np.uint8)
    if labels:  # site-style coordinates drawn inside the edge squares
        fs = q / 110
        for i in range(8):
            rank = str(i + 1) if flipped else str(8 - i)
            col = dark if i % 2 == 0 else light
            cv2.putText(img, rank, (round(q * 0.04), round(i * q + q * 0.22)), cv2.FONT_HERSHEY_SIMPLEX,
                        fs, col, max(1, round(q / 40)), cv2.LINE_AA)
            f = "hgfedcba"[i] if flipped else "abcdefgh"[i]
            col = dark if (7 + i) % 2 == 0 else light
            cv2.putText(img, f, (round((i + 1) * q - q * 0.2), round(8 * q - q * 0.05)), cv2.FONT_HERSHEY_SIMPLEX,
                        fs, col, max(1, round(q / 40)), cv2.LINE_AA)
    return img
