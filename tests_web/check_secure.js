#!/usr/bin/env node
'use strict';
// Khối SEC của docs/index.html phải giải đúng gói do firmware/esp32_power_logger/secure.h đóng.
// Gói mẫu sinh bằng: firmware/test/test_secure vector   (chạy từ thư mục gốc repo: node tests_web/check_secure.js)
const fs = require('fs'), path = require('path');
const html = fs.readFileSync(path.join(__dirname, '..', 'docs', 'index.html'), 'utf8');
const a = html.indexOf('/*SEC-BEGIN*/'), b = html.indexOf('/*SEC-END*/');
if (a < 0 || b < 0) { console.error('Không thấy đoạn SEC trong docs/index.html'); process.exit(1); }
const Sec = new Function(html.slice(a, b) + '\nreturn Sec;')();
const VECTOR = '4531000102030405060708090a0b4ae6e9790d5508d4cb1f277141acd89eee520dd135830c8f4870bf185c3fcc367cd93e73e724c9921135ba64c4017ce4c9c19c5c2b57fd6413376dc455d0b414d9b549ad0ed51639c75e4db7fe1e53692273249d5ff292';
const pkt = Uint8Array.from(Buffer.from(VECTOR, 'hex'));
let fails = 0;
const ok = (name, cond) => { if (!cond) { fails++; console.log('  LỖI ' + name); } };
const keys = Sec.derive('UITEST01', 'ABCDE23456');
ok('giải đúng gói của firmware', Sec.open(keys, pkt) === '{"p":42.5,"msg":"mật khẩu đúng mới đọc được dòng này"}');
ok('sai mật khẩu thì không đọc được', Sec.open(Sec.derive('UITEST01', 'ABCDE23457'), pkt) === null);
ok('sai mã thiết bị thì không đọc được', Sec.open(Sec.derive('UITEST02', 'ABCDE23456'), pkt) === null);
const bad = pkt.slice(); bad[20] ^= 1;
ok('gói bị sửa thì bỏ', Sec.open(keys, bad) === null);
ok('gói cụt thì bỏ', Sec.open(keys, pkt.slice(0, 20)) === null);
ok('nhận ra gói mã hoá', Sec.isSealed(pkt) && !Sec.isSealed(Uint8Array.from(Buffer.from('{"p":1}'))));
ok('chuẩn hoá mật khẩu gõ tay', Sec.norm(' abcde-23456 ') === 'ABCDE23456');
console.log('Mã hoá web: ' + (fails ? fails + ' lỗi' : 'đạt'));
process.exit(fails ? 1 : 0);
