"""Build web/mobile.html (the phone page) from web/mobile.src.html.

Inlines python-chess's piece drawings and the built-in piece templates
(web/default_templates.json, produced by tools/mobile_harness.js).
"""
import re
from pathlib import Path

import chess.svg

ROOT = Path(__file__).resolve().parent.parent
src = (ROOT / "web" / "mobile.src.html").read_text()
pieces = re.sub(r"\s+", " ", "".join(chess.svg.PIECES.values()))
tfile = ROOT / "web" / "default_templates.json"
templates = tfile.read_text().strip() if tfile.exists() else ""
out = src.replace("/*PIECES*/", pieces).replace('"/*DEFAULT_T*/"', repr(templates) if templates else '""')
(ROOT / "web" / "mobile.html").write_text(out)
print("wrote web/mobile.html", len(out), "bytes", "(with templates)" if templates else "(NO templates)")
