#!/usr/bin/env node
'use strict';
// Kiểm thử phần lõi (đọc CSV, ghép file, thống kê) của docs/index.html so với app/session.py.
// Chạy từ thư mục gốc repo:  node tests_web/check_parse.js
// Cần python3 để sinh file CSV bằng app/session.py. Đặt biến TZ giống nhau cho cả hai bên (mặc định dùng múi giờ máy).
const fs = require('fs'), path = require('path'), os = require('os'), cp = require('child_process');

const repo = path.resolve(__dirname, '..');
const html = fs.readFileSync(path.join(repo, 'docs', 'index.html'), 'utf8');
const a = html.indexOf('/*CORE-BEGIN*/'), b = html.indexOf('/*CORE-END*/');
if (a < 0 || b < 0) { console.error('Không thấy đoạn CORE trong docs/index.html'); process.exit(1); }
const Core = new Function(html.slice(a, b) + '\nreturn Core;')();

let pass = 0, fail = 0;
function ok(name, cond, extra) {
  if (cond) { pass++; } else { fail++; console.log('  KHÔNG KHỚP: ' + name + (extra ? '  ' + extra : '')); }
}
function near(x, y, tol) {
  if (x === null || x === undefined || y === null || y === undefined) return x == y;
  return Math.abs(x - y) <= (tol === undefined ? 1e-9 : tol) * Math.max(1, Math.abs(y));
}
function cmp(name, js, py) { ok(name, near(js, py), 'JS=' + js + ' Python=' + py); }

const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'vtb669-web-'));
const py = cp.spawnSync(process.env.PYTHON || 'python3', ['-I', path.join(__dirname, 'gen_expected.py'), tmp], { cwd: repo, encoding: 'utf8' });
if (py.status !== 0) {
  console.error('Không chạy được python để sinh dữ liệu mẫu:\n' + (py.stderr || py.error));
  process.exit(2);
}
console.log('Python:', py.stdout.trim(), ' TZ =', process.env.TZ || '(mặc định hệ thống)');
const exp = JSON.parse(fs.readFileSync(path.join(tmp, 'expected.json'), 'utf8'));

function load(name) { return Core.parseCSV(fs.readFileSync(path.join(tmp, name), 'utf8')); }
const KEYS = ['t', 'p', 'kwh', 'ia', 'ib', 'ic', 'ua', 'ub', 'uc', 'pf', 'hz'];

function checkParse(tag, file, expParsed, delim, extra) {
  const r = load(file);
  ok(tag + ': dấu phân cách', r.delim === delim, r.delim);
  ok(tag + ': số dòng', r.rows.length === expParsed.length, r.rows.length + ' vs ' + expParsed.length);
  let bad = 0;
  for (let i = 0; i < expParsed.length && i < r.rows.length; i++) {
    const e = expParsed[i], x = r.rows[i];
    for (let k = 0; k < KEYS.length; k++) if (x[KEYS[k]] !== e[k]) { bad++; if (bad < 4) console.log('   dòng ' + i + ' ' + KEYS[k] + ' JS=' + x[KEYS[k]] + ' Py=' + e[k]); }
    if (x.label !== e[11]) { bad++; if (bad < 4) console.log('   nhãn dòng ' + i + ': ' + x.label + ' vs ' + e[11]); }
  }
  ok(tag + ': giá trị từng ô trùng Python (' + expParsed.length * 12 + ' ô)', bad === 0, bad + ' ô lệch');
  if (extra !== undefined) ok(tag + ': cột phụ', r.extraCols === extra);
  return r;
}

function checkAnalyze(tag, js, py) {
  for (const k of ['samples', 'start_t', 'end_t', 'elapsed_s', 'peak_kw', 'peak_kw_t', 'avg_kw', 'kwh_integral', 'kwh_meter',
    'avg_pf', 'peak_demand', 'peak_demand_t', 'demand_now', 'above_threshold_s', 'gaps', 'interval_s'])
    cmp(tag + ': ' + k, js[k], py[k]);
  for (let i = 0; i < 3; i++) cmp(tag + ': peak_i[' + i + ']', js.peak_i[i], py.peak_i[i]);
  ok(tag + ': số giai đoạn', js.segments.length === py.segments.length, js.segments.length + ' vs ' + py.segments.length);
  const n = Math.min(js.segments.length, py.segments.length);
  for (let i = 0; i < n; i++) {
    const g = js.segments[i], h = py.segments[i];
    ok(tag + ': giai đoạn ' + i + ' tên', g.name === h.name, g.name + ' vs ' + h.name);
    for (const k of ['start_t', 'end_t', 'kwh', 'peak_kw', 'avg_kw', 'duration_s']) cmp(tag + ': giai đoạn ' + i + ' ' + k, g[k], h[k]);
  }
}

console.log('1) Đọc file');
const ra = checkParse('A (;)', 'a_semi.csv', exp.a.parsed, ';', false);
ok('A: có BOM mà vẫn đọc đúng tiêu đề', fs.readFileSync(path.join(tmp, 'a_semi.csv'))[0] === 0xEF);
ok('A: số dòng hỏng = ' + exp.bad_a, ra.bad === exp.bad_a, '' + ra.bad);
const rb = checkParse('B (,)', 'b_comma.csv', exp.b.parsed, ',', true);
ok('B: nhận cột phụ P TB 15 phút', rb.rows.some(function (r) { return isFinite(r.avg); }));
const rc = checkParse('C (,)', 'c_comma_1s.csv', exp.c.parsed, ',', false);

console.log('2) Thống kê từng file');
checkAnalyze('A', Core.analyze(ra.rows), exp.a.analyze);
checkAnalyze('B', Core.analyze(rb.rows), exp.b.analyze);
checkAnalyze('C (1 s)', Core.analyze(rc.rows), exp.c.analyze);

console.log('3) Ghép file (đưa B trước A để thử sắp xếp theo thời gian)');
const merged = Core.mergeRows([rb.rows, ra.rows]);
ok('ghép: đủ dòng', merged.length === ra.rows.length + rb.rows.length);
let sorted = true; for (let i = 1; i < merged.length; i++) if (merged[i].t <= merged[i - 1].t) sorted = false;
ok('ghép: tăng dần theo thời gian', sorted);
checkAnalyze('A+B (ngưỡng 100)', Core.analyze(merged, { threshold: 100 }), exp.all_thr100);
checkAnalyze('A+B (không ngưỡng)', Core.analyze(merged), exp.all_thr0);
ok('A+B: có thời gian trên ngưỡng > 0', exp.all_thr100.above_threshold_s > 0, '' + exp.all_thr100.above_threshold_s);
ok('A+B: có đúng 3 khoảng trống (2 phút, 1 phút giữa 2 file, 25 s)', exp.all_thr100.gaps === 3 && Core.analyze(merged).gaps === 3, '' + exp.all_thr100.gaps);
const dup = Core.mergeRows([ra.rows, ra.rows]);
ok('ghép cùng file hai lần: loại dòng trùng', dup.length === ra.rows.length, dup.length + ' vs ' + ra.rows.length);
checkAnalyze('A+A (loại trùng)', Core.analyze(dup), exp.a.analyze);

console.log('4) Các trường hợp biên của bộ đọc');
const hdr = 'Thời gian;P (kW);Điện năng (kWh);Ia (A);Ib (A);Ic (A);Ua (V);Ub (V);Uc (V);PF;Tần số (Hz);Nhãn';
let r1 = Core.parseCSV('\uFEFF' + hdr + '\r\n2026-12-20 06:00:00;1,5;10,25;1;2;3;220;221;222;0,9;50;Bắt đầu\r\n');
ok('BOM + CRLF + thập phân phẩy', r1.rows.length === 1 && r1.rows[0].p === 1.5 && r1.rows[0].kwh === 10.25 && r1.rows[0].label === 'Bắt đầu');
let r2 = Core.parseCSV(hdr.replace(/;/g, ',') + '\n2026-12-20 06:00:00,1.5,10.25,1,2,3,220,221,222,0.9,50,"Nhãn, có dấu phẩy"\n');
ok('dấu phẩy + nhãn có ngoặc kép', r2.rows.length === 1 && r2.rows[0].label === 'Nhãn, có dấu phẩy' && r2.rows[0].p === 1.5);
ok('file rỗng', Core.parseCSV('').rows.length === 0 && Core.parseCSV('\n\n').rows.length === 0);
ok('chỉ có tiêu đề', Core.parseCSV(hdr).rows.length === 0);
ok('không tiêu đề vẫn nhận dòng đầu', Core.parseCSV('2026-12-20 06:00:00;1,5;1;1;1;1;1;1;1;1;50;\n').rows.length === 1);

console.log('5) Dữ liệu mẫu và báo cáo');
const d0 = new Date(2026, 11, 25, 8, 0, 0).getTime() / 1000;
const demo = Core.makeSample(d0);
const dres = Core.analyze(demo, { threshold: 100 });
ok('mẫu: khoảng 3 giờ', dres.elapsed_s >= 10700 && dres.elapsed_s <= 10800, '' + dres.elapsed_s);
ok('mẫu: chu kỳ 5 giây', dres.interval_s === 5);
ok('mẫu: đỉnh gần 110 kW', dres.peak_kw > 109 && dres.peak_kw < 116, '' + dres.peak_kw);
ok('mẫu: có 5 giai đoạn', dres.segments.length === 5, '' + dres.segments.length);
ok('mẫu: có 1 khoảng trống', dres.gaps === 1, '' + dres.gaps);
ok('mẫu: demand đỉnh vượt 100 kW', dres.peak_demand > 100, '' + dres.peak_demand);
const rep = Core.buildReport(dres, 100, ['mẫu.csv']);
ok('báo cáo: có dòng kW đỉnh', /Công suất đỉnh;1\d\d,\d{3};kW/.test(rep));
ok('báo cáo: có 5 giai đoạn', rep.split('\r\n').filter(function (l) { return /^(Khởi động|Tăng tải|Giữ 110 kW|Giữ nhiệt|Làm nguội)/.test(l); }).length === 5);
ok('báo cáo: chống công thức Excel', Core.buildReport({ start_t: 0, end_t: 0, elapsed_s: 0, samples: 0, interval_s: 5, peak_kw: 0, peak_kw_t: 0, avg_kw: 0, kwh_integral: 0, kwh_meter: null, avg_pf: null, peak_i: [0, 0, 0], peak_demand: null, peak_demand_t: null, above_threshold_s: 0, gaps: 0,
  segments: [{ name: '=1+1', start_t: 0, duration_s: 0, kwh: 0, avg_kw: 0, peak_kw: 0 }] }, 0, []).indexOf("'=1+1") > 0);
ok('định dạng số', Core.fmtNum(1234.567, 1, true) === '1.234,6' && Core.fmtNum(-0.0001, 1) === '0,0' && Core.fmtNum(null, 1) === '—');
ok('định dạng thời lượng', Core.fmtDur(3725) === '1 giờ 02 phút' && Core.fmtDur(75) === '1 phút 15 giây');

fs.rmSync(tmp, { recursive: true, force: true });
console.log('\nKết quả: ' + pass + ' khớp, ' + fail + ' không khớp');
process.exit(fail ? 1 : 0);
