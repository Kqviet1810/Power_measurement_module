"""Báo cáo HTML một file, mở bằng trình duyệt, không cần mạng."""
from __future__ import annotations

import html
import json

from . import __version__
from .report_common import build_context, clock, dur, vn, wall
from .session import Sample

MAX_POINTS = 12000


def _thin(n: int) -> int:
    return max(1, -(-n // MAX_POINTS))


def build_html(samples: list[Sample], meta: dict) -> str:
    ctx = build_context(samples, meta)
    st = ctx["stats"]
    step = _thin(len(samples))
    idx = [i for i in range(len(samples)) if i % step == 0 or samples[i].label]
    pick = [samples[i] for i in idx]
    dem = [ctx["demand"][i] for i in idx]
    e0 = samples[0].kwh if samples else 0.0

    def col(f, nd):
        return [round(f(s), nd) for s in pick]

    data = {
        "t": [wall(s.t) for s in pick],
        "p": col(lambda s: s.p_kw, 2),
        "dem": [None if v is None else round(v, 2) for v in dem],
        "ia": col(lambda s: s.ia, 1), "ib": col(lambda s: s.ib, 1), "ic": col(lambda s: s.ic, 1),
        "ua": col(lambda s: s.ua, 1), "ub": col(lambda s: s.ub, 1), "uc": col(lambda s: s.uc, 1),
        "pf": col(lambda s: abs(s.pf), 3),
        "e": col(lambda s: s.kwh - e0, 2),
        "labels": [{"t": wall(s.t), "name": s.label} for s in samples if s.label],
        "gap": max(3 * (st["interval_s"] or 5), 15) * step,
        "threshold": ctx["threshold"], "demand_min": ctx["demand_min"],
    }

    def card(label, value, unit="", sub="", small=False):
        return (f'<div class="card"><div class="k">{html.escape(label)}</div>'
                f'<div class="v{" sm" if small else ""}">{value}<span class="u"> {unit}</span></div>'
                f'<div class="s">{html.escape(sub)}</div></div>')

    cards = [
        card("Điện năng tiêu thụ", vn(st["kwh_meter"] if st["kwh_meter"] is not None else st["kwh_integral"], 1), "kWh",
             "theo đồng hồ" if st["kwh_meter"] is not None else "tính từ công suất"),
        card("Công suất đỉnh", vn(st["peak_kw"], 1), "kW", "lúc " + clock(st["peak_kw_t"], False)),
        card("Công suất trung bình", vn(st["avg_kw"], 1), "kW", f"trong {dur(st['elapsed_s'])}"),
        card(f"Demand {ctx['demand_min']:g} phút đỉnh",
             vn(st["peak_demand"], 1) if st["peak_demand"] is not None else "-", "kW",
             "lúc " + clock(st["peak_demand_t"], False) if st["peak_demand"] is not None else "chưa đủ thời gian"),
        card("Hệ số công suất TB", vn(st["avg_pf"], 2) if st["avg_pf"] else "-", "", "khi tải trên 1 kW"),
        card("Dòng đỉnh Ia / Ib / Ic", " / ".join(vn(x, 0) for x in st["peak_i"]), "A", "", small=True),
    ]
    if ctx["threshold"] > 0:
        cards.append(card(f"Vượt ngưỡng {vn(ctx['threshold'], 0)} kW", dur(st["above_threshold_s"]), "",
                          f"theo demand {ctx['demand_min']:g} phút"))

    rows = "".join(
        f"<tr><td>{html.escape(g['name'])}</td><td>{clock(g['start_t'], False)}</td>"
        f"<td>{dur(g['duration_s'])}</td><td class='n'>{vn(g['kwh'], 1)}</td>"
        f"<td class='n'>{vn(g['avg_kw'], 1)}</td><td class='n'>{vn(g['peak_kw'], 1)}</td></tr>"
        for g in st["segments"])
    seg_html = ""
    if len(st["segments"]) > 1 or (st["segments"] and st["segments"][0]["name"] != "Bắt đầu"):
        seg_html = ("<h2>Theo giai đoạn</h2><table><tr><th>Giai đoạn</th><th>Bắt đầu</th><th>Thời lượng</th>"
                    "<th class='n'>kWh</th><th class='n'>kW TB</th><th class='n'>kW đỉnh</th></tr>" + rows + "</table>")

    warn = "".join(f'<div class="warn">{html.escape(w)}</div>' for w in ctx["warnings"])
    m = ctx["meta"]
    info = " · ".join(x for x in [
        f"{clock(st['start_t'])} đến {clock(st['end_t'])}",
        f"ghi mỗi {st['interval_s']:g} giây",
        f"{st['samples']} điểm dữ liệu",
        f"CT {ctx['ct']:g}/5" if ctx["ct"] > 1 else "",
    ] if x)
    note = f'<p class="note">{html.escape(ctx["note"])}</p>' if ctx["note"] else ""
    page = (TEMPLATE
            .replace("__TITLE__", html.escape(ctx["title"]))
            .replace("__INFO__", html.escape(info))
            .replace("__NOTE__", note)
            .replace("__WARN__", warn)
            .replace("__CARDS__", "".join(cards))
            .replace("__SEGMENTS__", seg_html)
            .replace("__VER__", __version__)
            .replace("__DATA__", json.dumps(data, separators=(",", ":"), ensure_ascii=False)))
    return page


def write_html(path: str, samples: list[Sample], meta: dict) -> None:
    with open(path, "w", encoding="utf-8") as f:
        f.write(build_html(samples, meta))


TEMPLATE = r"""<!DOCTYPE html>
<html lang="vi"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>__TITLE__</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f5f5f4;color:#1a1a1a;font:15px/1.5 "Segoe UI",system-ui,sans-serif}
main{max-width:1100px;margin:0 auto;padding:24px 16px 40px}
h1{font-size:24px;font-weight:600;margin:0 0 4px}h2{font-size:17px;font-weight:600;margin:28px 0 8px}
.info{color:#666;font-size:13px;margin:0 0 12px}.note{margin:0 0 12px;white-space:pre-wrap}
.warn{background:#fdf1d8;border:1px solid #e9c46a;color:#6b4a00;border-radius:8px;padding:8px 12px;margin:8px 0;font-size:14px}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:10px;margin:14px 0}
.card{background:#fff;border:1px solid #e4e4e2;border-radius:10px;padding:10px 14px}
.card .k{font-size:12px;color:#666}.card .v{font-size:26px;font-weight:600;font-variant-numeric:tabular-nums;line-height:1.3}
.card .v.sm{font-size:20px;line-height:1.7}.card .u{font-size:13px;font-weight:400;color:#666}.card .s{font-size:12px;color:#888;min-height:16px}
.chart{background:#fff;border:1px solid #e4e4e2;border-radius:10px;padding:12px 12px 6px;margin:12px 0;position:relative}
.chart h3{font-size:15px;font-weight:600;margin:0 0 2px}.leg{display:flex;gap:14px;flex-wrap:wrap;font-size:12px;color:#555;margin-bottom:2px}
.leg i{display:inline-block;width:14px;height:0;border-top:2.5px solid;vertical-align:middle;margin-right:4px}
.tip{position:absolute;pointer-events:none;background:#fff;border:1px solid #bbb;border-radius:6px;padding:6px 9px;font-size:12px;display:none;white-space:nowrap;z-index:5;box-shadow:0 2px 8px rgba(0,0,0,.12)}
.tip b{display:block;margin-bottom:2px}svg{display:block;width:100%}
table{border-collapse:collapse;width:100%;background:#fff;border:1px solid #e4e4e2;font-size:14px}
th,td{padding:6px 10px;border-bottom:1px solid #eee;text-align:left}td.n{text-align:right;font-variant-numeric:tabular-nums}th{background:#fafaf9;font-weight:600}th.n{text-align:right}
button{font:inherit;font-size:13px;padding:4px 12px;border:1px solid #bbb;background:#fff;border-radius:6px;cursor:pointer}
.bar{display:flex;justify-content:space-between;align-items:center;gap:10px;margin-top:8px;font-size:12px;color:#777}
footer{margin-top:28px;font-size:12px;color:#888}
@media print{body{background:#fff}.chart,.card{break-inside:avoid}button,.bar span{display:none}@page{size:A4;margin:12mm}}
</style></head><body><main>
<h1>__TITLE__</h1><p class="info">__INFO__</p>__NOTE__
__WARN__
<div class="cards">__CARDS__</div>
<div class="bar"><span>Kéo chuột trên biểu đồ để phóng to một đoạn, bấm đúp để quay lại. Rê chuột để xem giá trị.</span><button id="rz">Xem toàn bộ</button></div>
<div id="charts"></div>
__SEGMENTS__
<footer>Tạo bởi phần mềm Đo công suất lò VTB-669 v__VER__. Số liệu từ đồng hồ CHINT DTSU666.</footer>
</main>
<script>
const D=__DATA__;
const T=D.t,N=T.length;
let view=[T[0],T[N-1]];
const P2=n=>String(n).padStart(2,'0');
const dt=t=>new Date(t*1000);
const hm=t=>{const d=dt(t);return P2(d.getUTCHours())+':'+P2(d.getUTCMinutes())};
const full=t=>{const d=dt(t);return P2(d.getUTCDate())+'/'+P2(d.getUTCMonth()+1)+' '+hm(t)+':'+P2(dt(t).getUTCSeconds())};
const nf=(v,dp)=>v==null?'-':v.toLocaleString('vi-VN',{minimumFractionDigits:dp,maximumFractionDigits:dp});
function niceStep(r,n){const raw=r/n,p=Math.pow(10,Math.floor(Math.log10(raw))),f=raw/p;return(f<1.5?1:f<3?2:f<7?5:10)*p}
const TSTEPS=[60,120,300,600,900,1800,3600,7200,10800,21600,43200,86400];
const CH=[
 {title:'Công suất (kW)',unit:'kW',dp:1,zero:true,series:[{n:'Công suất',d:D.p,c:'#257de0'},{n:'Demand '+D.demand_min+' phút',d:D.dem,c:'#f47230',dash:'2 4'}],hline:D.threshold>0?{v:D.threshold,l:'Ngưỡng '+D.threshold+' kW'}:null},
 {title:'Dòng điện 3 pha (A)',unit:'A',dp:1,zero:true,series:[{n:'Ia',d:D.ia,c:'#257de0'},{n:'Ib',d:D.ib,c:'#f47230',dash:'10 4'},{n:'Ic',d:D.ic,c:'#00b894',dash:'2 3'}]},
 {title:'Điện năng tích lũy (kWh)',unit:'kWh',dp:1,zero:true,series:[{n:'Điện năng',d:D.e,c:'#008a17'}]},
 {title:'Hệ số công suất PF',unit:'',dp:2,fixed:[0,1],series:[{n:'PF',d:D.pf,c:'#6a4ce2'}]},
 {title:'Điện áp pha (V)',unit:'V',dp:1,series:[{n:'Ua',d:D.ua,c:'#257de0'},{n:'Ub',d:D.ub,c:'#f47230',dash:'10 4'},{n:'Uc',d:D.uc,c:'#00b894',dash:'2 3'}]}
];
const root=document.getElementById('charts');
CH.forEach(c=>{
 const el=document.createElement('div');el.className='chart';
 el.innerHTML='<h3>'+c.title+'</h3><div class="leg">'+c.series.map(s=>'<span><i style="border-color:'+s.c+';border-top-style:'+(s.dash?'dashed':'solid')+'"></i>'+s.n+'</span>').join('')+(c.hline?'<span><i style="border-color:#666;border-top-style:dashed"></i>'+c.hline.l+'</span>':'')+'</div><div class="plot"></div><div class="tip"></div>';
 root.appendChild(el);c.el=el;c.plot=el.querySelector('.plot');c.tip=el.querySelector('.tip');
});
const M={l:54,r:14,t:12,b:26},H=250;
function lo(a,x){let i=0,j=a.length-1;while(i<j){const m=(i+j)>>1;a[m]<x?i=m+1:j=m}return i}
function draw(c){
 const W=Math.max(320,c.plot.clientWidth||900);c.W=W;
 const x=t=>M.l+(t-view[0])/(view[1]-view[0]||1)*(W-M.l-M.r);
 c.x=x;
 const i0=Math.max(0,lo(T,view[0])-1),i1=Math.min(N-1,lo(T,view[1])+1);
 let mn=Infinity,mx=-Infinity;
 for(const s of c.series)for(let i=i0;i<=i1;i++){const v=s.d[i];if(v!=null){if(v<mn)mn=v;if(v>mx)mx=v}}
 if(c.hline){mx=Math.max(mx,c.hline.v);mn=Math.min(mn,c.hline.v)}
 if(!isFinite(mn)){mn=0;mx=1}
 if(c.fixed){mn=c.fixed[0];mx=c.fixed[1]}else{if(c.zero)mn=Math.min(0,mn);const pad=(mx-mn||1)*0.06;mx+=pad;if(!c.zero)mn-=pad}
 const st=niceStep(mx-mn,5);mn=c.zero||c.fixed?mn:Math.floor(mn/st)*st;mx=Math.ceil(mx/st)*st;
 c.mn=mn;c.mx=mx;
 const y=v=>H-M.b-(v-mn)/(mx-mn||1)*(H-M.t-M.b);c.y=y;
 let s='<svg viewBox="0 0 '+W+' '+H+'" height="'+H+'">';
 for(let v=Math.ceil(mn/st)*st;v<=mx+1e-9;v+=st){s+='<line x1="'+M.l+'" x2="'+(W-M.r)+'" y1="'+y(v)+'" y2="'+y(v)+'" stroke="#e7e7e7"/><text x="'+(M.l-6)+'" y="'+(y(v)+4)+'" text-anchor="end" font-size="11" fill="#666">'+nf(v,st<1?2:st<10&&st%1?1:0)+'</text>'}
 const span=view[1]-view[0];let ts=TSTEPS.find(q=>span/q<=8)||86400;
 const first=Math.ceil(view[0]/ts)*ts;
 for(let t=first;t<=view[1];t+=ts){const lbl=span>86400?P2(dt(t).getUTCDate())+'/'+P2(dt(t).getUTCMonth()+1)+' '+hm(t):hm(t);
  s+='<line x1="'+x(t)+'" x2="'+x(t)+'" y1="'+(H-M.b)+'" y2="'+(H-M.b+4)+'" stroke="#999"/><text x="'+x(t)+'" y="'+(H-8)+'" text-anchor="middle" font-size="11" fill="#666">'+lbl+'</text>'}
 s+='<line x1="'+M.l+'" x2="'+(W-M.r)+'" y1="'+(H-M.b)+'" y2="'+(H-M.b)+'" stroke="#c2c2c2"/>';
 if(c.hline)s+='<line x1="'+M.l+'" x2="'+(W-M.r)+'" y1="'+y(c.hline.v)+'" y2="'+y(c.hline.v)+'" stroke="#666" stroke-width="1.5" stroke-dasharray="6 4"/><text x="'+(W-M.r-4)+'" y="'+(y(c.hline.v)-4)+'" text-anchor="end" font-size="11" fill="#555">'+c.hline.l+'</text>';
 for(const L of D.labels){if(L.t<view[0]||L.t>view[1])continue;
  s+='<line x1="'+x(L.t)+'" x2="'+x(L.t)+'" y1="'+M.t+'" y2="'+(H-M.b)+'" stroke="#8a8a8a" stroke-dasharray="3 3"/><text x="'+(x(L.t)+4)+'" y="'+(M.t+10)+'" font-size="11" fill="#444">'+L.name.replace(/&/g,'&amp;').replace(/</g,'&lt;')+'</text>'}
 for(const se of c.series){let d='',pen=false,pt=null;
  for(let i=i0;i<=i1;i++){const v=se.d[i];if(v==null){pen=false;continue}
   if(pen&&T[i]-pt>D.gap)pen=false;
   d+=(pen?'L':'M')+x(T[i]).toFixed(1)+' '+y(v).toFixed(1);pen=true;pt=T[i]}
  s+='<path d="'+d+'" fill="none" stroke="'+se.c+'" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"'+(se.dash?' stroke-dasharray="'+se.dash+'"':'')+'/>'}
 s+='<g class="cur" style="display:none"><line y1="'+M.t+'" y2="'+(H-M.b)+'" stroke="#444"/></g><rect class="sel" y="'+M.t+'" height="'+(H-M.t-M.b)+'" fill="#257de0" opacity=".15" style="display:none"/>';
 s+='<rect class="hit" x="'+M.l+'" y="'+M.t+'" width="'+(W-M.l-M.r)+'" height="'+(H-M.t-M.b)+'" fill="transparent" style="cursor:crosshair"/></svg>';
 c.plot.innerHTML=s;
 const svg=c.plot.firstChild,hit=svg.querySelector('.hit');
 const tOf=ev=>{const r=svg.getBoundingClientRect();const px=(ev.clientX-r.left)*(W/r.width);return view[0]+(px-M.l)/(W-M.l-M.r)*(view[1]-view[0])};
 let drag=null;
 hit.addEventListener('mousedown',ev=>{drag=tOf(ev)});
 hit.addEventListener('mousemove',ev=>{const t=Math.min(view[1],Math.max(view[0],tOf(ev)));cross(t,c,ev);
  if(drag!=null){const sel=svg.querySelector('.sel'),a=Math.min(drag,t),b=Math.max(drag,t);sel.style.display='';sel.setAttribute('x',x(a));sel.setAttribute('width',Math.max(1,x(b)-x(a)))}});
 const end=ev=>{if(drag==null)return;const t=Math.min(view[1],Math.max(view[0],tOf(ev))),a=Math.min(drag,t),b=Math.max(drag,t);drag=null;if(b-a>60){view=[a,b]}renderAll()};
 hit.addEventListener('mouseup',end);
 hit.addEventListener('mouseleave',()=>{drag=null;hideCross()});
 hit.addEventListener('dblclick',()=>{view=[T[0],T[N-1]];renderAll()});
}
function hideCross(){CH.forEach(c=>{const g=c.plot.querySelector('.cur');if(g)g.style.display='none';c.tip.style.display='none'})}
function cross(t,src,ev){
 const i=Math.min(N-1,Math.max(0,(()=>{const k=lo(T,t);return k>0&&Math.abs(T[k-1]-t)<Math.abs(T[k]-t)?k-1:k})()));
 CH.forEach(c=>{const g=c.plot.querySelector('.cur');if(!g||!c.x)return;const px=c.x(T[i]);g.style.display='';const l=g.firstChild;l.setAttribute('x1',px);l.setAttribute('x2',px);
  if(c===src){c.tip.innerHTML='<b>'+full(T[i])+'</b>'+c.series.map(s=>'<div><span style="color:'+s.c+'">&#9632;</span> '+s.n+': '+nf(s.d[i],c.dp)+(c.unit?' '+c.unit:'')+'</div>').join('');
   c.tip.style.display='block';const r=c.el.getBoundingClientRect(),pr=c.plot.getBoundingClientRect();
   let left=(ev.clientX-r.left)+14;if(left>r.width-c.tip.offsetWidth-8)left=ev.clientX-r.left-c.tip.offsetWidth-14;
   c.tip.style.left=left+'px';c.tip.style.top=(pr.top-r.top+20)+'px'}else c.tip.style.display='none'})}
function renderAll(){CH.forEach(draw)}
document.getElementById('rz').onclick=()=>{view=[T[0],T[N-1]];renderAll()};
window.addEventListener('resize',renderAll);window.addEventListener('beforeprint',renderAll);
if(N>1)renderAll();else root.innerHTML='<p>Chưa có dữ liệu.</p>';
</script></body></html>
"""
