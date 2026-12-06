// Drives web/mobile.html in headless Chromium (needs playwright).
//   node tools/mobile_harness.js templates <start.png>         -> writes web/default_templates.json
//   node tools/mobile_harness.js test <cases-dir> [chess.js] [stockfish.asm.js]
// CDN scripts can be served from local copies (optional 3rd/4th args) to run offline.
const { chromium } = require('playwright');
const fs = require('fs'), path = require('path');
const ROOT = path.resolve(__dirname, '..');
const [mode, arg, chessJs, sfJs] = process.argv.slice(2);

async function open() {
  const b = await chromium.launch();
  const p = await b.newPage();
  p.on('pageerror', e => console.log('PAGE ERROR', e.message));
  await p.route('**/*', r => {
    const u = r.request().url();
    if (chessJs && /chess(\.min)?\.js$/.test(u)) return r.fulfill({ path: chessJs, contentType: 'text/javascript' });
    if (sfJs && u.includes('stockfish.asm.js')) return r.fulfill({ path: sfJs, contentType: 'text/javascript' });
    if (u.includes('fonts.g')) return r.abort();
    return r.continue();
  });
  await p.goto('file://' + path.join(ROOT, 'web', 'mobile.html'));
  await p.waitForFunction(() => window.__cr);
  return [b, p];
}
const imgData = (p, file) => p.evaluate(async b64 => {
  const blob = await (await fetch('data:image/png;base64,' + b64)).blob();
  window.__img = await window.__cr.loadImage(new File([blob], 'x.png', { type: 'image/png' }));
}, fs.readFileSync(file).toString('base64'));

(async () => {
  const [b, p] = await open();
  if (mode === 'templates') {
    await imgData(p, arg);
    const t = await p.evaluate(() => { const c = window.__cr, img = window.__img;
      return c.packT(c.buildTemplates(img, c.findBoard(img), false)); });
    fs.writeFileSync(path.join(ROOT, 'web', 'default_templates.json'), t);
    console.log('wrote web/default_templates.json');
  } else {
    const man = JSON.parse(fs.readFileSync(path.join(arg, 'manifest.json')));
    const res = {};
    for (const set of [...new Set(man.map(m => m.set))]) {
      if (set !== 'default') {  // calibrate with that set's start screenshot
        await imgData(p, path.join(arg, `start_${set}.png`));
        await p.evaluate(() => { const c = window.__cr, img = window.__img; window.__T = c.buildTemplates(img, c.findBoard(img), false); });
      } else await p.evaluate(() => { window.__T = undefined; });
      for (const m of man.filter(m => m.set === set)) {
        await imgData(p, path.join(arg, m.file));
        const got = await p.evaluate(async () => {
          const c = window.__cr, img = window.__img, t0 = performance.now();
          const box = c.findBoard(img);
          const T = window.__T || null;
          let rows;
          if (T) rows = c.readBoard(img, box, T).rows; else { await c.readShot(img); return { fen: c.fen().split(' ')[0], ms: performance.now() - t0 }; }
          c.S.g = null; c.S.sq.fill('.'); const fl = c.looksFlipped(rows);
          for (let r = 0; r < 8; r++) for (let q = 0; q < 8; q++) c.S.sq[(fl ? r : 7 - r) * 8 + (fl ? 7 - q : q)] = rows[r][q];
          return { fen: c.fen().split(' ')[0], ms: performance.now() - t0 };
        });
        res[set] = res[set] || { ok: 0, n: 0, ms: 0 };
        res[set].n++; res[set].ms += got.ms;
        if (got.fen === m.fen) res[set].ok++; else console.log('MISS', m.file, m.fen, got.fen);
      }
    }
    for (const [k, v] of Object.entries(res)) console.log(k, `${v.ok}/${v.n}`, `avg ${Math.round(v.ms / v.n)} ms`);
    if (sfJs) {  // end-to-end: read a screenshot and get a move from Stockfish
      await imgData(p, path.join(arg, man[1].file));
      await p.evaluate(async () => { await window.__cr.readShot(window.__img); });
      await p.selectOption('#think', '1000'); await p.click('#again');
      await p.waitForFunction(() => /best move/.test(document.getElementById('who').textContent), null, { timeout: 120000 });
      console.log('engine:', await p.textContent('#who'), await p.textContent('#bestmv'), await p.textContent('#besteval'));
      await p.setViewportSize({ width: 390, height: 844 });
      await p.screenshot({ path: path.join(arg, 'phone.png'), fullPage: true });
    }
  }
  await b.close();
})();
