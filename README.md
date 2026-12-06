# Stockfish screenshot move reader

A personal study tool. You give it a screenshot of a chess board, it works out the position and asks Stockfish for the best moves.

```
$ python -m chess_reader puzzle.png

Board found at x=301 y=121 size=557px  (white at the bottom)

r . b q k b . r
p p p p . p p p
. . n . . n . .
. . . . p . . Q
. . B . P . . .
. . . . . . . .
P P P P . P P P
R N B . K . N R

FEN: r1bqkb1r/pppp1ppp/2n2n2/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR w KQkq - 0 1

White to move. Stockfish says (eval from White's side, + = White better):
  BEST Qxf7#   (h5f7)  eval     #1  depth 20   1. Qxf7#
  #2   Qd1     (h5d1)  eval  -1.65  depth 19   1. Qd1 Nxe4 2. Nc3 Qh4 ...
```

> Use it for puzzles, books, videos and reviewing finished games. Using engine help during a live game breaks the fair-play rules of every chess site.

## Install

1. Python 3.9 or newer, then, from this folder:
   ```
   pip install -r requirements.txt
   ```
   If that fails while building `chess`, run `pip install --upgrade pip setuptools wheel` first.
2. Stockfish. The tool looks for it in this order: `--engine PATH`, the `STOCKFISH_PATH` environment variable, `stockfish` on your PATH, then the usual install folders.
   - Windows: download it from https://stockfishchess.org/download/ and use `--engine C:\path\to\stockfish.exe`, or set `STOCKFISH_PATH`.
   - macOS: `brew install stockfish`
   - Linux: `sudo apt install stockfish`

## Phone page (no computer needed)

`web/mobile.html` is a single page that does everything in the browser. Tap in moves for both sides and it shows the best move after each one (undo/redo, move list, promotion, flip for Black), or set up a position or read a screenshot. It uses board reading in JavaScript and Stockfish 10 compiled to JavaScript, loaded from jsDelivr. It's published as a Claude artifact, so it opens in the Claude app. Pick a screenshot from your photos and the best move appears. Calibration is saved in that browser.

To rebuild it after changing `web/mobile.src.html`:

```
python tools/build_mobile.py                                      # inline pieces + templates
node tools/mobile_harness.js templates start.png                  # (re)make web/default_templates.json
node tools/mobile_harness.js test CASES_DIR [chess.js] [stockfish.asm.js]   # recognition tests in Chromium
```

## Local website


```
python -m chess_reader web
```

This opens http://127.0.0.1:8000 in your browser. Drop a screenshot on the page, paste one with Ctrl/⌘+V, or click to choose a file. You get:

- the board it read, with an arrow on the best move
- the top moves with evals and lines
- buttons to switch whose turn it is, flip the board or open the position on lichess
- an editable FEN to fix a misread square and re-analyse
- calibration: upload a start-position screenshot from your site once

The site runs only on your computer. To open it from your phone on the same Wi-Fi, start it with `--host 0.0.0.0` and visit `http://<your-computer's-IP>:8000`. Other options: `--port 8080`, `--engine PATH`, `--no-browser`.

## Calibrate once for your board (recommended)

The built-in piece shapes are the classic lichess style (cburnett). Other sites and piece sets look different, so teach the tool your pieces once:

1. Open a board in the **starting position** on your site, with white at the bottom.
2. Take a screenshot, for example `start.png`. Extra UI around the board is fine.
3. Run:
   ```
   python -m chess_reader calibrate start.png
   ```
   It saves your pieces to `~/.chess_reader/templates.npz` and uses them from then on. It should print `Self-check: OK`.

If you later change piece set, calibrate again. If your start screenshot has black at the bottom, add `--black`.

## Analyse a position

Run these from this folder (the one that has `chess_reader/` in it).

```
python -m chess_reader shot.png                 # white to move if white is at the bottom
python -m chess_reader shot.png --turn b        # black to move
python -m chess_reader --clipboard              # use the image on the clipboard (Windows/macOS)
python -m chess_reader shot.png --time 5 --lines 5
python -m chess_reader shot.png --depth 25
```

| Option | What it does |
|---|---|
| `--turn w\|b` | Side to move. Default: the side at the bottom of the screenshot. |
| `--white` / `--black` | Which side is at the bottom. Default: guessed from where the pieces are. |
| `--time S` / `--depth N` | How long Stockfish thinks (default 2 seconds). |
| `--lines N` | How many candidate moves to show (default 3). |
| `--crop X,Y,W,H` | Give the board's pixel box yourself if auto-detection misses it. |
| `--debug board.png` | Save the board crop it found, to check the detection. |
| `--templates FILE` | Use a specific calibration file. |
| `--unicode` | Print the board with chess symbols. |
| `--engine PATH` | Path to Stockfish. |

### What a screenshot can't show

- **Side to move.** Pass `--turn` when it's not the side at the bottom.
- **Castling.** Assumed allowed whenever the king and rook are still on their starting squares.
- **En passant.** Never assumed.

### If it misreads squares

- Calibrate again with a clean start-position screenshot from the same site and piece set.
- Check the crop with `--debug board.png`, and pass `--crop` if the box is wrong.
- Arrows, drawn circles and the move-preview dot can hide pieces. Clear them before taking the screenshot.

If the board it read is not a legal position, it prints the board and FEN and stops instead of calling Stockfish. You can also paste the printed FEN into any analysis board to fix a square.

## How it works

1. **Find the board.** It looks for the 7 evenly spaced lines inside a checkerboard, where the edge flips between light and dark every square. Then it checks the 8×8 squares really alternate colour.
2. **Read each square.** It estimates the square's colour from its edges, so move highlights and board themes don't matter. Whatever differs from that colour is the piece. Its outline is scaled to a fixed size and compared with the 12 calibrated pieces by shape, shading and brightness.
3. **Ask Stockfish.** It uses [python-chess](https://python-chess.readthedocs.io/) to run Stockfish over UCI.

## Development

```
pip install -r requirements-dev.txt
python -m pytest tests                  # synthetic screenshots: random positions, themes, sizes, JPEG, flipped
python tools/make_default_templates.py  # rebuild templates/default.npz
```
