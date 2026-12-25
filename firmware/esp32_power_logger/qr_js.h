// Tạo tự động bởi tools/gen_qr_header.py từ docs/index.html. Đừng sửa tay.
#pragma once
static const char QR_JS[] = R"QRJS(
const QR = (function () {
  // Bộ tạo mã QR tối giản: chế độ byte, sửa lỗi mức M, phiên bản 1 đến 6 (tối đa 106 byte).
  const EXP = [], LOG = [];
  (function () { let x = 1; for (let i = 0; i < 255; i++) { EXP[i] = x; LOG[x] = i; x <<= 1; if (x & 256) x ^= 285; } for (let i = 255; i < 512; i++) EXP[i] = EXP[i - 255]; })();
  const gm = function (a, b) { return a && b ? EXP[LOG[a] + LOG[b]] : 0; };
  function ecc(data, n) {
    let g = [1];
    for (let i = 0; i < n; i++) { const h = []; for (let j = 0; j <= g.length; j++) h[j] = (g[j] || 0) ^ (j ? gm(g[j - 1], EXP[i]) : 0); g = h; }
    const r = []; for (let i = 0; i < n; i++) r[i] = 0;
    for (const b of data) { const f = b ^ r.shift(); r.push(0); for (let i = 0; i < n; i++) r[i] ^= gm(g[i + 1], f); }
    return r;
  }
  const VER = [null, [10, 1, 16], [16, 1, 28], [26, 1, 44], [18, 2, 32], [24, 2, 43], [16, 4, 27]];
  function make(text) {
    const bytes = Array.from(new TextEncoder().encode(text));
    let v = 1;
    while (v <= 6 && VER[v][1] * VER[v][2] * 8 < 12 + bytes.length * 8) v++;
    if (v > 6) throw new Error('Nội dung quá dài cho mã QR');
    const E = VER[v][0], NB = VER[v][1], DB = VER[v][2], cap = NB * DB;
    const bits = [];
    const put = function (val, len) { for (let i = len - 1; i >= 0; i--) bits.push((val >>> i) & 1); };
    put(4, 4); put(bytes.length, 8); for (const b of bytes) put(b, 8);
    put(0, Math.min(4, cap * 8 - bits.length)); while (bits.length % 8) bits.push(0);
    const cw = []; for (let i = 0; i < bits.length; i += 8) { let b = 0; for (let k = 0; k < 8; k++) b = b << 1 | bits[i + k]; cw.push(b); }
    for (let pad = 0xEC; cw.length < cap; pad ^= 0xEC ^ 0x11) cw.push(pad);
    const blocks = [], eccs = [];
    for (let i = 0; i < NB; i++) { const d = cw.slice(i * DB, (i + 1) * DB); blocks.push(d); eccs.push(ecc(d, E)); }
    const out = [];
    for (let i = 0; i < DB; i++) for (const b of blocks) out.push(b[i]);
    for (let i = 0; i < E; i++) for (const b of eccs) out.push(b[i]);
    const stream = []; for (const b of out) for (let k = 7; k >= 0; k--) stream.push((b >> k) & 1);
    for (let i = 0; i < (v > 1 ? 7 : 0); i++) stream.push(0);

    const n = 17 + 4 * v, M = [], Fn = [];
    for (let y = 0; y < n; y++) { M.push(new Array(n).fill(false)); Fn.push(new Array(n).fill(false)); }
    const setF = function (x, y, d) { M[y][x] = d; Fn[y][x] = true; };
    function finder(cx, cy) {
      for (let dy = -4; dy <= 4; dy++) for (let dx = -4; dx <= 4; dx++) {
        const x = cx + dx, y = cy + dy; if (x < 0 || y < 0 || x >= n || y >= n) continue;
        const d = Math.max(Math.abs(dx), Math.abs(dy)); setF(x, y, d !== 2 && d !== 4);
      }
    }
    finder(3, 3); finder(n - 4, 3); finder(3, n - 4);
    for (let i = 0; i < n; i++) { if (!Fn[6][i]) setF(i, 6, i % 2 === 0); if (!Fn[i][6]) setF(6, i, i % 2 === 0); }
    if (v > 1) {
      const c = 4 * v + 10;
      for (let dy = -2; dy <= 2; dy++) for (let dx = -2; dx <= 2; dx++) setF(c + dx, c + dy, Math.max(Math.abs(dx), Math.abs(dy)) !== 1);
    }
    function formatBits(mask) {
      const data = mask; let rem = data << 10;
      for (let i = 14; i >= 10; i--) if ((rem >>> i) & 1) rem ^= 0x537 << (i - 10);
      const b = ((data << 10) | rem) ^ 0x5412, bit = function (i) { return ((b >>> i) & 1) === 1; };
      for (let i = 0; i <= 5; i++) setF(8, i, bit(i));
      setF(8, 7, bit(6)); setF(8, 8, bit(7)); setF(7, 8, bit(8));
      for (let i = 9; i < 15; i++) setF(14 - i, 8, bit(i));
      for (let i = 0; i < 8; i++) setF(n - 1 - i, 8, bit(i));
      for (let i = 8; i < 15; i++) setF(8, n - 15 + i, bit(i));
      setF(8, n - 8, true);
    }
    formatBits(0);
    let k = 0;
    for (let right = n - 1; right >= 1; right -= 2) {
      if (right === 6) right = 5;
      for (let vert = 0; vert < n; vert++) for (let j = 0; j < 2; j++) {
        const x = right - j, up = ((right + 1) & 2) === 0, y = up ? n - 1 - vert : vert;
        if (!Fn[y][x] && k < stream.length) M[y][x] = stream[k++] === 1;
      }
    }
    const MASK = [
      function (x, y) { return (x + y) % 2 === 0; }, function (x, y) { return y % 2 === 0; },
      function (x, y) { return x % 3 === 0; }, function (x, y) { return (x + y) % 3 === 0; },
      function (x, y) { return (Math.floor(x / 3) + Math.floor(y / 2)) % 2 === 0; },
      function (x, y) { return x * y % 2 + x * y % 3 === 0; }, function (x, y) { return (x * y % 2 + x * y % 3) % 2 === 0; },
      function (x, y) { return ((x + y) % 2 + x * y % 3) % 2 === 0; }];
    function penalty() {
      let p = 0, dark = 0;
      for (let pass = 0; pass < 2; pass++) for (let a = 0; a < n; a++) {
        let run = 1, hist = '';
        for (let b = 0; b < n; b++) {
          const c = pass ? M[b][a] : M[a][b]; hist += c ? '1' : '0';
          if (b && c === (pass ? M[b - 1][a] : M[a][b - 1])) { run++; if (run === 5) p += 3; else if (run > 5) p++; } else run = 1;
        }
        const re = /(?=(10111010000|00001011101))/g; while (re.exec(hist)) { p += 40; re.lastIndex++; }
      }
      for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) {
        if (M[y][x]) dark++;
        if (x < n - 1 && y < n - 1 && M[y][x] === M[y][x + 1] && M[y][x] === M[y + 1][x] && M[y][x] === M[y + 1][x + 1]) p += 3;
      }
      return p + Math.floor(Math.abs(dark * 20 - n * n * 10) / (n * n)) * 10;
    }
    let best = 0, bestP = 1e9;
    for (let m = 0; m < 8; m++) {
      for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) if (!Fn[y][x] && MASK[m](x, y)) M[y][x] = !M[y][x];
      formatBits(m); const p = penalty(); if (p < bestP) { bestP = p; best = m; }
      for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) if (!Fn[y][x] && MASK[m](x, y)) M[y][x] = !M[y][x];
    }
    for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) if (!Fn[y][x] && MASK[best](x, y)) M[y][x] = !M[y][x];
    formatBits(best);
    return { n: n, get: function (x, y) { return x >= 0 && y >= 0 && x < n && y < n && M[y][x]; } };
  }
  function draw(cv, text, px, fg, bg) {
    const q = make(text), quiet = 4, size = (q.n + quiet * 2) * px;
    cv.width = size; cv.height = size;
    const c = cv.getContext('2d'); c.fillStyle = bg || '#fff'; c.fillRect(0, 0, size, size); c.fillStyle = fg || '#000';
    for (let y = 0; y < q.n; y++) for (let x = 0; x < q.n; x++) if (q.get(x, y)) c.fillRect((x + quiet) * px, (y + quiet) * px, px, px);
  }
  return { make: make, draw: draw };
})();
)QRJS";
