// Trang web nằm trong bộ đo, chỉ để nối/đổi WiFi (mọi thứ khác nằm ở web chính). Cùng phong cách với docs/index.html.
// Chỗ @@TÊN@@ được .ino thay bằng giá trị thật trước khi gửi.
#pragma once

#define PAGE_HEAD                                                                                                          \
  "<!doctype html><html lang=\"vi\"><head><meta charset=\"utf-8\">"                                                        \
  "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\"><title>Bộ đo công suất</title><style>"           \
  ":root{--bg:#f6f7f9;--card:#fff;--fg:#16181d;--mut:#656d7b;--line:#e3e6eb;--acc:#2563eb;--good:#15803d;--bad:#d02b20}"   \
  "@media(prefers-color-scheme:dark){:root{--bg:#0f1115;--card:#171a21;--fg:#e8eaee;--mut:#919aa8;--line:#2a303a;"         \
  "--acc:#6ea0ff;--good:#4ade80;--bad:#f87171}}"                                                                           \
  "*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.45 system-ui,sans-serif}"         \
  "main{max-width:480px;margin:0 auto;padding:16px}h1{font-size:1.15rem;margin:4px 0 2px}h2{font-size:1rem;margin:0 0 10px}" \
  ".sub{color:var(--mut);font-size:.88rem;margin:0 0 14px}"                                                                \
  ".card{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:16px;margin-bottom:12px}"           \
  "label{display:block;font-size:.85rem;color:var(--mut);margin:10px 0 4px}"                                               \
  "input[type=text],input[type=password],input[type=number],select{width:100%;font:inherit;min-height:46px;padding:8px 12px;" \
  "border-radius:12px;border:1px solid var(--line);background:var(--bg);color:var(--fg)}"                                  \
  ".chk{display:flex;gap:10px;align-items:center;color:var(--fg);font-size:.92rem}.chk input{width:20px;height:20px}"       \
  "button,.btn{display:block;width:100%;font:600 1rem system-ui,sans-serif;min-height:48px;padding:12px;border-radius:12px;" \
  "border:1px solid var(--line);background:var(--card);color:var(--fg);text-align:center;text-decoration:none;margin-top:12px}" \
  ".pri{background:var(--acc);border-color:var(--acc);color:#fff}"                                                          \
  "summary{font-weight:600;cursor:pointer;min-height:28px}"                                                                \
  "a{color:var(--acc)}"                                                                                                    \
  "body{height:100vh;height:100dvh;overflow:hidden}main{height:100%;display:flex;flex-direction:column;padding:12px 14px}"  \
  "h1,.sub,.btn,button{flex:none}.card{margin-bottom:8px;padding:12px}.fill{flex:1;min-height:0;overflow:auto}"             \
  "</style></head><body><main>"

static const char PAGE_CONFIG[] = PAGE_HEAD R"HTML(
<h1>Nối WiFi cho bộ đo</h1><p class="sub">Mã thiết bị @@ID@@</p>
<form method="post" action="/config">
<section class="card wifi">
<div id="nets" class="nets"><p class="sub">Đang tìm mạng WiFi…</p></div>
<button type="button" id="rescan">Tìm lại mạng</button>
<label for="wssid">Tên WiFi (2,4 GHz)</label><input type="text" id="wssid" name="wssid" value="@@SSID@@" autocapitalize="off" autocomplete="off">
<label for="wpass">Mật khẩu WiFi (để trống nếu giữ nguyên)</label><input type="password" id="wpass" name="wpass" autocomplete="off">
<label class="chk"><input type="checkbox" id="show"> Hiện mật khẩu</label>
</section>
<button class="pri">Lưu và kết nối</button>
</form>
<a class="btn" href="@@LINK@@">Xem số đo và cài đặt (cần Internet)</a>
<style>form{flex:1;min-height:0;display:flex;flex-direction:column}
.wifi{flex:1;min-height:0;display:flex;flex-direction:column;margin-bottom:0}
.wifi>*{flex:none}.wifi .nets{flex:1 1 0;min-height:52px;overflow:auto}#rescan{min-height:36px;padding:4px;margin-top:6px}
.nets button{display:flex;justify-content:space-between;gap:10px;margin-top:8px;font-weight:500;text-align:left}
.nets button.sel{border-color:var(--acc);box-shadow:0 0 0 1px var(--acc)}.nets small{color:var(--mut);white-space:nowrap}</style>
<script>
const $=id=>document.getElementById(id);
$('show').onchange=e=>$('wpass').type=e.target.checked?'text':'password';
// chưa có Internet thì bộ đo không biết giờ: lấy giờ của điện thoại
fetch('/settime',{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded'},body:'epoch='+Math.floor(Date.now()/1000)}).catch(()=>{});
const bars=r=>r>-60?'sóng mạnh':r>-75?'sóng vừa':'sóng yếu';
async function scan(){
  const box=$('nets');box.innerHTML='<p class="sub">Đang tìm mạng WiFi…</p>';
  try{
    const list=await (await fetch('/api/scan',{cache:'no-store'})).json();
    box.textContent='';
    if(!list.length){box.innerHTML='<p class="sub">Không thấy mạng 2,4 GHz nào. Gõ tên vào ô bên dưới.</p>';return}
    for(const n of list){
      const b=document.createElement('button');b.type='button';
      const a=document.createElement('span');a.textContent=n.s;const i=document.createElement('small');i.textContent=bars(n.r);
      b.append(a,i);if(n.s===$('wssid').value)b.className='sel';
      b.onclick=()=>{$('wssid').value=n.s;box.querySelectorAll('button').forEach(x=>x.className='');b.className='sel';$('wpass').focus()};
      box.append(b);
    }
  }catch(e){box.innerHTML='<p class="sub">Không tìm được. Gõ tên WiFi vào ô bên dưới.</p>'}
}
$('rescan').onclick=scan;scan();
</script></main></body></html>)HTML";

// Sau khi lưu: tự chuyển sang trang web chính ngay khi điện thoại có Internet trở lại.
static const char PAGE_SAVED[] = PAGE_HEAD R"HTML(
<h1>Đã lưu</h1>
<section class="card"><p>Bộ đo đang khởi động lại để nối WiFi <b>@@SSID@@</b>.</p>
<p class="sub">Điện thoại sẽ rời WiFi BoDoCongSuat và trang số đo tự mở khi có Internet. Nếu không tự mở, bấm nút dưới.</p>
<a class="btn pri" href="@@LINK@@">Mở trang số đo</a></section>
<section class="card"><p class="sub">Nếu không vào được mạng mới, bộ đo tự quay về mạng cũ; chưa có mạng cũ thì WiFi <b>BoDoCongSuat</b> hiện lại sau khoảng 30 giây.</p></section>
<script>
const link="@@LINK@@";
setTimeout(function probe(){
  fetch('https://kqviet1810.github.io/Power_measurement_module/manifest.webmanifest?t='+Date.now(),{mode:'no-cors',cache:'no-store'})
    .then(()=>location.replace(link)).catch(()=>setTimeout(probe,3000));
},8000);
</script></main></body></html>)HTML";
