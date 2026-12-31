#!/usr/bin/env node
// DevLink: nối thẳng tới bộ đo qua máy chủ MQTT (không cần cùng mạng, không cần cáp). Xem README.md cùng thư mục.
import crypto from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { connect, derive, open, CHUNK } from './lib.mjs';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const sketch = path.join(root, 'firmware', 'esp32_power_logger');
const CONF = process.env.DEVLINK_CONFIG || path.join(os.homedir(), '.vtb669-dev.json');
const FQBN = 'esp32:esp32:esp32:PSRAM=disabled,PartitionScheme=min_spiffs';
const HELP = `node devlink.mjs <lệnh>
  setup <MÃ> [mật khẩu]   tạo khoá phát triển và devkey.h (làm một lần, rồi nạp cáp)
  status | info | get     số đo trực tiếp | thông tin thiết bị | cài đặt
  set khoá=giá_trị ...    thr dmin intv addr baud excel ss se sw mq
  scan | wifi <tên> [mật khẩu]
  log [-f] | ls | cat <file> [nơi lưu] | rm <file>
  rs485 <hex>             gửi khung thô ra RS485, in phản hồi (CRC tự thêm)
  restart | time
  flash [file.bin]        biên dịch (nếu không cho file), nạp từ xa, kiểm tra, xác nhận`;

const args = process.argv.slice(2);
const cmd = args.shift();
const die = (m) => { console.error(m); process.exit(1); };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function setup() {
  const id = (args[0] || '').toUpperCase().replace(/[^A-Z0-9]/g, '');
  if (id.length !== 8) die('Mã thiết bị gồm 8 ký tự: node devlink.mjs setup XXXX-XXXX');
  let old = {};
  try { old = JSON.parse(fs.readFileSync(CONF, 'utf8')); } catch { /* chưa có */ }
  const conf = { id, pass: args[1] || old.pass || '12345678', key: old.key || crypto.randomBytes(24).toString('hex') };
  fs.writeFileSync(CONF, JSON.stringify(conf, null, 2), { mode: 0o600 });
  fs.writeFileSync(path.join(sketch, 'devkey.h'), `// Khoá phát triển của DevLink. KHÔNG đưa lên git.\n#define DEV_KEY "${conf.key}"\n`);
  console.log(`Đã ghi ${CONF} và devkey.h. Nạp firmware bằng cáp một lần để bộ đo nhận khoá.`);
}

function findCli() {
  const c = [process.env.ARDUINO_CLI,
    path.join(process.env.LOCALAPPDATA || '', 'Programs/arduino-ide/resources/app/lib/backend/resources/arduino-cli.exe'),
    'C:/Program Files/Arduino IDE/resources/app/lib/backend/resources/arduino-cli.exe'].find((p) => p && fs.existsSync(p));
  return c || 'arduino-cli';
}
function build() {
  if (!fs.existsSync(path.join(sketch, 'devkey.h'))) die('Chưa có devkey.h: bản nạp sẽ mất quyền DevLink. Chạy setup trước.');
  const out = fs.mkdtempSync(path.join(os.tmpdir(), 'vtb-fw-'));
  console.log('Đang biên dịch…');
  execFileSync(findCli(), ['compile', '--fqbn', FQBN, '--output-dir', out, sketch], { stdio: 'inherit' });
  return path.join(out, 'esp32_power_logger.ino.bin');
}

const crc16 = (b) => { let c = 0xFFFF; for (const x of b) { c ^= x; for (let i = 0; i < 8; i++) c = c & 1 ? (c >> 1) ^ 0xA001 : c >> 1; } return Buffer.from([c & 255, c >> 8]); };

async function flash(dev, file) {
  const bin = fs.readFileSync(file);
  if (bin[0] !== 0xE9) die('Không phải file firmware ESP32: ' + file);
  const md5 = crypto.createHash('md5').update(bin).digest('hex');
  const before = (await dev.call('info'));
  console.log(`Bản đang chạy: ${before.fw}. Nạp ${bin.length} byte…`);
  await dev.call('ota_begin', { size: bin.length, md5 });
  let off = 0, shown = -1;
  while (off < bin.length) {
    const r = await dev.call('ota_data', { off }, bin.subarray(off, off + CHUNK), { tries: 8 });
    if (r.next === off) die('bộ đo không ghi được khối tại ' + off);
    off = r.next;
    const pct = Math.floor(off * 10 / bin.length) * 10;
    if (pct !== shown) { shown = pct; console.log(`  ${pct}%`); }
  }
  await dev.call('ota_end', {}, null, { tries: 1, timeout: 20000 });
  console.log('Đã nạp xong, chờ bộ đo khởi động lại…');
  await sleep(8000);
  const end = Date.now() + 120000;
  let info;
  while (Date.now() < end) {
    try { dev.reset(); info = await dev.call('info', {}, null, { tries: 1, timeout: 5000 }); if (info.up < 180) break; } catch { /* đang khởi động */ }
    info = null;
    await sleep(3000);
  }
  if (!info) die('Bộ đo không quay lại. Nó sẽ tự trở về bản cũ sau tối đa 10 phút.');
  if (!info.pending) die(`Bộ đo đang chạy bản ${info.fw} (đã tự quay về bản cũ?).`);
  await dev.call('ota_confirm');
  console.log(`Xong. Bản mới: ${info.fw}, đã xác nhận giữ.`);
}

async function main() {
  if (!cmd || cmd === 'help') return console.log(HELP);
  if (cmd === 'setup') return setup();
  let conf;
  try { conf = JSON.parse(fs.readFileSync(CONF, 'utf8')); } catch { die('Chưa cấu hình: node devlink.mjs setup <MÃ>'); }
  const file = cmd === 'flash' ? args[0] || build() : null;
  const broker = process.env.DEVLINK_BROKER || 'wss://broker.hivemq.com:8884/mqtt';
  let live = null;
  const userKeys = cmd === 'status' ? derive(conf.id, conf.pass) : null;
  const dev = await connect({ broker, id: conf.id, secret: conf.key, onLive: (d) => { if (userKeys) live = open(userKeys, d)?.toString() ?? live; } });
  try {
    if (cmd === 'status') {
      for (let i = 0; i < 20 && !live; i++) await sleep(300);
      console.log('Trạng thái:', dev.online() === null ? 'không rõ' : dev.online() ? 'trực tuyến' : 'ngoại tuyến');
      console.log(live || 'Chưa nhận được số liệu (sai mật khẩu?)');
      return;
    }
    const show = (r) => { const { re, ok, bin, ...rest } = r; console.log(JSON.stringify(rest, null, 2)); };
    if (cmd === 'info' || cmd === 'get' || cmd === 'scan') show(await dev.call(cmd, {}, null, { timeout: 20000 }));
    else if (cmd === 'set') { await dev.call('set', Object.fromEntries(args.map((a) => a.split('=')))); console.log('Đã lưu, bộ đo đang khởi động lại.'); }
    else if (cmd === 'wifi') { await dev.call('wifi', { ssid: args[0], pass: args[1] || '' }); console.log('Đã lưu. Nếu không vào được mạng mới, bộ đo tự quay về mạng cũ.'); }
    else if (cmd === 'restart') { await dev.call('restart'); console.log('Đang khởi động lại.'); }
    else if (cmd === 'time') { await dev.call('time', { epoch: Math.floor(Date.now() / 1000) }); console.log('Đã đặt giờ.'); }
    else if (cmd === 'ls') process.stdout.write((await dev.call('ls')).bin.toString());
    else if (cmd === 'rm') { await dev.call('rm', { f: args[0] }); console.log('Đã xoá ' + args[0]); }
    else if (cmd === 'cat') {
      const parts = []; let off = 0, size = 1;
      while (off < size) {
        const r = await dev.call('read', { f: args[0], off, len: CHUNK }, null, { tries: 5 });
        size = r.size; if (!r.bin.length) break;
        parts.push(r.bin); off += r.bin.length;
      }
      if (args[1]) { fs.writeFileSync(args[1], Buffer.concat(parts)); console.log(`Đã lưu ${off} byte vào ${args[1]}`); }
      else process.stdout.write(Buffer.concat(parts));
    } else if (cmd === 'log') {
      let from = 0;
      for (;;) {
        const r = await dev.call('log', { from });
        process.stdout.write(r.bin.toString());
        from = r.next;
        if (!r.bin.length) { if (args[0] !== '-f') break; await sleep(3000); }
      }
    } else if (cmd === 'rs485') {
      const tx = Buffer.from(args.join('').replace(/\s/g, ''), 'hex');
      const r = await dev.call('rs485', {}, Buffer.concat([tx, crc16(tx)]));
      console.log('gửi:', tx.toString('hex'), '\nnhận:', r.bin.toString('hex') || '(không có gì)');
    } else if (cmd === 'flash') await flash(dev, file);
    else console.log(HELP);
  } finally {
    dev.close();
  }
}
main().catch((e) => die('Lỗi: ' + e.message));
