// Bộ đo giả nói đúng giao thức của remote_core.h, để thử web và DevLink khi không có mạch.
//   node fake_device.mjs [ws://127.0.0.1:9001] [MÃ] [mật khẩu] [khoá phát triển]
import crypto from 'node:crypto';
import { derive, seal, open, mqtt } from './lib.mjs';

const [broker = 'ws://127.0.0.1:9001', id = 'TESTTEST', pass = '12345678', devKey = 'khoa-thu-nghiem-0123456789'] = process.argv.slice(2);
const user = derive(id, pass), dev = derive(id, devKey);
let sid = crypto.randomBytes(4).toString('hex'), started = Date.now(), pending = 0, fw = 'ban-gia-1';
const seq = [0, 0];
const cfg = { thr: 0, dmin: 15, intv: 5, addr: 1, baud: 9600, excel: 1, ss: 1, se: 0, sw: 0, mq: 1 };
let wifi = 'Mang-Xuong', ota = null;
const csv = '\ufeffThời gian;Ua (V);Ub (V);Uc (V);Ia (A);Ib (A);Ic (A);P (kW);PF;Tần số (Hz);Điện năng (kWh);Hệ số CT;Ghi chú;TB trượt (kW);Vượt ngưỡng\r\n' +
  Array.from({ length: 200 }, (_, i) => `2026-12-30 08:${String(Math.floor(i / 12)).padStart(2, '0')}:${String((i % 12) * 5).padStart(2, '0')};231,0;230,5;232,1;40,1;39,8;40,4;${(25 + i % 10).toFixed(2).replace('.', ',')};0,950;50,00;${(100 + i / 20).toFixed(2).replace('.', ',')};80;;;`).join('\r\n') + '\r\n';
const files = { 'data_2026-12-30.csv': Buffer.from(csv), 'loi.log': Buffer.from('2026-12-30 08:00:00;Khởi động\r\n') };

function run(c, q, body, isDev) {
  if (c === 'info') return [{ fw, ssid: wifi, ip: '192.168.1.50', rssi: -58, up: Math.floor((Date.now() - started) / 1000), heap: 200000, reset: 'bật nguồn', meter_ok: 1, meter_err: '', errs: 3, rows: 200, sd_ok: 1, free_mb: 7600, pending }];
  if (c === 'get') return [cfg];
  if (c === 'set') { for (const k in cfg) if (k in q) cfg[k] = Number(q[k]); return [{}]; }
  if (c === 'scan') return [{ nets: [{ s: wifi, r: -55 }, { s: 'Van-phong', r: -70 }] }];
  if (c === 'wifi') { wifi = q.ssid; return [{}]; }
  if (c === 'restart') { sid = crypto.randomBytes(4).toString('hex'); started = Date.now(); return [{}]; }
  if (c === 'time') return [{}];
  if (c === 'ls') return [{}, Buffer.from(Object.entries(files).map(([n, d]) => `${n} ${d.length}\n`).join(''))];
  if (c === 'read') { const f = files[q.f]; if (!f) return 'Không có file'; return [{ size: f.length }, f.subarray(+q.off, +q.off + Math.min(4096, +q.len))]; }
  if (!isDev) return 'Lệnh này cần khoá phát triển';
  if (c === 'log') { const t = Buffer.from('nhật ký thử\n'); return [{ next: t.length }, t.subarray(+q.from)]; }
  if (c === 'rs485') return [{}, body];
  if (c === 'rm') { delete files[q.f]; return [{}]; }
  if (c === 'ota_begin') { ota = { size: +q.size, md5: q.md5, parts: [], n: 0 }; return [{}]; }
  if (c === 'ota_data') { if (!ota) return 'Chưa bắt đầu nạp'; if (+q.off === ota.n) { ota.parts.push(Buffer.from(body)); ota.n += body.length; } return [{ next: ota.n }]; }
  if (c === 'ota_end') {
    if (!ota || ota.n !== ota.size || crypto.createHash('md5').update(Buffer.concat(ota.parts)).digest('hex') !== ota.md5) return 'Mã kiểm sai';
    ota = null; fw = 'ban-gia-2'; pending = 1; sid = crypto.randomBytes(4).toString('hex'); started = Date.now(); return [{}];
  }
  if (c === 'ota_confirm') { pending = 0; return [{}]; }
  return 'Lệnh không biết';
}

const mq = await mqtt(broker, [`vtb669/${id}/req`], (_, data) => {
  let keys = dev, plain = open(dev, data);
  const isDev = !!plain;
  if (!plain) { keys = user; plain = open(user, data); }
  if (!plain) return;
  const cut = plain.indexOf('\n\n');
  const q = Object.fromEntries(plain.subarray(0, cut).toString().split('\n').map((l) => [l.slice(0, l.indexOf('=')), l.slice(l.indexOf('=') + 1)]));
  const role = isDev ? 1 : 0;
  let res, bin = Buffer.alloc(0);
  if (q.cmd === 'hello') res = { sid, seq: seq[role], dev: role, ok: 1 };
  else if (q.sid !== sid) res = { ok: 0, err: 'sid' };
  else if (!(+q.seq > seq[role])) res = { ok: 0, err: 'seq' };
  else {
    seq[role] = +q.seq;
    const r = run(q.cmd, q, plain.subarray(cut + 2), isDev);
    if (typeof r === 'string') res = { ok: 0, err: r };
    else { res = { ...r[0], ok: 1 }; bin = r[1] || bin; }
  }
  mq.publish(`vtb669/${id}/res`, seal(keys, Buffer.concat([Buffer.from(JSON.stringify({ re: q.id, ...res }) + '\n'), bin])));
});
mq.publish(`vtb669/${id}/online`, 'online', true);
let n = 0;
const tick = () => {
  const p = 25 + 5 * Math.sin(n++ / 5);
  const j = { time: '2026-12-30 08:00:00', p, kwh: 105.2, ia: 40.1, ib: 39.8, ic: 40.4, ua: 231, ub: 230.5, uc: 232.1, pf: 0.95, hz: 50, avg: 24.1, avg_ready: 1, peak: 31.2, peak_avg: 27, thr: cfg.thr, over: 0, meter_ok: 1, sd_ok: 1, time_ok: 1, have: 1, rows: 200, errs: 3, queued: 0, dropped: 0, ct: 80, free_mb: 7600, up: 100, age: 1, msg: 'Đang đo bình thường' };
  mq.publish(`vtb669/${id}/live`, seal(user, JSON.stringify(j)), true);
};
tick();
setInterval(tick, 2000);
mq.onClose = () => process.exit(0);
console.log('bộ đo giả sẵn sàng', id);
