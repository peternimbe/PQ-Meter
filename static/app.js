"use strict";

const $ = (sel) => document.querySelector(sel);
const titles = {overview:"Overview", exchange:"Live exchange", simulator:"Link simulator", fleet:"Fleet & device", evidence:"Evidence"};
const reduceMotion = matchMedia("(prefers-reduced-motion: reduce)");
const state = {initial:null, latest:null, exchange:null, evidence:null, step:0, timer:null, view:"overview"};
let exchangeRequest = 0;
let flightStart = 0;
let advancing = false;
const colors = {classical:"#55d9cc", pq:"#b18bff", staged:"#f3c467"};
const fmt = (x, digits=2) => x == null ? "—" : Number(x).toLocaleString("en", {maximumFractionDigits:digits, minimumFractionDigits:digits});
const num = (x) => x == null ? "—" : Number(x).toLocaleString("en");
const esc = (s) => String(s ?? "—").replace(/[&<>"']/g, (c) => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const statusCell = (yes, a="Pass", b="Fail") => '<span class="'+(yes?"success-text":"warning-text")+'">'+esc(yes?a:b)+'</span>';
const htmlTable = (head, body) => "<table><thead><tr>"+head.map(v=>"<th scope=\"col\">"+esc(v)+"</th>").join("")+
  "</tr></thead><tbody>"+body.map(row=>"<tr>"+row.map(v=>"<td>"+v+"</td>").join("")+"</tr>").join("")+"</tbody></table>";

async function api(path, body) {
  const options = body === undefined ? {} : {method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)};
  const res = await fetch(path, options);
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || "The Python request failed.");
  return data;
}
function notify(error) {
  const box = $("#error-notice");
  box.textContent = error ? error.message : "";
  box.hidden = !error;
}
function showView() {
  const name = location.hash.slice(1);
  const next = Object.hasOwn(titles,name) ? name : "overview";
  if (state.view === "exchange" && next !== "exchange") stopPlay();
  state.view = next;
  for (const id of Object.keys(titles)) {
    $("#"+id).hidden = id !== next;
    const link = document.querySelector('[data-view="'+id+'"]');
    if (id === next) link.setAttribute("aria-current","page");
    else link.removeAttribute("aria-current");
  }
  $("#current-view").textContent = titles[next];
  window.scrollTo(0,0);
  requestAnimationFrame(drawCurrent);
}
window.addEventListener("hashchange",showView);

function canvasFrame(canvas) {
  const {width,height} = canvas.getBoundingClientRect();
  if (width < 2 || height < 2) return null;
  const dpr = Math.min(devicePixelRatio || 1, 2);
  const w = Math.round(width*dpr), h = Math.round(height*dpr);
  if (canvas.width !== w || canvas.height !== h) {canvas.width=w; canvas.height=h;}
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr,0,0,dpr,0,0);
  ctx.clearRect(0,0,width,height);
  return {ctx,w:width,h:height};
}
function trace(ctx, points, color, size=1) {
  if (!points.length) return;
  ctx.beginPath();
  for (let i=0;i<points.length;i++) {
    const [x,y] = points[i];
    if (i===0) ctx.moveTo(x,y); else ctx.lineTo(x,y);
  }
  ctx.strokeStyle=color;ctx.lineWidth=size;ctx.stroke();
}

function heroFrame(now) {
  const canvas=$("#hero-art"), data=canvasFrame(canvas);
  if (!data) return;
  const {ctx,w,h}=data;
  const t=reduceMotion.matches ? 1.25 : now/1000;
  const cx=w*.51, cy=h*.46, radius=Math.min(w,h)*.253;
  const s=Math.min(w/450,h/320);
  const left=[w*.16,h*.68], right=[w*.85,h*.32];
  ctx.save();
  ctx.lineJoin="round";
  const bg=ctx.createRadialGradient(cx,cy,3,cx,cy,radius*2.8);
  bg.addColorStop(0,"#7141cf69"); bg.addColorStop(.64,"#6a39a912"); bg.addColorStop(1,"#1d142f00");
  ctx.fillStyle=bg;ctx.fillRect(0,0,w,h);
  // Telegraph tracks behind the central cryptographic exchange.
  const a=[left,[cx-radius*1.05,left[1]],[cx-radius*.45,cy+radius*.35],[cx,cy]];
  const b=[[cx,cy],[cx+radius*.42,cy-radius*.34],[cx+radius*.98,right[1]],right];
  trace(ctx,a,"#9e6bed54",2); trace(ctx,b,"#71e8cf57",2);
  for (let k=0;k<4;k++) {
    const dy=(k-1.5)*14*s;
    trace(ctx,[[0,left[1]+dy],[left[0]*.78,left[1]+dy],[left[0]*1.2,left[1]+dy-16*s]], "#8a66c427",1);
    trace(ctx,[[right[0]*.98,right[1]+dy+12*s],[right[0]*1.10,right[1]+dy],[w,right[1]+dy]], "#78d8ce28",1);
  }
  for (let j=0;j<3;j++) {
    ctx.beginPath();
    ctx.ellipse(cx,cy,radius*(1.27+j*.24),radius*(.73+j*.15),-.4,0,Math.PI*2);
    ctx.strokeStyle=["#ba98ff74","#a17bf542","#ceb4ff20"][j];ctx.lineWidth=1;ctx.stroke();
  }
  for (let j=0;j<102;j++) {
    const y=1-(j+.5)*2/102, spread=Math.sqrt(1-y*y), a0=j*2.39996+t*.2;
    const z=Math.sin(a0)*spread, x=Math.cos(a0)*spread;
    ctx.beginPath();ctx.arc(cx+x*radius,cy+y*radius,Math.max(1,(z+1)*1.28*s),0,7);
    ctx.fillStyle=z>.15?"#d6b7ffa7":"#976cf932";ctx.fill();
  }
  ctx.beginPath();ctx.arc(cx,cy,radius,0,7);ctx.strokeStyle="#9d73e94a";ctx.stroke();
  const core=ctx.createRadialGradient(cx,cy,0,cx,cy,radius*.72);
  core.addColorStop(0,"#dcbdff53");core.addColorStop(1,"#b17cff00");
  ctx.fillStyle=core;ctx.fillRect(cx-radius,cy-radius,radius*2,radius*2);
  for (let k=0;k<3;k++) {
    const angle=t*(.5+k*.1)+k*2.11;
    const x=cx+Math.cos(angle)*radius*1.39,y=cy+Math.sin(angle)*radius*.88;
    const color=k===1?"#76f4ce":"#ddbdff";
    ctx.save();ctx.shadowColor=color;ctx.shadowBlur=15;ctx.fillStyle=color;
    ctx.beginPath();ctx.arc(x,y,3.2,0,7);ctx.fill();ctx.restore();
  }
  ctx.save();ctx.translate(cx,cy);ctx.rotate(Math.PI/4);
  ctx.fillStyle="#2a1848";ctx.strokeStyle="#d6b5ff";ctx.lineWidth=1.4;ctx.shadowBlur=22;ctx.shadowColor="#c198ff";
  ctx.beginPath();ctx.roundRect(-19*s,-19*s,38*s,38*s,6*s);ctx.fill();ctx.stroke();ctx.restore();
  ctx.font="bold "+Math.max(10,16*s)+"px system-ui";ctx.textAlign="center";ctx.textBaseline="middle";ctx.fillStyle="#f4e9ff";ctx.fillText("Q",cx,cy);
  function dot(points, phase, color) {
    const q=((t*.55+phase)%1)*(points.length-1), j=Math.floor(q), f=q-j;
    const x=points[j][0]+(points[j+1][0]-points[j][0])*f;
    const y=points[j][1]+(points[j+1][1]-points[j][1])*f;
    ctx.save();ctx.translate(x,y);ctx.rotate(Math.PI/4);ctx.fillStyle=color;ctx.shadowBlur=15;ctx.shadowColor=color;
    ctx.fillRect(-3,-3,6,6);ctx.restore();
  }
  dot(a,.08,"#c697ff");dot(b,.67,"#78f1cf");
  function endpoint(at,label,isGateway) {
    const [x,y]=at, size=22*s, tone=isGateway?"#80e9cc":"#c99cfb";
    ctx.save();ctx.shadowColor=tone;ctx.shadowBlur=18;
    ctx.beginPath();ctx.roundRect(x-size,y-size,size*2,size*2,9*s);
    ctx.fillStyle=isGateway?"#174034":"#342154";ctx.strokeStyle=tone;ctx.lineWidth=1;ctx.fill();ctx.stroke();ctx.shadowBlur=0;
    ctx.strokeStyle=tone;ctx.lineWidth=1.6;
    ctx.beginPath();
    if (isGateway) {
      ctx.roundRect(x-10*s,y-2*s,20*s,10*s,2*s);ctx.moveTo(x-4*s,y-2*s);ctx.lineTo(x-4*s,y-10*s);ctx.moveTo(x+4*s,y-2*s);ctx.lineTo(x+4*s,y-10*s);
    } else {
      ctx.roundRect(x-7*s,y-10*s,14*s,20*s,2*s);ctx.moveTo(x-4*s,y-5*s);ctx.lineTo(x+4*s,y-5*s);ctx.lineTo(x+4*s,y-1*s);ctx.lineTo(x-4*s,y-1*s);ctx.closePath();
    }
    ctx.stroke();ctx.fillStyle="#e1d1fb";ctx.font="600 "+Math.max(8,11*s)+"px ui-monospace,monospace";
    ctx.fillText(label,x,y+size+13*s);ctx.restore();
  }
  endpoint(left,"METER",false);endpoint(right,"GATEWAY",true);
  ctx.restore();
}
function animate(now) {
  if (!document.hidden) {
    if (state.view === "overview") heroFrame(now);
    if (state.view === "exchange") exchangeFrame(now);
  }
  requestAnimationFrame(animate);
}
requestAnimationFrame(animate);

function plot(canvas, series, {xMax, xMin=0, deadline=null, dates=false}={}) {
  const d=canvasFrame(canvas);
  if (!d || !series.length) return;
  const {ctx,w,h}=d, left=39,right=w-18, top=13,bottom=h-28;
  const px=x=>left+(x-xMin)/(xMax-xMin)*(right-left), py=y=>bottom-y/100*(bottom-top);
  ctx.font="10px ui-monospace,monospace";ctx.textBaseline="middle";
  for (const value of [0,25,50,75,100]) {
    const y=py(value);
    trace(ctx,[[left,y],[right,y]],"#322743");
    ctx.fillStyle="#a598bb";ctx.textAlign="right";ctx.fillText(value+"%",left-6,y);
  }
  for (let i=0;i<=5;i++) {
    const val=xMin+(xMax-xMin)*i/5;
    ctx.fillStyle="#a598bb";ctx.textAlign="center";
    const label=dates ? "d " + Math.round(val) : fmt(val, xMax < 3 ? 1 : 0)+"s";
    ctx.fillText(label,px(val),bottom+16);
  }
  if (deadline !== null) {
    ctx.setLineDash([4,4]);trace(ctx,[[px(deadline),top],[px(deadline),bottom]],"#e6a3bd",1.3);ctx.setLineDash([]);
  }
  if (series[1]) {
    const points=series[1].curve.map(([x,y])=>[px(x),py(y)]);
    if (points.length) {
      const fill=ctx.createLinearGradient(0,top,0,bottom);
      fill.addColorStop(0,"#a480ff46");fill.addColorStop(1,"#a480ff03");
      ctx.beginPath();ctx.moveTo(points[0][0],bottom);
      points.forEach(([x,y])=>ctx.lineTo(x,y));
      ctx.lineTo(points.at(-1)[0],bottom);ctx.closePath();ctx.fillStyle=fill;ctx.fill();
    }
  }
  for (const s of series) trace(ctx,s.curve.map(([x,y])=>[px(x),py(y)]),s.color,2.1);
}
function drawLink(sel, data) {
  const results=data.profiles;
  const series=[{color:colors.classical,curve:results.Classical.curve},{color:colors.pq,curve:results.PQC.curve}];
  plot($(sel+" canvas"),series,{xMax:series[0].curve.at(-1)[0],deadline:data.link.deadline_s});
}
function drawCurrent() {
  if (!state.initial) return;
  if (state.view==="overview") drawLink("#overview-chart", state.initial.reference);
  if (state.view==="simulator") drawLink("#sim-chart", state.latest);
  if (state.view==="fleet") {
    const palette=[colors.classical,colors.pq,colors.staged];
    plot($("#fleet-chart canvas"), state.latest.fleet.map((r,i)=>({color:palette[i],curve:r.daily})),{xMin:1,xMax:21,dates:true});
  }
}
window.addEventListener("resize",drawCurrent);

function renderOverview(data) {
  const p=data.reference.profiles.PQC,c=data.reference.profiles.Classical;
  const wire=data.wire.PQC.reduce((a,b)=>a+b,0), baseline=data.wire.Classical.reduce((a,b)=>a+b,0);
  const metrics=[
    ["⇄","PQC exchange",num(wire)+" B",fmt(wire/baseline)+"× the classical exchange size","purple-value"],
    ["⏱","PQC on time · constrained",fmt(p.on_time_pct)+"%",num(data.reference.trials)+" seeded trials · 11 s deadline","purple-value"],
    ["∿","Classical on time · constrained",fmt(c.on_time_pct)+"%","Same link and trial seed","mint-value"],
    ["▧","Staged fleet compatibility",fmt(data.reference.fleet.at(-1).compatibility)+"%","Modeled policy admission · 120 meters","mint-value"],
  ];
  $("#overview-metrics").innerHTML=metrics.map(([icon,label,value,detail,color])=>
    '<div class="metric"><label><i aria-hidden="true">'+esc(icon)+'</i>'+esc(label)+'</label><strong class="'+color+'">'+esc(value)+'</strong><small>'+esc(detail)+'</small></div>').join("");
}

function showCase() {
  if (!state.initial) return;
  const id=Number($("#case-select").value), c=state.initial.cases[id];
  $("#case-details").innerHTML="<div><span>Meter profile</span><strong>"+esc(c.profile)+
    "</strong></div><div><span>Gateway policy</span><strong>"+esc(c.policy)+
    "</strong></div><div><span>Expected outcome</span><strong>"+(c.expected==="accepted"?"Accept":"Reject")+"</strong></div>";
}
function stopPlay() {
  if (state.timer) clearInterval(state.timer);
  state.timer=null;
  $("#play-steps").textContent="▶ Play";
}
function renderStep() {
  const run=state.exchange;
  const entries=run?.steps || [];
  const step=entries[state.step];
  $("#step-title").textContent=step?.title || "Prepare an exchange";
  $("#step-detail").textContent=step?.detail || "Select a migration scenario and run the exchange.";
  $("#step-counter").textContent=step ? "STEP "+(state.step+1)+(run.done ? " / "+entries.length : " · LIVE") : "READY";
  $("#previous-step").disabled=!step || state.step===0;
  $("#next-step").disabled=advancing || !step || (run.done && state.step===entries.length-1);
  $("#play-steps").disabled=!step;
  $("#step-tabs").innerHTML=entries.map((entry,i)=>
    '<button type="button" data-step="'+i+'" aria-label="'+esc(entry.title)+'"'+(state.step===i?' aria-current="step"':'')+'>'+(i+1)+'</button>').join("");
  flightStart=performance.now();
  $("#record-table").innerHTML=entries.length ? htmlTable(["Flight","Record","Direction","Application bytes","Host step"],
    entries.map((entry,i)=>[num(i+1),esc(entry.title),entry.sender==="meter"?"Meter → Gateway":"Gateway → Meter",
      entry.rejected?"—":num(entry.bytes),fmt(entry.ms,3)+" ms"])) : "<p>Records appear here after an exchange.</p>";
  if (step) $("#record-table tbody").rows[state.step]?.classList.add("selected");
}
function renderExchangeResult(run) {
  if (!run.done) {
    $("#exchange-result").textContent=num(run.records)+" live record(s) processed · "+num(run.bytes)+" B. Advance to continue.";
    return;
  }
  const ok=run.outcome==="accepted";
  $("#exchange-result").innerHTML="<strong"+(ok?"":' class="warn"')+">"+(ok?"Authenticated":"Rejected by policy")+"</strong><br>"+
    num(run.records)+" records · "+num(run.bytes)+" B"+(ok?" · "+fmt(run.handshake_ms)+" ms host handshake":"")+
    (run.telemetry?"<br>Gateway decoded <strong>"+num(run.telemetry.energy_wh)+" Wh</strong> from "+esc(run.telemetry.meter_id)+".":"");
}
async function runExchange(id) {
  if (!state.initial) {notify(new Error("Python runtime unavailable. Start Q-Meter with its launcher, then reopen http://127.0.0.1:8765."));return;}
  const ticket=++exchangeRequest;
  stopPlay();
  $("#case-select").value=id;
  showCase();
  advancing=false;state.exchange=null;state.step=0;renderStep();
  $("#run-exchange").disabled=true;
  $("#exchange-result").textContent="Starting Python exchange…";
  notify(null);
  try {
    const result=await api("/api/exchange/start",{case:Number(id)});
    if (ticket!==exchangeRequest) return;
    state.exchange=result;state.step=0;
    renderExchangeResult(result);renderStep();
  } catch(error) {
    if (ticket===exchangeRequest) {notify(error);$("#exchange-result").textContent="Exchange failed.";}
  } finally {if(ticket===exchangeRequest) $("#run-exchange").disabled=false;}
}
function changeStep(index) {
  if (!state.exchange) return;
  state.step=Math.min(state.exchange.steps.length-1,Math.max(0,index));
  renderStep();
}
async function advanceStep() {
  const run=state.exchange;
  if (!run || advancing) return;
  if (state.step < run.steps.length-1) {changeStep(state.step+1);return;}
  if (run.done) {stopPlay();return;}
  const ticket=exchangeRequest;
  advancing=true;$("#next-step").disabled=true;
  try {
    const result=await api("/api/exchange/next",{run:run.run,cursor:run.steps.length});
    if (ticket!==exchangeRequest) return;
    state.exchange=result;
    state.step=result.steps.length-1;
    renderExchangeResult(result);
    if (result.done) stopPlay();
  } catch(error) {if(ticket===exchangeRequest){stopPlay();notify(error);}}
  finally {if(ticket===exchangeRequest){advancing=false;renderStep();}}
}
$("#case-select").addEventListener("change",()=>{
  showCase();++exchangeRequest;stopPlay();advancing=false;state.exchange=null;state.step=0;renderStep();
  $("#run-exchange").disabled=false;$("#exchange-result").textContent="Start the selected scenario to inspect its outcome.";
});
$("#run-exchange").addEventListener("click",()=>runExchange($("#case-select").value));
$("#previous-step").addEventListener("click",()=>{stopPlay();changeStep(state.step-1)});
$("#next-step").addEventListener("click",()=>{stopPlay();return advanceStep()});
$("#step-tabs").addEventListener("click",event=>{const b=event.target.closest("[data-step]");if(b){stopPlay();changeStep(+b.dataset.step)}});
$("#play-steps").addEventListener("click",()=>{
  if (state.timer) {stopPlay();return;}
  if (!state.exchange) return;
  if (state.exchange.done) changeStep(0);
  $("#play-steps").textContent="Ⅱ Pause";
  state.timer=setInterval(advanceStep,1250);
});
$("#run-migration-suite").addEventListener("click",async()=>{
  const button=$("#run-migration-suite");button.disabled=true;notify(null);
  try {
    const result=await api("/api/migration-suite",{});
    state.migrationSuite=result.cases;
    $("#migration-suite").hidden=false;
    $("#migration-results").innerHTML=htmlTable(["Scenario","Result","Records","Application bytes"],
      result.cases.map(c=>[esc(c.name),esc(c.outcome),num(c.records),num(c.bytes)]));
    $("#migration-suite").scrollIntoView({block:"nearest"});
  } catch(error){notify(error);}
  finally {button.disabled=false;}
});
document.addEventListener("click",event=>{
  const button=event.target.closest("[data-case], [data-action]");
  if (!button) return;
  if (button.dataset.action==="download") download();
  else {location.hash="exchange";runExchange(button.dataset.case ?? 3);}
});
function selectPreset(name) {
  if (!state.initial || name==="custom") return;
  const p=state.initial.presets[name], f=$("#simulate-form");
  for(const [key,val] of Object.entries({rate:p.bps/1000,payload:p.payload,loss:p.loss*100,deadline:p.deadline_s,wait:p.wait_ms,attempts:p.attempts})) f.elements[key].value=val;
}
$("#preset").addEventListener("change",()=>selectPreset($("#preset").value));
$("#simulate-form .fields").addEventListener("input",()=>{$("#preset").value="custom"});
$("#simulate-form").addEventListener("submit",async event=>{
  event.preventDefault();
  const btn=$("#simulate-button"), form=event.currentTarget, f=new FormData(form);
  const body=Object.fromEntries([...f].map(([k,v])=>[k,Number(v)]));
  body.bps=Math.round(body.rate*1000);delete body.rate;
  btn.disabled=true;btn.textContent="Running paired trials…";notify(null);
  try {
    state.latest=await api("/api/simulate",body);
    renderSimulation();renderFleet();drawCurrent();
  } catch(error) {notify(error);}
  finally {btn.disabled=false;btn.textContent="▶ Run simulation";}
});
function renderSimulation() {
  const s=state.latest,p=s.profiles.PQC;
  $("#sim-description").textContent=num(s.trials)+" paired trials · "+fmt(s.link.bps/1000,1)+" kb/s · "+num(s.link.deadline_s)+" s deadline";
  const verdict=p["on_time_pct"]>=95;
  const reason=p.zero_loss_s>s.link.deadline_s?"The zero-loss serialization floor exceeds the deadline.":p.complete_pct<95?"Retry exhaustion holds completion below the service target.":!verdict?"Enough trials complete, but too many finish after the deadline.":"This scenario reaches the 95% modeled service target.";
  $("#finding").innerHTML="<strong"+(verdict?"":' class="warn"')+">PQC "+fmt(p.on_time_pct)+"% on time</strong> · "+esc(reason)+
    " Paired classical-only / PQC-only successes: "+num(s.paired.classical_only)+" / "+num(s.paired.pqc_only)+".";
  $("#sim-table").innerHTML=htmlTable(["Profile","On time","95% CI","Fragments","Zero loss","Mean retries","Energy proxy"],
    Object.values(s.profiles).map(v=>[esc(v.profile),fmt(v.on_time_pct)+"%",fmt(v["CI low %"])+"–"+fmt(v["CI high %"])+"%",num(v.fragments),fmt(v.zero_loss_s,3)+" s",fmt(v["avg retries"]),fmt(v["avg link proxy mJ"])+" mJ"]));
  $("#mitigation-table").innerHTML=htmlTable(["Change","On time","Lower CI ≥95%","Mean bytes"],s.mitigations.map(x=>[esc(x.name),fmt(x.on_time)+"%",statusCell(x.ci_low>=95,"Yes","No"),fmt(x.bytes,0)]));
}
function renderFleet() {
  $("#fleet-table").innerHTML=htmlTable(["Strategy","Denied","Policy fit","On time"],state.latest.fleet.map(r=>[esc(r.name),num(r.denied),fmt(r.compatibility)+"%",fmt(r.service)+"%"]));
  $("#budget-table").innerHTML=htmlTable(["Target","Profile","Scratch available / needed","Flash available / needed","Buffer + verifier","Fit"],state.initial.budgets.map(r=>[esc(r.target),esc(r.profile),fmt(r.scratch)+" / "+num(r.required_scratch)+" KiB",num(r.flash)+" / "+num(r.required_flash)+" KiB",num(r.reserve)+" B",statusCell(r.fits,"Fits","Over budget")]));
}
$("#run-evidence").addEventListener("click",async()=>{
  const b=$("#run-evidence");b.disabled=true;b.textContent="Running…";notify(null);
  try {
    state.evidence=await api("/api/evidence",{});
    const {checks,adapter}=state.evidence;
    const passed=checks.filter(c=>c.pass).length;
    $("#evidence-results").innerHTML='<p class="finding"><strong>'+passed+'/'+checks.length+' matched expectations</strong> · '+adapter.length+' local vector parameter sets checked.</p><div class="table-scroll">'+htmlTable(["Group","Check","Observed","Result"],checks.map(c=>[esc(c.group),esc(c.name),esc(c.outcome),statusCell(c.pass)]))+"</div>";
  } catch(error) {notify(error);}
  finally {b.disabled=false;b.textContent="▶ Run checks";}
});
function download() {
  if (!state.initial) {notify(new Error("Wait for the Python runtime to load."));return;}
  const data={app:"Q-Meter",created_at:new Date().toISOString(),link_simulation:state.latest,
    exchange:state.exchange ? {...state.exchange,run:undefined} : null,migration_suite:state.migrationSuite || null,feasibility_sweep:state.sweep || null,host_validation:state.evidence,device_model:state.initial.budgets};
  const url=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:"application/json"}));
  const a=document.createElement("a");a.href=url;a.download="Q-Meter-evidence.json";a.click();
  window.setTimeout(()=>URL.revokeObjectURL(url),1000);
}
showView();
(async()=>{
  try {
    const initial=await api("/api/overview");
    if (!initial.runtime?.ready || initial.runtime.build !== "2.0") throw new Error("Restart the updated Python server.");
    state.initial=initial;
    state.latest=state.initial.reference;
    $("#rail-status").textContent="Python self-test passed";
    $("#case-select").innerHTML=state.initial.cases.map(c=>'<option value="'+c.id+'">'+esc(c.name)+'</option>').join("");
    $("#case-select").value="3";showCase();renderStep();selectPreset("constrained");
    renderOverview(state.initial);renderSimulation();renderFleet();drawCurrent();
  } catch(error) {
    $("#rail-status").textContent="Runtime unavailable";
    notify(new Error("Cannot reach the Q-Meter Python runtime. Extract the ZIP, run Start_Q-Meter_Windows.bat, and open http://127.0.0.1:8765. If the launcher reports an error, check Q-Meter-startup.log in the app folder."));
  }
})();

function exchangeFrame(now) {
  const d=canvasFrame($("#exchange-art"));
  if (!d) return;
  const {ctx,w,h}=d;
  const scale=Math.min(w/550,h/270);
  const meter=[w*.27,h*.59], gate=[w*.73,h*.51], offset=67*scale;
  const step=state.exchange?.steps[state.step];
  const t=reduceMotion.matches||!step ? .52 : Math.max(0,Math.min(1,(now-flightStart)/1050));
  const color=step?.rejected ? "#ff9f9f" : step?.sender==="gateway" ? "#78efcd" : "#c399ff";
  function polygon(points,fill,edge) {
    ctx.beginPath();points.forEach(([x,y],i)=>{if(i)ctx.lineTo(x,y);else ctx.moveTo(x,y)});ctx.closePath();
    ctx.fillStyle=fill;ctx.fill();
    if(edge){ctx.strokeStyle=edge;ctx.lineWidth=1;ctx.stroke();}
  }
  function square(x,y,w,h,fill,edge,r=3*scale) {
    ctx.beginPath();ctx.roundRect(x,y,w,h,r);ctx.fillStyle=fill;ctx.fill();
    if(edge){ctx.strokeStyle=edge;ctx.lineWidth=1;ctx.stroke();}
  }
  const halo=ctx.createRadialGradient(w*.5,h*.53,0,w*.5,h*.53,w*.63);
  halo.addColorStop(0,"#68469638");halo.addColorStop(1,"#140f2600");
  ctx.fillStyle=halo;ctx.fillRect(0,0,w,h);
  const gx=w*.5,gy=h*.67;
  for(let i=-12;i<=12;i++){
    const ox=i*34*scale;
    trace(ctx,[[gx+ox-250*scale,gy-118*scale],[gx+ox+250*scale,gy+118*scale]],"#b69beb17");
    trace(ctx,[[gx+ox+250*scale,gy-118*scale],[gx+ox-250*scale,gy+118*scale]],"#b69beb17");
  }
  function device([x,y],which) {
    const s=scale,g=which==="gateway", a=g?"#86edcf":"#c399ff";
    const box=46*s, depth=19*s, rise=(g?55:67)*s;
    const base=[[x-58*s,y-1*s],[x-9*s,y-18*s],[x+64*s,y+3*s],[x+12*s,y+24*s]];
    polygon(base,"#29203d",a+"75");
    polygon([base[0],base[3],[base[3][0],base[3][1]+7*s],[base[0][0],base[0][1]+7*s]],"#211833","#584276");
    polygon([base[3],base[2],[base[2][0],base[2][1]+7*s],[base[3][0],base[3][1]+7*s]],"#171225","#584276");
    const f=x-box/2, u=y-rise, q=x+box/2;
    polygon([[q,u],[q+depth,u-12*s],[q+depth,y-12*s],[q,y]],g?"#1c403b":"#2c2048",a+"85");
    polygon([[f,u],[f+depth,u-12*s],[q+depth,u-12*s],[q,u]],g?"#3d7162":"#67488d",a+"9a");
    square(f,u,box,rise,g?"#214a40":"#41305c",a+"a0");
    square(f+6*s,u+8*s,box-12*s,18*s,"#141528",a+"65");
    if(g){
      for(let i=0;i<3;i++){
        square(f+(9+i*10)*s,u+13*s,5*s,5*s,i===0?a:"#4a7c71",null,1*s);
        trace(ctx,[[f+10*s,u+(32+i*6)*s],[q-9*s,u+(32+i*6)*s]],"#8fe0c771",1);
      }
      trace(ctx,[[q+12*s,u-6*s],[q+12*s,u-29*s]],a,2*s);
      ctx.beginPath();ctx.arc(q+12*s,u-30*s,2.8*s,0,7);ctx.fillStyle=a;ctx.fill();
    } else {
      ctx.fillStyle=a;ctx.font="bold "+10*s+"px ui-monospace,monospace";ctx.textAlign="center";
      ctx.fillText("1842",x,u+21*s);
      ctx.fillStyle="#b085e9";ctx.font=7*s+"px ui-monospace,monospace";ctx.fillText("Wh",x,u+35*s);
      for(let i=0;i<3;i++){ctx.beginPath();ctx.arc(f+(12+i*11)*s,y-13*s,2.5*s,0,7);ctx.fillStyle=i===0?a:"#736185";ctx.fill();}
    }
    const ringY=y+31*s;
    ctx.beginPath();ctx.ellipse(x,ringY,4*s,2.7*s,0,0,7);
    ctx.fillStyle=a;ctx.shadowColor=a;ctx.shadowBlur=12;ctx.fill();ctx.shadowBlur=0;
  }
  const course=[[meter[0]+offset,meter[1]-16*scale],[w*.50,meter[1]-16*scale],
                [w*.53,gate[1]-16*scale],[gate[0]-offset,gate[1]-16*scale]];
  ctx.setLineDash([4,5]);trace(ctx,course,"#9d79ce88",1.5);ctx.setLineDash([]);
  const travel=step?.sender==="gateway"?[...course].reverse():course;
  if(step){
    for(let j=0;j<3;j++){
      const v=Math.max(0,t-j*.13)*(travel.length-1);
      const i=Math.min(travel.length-2,Math.floor(v)),f=v-i;
      const x=travel[i][0]+(travel[i+1][0]-travel[i][0])*f;
      const y=travel[i][1]+(travel[i+1][1]-travel[i][1])*f;
      ctx.save();ctx.globalAlpha=1-j*.25;ctx.shadowBlur=14;ctx.shadowColor=color;
      square(x-5*scale,y-4*scale,10*scale,8*scale,color,"#f6e7ff",2*scale);
      ctx.restore();
    }
    const caption=step.rejected?"POLICY DENIAL":num(step.bytes)+" B";
    square(w*.5-61*scale,h*.16,122*scale,22*scale,"#291d42",color+"8c",5*scale);
    ctx.font="bold "+9*scale+"px ui-monospace,monospace";ctx.fillStyle=color;ctx.textAlign="center";
    ctx.fillText(caption,w*.5,h*.16+14*scale);
  }
  device(meter,"meter");device(gate,"gateway");
}

$("#run-sweep").addEventListener("click",async()=>{
  const form=$("#simulate-form");
  if (!form.reportValidity()) return;
  const b=$("#run-sweep");
  const input=Object.fromEntries([...new FormData(form)].map(([k,v])=>[k,Number(v)]));
  input.bps=Math.round(input.rate*1000);delete input.rate;
  b.disabled=true;b.textContent="Sweeping…";notify(null);
  try {
    const sweep=await api("/api/sweep",input);
    state.sweep=sweep;
    const cells=sweep.values.map((values,i)=>[
      fmt(sweep.losses[i]*100,1)+"%",
      ...values.map((value,j)=>{
        const grade=value>=95?"pass":value>=80?"high":value>=45?"mid":"zero";
        const rate=sweep.rates[j]/1000, loss=sweep.losses[i]*100;
        return '<button type="button" class="heat-'+grade+'" data-rate="'+rate+'" data-loss="'+loss+'" aria-label="'+
          esc(fmt(rate,2)+" kilobits per second, "+fmt(loss,1)+" percent loss: "+fmt(value,1)+" percent on time")+'">'+fmt(value,1)+'%</button>';
      })
    ]);
    $("#heatmap").innerHTML='<div class="heat-table">'+htmlTable(["Loss",...sweep.rates.map(r=>fmt(r/1000,1)+" kb/s")],cells)+
      '</div><p class="heat-note">'+num(sweep.trials_per_cell)+" paired-seed model trials per grid point. Teal cells meet the 95% target.</p>";
  } catch(error) {notify(error);}
  finally {b.disabled=false;b.textContent="Sweep link margins";}
});
$("#heatmap").addEventListener("click",event=>{
  const button=event.target.closest("[data-rate]");
  if(!button)return;
  const form=$("#simulate-form"), fields=form.elements;
  fields.rate.value=button.dataset.rate;
  fields.loss.value=Number(button.dataset.loss).toFixed(1);
  $("#preset").value="custom";
  if (!$("#simulate-button").disabled) form.requestSubmit();
});
