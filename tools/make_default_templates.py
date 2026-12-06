"""Build templates/default.npz from python-chess's built-in piece set."""
import sys
from pathlib import Path

import chess

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from chess_reader import vision  # noqa: E402
from render import render_board  # noqa: E402

img = render_board(chess.Board(), size=640)
t = vision.build_templates_from_start(img)
out = Path(__file__).resolve().parent.parent / "templates" / "default.npz"
t.save(out)
print("wrote", out)
