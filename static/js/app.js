/* ═══════════════════════════════════════════════════════════
   COC 守秘人助手 —— 卷宗档案
   ═══════════════════════════════════════════════════════════ */

const $ = id => document.getElementById(id);
const esc = s => { const d = document.createElement("div"); d.textContent = s ?? ""; return d.innerHTML; };

const ATTRS = [["STR","力量"],["CON","体质"],["SIZ","体型"],["DEX","敏捷"],
               ["APP","外貌"],["POW","意志"],["INT","智力"],["EDU","教育"]];
const ATTR_KEYS = ATTRS.map(a => a[0]);
const MAXK = { HP:"max_hp", SAN:"max_san", MP:"max_mp" };

/* 空态引导：点了往输入框填话术，不直接发送 —— 让用户看见"原来是这么问的" */
const TIPS = [
  ["创建角色卡","掷骰、定属性、选职业、分技能","帮我创建一张角色卡"],
  ["查询规则","问规则书里的任何条目","理智检定失败会怎样？"],
  ["技能检定","让守秘人替你掷骰","我要用侦查检定"],
  ["模组线索","上传模组后可直接询问","这个模组里有什么线索？"],
];

/* SAN 越低，页边浮现的字越多 */
const WHISPERS = [
  "",
  "……纸边有人用铅笔写过一行字，擦掉了。",
  "「别读第四页。」——不是你的字迹。",
  "他们一直都在这儿。你只是终于看见了。",
];

/* ── 状态 ── */
let sid = localStorage.getItem("coc_current_session") || genSid();
let cid = localStorage.getItem("coc_current_character") || "";
let card = null;          // 当前角色卡完整数据
let sessions = [];
let busy = false;
let onConfirm = null;

function genSid(){ return Date.now().toString(36) + Math.random().toString(36).slice(2,6); }
function saveSid(){ localStorage.setItem("coc_current_session", sid); }
function saveCid(){ localStorage.setItem("coc_current_character", cid || ""); }

/* ═══════════ toast / 确认框 ═══════════ */
function toast(t, bad){
  const el = $("toast");
  el.textContent = t;
  el.className = "toast on" + (bad ? " bad" : "");
  clearTimeout(el._t);
  el._t = setTimeout(() => el.classList.remove("on"), 2400);
}

/* 替代原生 confirm() */
function ask(title, text, fn){
  $("dTitle").textContent = title;
  $("dText").textContent = text;
  onConfirm = fn;
  $("veil").classList.add("on");
}
function closeDlg(){ $("veil").classList.remove("on"); onConfirm = null; }
$("dNo").onclick = closeDlg;
$("dGo").onclick = () => { const f = onConfirm; closeDlg(); f && f(); };
$("veil").onclick = e => { if(e.target === $("veil")) closeDlg(); };

/* ═══════════ 理智污染：SAN 决定整页的状态 ═══════════
   理智不只是一根条，它决定你眼前这份文件的样子：
   纸变暗、暗角收紧、符号浮现、页边出现别人留下的字。       */
function applyTaint(){
  const sheet = $("midSheet");
  sheet.classList.remove("san-1","san-2","san-3");

  let level = 0;
  if(card && card.SAN != null && card.max_san){
    const pct = card.SAN / card.max_san;
    if(pct <= 0.25) level = 3;
    else if(pct <= 0.5) level = 2;
    else if(pct <= 0.75) level = 1;
  }
  if(level) sheet.classList.add("san-" + level);

  const w = $("whisper");
  if(level >= 1 && WHISPERS[level]){
    w.querySelector("i").textContent = WHISPERS[level];
    w.classList.add("on");
  }else{
    w.classList.remove("on");
  }
}

/* ═══════════ 涂黑：§…§ → 不可名状 ═══════════
   逐字追加时 § 还只是普通字符，所以流式结束后才转成涂黑块。 */
const REDACT_TIP = "此处字迹辨认不能";
function applyRedaction(el){
  const raw = el.textContent;
  if(!raw.includes("§")) return;
  el.textContent = "";
  raw.split("§").forEach((part, i) => {
    if(i % 2 === 1){
      const s = document.createElement("span");
      s.className = "redact";
      s.textContent = part;
      s.title = REDACT_TIP;
      el.appendChild(s);
    }else if(part){
      el.appendChild(document.createTextNode(part));
    }
  });
}

/* ═══════════ 左栏：会话列表 ═══════════ */
async function loadSessions(){
  try{
    const r = await fetch("/api/sessions");
    sessions = await r.json();
    if(!Array.isArray(sessions)) sessions = [];
  }catch(e){ sessions = []; }

  // 当前会话可能还没落盘（没发过消息），补进列表
  if(!sessions.find(s => s.id === sid)){
    sessions.unshift({ id: sid, name: fmtSidName(sid) });
  }
  renderCases();
  syncHead();
}

function fmtSidName(id){
  const ts = parseInt(id, 36);
  if(!isNaN(ts) && ts > 1700000000000){
    return new Date(ts).toLocaleString("zh-CN",
      { month:"numeric", day:"numeric", hour:"2-digit", minute:"2-digit" });
  }
  return id.slice(0, 10);
}

function renderCases(){
  const box = $("cases");
  box.innerHTML = "";
  sessions.forEach(s => {
    const row = document.createElement("div");
    row.className = "case" + (s.id === sid ? " on" : "");
    row.dataset.no = s.id.slice(-3);

    const nm = document.createElement("span");
    nm.textContent = s.name || s.id;
    nm.title = "单击切换 · 双击重命名";
    row.appendChild(nm);

    const x = document.createElement("button");
    x.className = "case-x";
    x.textContent = "×";
    x.title = "删除会话";
    row.appendChild(x);

    row.onclick = () => switchSession(s.id);
    nm.ondblclick = e => { e.stopPropagation(); startRename(row, nm, s); };
    x.onclick = e => { e.stopPropagation(); confirmDeleteSession(s); };
    box.appendChild(row);
  });
}

/* 行内重命名，替代原生 prompt() */
function startRename(row, nm, s){
  const inp = document.createElement("input");
  inp.value = s.name || "";
  row.replaceChild(inp, nm);
  inp.focus();
  inp.select();

  let settled = false;
  const done = async ok => {
    if(settled) return;
    settled = true;
    const next = inp.value.trim();
    if(ok && next && next !== s.name){
      try{
        await fetch(`/api/sessions/${s.id}/name`, {
          method:"PUT",
          headers:{ "Content-Type":"application/json" },
          body: JSON.stringify({ name: next }),
        });
        s.name = next;
      }catch(e){ toast("重命名失败", true); }
    }
    renderCases();
    syncHead();
  };
  inp.onclick = ev => ev.stopPropagation();
  inp.onblur = () => done(true);
  inp.onkeydown = ev => {
    if(ev.key === "Enter"){ ev.preventDefault(); done(true); }
    if(ev.key === "Escape"){ ev.preventDefault(); done(false); }
  };
}

function confirmDeleteSession(s){
  ask("删除会话", `「${s.name || s.id}」的对话记录与角色卡都会一并删除，无法恢复。`, async () => {
    try{
      await fetch(`/api/sessions/${s.id}`, { method:"DELETE" });
    }catch(e){ /* 未落盘的会话后端会返回 404，忽略 */ }
    sessions = sessions.filter(x => x.id !== s.id);
    if(s.id === sid){
      sid = sessions[0]?.id || genSid();
      saveSid();
      cid = ""; saveCid();
      await Promise.all([loadHistory(), loadCharacters(), loadKB()]);
    }
    renderCases();
    syncHead();
    toast("会话已删除");
  });
}

async function switchSession(id){
  if(id === sid || busy) return;
  sid = id;
  saveSid();
  cid = "";           // 角色卡按会话隔离，切会话后重新取活跃角色
  saveCid();
  renderCases();
  syncHead();
  await Promise.all([loadHistory(), loadCharacters(), loadKB()]);
}

function syncHead(){
  const s = sessions.find(s => s.id === sid);
  $("caseTitle").textContent = s ? (s.name || s.id) : "COC 守秘人助手";
  $("caseNo").textContent = s ? "守秘人在场" : "";
}

$("bNew").onclick = async () => {
  if(busy) return;
  sid = genSid();
  saveSid();
  cid = ""; saveCid();
  sessions.unshift({ id: sid, name: fmtSidName(sid) });
  renderCases();
  syncHead();
  await Promise.all([loadHistory(), loadCharacters(), loadKB()]);
  toast("已新建对话 · 双击标题可重命名");
};

/* ═══════════ 知识库 ═══════════ */
async function loadKB(){
  let cols = [];
  try{
    const r = await fetch(`/api/collections?session_id=${encodeURIComponent(sid)}`);
    cols = await r.json();
    if(!Array.isArray(cols)) cols = [];
  }catch(e){ cols = []; }

  $("kb").innerHTML = cols.map(c =>
    `<div class="kb-row"><span class="kb-dot"></span><span>${esc(c.label || c.name)}</span></div>`
  ).join("") || `<div class="kb-row" style="opacity:.55">还没有知识库</div>`;
}

/* 上传三态：上传中 / 上传完成 / 报错 —— 替代原生 alert() */
$("fUp").onchange = async () => {
  const f = $("fUp").files[0];
  if(!f) return;

  const lb = $("bUp");
  const reset = () => { lb.textContent = "＋ 上传模组 PDF"; lb.className = "up"; $("fUp").value = ""; };

  if(!f.name.toLowerCase().endsWith(".pdf")){
    lb.textContent = "✕ 只支持 PDF 文件";
    lb.className = "up bad";
    setTimeout(reset, 2000);
    return;
  }

  lb.textContent = "上传中……";
  lb.className = "up busy";

  const form = new FormData();
  form.append("file", f);
  form.append("session_id", sid);

  try{
    const r = await fetch("/api/upload_module", { method:"POST", body: form });
    const data = await r.json();
    if(data.ok){
      lb.textContent = "✓ 上传完成";
      lb.className = "up ok";
      await loadKB();
      toast(`「${f.name}」已建立索引，可以直接问了`);
      setTimeout(reset, 1500);
    }else{
      lb.textContent = "✕ 上传失败";
      lb.className = "up bad";
      toast(data.error || "上传失败", true);
      setTimeout(reset, 2200);
    }
  }catch(e){
    lb.textContent = "✕ 上传出错";
    lb.className = "up bad";
    toast("上传出错：" + e.message, true);
    setTimeout(reset, 2200);
  }
};

/* ═══════════ 中栏：记录条 ═══════════ */
function nowHM(){
  return new Date().toLocaleTimeString("zh-CN", { hour:"2-digit", minute:"2-digit" });
}

function recEl(role, text, toolName){
  const wrap = document.createElement("div");
  wrap.className = "rec " + role;

  const who = document.createElement("div");
  who.className = "rec-who";
  who.innerHTML = `<span>${role === "kp" ? "守 秘 人" : "调 查 员"}</span>
    <span class="rec-t">${nowHM()}</span>`;
  wrap.appendChild(who);

  if(toolName){
    const t = document.createElement("div");
    t.className = "tool done";
    t.textContent = `✓ 已查阅 ${toolName}`;
    wrap.appendChild(t);
  }

  const body = document.createElement("div");
  body.className = "rec-body";
  body.textContent = text || "";
  applyRedaction(body);
  wrap.appendChild(body);

  $("log").appendChild(wrap);
  scrollLog();
  return wrap;
}

function scrollLog(){ $("log").scrollTop = $("log").scrollHeight; }

async function loadHistory(){
  const log = $("log");
  log.innerHTML = "";
  let msgs = [];
  try{
    const r = await fetch(`/api/sessions/${encodeURIComponent(sid)}`);
    if(r.ok){
      const data = await r.json();
      msgs = data.messages || [];
    }
  }catch(e){ /* 新会话没有历史，落到空态引导 */ }

  const shown = msgs.filter(m => m.type !== "SystemMessage" && m.type !== "ToolMessage");
  if(!shown.length){ renderIntro(); applyTaint(); return; }

  shown.forEach(m => {
    const role = m.type === "HumanMessage" ? "pc" : "kp";
    // 纯工具调用的 AIMessage 没有正文，只标一行"已查阅"
    const toolName = (m.tool_calls && m.tool_calls.length)
      ? m.tool_calls.map(tc => tc.name).join("、") : null;
    const text = stripMd(m.content || "");
    if(!text && !toolName) return;
    recEl(role, text, toolName);
  });
  applyTaint();
}

function renderIntro(){
  const box = document.createElement("div");
  box.className = "intro";
  box.innerHTML = `
    <div class="lead">即使世界注定毁灭，我也愿意为你提供帮助。</div>
    <p>用平常说话的方式讲你想做什么就行 —— 我替你查书、掷骰、记账。</p>
    <p style="color:var(--verdigris);font-family:'Kaiti SC','KaiTi',serif">
       有一件事先说清楚：查到某些名字是要付代价的。到时候我会先问你一遍。</p>
    <div class="orn">⁂</div>
    <div class="tips">${TIPS.map((t,i) =>
      `<div class="tip" data-i="${i}"><b>${esc(t[0])}</b><span>${esc(t[1])}</span></div>`).join("")}</div>`;
  box.querySelectorAll(".tip").forEach(el => {
    el.onclick = () => { $("msg").value = TIPS[+el.dataset.i][2]; $("msg").focus(); };
  });
  $("log").appendChild(box);
}

function dropIntro(){
  const el = $("log").querySelector(".intro");
  if(el) el.remove();
}

/* ═══════════ 发送 + SSE 流式 ═══════════
   工具状态写进独立的 .tool 元素，正文在 .rec-body 里持续累积。
   旧实现把状态字符串写进气泡本体并清空累积文本，已输出的正文会被冲掉。 */
async function send(){
  const text = $("msg").value.trim();
  if(!text || busy) return;
  busy = true;
  $("msg").disabled = true;
  $("bSend").disabled = true;

  dropIntro();
  recEl("pc", text);
  $("msg").value = "";

  const wrap = recEl("kp", "");
  const body = wrap.querySelector(".rec-body");
  let statusEl = null;   // 工具状态，独立于正文
  let acc = "";          // 正文累积，任何时候都不清空

  body.classList.add("caret");

  try{
    const res = await fetch("/chat", {
      method:"POST",
      headers:{ "Content-Type":"application/json" },
      body: JSON.stringify({ message: text, session_id: sid, character_id: cid || "default" }),
    });
    if(!res.ok || !res.body) throw new Error("HTTP " + res.status);

    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";

    while(true){
      const { done, value } = await reader.read();
      if(done) break;

      buffer += decoder.decode(value, { stream:true });
      const lines = buffer.split("\n");
      buffer = lines.pop() || "";

      for(const line of lines){
        if(!line.startsWith("data: ")) continue;
        const payload = line.slice(6);
        if(payload === "[DONE]") continue;

        let data;
        try{ data = JSON.parse(payload); }catch(e){ continue; }

        if(data.type === "tool"){
          if(!statusEl){
            statusEl = document.createElement("div");
            statusEl.className = "tool";
            wrap.insertBefore(statusEl, body);
          }
          statusEl.className = "tool";
          statusEl.innerHTML =
            `<span class="blink"></span><span>正在查阅 ${esc(data.tools.join("、"))}……</span>`;
        }else if(data.type === "tool_done"){
          if(statusEl){
            statusEl.className = "tool done";
            statusEl.textContent = "✓ 已查阅";
          }
        }else if(data.type === "chunk"){
          acc += data.content;
          body.textContent = stripMd(acc);
        }else if(data.type === "text"){
          acc = data.content;
          body.textContent = stripMd(acc);
        }
      }
      scrollLog();
    }

    body.classList.remove("caret");
    if(!acc.trim() && !statusEl) body.textContent = "（守秘人没有回应）";
    applyRedaction(body);       // 流完再涂黑
  }catch(err){
    body.classList.remove("caret");
    if(!acc.trim()){
      body.classList.add("rec-err");
      body.textContent = "线路中断了。稍后再试一次。";
    }else{
      // 已有正文就保留，只在末尾标注中断
      const e = document.createElement("div");
      e.className = "rec-err";
      e.textContent = "（连接中断，回答可能不完整）";
      wrap.appendChild(e);
    }
  }

  busy = false;
  $("msg").disabled = false;
  $("bSend").disabled = false;
  $("msg").focus();

  // 首次发消息后会话才落盘，刷新列表拿到后端生成的名字
  await Promise.all([loadSessions(), loadCharacters()]);
}

/* ═══════════ 右栏：角色卡 ═══════════ */
async function loadCharacters(){
  let chars = [];
  try{
    const r = await fetch(`/api/characters?session_id=${encodeURIComponent(sid)}`);
    chars = await r.json();
    if(!Array.isArray(chars)) chars = [];
  }catch(e){ chars = []; }

  const sel = $("sel");
  sel.innerHTML = "";

  if(!chars.length){
    sel.innerHTML = `<option value="">无角色卡</option>`;
    $("bExp").style.display = $("bDel").style.display = "none";
    cid = ""; saveCid();
    card = null;
    renderDos();
    return;
  }

  $("bExp").style.display = $("bDel").style.display = "";
  chars.forEach(c => {
    const o = document.createElement("option");
    o.value = c.id;
    o.textContent = c.name;
    sel.appendChild(o);
  });

  // 当前角色不在列表里（切了会话 / 被删了）：跟随后端的活跃角色
  if(!chars.find(c => c.id === cid)){
    cid = (chars.find(c => c.active) || chars[0]).id;
    saveCid();
  }
  sel.value = cid;
  await loadCard();
}

async function loadCard(){
  if(!cid){ card = null; renderDos(); return; }
  try{
    const r = await fetch(`/api/characters/${encodeURIComponent(cid)}?session_id=${encodeURIComponent(sid)}`);
    card = r.ok ? await r.json() : null;
  }catch(e){ card = null; }
  renderDos();
}

/* 理智档位对应的批注 */
function sanNote(pct){
  if(pct <= 0.25) return "所剩无几";
  if(pct <= 0.5)  return "已近临界";
  if(pct <= 0.75) return "有所动摇";
  return "";
}

function renderDos(){
  const box = $("dos");

  if(!card){
    box.innerHTML = `<div class="empty">还没有角色卡。<br>
      跟守秘人说一句「帮我创建一张角色卡」，他会带你走完掷骰、定属性、选职业、分技能。</div>`;
    applyTaint();
    return;
  }

  // 只有名字没有属性（对应 character_tool._format_card 的防御分支）
  if(ATTR_KEYS.some(k => !(k in card))){
    box.innerHTML = `
      <div class="who">${esc(card.name)}</div>
      <div class="who-sub">空白角色卡</div>
      <div class="empty">这张卡还没有属性值。<br>
        先让守秘人掷骰，再把属性写上去。<br><br>
        <em>—— 只有封皮，内页是空的。</em></div>`;
    applyTaint();
    return;
  }

  const pct = card.SAN / (card.max_san || 1);
  const note = sanNote(pct);
  const sanPct = Math.max(0, Math.min(100, pct * 100));

  const vit = (k, mx, cls) => {
    const cur = card[k], max = card[mx] || 1;
    const p = Math.max(0, Math.min(100, cur / max * 100));
    return `<div class="vit">
      <span class="vit-n">${k}</span>
      <button class="stp" data-dec="${k}" title="减 1" ${cur <= 0 ? "disabled" : ""}>−</button>
      <div class="vit-bar"><div class="vit-fill ${cls}" style="width:${p}%"></div>
        <div class="vit-txt">${cur} / ${max}</div></div>
      <button class="stp" data-inc="${k}" title="加 1" ${cur >= max ? "disabled" : ""}>+</button>
    </div>`;
  };

  const skills = card.skills || {};
  const occSet = new Set(card.occupational_skills || []);
  const rows = Object.keys(skills).filter(k => skills[k] > 0)
    .sort((a,b) => skills[b] - skills[a])
    .map(k => `<div class="skill${k === "克苏鲁神话" ? " myth" : ""}">
        <span class="nm">${esc(k)}</span>
        ${occSet.has(k) ? '<span class="occ">本职</span>' : ''}
        <span class="vl">${skills[k]}%</span>
        <button class="roll" data-roll="${esc(k)}" title="以 ${skills[k]}% 检定">🎲</button>
      </div>`).join("");

  box.innerHTML = `
    <div class="who">${esc(card.name)}</div>
    <div class="who-sub">${card.age ? card.age + " 岁" : "年龄未定"}${card.occupation ? " · " + esc(card.occupation) : ""}${card._age_adjusted ? " · 已计年龄修正" : ""}</div>

    <div class="sec">SANITY · 理智</div>
    <div class="san-box">
      <div class="san-top">
        <span class="san-lb">SAN</span>
        <span class="san-val">${card.SAN}</span>
        <span class="san-max">/ ${card.max_san}</span>
        ${note ? `<span class="san-note">${note}</span>` : ""}
      </div>
      <div class="san-ctl">
        <button class="stp" data-dec="SAN" title="理智 −1" ${card.SAN <= 0 ? "disabled" : ""}>−</button>
        <div class="vit-bar"><div class="vit-fill f-san" style="width:${sanPct}%"></div></div>
        <button class="stp" data-inc="SAN" title="理智 +1" ${card.SAN >= card.max_san ? "disabled" : ""}>+</button>
      </div>
    </div>

    <div class="sec">VITALS · 状态</div>
    ${vit("HP","max_hp","f-hp")}
    ${vit("MP","max_mp","f-mp")}

    <div class="sec">ATTRIBUTES · 属性</div>
    <div class="attrs">${ATTRS.map(([k,cn]) =>
      `<div class="attr"><span class="k">${cn}</span><span class="v">${card[k]}</span></div>`).join("")}</div>

    <div class="sec">DERIVED · 派生</div>
    <div class="duo">
      <span>幸运 <b>${card.Luck}</b></span><span>DB <b>${card.DB}</b></span>
      <span>体格 <b>${card.Build}</b></span><span>移动 <b>${card.MOV}</b></span>
    </div>

    ${card.occupation ? `<div class="sec">OCCUPATION · 职业</div>
      <div class="duo"><span>${esc(card.occupation)}</span><span>信用评级 <b>${card.credit_rating || 0}%</b></span></div>` : ""}

    ${rows ? `<div class="sec">SKILLS · 技能</div>${rows}` : ""}

    ${(card.occ_points || card.interest_points) ? `<div class="sec">POINTS · 剩余点数</div>
      <div class="pool"><span>职业 ${card.occ_points || 0}</span><span>兴趣 ${card.interest_points || 0}</span></div>` : ""}`;

  box.querySelectorAll("[data-roll]").forEach(b => b.onclick = () => rollSkill(b.dataset.roll, b));
  box.querySelectorAll("[data-dec]").forEach(b => b.onclick = () => bump(b.dataset.dec, -1));
  box.querySelectorAll("[data-inc]").forEach(b => b.onclick = () => bump(b.dataset.inc, +1));

  applyTaint();
}

/* ── HP/SAN/MP 增减：后端 PATCH 负责夹在 0..max ── */
async function bump(key, d){
  if(!card) return;
  const max = card[MAXK[key]] || 1;
  const before = card[key] || 0;
  const want = Math.max(0, Math.min(max, before + d));
  if(want === before) return;

  try{
    const r = await fetch(`/api/characters/${encodeURIComponent(cid)}?session_id=${encodeURIComponent(sid)}`, {
      method:"PATCH",
      headers:{ "Content-Type":"application/json" },
      body: JSON.stringify({ [key]: want }),
    });
    const data = await r.json();
    if(!r.ok) throw new Error(data.error || "更新失败");
    card = data.character;
  }catch(e){
    toast("保存失败：" + e.message, true);
    return;
  }

  renderDos();
  const next = card[key];

  if(key === "SAN"){
    if(next === 0){ toast("理智归零。他不再是调查员了，而成了故事的一部分。", true); return; }
    // 跨过档位时给一句提示，让"界面变了"这件事有解释
    const wasPct = before / max, nowPct = next / max;
    const crossed = [0.75, 0.5, 0.25].find(t => wasPct > t && nowPct <= t);
    if(crossed !== undefined){
      toast(`理智 ${next}/${max} —— 纸上的字似乎比刚才难认了。`, true);
      return;
    }
  }
  if(next === 0){ toast(`${key} 归零。`, true); return; }
  toast(`${key} ${d > 0 ? "+" : "−"}1 → ${next}/${max}`);
}

/* ── 技能检定：走 /api/check，判定与守秘人掷骰同一实现 ── */
const GRADE_KIND = {
  "大成功":"crit", "大失败":"crit",
  "极难成功":"win", "困难成功":"win", "成功":"win",
  "失败":"lose",
};

async function rollSkill(name, btn){
  if(btn.disabled) return;
  btn.disabled = true;
  try{
    const r = await fetch("/api/check", {
      method:"POST",
      headers:{ "Content-Type":"application/json" },
      body: JSON.stringify({ session_id: sid, character_id: cid, skill_name: name }),
    });
    const data = await r.json();
    if(!r.ok) throw new Error(data.error || "检定失败");

    dropIntro();
    const kind = GRADE_KIND[data.grade] || "lose";
    const wrap = document.createElement("div");
    wrap.className = "rec kp";
    wrap.innerHTML = `
      <div class="rec-who"><span>检 定 结 果</span>
        <span class="rec-t">${nowHM()}</span></div>
      <div class="verdict ${kind}">
        ${esc(data.skill_name)}　${data.skill_value}%　来源：角色卡<br>
        掷骰 ${data.roll} ／ <span class="g">${esc(data.grade)}</span>
      </div>`;
    $("log").appendChild(wrap);
    scrollLog();

    if(data.grade === "大失败"){
      document.body.classList.add("flick");
      setTimeout(() => document.body.classList.remove("flick"), 520);
      toast(`${name} ${data.roll} · 大失败`, true);
    }else{
      toast(`${name} ${data.roll} · ${data.grade}`);
    }
  }catch(e){
    toast(e.message, true);
  }finally{
    btn.disabled = false;
  }
}

/* ── 导出 / 删除 / 切换 ── */
$("bExp").onclick = async () => {
  if(!cid) return;
  try{
    const r = await fetch(`/api/characters/${encodeURIComponent(cid)}/export?session_id=${encodeURIComponent(sid)}`);
    if(!r.ok) throw new Error("导出失败");
    const data = await r.json();
    await navigator.clipboard.writeText(data.st);
    $("bExp").textContent = "✓";
    setTimeout(() => { $("bExp").textContent = "📋"; }, 1400);
    toast(".st 已复制，可直接粘给骰子机器人");
  }catch(e){
    toast("复制失败：" + e.message, true);
  }
};

$("bDel").onclick = () => {
  if(!cid || !card) return;
  ask("删除角色卡", `「${card.name}」的属性、技能与全部记录都会删除，无法恢复。`, async () => {
    try{
      const r = await fetch(`/api/characters/${encodeURIComponent(cid)}?session_id=${encodeURIComponent(sid)}`,
                            { method:"DELETE" });
      if(!r.ok) throw new Error("删除失败");
      cid = ""; saveCid();
      await loadCharacters();
      toast("角色卡已删除");
    }catch(e){ toast(e.message, true); }
  });
};

$("sel").onchange = async () => {
  const next = $("sel").value;
  if(!next || next === cid) return;
  cid = next;
  saveCid();
  // 同步后端活跃角色，让守秘人的工具读到同一张卡
  try{
    await fetch(`/api/characters/${encodeURIComponent(cid)}/active?session_id=${encodeURIComponent(sid)}`,
                { method:"PUT" });
  }catch(e){ /* 失败不阻塞展示 */ }
  await loadCard();
};

/* ═══════════ markdown 去壳 ═══════════
   正文按纯文本排版（宋体、pre-wrap），所以把 markdown 记号剥掉。 */
function stripMd(text){
  if(!text) return text;
  return text
    .replace(/^#{1,6}\s+/gm, "")
    .replace(/\*\*(.+?)\*\*/g, "$1")
    .replace(/\*(.+?)\*/g, "$1")
    .replace(/~~(.+?)~~/g, "$1")
    .replace(/`{1,3}[^`]*`{1,3}/g, "")
    .replace(/^[-*]\s+/gm, "")
    .replace(/^\d+\.\s+/gm, "");
}

/* ═══════════ 事件 + 初始化 ═══════════ */
$("bSend").onclick = send;
$("msg").onkeydown = e => { if(e.key === "Enter"){ e.preventDefault(); send(); } };

saveSid();
loadSessions();
loadHistory();
loadKB();
loadCharacters();
