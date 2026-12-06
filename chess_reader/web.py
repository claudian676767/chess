"""Local website: upload or paste a screenshot, get Stockfish's best moves.

Start with:  python -m chess_reader web     then open http://127.0.0.1:8000
Uses only the standard library HTTP server, so no extra installs.
"""
from __future__ import annotations

import json
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import chess
import chess.engine
import chess.svg
import cv2
import numpy as np

from . import vision
from .cli import USER_TEMPLATES, find_engine, fmt_score, load_templates, rows_to_board

STATIC = Path(__file__).resolve().parent / "static"
MAX_UPLOAD = 25 * 1024 * 1024
ENGINE_PATH: str | None = None
_engine_lock = threading.Lock()  # one Stockfish search at a time


class UserError(Exception):
    pass


# --------------------------------------------------------------------------- #
# Core actions (return JSON-able dicts)
# --------------------------------------------------------------------------- #
def decode_image(data: bytes) -> np.ndarray:
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise UserError("That file isn't an image I can read. Use PNG or JPG.")
    return img


def board_svg(board: chess.Board, flipped: bool, best: chess.Move | None) -> str:
    arrows = [chess.svg.Arrow(best.from_square, best.to_square, color="#2f9e44cc")] if best else []
    check = board.king(board.turn) if board.is_check() else None
    return chess.svg.board(board, flipped=flipped, arrows=arrows, check=check, size=440,
                           colors={"square light": "#eeeed2", "square dark": "#769656"})


def run_engine(board: chess.Board, seconds: float, lines: int) -> list[dict]:
    with _engine_lock:
        engine = chess.engine.SimpleEngine.popen_uci(find_engine(ENGINE_PATH))
        try:
            infos = engine.analyse(board, chess.engine.Limit(time=seconds), multipv=lines)
        finally:
            engine.quit()
    out = []
    for info in infos:
        pv = info.get("pv", [])
        if not pv:
            continue
        out.append({
            "san": board.san(pv[0]),
            "uci": pv[0].uci(),
            "eval": fmt_score(info["score"]),
            "depth": info.get("depth"),
            "line": board.variation_san(pv[:10]),
        })
    return out


def analyse_board(board: chess.Board, flipped: bool, seconds: float, lines: int) -> dict:
    res = {"fen": board.fen(), "flipped": flipped,
           "turn": "w" if board.turn == chess.WHITE else "b", "moves": []}
    status = board.status()
    if status != chess.STATUS_VALID:
        problems = [name.lower().replace("_", " ") for name, flag in chess.Status.__members__.items()
                    if flag and flag in status and name != "VALID"]
        res["error"] = ("The position I read isn't legal (" + ", ".join(problems) + "). "
                        "Fix the FEN below, switch whose turn it is, or calibrate for your site.")
        res["svg"] = board_svg(board, flipped, None)
        return res
    if board.is_game_over():
        res["gameover"] = "Game over: " + board.result()
        res["svg"] = board_svg(board, flipped, None)
        return res
    res["moves"] = run_engine(board, seconds, lines)
    best = chess.Move.from_uci(res["moves"][0]["uci"]) if res["moves"] else None
    res["svg"] = board_svg(board, flipped, best)
    return res


def action_analyze(data: bytes, q: dict) -> dict:
    img = decode_image(data)
    box = vision.find_board(img)
    board_img = vision.crop_board(img, box)
    rows, confs = vision.classify_board(board_img, load_templates(None))
    orient = q.get("orient", "auto")
    flipped = vision.looks_flipped(rows) if orient == "auto" else orient == "black"
    turn_q = q.get("turn", "auto")
    if turn_q == "auto":
        turn = chess.BLACK if flipped else chess.WHITE
    else:
        turn = chess.WHITE if turn_q == "w" else chess.BLACK
    board = rows_to_board(rows, flipped, turn)
    res = analyse_board(board, flipped, _seconds(q), _lines(q))
    res["box"] = list(box)
    res["low_confidence"] = [
        chess.square_name(chess.square(7 - c, r) if flipped else chess.square(c, 7 - r))
        for r in range(8) for c in range(8) if confs[r][c] < 0.15]
    res["calibrated"] = USER_TEMPLATES.exists()
    return res


def action_fen(q: dict) -> dict:
    try:
        board = chess.Board(q.get("fen", ""))
    except ValueError as e:
        raise UserError(f"Bad FEN: {e}")
    return analyse_board(board, q.get("orient") == "black", _seconds(q), _lines(q))


def action_calibrate(data: bytes, q: dict) -> dict:
    img = decode_image(data)
    box = vision.find_board(img)
    board_img = vision.crop_board(img, box)
    flipped = q.get("orient") == "black"
    try:
        t = vision.build_templates_from_start(board_img, flipped=flipped)
    except ValueError as e:
        raise UserError(str(e))
    rows, _ = vision.classify_board(board_img, t)
    expected = vision.START_ROWS if not flipped else [r[::-1] for r in vision.START_ROWS[::-1]]
    if rows != expected:
        raise UserError("Calibration didn't read back cleanly, so it wasn't saved. Use a clean "
                        "screenshot of the starting position (no arrows or highlights).")
    USER_TEMPLATES.parent.mkdir(parents=True, exist_ok=True)
    t.save(USER_TEMPLATES)
    return {"ok": True, "message": "Calibrated. Your pieces are saved and will be used from now on."}


def action_reset() -> dict:
    if USER_TEMPLATES.exists():
        USER_TEMPLATES.unlink()
    return {"ok": True, "message": "Calibration removed. Using the built-in pieces."}


def _seconds(q: dict) -> float:
    try:
        return min(max(float(q.get("time", 2)), 0.1), 30.0)
    except ValueError:
        return 2.0


def _lines(q: dict) -> int:
    try:
        return min(max(int(q.get("lines", 3)), 1), 5)
    except ValueError:
        return 3


# --------------------------------------------------------------------------- #
# HTTP
# --------------------------------------------------------------------------- #
class Handler(BaseHTTPRequestHandler):
    server_version = "ChessReader/1.0"

    def log_message(self, fmt, *args):  # quieter console
        pass

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, obj: dict) -> None:
        self._send(code, json.dumps(obj).encode(), "application/json")

    def do_GET(self):
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            self._send(200, (STATIC / "index.html").read_bytes(), "text/html; charset=utf-8")
        elif path == "/api/status":
            self._json(200, {"calibrated": USER_TEMPLATES.exists()})
        else:
            self._send(404, b"Not found", "text/plain")

    def do_POST(self):
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_UPLOAD:
            return self._json(413, {"error": "Image too large (max 25 MB)."})
        data = self.rfile.read(length) if length else b""
        try:
            if url.path == "/api/analyze":
                res = action_analyze(data, q)
            elif url.path == "/api/fen":
                res = action_fen(q)
            elif url.path == "/api/calibrate":
                res = action_calibrate(data, q)
            elif url.path == "/api/reset":
                res = action_reset()
            else:
                return self._send(404, b"Not found", "text/plain")
            self._json(200, res)
        except UserError as e:
            self._json(400, {"error": str(e)})
        except SystemExit as e:  # find_engine() exits when Stockfish is missing
            self._json(500, {"error": str(e)})
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            self._json(500, {"error": f"Something went wrong: {e}"})


def serve(host: str = "127.0.0.1", port: int = 8000, engine: str | None = None, open_browser=True) -> None:
    global ENGINE_PATH
    ENGINE_PATH = engine
    find_engine(engine)  # fail early with a clear message
    httpd = ThreadingHTTPServer((host, port), Handler)
    url = f"http://{'127.0.0.1' if host in ('0.0.0.0', '') else host}:{port}"
    print(f"Chess reader running at {url}  (Ctrl+C to stop)")
    if open_browser:
        import webbrowser
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
