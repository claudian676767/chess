"""Board detection and piece recognition from a screenshot.

Pipeline:
  1. find_board()      -> locate the 8x8 board inside the screenshot
  2. square_features() -> background-independent features per square
  3. classify_board()  -> match features against piece templates
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

FEAT = 32                # feature image size (FEAT x FEAT)
BG_DIST = 38.0           # colour distance that counts as "not background"
EMPTY_FRACTION = 0.04    # below this foreground fraction a square is empty
PIECES = "PNBRQKpnbrqk"  # white upper-case, black lower-case

# Standard starting position as 8 rows (top row = rank 8), used for calibration.
START_ROWS = ["rnbqkbnr", "pppppppp", "........", "........",
              "........", "........", "PPPPPPPP", "RNBQKBNR"]


# --------------------------------------------------------------------------- #
# Loading
# --------------------------------------------------------------------------- #
def load_image(path: str | Path) -> np.ndarray:
    # imdecode(fromfile) instead of imread: works with non-ASCII paths on Windows
    try:
        img = cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_COLOR)
    except OSError:
        img = None
    if img is None:
        raise ValueError(f"Could not read image: {path}")
    return img


def pil_to_bgr(pil_img) -> np.ndarray:
    rgb = np.array(pil_img.convert("RGB"))
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)


# --------------------------------------------------------------------------- #
# Board detection
# --------------------------------------------------------------------------- #
def _line_profile(gray: np.ndarray, axis: int) -> np.ndarray:
    """Score each column (axis=1) or row (axis=0) for being an internal board line.

    Along an internal grid line of a checkerboard the edge flips between
    light->dark and dark->light every square, so the line has strong positive
    AND negative gradients. Product of both sums highlights exactly that.
    """
    if axis == 1:
        g = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
        pos = np.clip(g, 0, None).sum(axis=0)
        neg = np.clip(-g, 0, None).sum(axis=0)
    else:
        g = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
        pos = np.clip(g, 0, None).sum(axis=1)
        neg = np.clip(-g, 0, None).sum(axis=1)
    prof = np.sqrt(pos * neg)
    # spread peaks by +-1px so non-integer square sizes still hit them
    prof = np.maximum.reduce([prof, np.roll(prof, 1), np.roll(prof, -1)])
    return prof / (prof.max() + 1e-6)


def _best_grid(prof: np.ndarray, min_sq: float, max_sq: float):
    """Find start, square size maximising the 7 internal line scores."""
    n = len(prof)
    best = (-1.0, 0.0, 0.0)
    sizes = np.arange(min_sq, max_sq + 0.01, 0.5)
    for s in sizes:
        max_start = n - 8 * s
        if max_start < 0:
            break
        starts = np.arange(0, int(max_start) + 1)
        score = np.zeros(len(starts), dtype=np.float32)
        for k in range(1, 8):
            idx = np.round(starts + k * s).astype(int)
            score += prof[np.clip(idx, 0, n - 1)]
        # penalise if the line between the 7 picks is also strong at half-steps
        # (guards against locking onto a pattern with half the square size)
        half = np.zeros(len(starts), dtype=np.float32)
        for k in range(1, 8):
            idx = np.round(starts + (k - 0.5) * s).astype(int)
            half += prof[np.clip(idx, 0, n - 1)]
        score = score - 0.5 * half
        i = int(np.argmax(score))
        if score[i] > best[0]:
            best = (float(score[i]), float(starts[i]), float(s))
    return best


def find_board(img: np.ndarray) -> tuple[int, int, int, int]:
    """Return (x, y, w, h) of the board in the image."""
    h, w = img.shape[:2]
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32)
    min_side = min(h, w)
    min_sq = max(8.0, min_side / 8 * 0.25)

    sx, x0, qx = _best_grid(_line_profile(gray, 1), min_sq, w / 8.0)
    sy, y0, qy = _best_grid(_line_profile(gray, 0), min_sq, h / 8.0)

    # Squares must be square. If the two axes disagree, fall back to the
    # smaller-error assumption that the board is the whole (cropped) image.
    if qx <= 0 or qy <= 0 or abs(qx - qy) / max(qx, qy) > 0.06:
        side = min(h, w)
        return (0, 0, side, side)
    q = (qx + qy) / 2
    # The 7-internal-lines search can land one square off when an edge file is
    # empty; pick the shift whose 64 squares look most like a checkerboard.
    best = None
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            bx, by = x0 + dx * q, y0 + dy * q
            if bx < -0.5 or by < -0.5 or bx + 8 * q > w + 0.5 or by + 8 * q > h + 0.5:
                continue
            sc = _checker_score(img, bx, by, q)
            if best is None or sc > best[0]:
                best = (sc, bx, by)
    _, x0, y0 = best
    side = int(round(8 * q))
    x, y = max(0, int(round(x0))), max(0, int(round(y0)))
    side = min(side, w - x, h - y)
    return (x, y, side, side)


def _checker_score(img: np.ndarray, x0: float, y0: float, q: float) -> float:
    """How checkerboard-like is the 8x8 grid at (x0, y0) with square size q."""
    cols = np.zeros((8, 8, 3), np.float32)
    for r in range(8):
        for c in range(8):
            ya, yb = int(round(y0 + r * q)), int(round(y0 + (r + 1) * q))
            xa, xb = int(round(x0 + c * q)), int(round(x0 + (c + 1) * q))
            cols[r, c] = _background_color(img[ya:yb, xa:xb])
    parity = (np.indices((8, 8)).sum(axis=0) % 2).astype(bool)
    a, b = cols[parity], cols[~parity]
    between = np.linalg.norm(np.median(a, 0) - np.median(b, 0))
    # mean, not median: a row/column of non-board pixels must hurt the score
    within = np.mean(np.linalg.norm(a - np.median(a, 0), axis=1)) + \
        np.mean(np.linalg.norm(b - np.median(b, 0), axis=1))
    return float(between - 2 * within)


def crop_board(img: np.ndarray, box: tuple[int, int, int, int]) -> np.ndarray:
    x, y, w, h = box
    return img[y:y + h, x:x + w]


def split_squares(board: np.ndarray) -> list[list[np.ndarray]]:
    """Return 8x8 list of square images, [row][col], row 0 = top of image."""
    h, w = board.shape[:2]
    out = []
    for r in range(8):
        row = []
        for c in range(8):
            y0, y1 = round(r * h / 8), round((r + 1) * h / 8)
            x0, x1 = round(c * w / 8), round((c + 1) * w / 8)
            row.append(board[y0:y1, x0:x1])
        out.append(row)
    return out


# --------------------------------------------------------------------------- #
# Per-square features
# --------------------------------------------------------------------------- #
@dataclass
class SquareFeature:
    empty: bool
    fg_fraction: float
    mask: np.ndarray | None = None   # FEATxFEAT float32 0..1 silhouette
    gray: np.ndarray | None = None   # FEATxFEAT float32 0..1 luminance (in mask)
    brightness: float = 0.0          # mean luminance of the piece pixels


def _background_color(sq: np.ndarray) -> np.ndarray:
    h, w = sq.shape[:2]
    b = max(1, min(h, w) // 12)
    border = np.concatenate([
        sq[:b].reshape(-1, 3), sq[-b:].reshape(-1, 3),
        sq[:, :b].reshape(-1, 3), sq[:, -b:].reshape(-1, 3),
    ]).astype(np.float32)
    return np.median(border, axis=0)


def board_colors(squares) -> list[np.ndarray]:
    """The board's two square colours (median over each colour's squares)."""
    cols = np.array([[_background_color(squares[r][c]) for c in range(8)] for r in range(8)])
    parity = (np.indices((8, 8)).sum(axis=0) % 2).astype(bool)
    return [np.median(cols[~parity], axis=0), np.median(cols[parity], axis=0)]


def square_features(sq: np.ndarray, extra_bg=()) -> SquareFeature:
    """extra_bg: other colours to treat as background (the board's two square
    colours), which removes coordinate labels drawn in the opposite colour."""
    h, w = sq.shape[:2]
    inset = max(1, min(h, w) // 12)
    inner = sq[inset:h - inset, inset:w - inset].astype(np.float32)
    fg = np.ones(inner.shape[:2], bool)
    for bg in (_background_color(sq), *extra_bg):
        fg &= np.linalg.norm(inner - bg, axis=2) > BG_DIST
    fg = fg.astype(np.uint8)
    inner = inner.astype(np.uint8)
    fg = cv2.morphologyEx(fg, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))

    # keep only reasonably large blobs (drops coordinate labels / dots)
    contours, _ = cv2.findContours(fg, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    # Keep the piece, drop small separate blobs such as coordinate labels:
    # tiny contours relative to the square or to the largest blob are dropped.
    areas = [cv2.contourArea(c) for c in contours]
    if areas:
        area_min = max(0.005 * fg.size, 0.03 * max(areas))
        contours = [c for c, a in zip(contours, areas) if a >= area_min]
    filled = np.zeros_like(fg)
    if contours:
        cv2.drawContours(filled, contours, -1, 1, thickness=cv2.FILLED)
    frac = float(filled.mean())
    if frac < EMPTY_FRACTION:
        return SquareFeature(empty=True, fg_fraction=frac)

    ys, xs = np.nonzero(filled)
    y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    m = filled[y0:y1, x0:x1].astype(np.float32)
    g = cv2.cvtColor(inner[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY).astype(np.float32) / 255.0

    # pad to square, keeping aspect ratio, then resize -> scale invariant
    hh, ww = m.shape
    side = max(hh, ww)
    pm = np.zeros((side, side), np.float32)
    pg = np.zeros((side, side), np.float32)
    oy, ox = (side - hh) // 2, (side - ww) // 2
    pm[oy:oy + hh, ox:ox + ww] = m
    pg[oy:oy + hh, ox:ox + ww] = g * m
    pm = cv2.resize(pm, (FEAT, FEAT), interpolation=cv2.INTER_AREA)
    pg = cv2.resize(pg, (FEAT, FEAT), interpolation=cv2.INTER_AREA)
    bright = float((g * m).sum() / max(m.sum(), 1.0))
    return SquareFeature(False, frac, pm, pg, bright)


# --------------------------------------------------------------------------- #
# Templates
# --------------------------------------------------------------------------- #
@dataclass
class Templates:
    masks: dict[str, np.ndarray]
    grays: dict[str, np.ndarray]
    bright: dict[str, float]

    def save(self, path: str | Path) -> None:
        data = {}
        for p in PIECES:
            key = ("w" if p.isupper() else "b") + p.upper()
            data[f"mask_{key}"] = self.masks[p]
            data[f"gray_{key}"] = self.grays[p]
            data[f"bright_{key}"] = np.float32(self.bright[p])
        np.savez_compressed(str(path), **data)

    @classmethod
    def load(cls, path: str | Path) -> "Templates":
        d = np.load(str(path))
        masks, grays, bright = {}, {}, {}
        for p in PIECES:
            key = ("w" if p.isupper() else "b") + p.upper()
            masks[p] = d[f"mask_{key}"]
            grays[p] = d[f"gray_{key}"]
            bright[p] = float(d[f"bright_{key}"])
        return cls(masks, grays, bright)


def build_templates_from_start(board: np.ndarray, flipped: bool = False) -> Templates:
    """Build templates from a cropped board image of the starting position."""
    squares = split_squares(board)
    bgs = board_colors(squares)
    rows = START_ROWS if not flipped else [r[::-1] for r in START_ROWS[::-1]]
    acc: dict[str, list[SquareFeature]] = {p: [] for p in PIECES}
    for r in range(8):
        for c in range(8):
            p = rows[r][c]
            if p == ".":
                continue
            f = square_features(squares[r][c], bgs)
            if f.empty:
                raise ValueError(
                    f"Calibration failed: expected '{p}' at row {r}, col {c} but "
                    "the square looks empty. Is this the starting position and is "
                    "the board cropped correctly?")
            acc[p].append(f)
    masks = {p: np.mean([f.mask for f in fs], axis=0) for p, fs in acc.items()}
    grays = {p: np.mean([f.gray for f in fs], axis=0) for p, fs in acc.items()}
    bright = {p: float(np.mean([f.brightness for f in fs])) for p, fs in acc.items()}
    return Templates(masks, grays, bright)


# --------------------------------------------------------------------------- #
# Classification
# --------------------------------------------------------------------------- #
def classify_square(f: SquareFeature, t: Templates) -> tuple[str, float]:
    """Return (piece char or '.', confidence 0..1)."""
    if f.empty:
        return ".", 1.0 - f.fg_fraction / EMPTY_FRACTION * 0.5
    # Compare against all 12 templates: silhouette + inner shading + overall
    # brightness (each piece type has its own white/black brightness).
    scores = {}
    for p in PIECES:
        dm = np.abs(f.mask - t.masks[p]).mean()
        dg = np.abs(f.gray - t.grays[p]).mean()
        db = abs(f.brightness - t.bright[p])
        scores[p] = dm + 0.5 * dg + 0.5 * db
    ranked = sorted(scores.items(), key=lambda kv: kv[1])
    best, second = ranked[0], ranked[1]
    conf = float(np.clip((second[1] - best[1]) / (second[1] + 1e-6) * 3, 0, 1))
    return best[0], conf


def classify_board(board: np.ndarray, t: Templates):
    """Return (rows, confidences) with rows as 8 strings, row 0 = top of image."""
    squares = split_squares(board)
    bgs = board_colors(squares)
    rows, confs = [], []
    for r in range(8):
        row, crow = "", []
        for c in range(8):
            p, conf = classify_square(square_features(squares[r][c], bgs), t)
            row += p
            crow.append(conf)
        rows.append(row)
        confs.append(crow)
    return rows, confs


def looks_flipped(rows: list[str]) -> bool:
    """Heuristic: white pieces mostly at the top of the image means black is at the bottom."""
    def mean_row(chars):
        pos = [r for r, row in enumerate(rows) for ch in row if ch in chars]
        return np.mean(pos) if pos else None

    wk, bk = mean_row("K"), mean_row("k")
    if wk is not None and bk is not None and wk != bk:
        # kings are a strong signal but can wander; combine with all pieces
        w_all, b_all = mean_row("PNBRQK"), mean_row("pnbrqk")
        wp, bp = mean_row("P"), mean_row("p")
        votes = int(wk < bk) + int(w_all < b_all) + int(
            (3.5 if wp is None else wp) < (3.5 if bp is None else bp))
        return votes >= 2
    w_all, b_all = mean_row("PNBRQK"), mean_row("pnbrqk")
    if w_all is None or b_all is None:
        return False
    return bool(w_all < b_all)
