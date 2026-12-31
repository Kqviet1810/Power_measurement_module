// Phần dùng chung của DevLink và thiết bị giả: mã hoá (khớp secure.h), MQTT qua WebSocket, gói lệnh (khớp remote_core.h).
import crypto from 'node:crypto';

export const CHUNK = 4096;
const sha = (...p) => { const h = crypto.createHash('sha256'); for (const x of p) h.update(x); return h.digest(); };
const hmac = (k, ...p) => { const h = crypto.createHmac('sha256', k); for (const x of p) h.update(x); return h.digest(); };

export function derive(id, pass) {
  let h = sha('vtb669:', id, ':', pass);
  for (let i = 0; i < 20000; i++) h = sha(h, pass);
  return { enc: hmac(h, 'enc'), mac: hmac(h, 'mac') };
}
function xor(keys, nonce, data) {
  const out = Buffer.alloc(data.length), be = Buffer.alloc(4);
  for (let i = 0; i < data.length; i += 32) {
    be.writeUInt32BE(i / 32);
    const ks = hmac(keys.enc, nonce, be);
    for (let k = i; k < Math.min(i + 32, data.length); k++) out[k] = data[k] ^ ks[k - i];
  }
  return out;
}
export function seal(keys, plain, nonce = crypto.randomBytes(12)) {
  const c = xor(keys, nonce, Buffer.from(plain));
  return Buffer.concat([Buffer.from('E1'), nonce, c, hmac(keys.mac, nonce, c).subarray(0, 16)]);
}
export function open(keys, pkt) {
  if (pkt.length < 30 || pkt[0] !== 0x45 || pkt[1] !== 0x31) return null;
  const nonce = pkt.subarray(2, 14), c = pkt.subarray(14, pkt.length - 16);
  if (!crypto.timingSafeEqual(hmac(keys.mac, nonce, c).subarray(0, 16), pkt.subarray(pkt.length - 16))) return null;
  return xor(keys, nonce, c);
}
export function buildRequest(params, body) {
  const head = Object.entries(params).map(([k, v]) => {
    if (String(v).includes('\n')) throw new Error('giá trị không được xuống dòng: ' + k);
    return k + '=' + v;
  }).join('\n');
  return Buffer.concat([Buffer.from(head + '\n\n'), body ? Buffer.from(body) : Buffer.alloc(0)]);
}

/* ---------- MQTT 3.1.1, QoS 0 ---------- */
const str = (s) => { const u = Buffer.from(s); return Buffer.concat([Buffer.from([u.length >> 8, u.length & 255]), u]); };
function packet(head, body) {
  const len = []; let n = body.length;
  do { let b = n % 128; n = Math.floor(n / 128); if (n) b |= 128; len.push(b); } while (n);
  return Buffer.concat([Buffer.from([head, ...len]), body]);
}
export function mqtt(url, topics, onMessage) {
  return new Promise((resolve, reject) => {
    const ws = new WebSocket(url, 'mqtt');
    ws.binaryType = 'arraybuffer';
    let buf = Buffer.alloc(0), ping;
    const timer = setTimeout(() => { ws.close(); reject(new Error('không nối được máy chủ ' + url)); }, 15000);
    const api = {
      publish: (topic, payload, retain) => ws.send(packet(retain ? 0x31 : 0x30, Buffer.concat([str(topic), Buffer.from(payload)]))),
      close: () => { clearInterval(ping); ws.close(); },
      onClose: null,
    };
    ws.onopen = () => ws.send(packet(0x10, Buffer.concat([str('MQTT'), Buffer.from([4, 2, 0, 60]), str('dl-' + crypto.randomBytes(6).toString('hex'))])));
    ws.onerror = () => { clearTimeout(timer); reject(new Error('không nối được máy chủ ' + url)); };
    ws.onclose = () => { clearInterval(ping); api.onClose?.(); };
    ws.onmessage = (ev) => {
      buf = Buffer.concat([buf, Buffer.from(ev.data)]);
      for (;;) {
        let i = 1, rem = 0, mult = 1, done = false;
        while (i < buf.length && i <= 4) { const b = buf[i++]; rem += (b & 127) * mult; mult *= 128; if (!(b & 128)) { done = true; break; } }
        if (!done || buf.length < i + rem) return;
        const type = buf[0] >> 4, body = buf.subarray(i, i + rem);
        buf = buf.subarray(i + rem);
        if (type === 2) {
          clearTimeout(timer);
          topics.forEach((t, k) => ws.send(packet(0x82, Buffer.concat([Buffer.from([0, k + 1]), str(t), Buffer.from([0])]))));
          ping = setInterval(() => ws.send(Buffer.from([0xC0, 0])), 25000);
          resolve(api);
        } else if (type === 3) {
          const tl = body.readUInt16BE(0);
          onMessage(body.subarray(2, 2 + tl).toString(), Buffer.from(body.subarray(2 + tl)));
        }
      }
    };
  });
}

/* ---------- gọi lệnh tới bộ đo ---------- */
export async function connect({ broker, id, secret, onLive }) {
  const keys = derive(id, secret);
  const waiting = new Map();
  let online = null;
  const mq = await mqtt(broker, [`vtb669/${id}/res`, `vtb669/${id}/online`, `vtb669/${id}/live`], (topic, data) => {
    const kind = topic.split('/')[2];
    if (kind === 'online') online = data.toString() === 'online';
    else if (kind === 'live') onLive?.(data);
    else {
      const plain = open(keys, data);
      if (!plain) return;
      const nl = plain.indexOf(10);
      const json = JSON.parse(plain.subarray(0, nl).toString());
      waiting.get(json.re)?.({ ...json, bin: plain.subarray(nl + 1) });
    }
  });
  let sid = '', seq = 0;
  function raw(params, body, timeout) {
    const rid = crypto.randomBytes(6).toString('hex');
    return new Promise((resolve, reject) => {
      const t = setTimeout(() => { waiting.delete(rid); reject(new Error('bộ đo không trả lời')); }, timeout);
      waiting.set(rid, (r) => { clearTimeout(t); waiting.delete(rid); resolve(r); });
      mq.publish(`vtb669/${id}/req`, seal(keys, buildRequest({ ...params, id: rid }, body)));
    });
  }
  async function hello(timeout = 8000) {
    const r = await raw({ cmd: 'hello' }, null, timeout);
    sid = r.sid; seq = Math.max(seq, r.seq, Date.now());
    return r;
  }
  async function call(cmd, params = {}, body = null, { tries = 3, timeout = 10000 } = {}) {
    let last;
    for (let k = 0; k < tries; k++) {
      try {
        if (!sid) await hello();
        seq = Math.max(seq + 1, Date.now());
        const r = await raw({ cmd, sid, seq, ...params }, body, timeout);
        if (r.ok) return r;
        if (r.err === 'sid' || r.err === 'seq') { sid = ''; last = new Error('bộ đo vừa khởi động lại'); continue; }
        throw Object.assign(new Error(r.err), { fatal: true });
      } catch (e) {
        if (e.fatal) throw e;
        last = e;
      }
    }
    throw last;
  }
  return { call, hello, close: () => mq.close(), online: () => online, keys, reset: () => { sid = ''; } };
}
