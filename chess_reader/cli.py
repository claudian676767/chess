"""Command line entry point: screenshot in, Stockfish analysis out."""
from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path

import chess
import chess.engine

from . import vision

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_TEMPLATES = ROOT / "templates" / "default.npz"
USER_TEMPLATES = Path.home() / ".chess_reader" / "templates.npz"


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def find_engine(explicit: str | None) -> str:
    for cand in (explicit, os.environ.get("STOCKFISH_PATH"), shutil.which("stockfish"),
                 "/usr/games/stockfish", "/opt/homebrew/bin/stockfish",
                 "/usr/local/bin/stockfish"):
        if cand and Path(cand).exists():
            return cand
    sys.exit("Stockfish not found. Install it and/or pass --engine PATH "
             "(or set STOCKFISH_PATH).")


def get_image(args):
    if args.clipboard:
        try:
            from PIL import ImageGrab
        except ImportError:
            sys.exit("--clipboard needs Pillow: pip install pillow")
        clip = ImageGrab.grabclipboard()
        if clip is None or isinstance(clip, list):
            sys.exit("No image found on the clipboard.")
        return vision.pil_to_bgr(clip)
    if not args.image:
        sys.exit("Give a screenshot path, or use --clipboard.")
    return vision.load_image(args.image)


def locate(img, crop: str | None):
    if crop:
        x, y, w, h = (int(v) for v in crop.split(","))
        side = min(w, h)
        return (x, y, side, side)
    return vision.find_board(img)


def load_templates(path: str | None) -> vision.Templates:
    if path:
        return vision.Templates.load(path)
    if USER_TEMPLATES.exists():
        return vision.Templates.load(USER_TEMPLATES)
    return vision.Templates.load(DEFAULT_TEMPLATES)


def rows_to_board(rows: list[str], flipped: bool, turn: chess.Color) -> chess.Board:
    board = chess.Board(None)
    for r in range(8):
        for c in range(8):
            ch = rows[r][c]
            if ch == ".":
                continue
            if flipped:
                sq = chess.square(7 - c, r)
            else:
                sq = chess.square(c, 7 - r)
            board.set_piece_at(sq, chess.Piece.from_symbol(ch))
    board.turn = turn
    # Castling rights can't be seen in a picture: assume available when the
    # king and rook still sit on their home squares.
    rights = ""
    if board.piece_at(chess.E1) == chess.Piece.from_symbol("K"):
        if board.piece_at(chess.H1) == chess.Piece.from_symbol("R"):
            rights += "K"
        if board.piece_at(chess.A1) == chess.Piece.from_symbol("R"):
            rights += "Q"
    if board.piece_at(chess.E8) == chess.Piece.from_symbol("k"):
        if board.piece_at(chess.H8) == chess.Piece.from_symbol("r"):
            rights += "k"
        if board.piece_at(chess.A8) == chess.Piece.from_symbol("r"):
            rights += "q"
    board.set_castling_fen(rights or "-")
    return board


def fmt_score(score: chess.engine.PovScore) -> str:
    s = score.white()
    if s.is_mate():
        m = s.mate()
        return f"#{m}" if m > 0 else f"#-{-m}"
    return f"{s.score() / 100:+.2f}"


# --------------------------------------------------------------------------- #
# Commands
# --------------------------------------------------------------------------- #
def cmd_calibrate(args) -> None:
    img = get_image(args)
    box = locate(img, args.crop)
    board_img = vision.crop_board(img, box)
    t = vision.build_templates_from_start(board_img, flipped=args.black)
    out = Path(args.out) if args.out else USER_TEMPLATES
    out.parent.mkdir(parents=True, exist_ok=True)
    t.save(out)
    # sanity check: re-read the same screenshot
    rows, _ = vision.classify_board(board_img, t)
    expected = vision.START_ROWS if not args.black else [r[::-1] for r in vision.START_ROWS[::-1]]
    ok = rows == expected
    print(f"Board found at x={box[0]} y={box[1]} size={box[2]}px")
    print(f"Saved templates to {out}")
    print("Self-check:", "OK - start position read back correctly" if ok
          else "WARNING - start position did not read back exactly:\n" + "\n".join(rows))


def cmd_analyze(args) -> None:
    img = get_image(args)
    box = locate(img, args.crop)
    board_img = vision.crop_board(img, box)
    if args.debug:
        import cv2
        cv2.imwrite(args.debug, board_img)
    t = load_templates(args.templates)
    rows, confs = vision.classify_board(board_img, t)

    if args.black:
        flipped = True
    elif args.white:
        flipped = False
    else:
        flipped = vision.looks_flipped(rows)

    if args.turn:
        turn = chess.WHITE if args.turn == "w" else chess.BLACK
    else:  # default: the side playing from the bottom of the screen
        turn = chess.BLACK if flipped else chess.WHITE

    board = rows_to_board(rows, flipped, turn)

    print(f"Board found at x={box[0]} y={box[1]} size={box[2]}px"
          f"  ({'black' if flipped else 'white'} at the bottom)")
    print()
    print(board.unicode(invert_color=True, borders=False) if args.unicode else board)
    print()
    print("FEN:", board.fen())
    low = [(chess.square_name(chess.square(7 - c, r) if flipped else chess.square(c, 7 - r)),
            rows[r][c]) for r in range(8) for c in range(8) if confs[r][c] < 0.15]
    if low:
        print("Low-confidence squares:", ", ".join(f"{s}={p}" for s, p in low))

    status = board.status()
    if status != chess.STATUS_VALID:
        print("\nThe recognised position is not legal, so it was not sent to Stockfish.")
        print("Problems:", ", ".join(name for name, flag in chess.Status.__members__.items()
                                     if flag and flag in status and name != "VALID"))
        print("Tips: check --turn, try --white/--black, --crop, or run 'calibrate' "
              "with a start-position screenshot from your site.")
        sys.exit(2)

    if board.is_game_over():
        print("\nGame over:", board.result())
        return

    engine = chess.engine.SimpleEngine.popen_uci(find_engine(args.engine))
    try:
        if args.threads:
            engine.configure({"Threads": args.threads})
        limit = chess.engine.Limit(depth=args.depth) if args.depth else chess.engine.Limit(time=args.time)
        infos = engine.analyse(board, limit, multipv=args.lines)
    finally:
        engine.quit()

    side = "White" if board.turn == chess.WHITE else "Black"
    print(f"\n{side} to move. Stockfish says (eval from White's side, + = White better):")
    for i, info in enumerate(infos, 1):
        pv = info.get("pv", [])
        if not pv:
            continue
        san_line = board.variation_san(pv[:args.pv_len])
        tag = "BEST" if i == 1 else f"#{i}  "
        print(f"  {tag} {board.san(pv[0]):<7} ({pv[0].uci()})  eval {fmt_score(info['score']):>6}"
              f"  depth {info.get('depth', '?')}   {san_line}")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="chess-reader",
        description="Read a chess position from a screenshot and ask Stockfish for the best move.")
    sub = p.add_subparsers(dest="cmd")

    def common(sp):
        sp.add_argument("image", nargs="?", help="screenshot file (png/jpg)")
        sp.add_argument("--clipboard", action="store_true", help="read the image from the clipboard")
        sp.add_argument("--crop", metavar="X,Y,W,H", help="board position in pixels (skip auto-detect)")
        sp.add_argument("--black", action="store_true", help="black is at the bottom of the screenshot")

    a = sub.add_parser("analyze", help="analyse a screenshot (default command)")
    common(a)
    a.add_argument("--white", action="store_true", help="white is at the bottom (skip auto-detect)")
    a.add_argument("--turn", choices=["w", "b"], help="side to move (default: side at the bottom)")
    a.add_argument("--time", type=float, default=2.0, help="seconds to think (default 2)")
    a.add_argument("--depth", type=int, help="search depth instead of time")
    a.add_argument("--lines", type=int, default=3, help="number of candidate moves (default 3)")
    a.add_argument("--pv-len", type=int, default=8, help="moves of each line to show")
    a.add_argument("--threads", type=int, help="Stockfish threads")
    a.add_argument("--engine", help="path to the Stockfish binary")
    a.add_argument("--templates", help="templates .npz file (default: your calibration, else built-in)")
    a.add_argument("--unicode", action="store_true", help="print the board with unicode pieces")
    a.add_argument("--debug", metavar="PNG", help="save the detected board crop here")
    a.set_defaults(func=cmd_analyze)

    c = sub.add_parser("calibrate", help="learn your site's piece set from a start-position screenshot")
    common(c)
    c.add_argument("--out", help=f"where to save templates (default {USER_TEMPLATES})")
    c.set_defaults(func=cmd_calibrate)

    w = sub.add_parser("web", help="start the website (upload screenshots in your browser)")
    w.add_argument("--port", type=int, default=8000)
    w.add_argument("--host", default="127.0.0.1",
                   help="use 0.0.0.0 to open it from your phone on the same Wi-Fi")
    w.add_argument("--engine", help="path to the Stockfish binary")
    w.add_argument("--no-browser", action="store_true", help="don't open a browser tab")
    w.set_defaults(func=cmd_web)
    return p


def cmd_web(args) -> None:
    from .web import serve
    serve(args.host, args.port, args.engine, open_browser=not args.no_browser)


def main(argv=None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("analyze", "calibrate", "web", "-h", "--help"):
        argv.insert(0, "analyze")
    args = build_parser().parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
