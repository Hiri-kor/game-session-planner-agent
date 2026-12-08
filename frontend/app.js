// TFT 세션 플래너 화면 — 백엔드 API로 작전 회의(대화) · 세션 계획 · 실행 기록을 보여 준다 (F3018, F3019)
// 게임 이미지는 /api/assets 가 주는 Riot Data Dragon 주소를 쓴다 (비상업 팬 프로젝트, 하단 고지문).
const API = "http://localhost:8000";

const STAGE_LABEL = {
  analyze: "요청 분석", plan: "작업 계획 (Planner)", execute: "Tool 호출", work: "작업 수행 (Worker)",
  verify: "검증 (로깅 Agent)", judge: "제약 판단", enrich: "보조 정보", respond: "응답 생성",
};
const TOOL_LABEL = {
  get_recent_matches: "최근 매치 조회", get_match_detail: "매치 상세 조회", get_rank: "랭크 조회",
  search_guide_videos: "공략 영상 검색", search_knowledge: "지식 검색 (RAG)", list_schedule: "일정 조회",
  register_plan: "캘린더 등록",
};
const CODE_LABEL = {
  INVALID_KEY: "API 키 문제", RATE_LIMIT: "호출 한도 초과", NOT_FOUND: "대상 없음", NO_DATA: "결과 없음",
  NO_RANK: "랭크 없음", NOT_TOGETHER: "함께한 판 아님", UPSTREAM_ERROR: "외부 API 오류", BAD_ARGUMENT: "입력 오류",
  NO_INDEX: "색인 없음",
};
const VERDICT_LABEL = { normal: "정상", anomaly: "이상", undeterminable: "판정 불가", unavailable: "판정 없음" };

// ── 공통 ──────────────────────────────────────────────────────
const $ = (sel) => document.querySelector(sel);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => (
  { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const safeImg = (u) => (/^https:\/\/(ddragon\.leagueoflegends\.com|i\.ytimg\.com)\//.test(u || "") ? u : null);
const ytId = (u) => (u || "").match(/^https:\/\/(?:www\.)?youtube\.com\/watch\?v=([\w-]{6,})$/)?.[1];

function store(key, value) {
  try {
    if (value === undefined) return sessionStorage.getItem(key);
    if (value === null) sessionStorage.removeItem(key); else sessionStorage.setItem(key, value);
  } catch { return null; }
}

async function api(path, options = {}) {
  let res;
  try {
    res = await fetch(API + path, { headers: { "Content-Type": "application/json" }, ...options });
  } catch {
    throw new Error("백엔드 서버에 연결하지 못했습니다. backend 폴더에서 uvicorn app.main:app 이 켜져 있는지 확인해 주세요.");
  }
  if (res.status === 204) return null;
  const body = await res.json().catch(() => null);
  if (!res.ok) {
    const fields = body?.fields?.length ? ` (${body.fields.join(", ")})` : "";
    throw new Error((typeof body?.detail === "string" ? body.detail : "요청을 처리하지 못했습니다.") + fields);
  }
  return body;
}

function notice(text, kind = "warn") {
  const b = $("#notice-bar");
  if (!text) { b.classList.add("hidden"); return; }
  b.textContent = text;
  b.className = `notice-bar ${kind === "error" ? "error" : ""}`;
}

// ── 게임 이미지 ───────────────────────────────────────────────
let assets = { champions: {}, traits: {}, costs: {}, regalia: {}, queues: {}, arenas: [] };
const champImg = (name) => safeImg(assets.champions[name]);
const traitImg = (name) => safeImg(assets.traits[name]);
const costColor = (name) => `var(--cost${assets.costs[name] || 1})`;

function traitBadges(names) {
  return `<div class="traits">${(names || []).map((n) => {
    const src = traitImg(n);
    return `<span class="trait"><span class="trait-hex">${src ? `<img src="${esc(src)}" alt="">` : ""}</span>${esc(n)}</span>`;
  }).join("")}</div>`;
}

function deckTraits(deckName) {          // "치명적인 꽃 + 가시의 여인" / "A + B / C + D"
  return deckName.split(/\s*[+/]\s*/).filter(Boolean);
}

async function loadAssets() {
  try {
    assets = await api("/api/assets");
  } catch { return; }
  const art = assets.arenas[Math.floor(Math.random() * assets.arenas.length)];
  if (safeImg(art)) $("#banner-art").style.backgroundImage = `url("${art}")`;
  renderShop();
}

function renderShop() {
  const names = Object.keys(assets.champions);
  if (!names.length) return;
  const pick = [...names].sort(() => Math.random() - 0.5).slice(0, 5);
  $("#shop").innerHTML = pick.map((n) => `
    <div class="shop-card" style="--c:${costColor(n)}"><img src="${esc(champImg(n))}" alt="" loading="lazy"><span>${esc(n)}</span></div>`).join("");
}

// ── 탭 ────────────────────────────────────────────────────────
document.querySelectorAll(".tab").forEach((btn) => btn.addEventListener("click", () => {
  document.querySelectorAll(".tab").forEach((b) => {
    b.classList.toggle("active", b === btn);
    b.setAttribute("aria-selected", String(b === btn));
  });
  document.querySelectorAll(".panel").forEach((p) => p.classList.toggle("active", p.id === `tab-${btn.dataset.tab}`));
  if (btn.dataset.tab === "plans") loadPlans();
  if (btn.dataset.tab === "logs") loadLogs();
}));

async function checkServer() {
  const el = $("#server-status");
  try {
    const h = await api("/api/health");
    el.textContent = h.logging_agent ? "서버 연결됨" : "서버 연결됨 (로깅 Agent 꺼짐)";
    el.className = "server-status ok";
  } catch {
    el.textContent = "서버 연결 안 됨";
    el.className = "server-status down";
  }
}

// ── 실행 과정 타임라인 (작전 회의 · 실행 기록 공용) ───────────
function renderTimeline(events) {
  const items = [];
  let group = null;     // 연속된 같은 Tool 호출은 한 줄로 묶는다 (순서는 그대로)
  const flush = () => {
    if (!group) return;
    const g = group;
    const parts = [`${g.n}회`];
    if (g.cached) parts.push(`캐시 ${g.cached}`);
    if (g.fail) parts.push(`실패 ${g.fail}${g.codes.size ? ` (${[...g.codes].map((c) => CODE_LABEL[c] || c).join(", ")})` : ""}`);
    items.push(`<li class="${g.fail ? "tool-fail" : "tool-ok"}">${esc(TOOL_LABEL[g.tool] || g.tool)} ${esc(parts.join(", "))}<span class="ms">${g.ms}ms</span></li>`);
    group = null;
  };
  for (const e of events) {
    const d = e.data || {};
    if (e.type === "tool_result") {
      if (group && group.tool !== d.tool) flush();
      group ??= { tool: d.tool, n: 0, ms: 0, cached: 0, fail: 0, codes: new Set() };
      group.n += 1; group.ms += d.ms || 0;
      if (d.cached) group.cached += 1;
      if (!d.ok) { group.fail += 1; if (d.code) group.codes.add(d.code); }
      continue;
    }
    if (["tool_call", "task_result", "verify_request"].includes(e.type)) continue;
    flush();
    if (e.type === "stage_start") {
      items.push(`<li class="stage">${esc(STAGE_LABEL[e.stage] || e.stage)}${d.attempt ? ` (재계획 ${esc(d.attempt)}회차)` : ""}${d.count ? `<span class="ms">${esc(d.count)}판</span>` : ""}</li>`);
    } else if (e.type === "llm_decision") {
      items.push(`<li class="decision">LLM 판단: 의도 ${esc(d.value)} — ${esc(d.reason)}<span class="ms">${esc(d.ms ?? "")}ms</span></li>`);
    } else if (e.type === "rule_decision") {
      items.push(`<li class="group">규칙 판단: 의도 ${esc(d.value)} (LLM 호출 없음)</li>`);
    } else if (e.type === "replan") {
      items.push(`<li class="replan">재계획 ${esc(d.attempt)}/${esc(d.limit)}: ${esc(d.reason)}, ${esc(d.change)}</li>`);
    } else if (e.type === "reuse") {
      items.push(`<li class="reuse">이미 받은 결과 재사용: ${esc(TOOL_LABEL[d.tool] || d.tool)}${d.count ? ` ${esc(d.count)}건` : ""}</li>`);
    } else if (e.type === "task_list") {
      items.push(`<li class="decision">Planner가 Worker에게: ${(d.tasks || []).map((t) => esc(TOOL_LABEL[t.tool] || t.tool)).join(", ")}<span class="ms">${esc(d.reason || "")}</span></li>`);
    } else if (e.type === "verification") {
      items.push(`<li class="${d.verdict === "anomaly" ? "replan" : "group"}">로깅 Agent 판정 ${esc(d.checkpoint)}: ${esc(VERDICT_LABEL[d.verdict] || d.verdict)}${d.warnings?.length ? `, ${esc(d.warnings.join("; "))}` : ""}</li>`);
    } else if (e.type === "worker_decision") {
      items.push(`<li class="${d.llm ? "decision" : "group"}">Worker 판단 (${d.llm ? "LLM" : "규칙"}): ${esc(d.action)}, ${esc(d.reason)}${d.new_args ? ` → ${esc(JSON.stringify(d.new_args))}` : ""}</li>`);
    } else if (e.type === "plan_change_request") {
      items.push(`<li class="replan">Worker가 Planner에게 계획 변경 요청: ${esc(d.reason)}</li>`);
    } else if (e.type === "stage_end" && e.stage === "analyze" && d.missing?.length) {
      items.push(`<li class="group">부족한 조건이 있어 되묻기: ${esc(d.missing.join(", "))}</li>`);
    } else if (e.type === "stage_end" && e.stage === "judge" && d.verdict) {
      items.push(`<li class="group">판정 ${esc(d.verdict)}${d.games_used != null ? `, ${esc(d.games_used)}판 분석` : ""}${d.reason ? `, ${esc(d.reason)}` : ""}</li>`);
    } else if (e.type === "llm_call") {
      items.push(`<li class="group">LLM 응답 작성${d.fallback ? " (실패해 템플릿으로)" : ""}${d.ms ? `<span class="ms">${esc(d.ms)}ms</span>` : ""}</li>`);
    } else if (e.type === "run_start") {
      items.push(`<li class="group">요청: “${esc(d.message)}”</li>`);
    } else if (e.type === "run_end") {
      items.push(`<li class="group">끝: ${esc(d.status)}, ${esc(d.elapsed_ms)}ms</li>`);
    }
  }
  flush();
  return `<ol class="timeline">${items.join("")}</ol>`;
}

// ── 판단 근거: 덱 카드 + 시간 · LP + 제외 + 영상 ───────────────
function deckCard(d, first, basis) {
  const carry = d.carry || d.partner_carry;
  const art = champImg(carry);
  const traits = d.traits?.length ? d.traits : deckTraits(d.deck);
  const stats = d.games != null
    ? `<div class="stat"><b>${esc(d.avg_placement)}등</b><span>평균 순위</span></div>
       <div class="stat"><b>${esc(d.top4_rate_pct)}%</b><span>4등 안</span></div>
       <div class="stat"><b>${esc(d.games)}판</b><span>표본</span></div>`
    : d.me ? `<div class="stat"><b>${esc(d.me.avg_placement)}등</b><span>나의 평균</span></div>
              <div class="stat"><b>${esc(d.partner.avg_placement)}등</b><span>친구 평균</span></div>` : "";
  return `<article class="deck ${first ? "reveal" : "secondary"}">
    ${art ? `<div class="deck-art"><img src="${esc(art)}" alt="${esc(carry)} 스플래시 아트"></div>` : ""}
    <div class="deck-body">
      ${first ? `<div class="deck-rank">추천 덱 · ${esc(basis)}</div>` : ""}
      <h3 class="deck-name">${esc(d.deck)}</h3>
      ${traitBadges(first ? traits : traits.slice(0, 2))}
      ${first ? `<div class="deck-stats">${stats}</div>` : ""}
      ${carry ? `<div class="deck-carry">핵심 유닛 <b>${esc(d.carry || "")}</b>${d.partner_carry ? ` / 친구 <b>${esc(d.partner_carry)}</b>` : ""}</div>` : ""}
    </div>
  </article>`;
}

function videoCards(videos) {
  if (!videos?.length) return "";
  return `<div class="videos">${videos.map((v) => {
    const id = ytId(v.url);
    return id ? `<a class="video" href="${esc(v.url)}" target="_blank" rel="noopener noreferrer">
      <img src="https://i.ytimg.com/vi/${esc(id)}/mqdefault.jpg" alt="" loading="lazy">${esc(v.title)}<span class="ch">${esc(v.channel)}</span></a>` : "";
  }).join("")}</div>`;
}

function renderResult(r) {
  if (!r) return "";
  if (!r.time) {      // 정보 질문 · 코칭: 출처와 공략 영상
    const src = r.sources?.length
      ? `<div class="sources">${r.sources.map((s, i) => `<a href="${esc(s.url)}" target="_blank" rel="noopener noreferrer">[${i + 1}] ${esc(s.title)}</a>`).join("")}</div>` : "";
    return src + videoCards(r.videos);
  }
  const out = [];
  (r.recommended || []).forEach((d, i) => out.push(deckCard(d, i === 0, `${r.basis} ${r.games_used}판`)));

  const t = r.time;
  const facts = [];
  if (t.estimated_games != null) {
    facts.push(`<div class="fact"><h4>${esc(t.start)}~${esc(t.end)}에 할 수 있는 판수</h4>
      <div class="big">${esc(t.estimated_games)}판</div>
      <div class="formula">${esc(t.window_min)}분 ÷ (평균 ${esc(t.avg_play_min)}분 + 여유 ${esc(t.buffer_min)}분)</div>
      ${t.busy?.length ? `<div class="busy">겹친 일정: ${t.busy.map((b) => `${esc(b.title)} ${esc(b.start)}~${esc(b.end)}`).join(", ")}</div>` : ""}
      <div class="note">여유 시간은 대기열과 로비 시간을 가정한 값이에요.</div></div>`);
  }
  if (r.lp) {
    const cur = safeImg(assets.regalia[r.lp.current_tier]);
    const tgt = safeImg(assets.regalia[r.lp.target_tier]);
    facts.push(`<div class="fact"><h4>목표 티어까지</h4>
      ${r.lp.current ? `<div class="tiers">${cur ? `<img src="${esc(cur)}" alt="${esc(r.lp.current)}">` : ""}<span class="arrow">→</span>${tgt ? `<img src="${esc(tgt)}" alt="${esc(r.lp.target)}">` : ""}
        <div><div class="big">${r.lp.lp_per_game_needed ? `+${esc(r.lp.lp_per_game_needed)} LP` : esc(r.lp.remaining_lp) + " LP"}</div>
        <div class="formula">${r.lp.lp_per_game_needed ? "판당 평균" : "남은 LP"}</div></div></div>
        <div class="formula">${esc(r.lp.current)} → ${esc(r.lp.target)}, 남은 ${esc(r.lp.remaining_lp)} LP</div>` : ""}
      ${r.lp.note ? `<div class="note">${esc(r.lp.note)}</div>` : `<div class="note">순위별 LP 획득량은 알 수 없어 필요한 평균값만 보여 줘요.</div>`}</div>`);
  }
  if (facts.length) out.push(`<div class="facts">${facts.join("")}</div>`);

  out.push(videoCards(r.videos));
  const ex = Object.entries(r.excluded_modes || {});
  if (r.excluded_decks?.length || ex.length) {
    out.push(`<details class="excluded"><summary>제외한 덱 ${r.excluded_decks?.length || 0}개${ex.length ? `, 분석에서 뺀 판 ${ex.map(([k, v]) => `${esc(k)} ${esc(v)}판`).join(", ")}` : ""}</summary>
      <ul>${(r.excluded_decks || []).map((d) => `<li><span>${d.who ? `${esc(d.who)}: ` : ""}${esc(d.deck)}</span><span>${esc(d.reason)}</span></li>`).join("")}</ul></details>`);
  }
  return out.join("");
}

// ── 작전 회의 ─────────────────────────────────────────────────
let sessionId = store("sessionId") || null;

function addMessage(role, html, cls = "") {
  $("#intro")?.classList.add("hidden");
  const div = document.createElement("div");
  div.className = `msg ${role} ${cls}`;
  div.innerHTML = html;
  $("#messages").appendChild(div);
  div.scrollIntoView({ behavior: "smooth", block: "end" });
  return div;
}

function saveButton(draft) {
  const wrap = document.createElement("div");
  wrap.className = "save-row";
  wrap.innerHTML = `<button class="btn-gold">이 세션 저장</button><span class="muted">${esc(draft.play_date)} ${esc(draft.start_time)}~${esc(draft.end_time)}, ${esc(draft.estimated_games ?? "?")}판</span>`;
  const btn = wrap.querySelector("button");
  btn.addEventListener("click", async () => {
    btn.disabled = true;
    try {
      const res = await api("/api/plans", { method: "POST", body: JSON.stringify(draft) });
      const over = res.overlaps.length
        ? ` 같은 날 겹치는 세션이 있어요: ${res.overlaps.map((o) => `#${o.plan_id} ${o.start_time}~${o.end_time}`).join(", ")}` : "";
      wrap.innerHTML = `<span class="tag ${res.overlaps.length ? "replan" : "ok"}">#${esc(res.plan.plan_id)} 저장함</span><span class="muted">${esc(over)}</span>`;
    } catch (err) {
      btn.disabled = false;
      notice(err.message, "error");
    }
  });
  return wrap;
}

async function send(message) {
  addMessage("user", `<div class="bubble">${esc(message)}</div>`);
  const thinking = addMessage("bot", `<div class="bubble"><span class="dots">최근 판을 살펴보는 중</span> <span class="elapsed"></span></div>`, "thinking");
  const t0 = Date.now();
  const timer = setInterval(() => { thinking.querySelector(".elapsed").textContent = `${Math.round((Date.now() - t0) / 1000)}초`; }, 500);
  $("#send-btn").disabled = true;
  notice(null);
  try {
    const r = await api("/api/chat", { method: "POST", body: JSON.stringify({ message, session_id: sessionId }) });
    sessionId = r.session_id;
    store("sessionId", sessionId);
    thinking.remove();
    const tools = r.trace.filter((e) => e.type === "tool_call").length;
    const replans = r.trace.filter((e) => e.type === "replan").length;
    const failed = r.trace.filter((e) => e.type === "tool_result" && !e.data.ok).length;
    const msg = addMessage("bot", `<div class="bubble">${esc(r.reply)}</div>${renderResult(r.result)}
      <div class="meta"><span>${(r.elapsed_ms / 1000).toFixed(1)}초</span><span>Tool ${tools}회</span>
        ${replans ? `<span class="tag replan">재계획 ${replans}회</span>` : ""}${failed ? `<span class="tag err">Tool 실패 ${failed}회</span>` : ""}</div>
      <details class="trace"><summary>Agent가 거친 단계 보기</summary>${renderTimeline(r.trace)}</details>`, `status-${r.status}`);
    if (r.draft_plan) msg.insertBefore(saveButton(r.draft_plan), msg.querySelector(".meta"));
    if (r.status === "config") notice("API 키를 확인해 주세요. " + r.reply);
    if (r.saved?.overlaps?.length) notice("저장한 세션과 같은 날 시간이 겹치는 세션이 있어요. 세션 계획 탭에서 확인해 주세요.");
  } catch (err) {
    thinking.remove();
    addMessage("bot", `<div class="bubble">${esc(err.message)}</div>`, "status-error");
  } finally {
    clearInterval(timer);
    $("#send-btn").disabled = false;
    $("#chat-input").focus();
  }
}

$("#chat-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const v = $("#chat-input").value.trim();
  if (!v) return;
  $("#chat-input").value = "";
  send(v);
});
document.querySelectorAll(".example").forEach((b) => b.addEventListener("click", () => {
  $("#chat-input").value = b.textContent.trim();
  $("#chat-input").focus();
}));
$("#new-session").addEventListener("click", () => {
  sessionId = null;
  store("sessionId", null);
  document.querySelectorAll("#messages .msg").forEach((m) => m.remove());
  $("#intro").classList.remove("hidden");
  renderShop();
  notice(null);
});

// ── 세션 계획 ─────────────────────────────────────────────────
function planToast(text, warn = false) {
  const n = $("#plan-notice");
  n.textContent = text;
  n.className = `toast ${warn ? "warn" : ""}`;
  clearTimeout(planToast.t);
  planToast.t = setTimeout(() => n.classList.add("hidden"), 6000);
}

function planForm(p) {
  return `<form class="plan-form">
    <label>날짜<input name="play_date" type="date" value="${esc(p.play_date)}" required></label>
    <label>시작<input name="start_time" type="time" value="${esc(p.start_time)}" required></label>
    <label>끝<input name="end_time" type="time" value="${esc(p.end_time)}" required></label>
    <label>예상 판수<input name="estimated_games" type="number" min="0" value="${esc(p.estimated_games ?? "")}"></label>
    <label class="wide">덱 (쉼표로 구분)<input name="decks" value="${esc(p.decks.join(", "))}"></label>
    <label class="wide">메모<input name="memo" maxlength="200" value="${esc(p.memo ?? "")}"></label>
    <div class="save-row wide"><button class="btn-gold" type="submit">수정 저장</button><button class="ghost cancel" type="button">취소</button></div>
  </form>`;
}

const WEEK = "일월화수목금토";
async function loadPlans() {
  const box = $("#plans");
  try {
    const plans = await api("/api/plans");
    if (!plans.length) {
      box.innerHTML = `<div class="empty">저장한 세션이 없어요. 작전 회의에서 계획을 세운 뒤 "이 세션 저장"을 누르세요.</div>`;
      return;
    }
    box.innerHTML = plans.map((p) => {
      const d = new Date(`${p.play_date}T00:00:00`);
      const q = safeImg(assets.queues[p.mode === "duo" ? "1160" : "1100"]);
      return `<article class="plan" data-id="${p.plan_id}">
        <div class="plan-date"><b>${d.getMonth() + 1}/${d.getDate()}</b><span>${WEEK[d.getDay()]}요일</span></div>
        <div>
          <div class="plan-time">${q ? `<img src="${esc(q)}" alt="">` : ""}${esc(p.start_time)}~${esc(p.end_time)} ${p.mode === "duo" ? "더블업" : "솔로 랭크"}</div>
          <div class="plan-sub">#${p.plan_id}, ${esc(p.riot_id)}${p.partner_riot_id ? `와 ${esc(p.partner_riot_id)}` : ""}${p.estimated_games != null ? `, 약 ${esc(p.estimated_games)}판` : ""}${p.lp_per_game_needed ? `, 판당 +${esc(p.lp_per_game_needed)} LP 필요` : ""}</div>
          ${p.decks.map((dk) => traitBadges(deckTraits(dk))).join("")}
          ${p.memo ? `<div class="plan-sub">${esc(p.memo)}</div>` : ""}
        </div>
        <div class="plan-actions"><button class="ghost edit">수정</button><button class="ghost danger delete">삭제</button></div>
        <div class="edit-slot" style="grid-column:1/-1"></div>
      </article>`;
    }).join("");
    box.querySelectorAll(".plan").forEach((el) => {
      const plan = plans.find((x) => x.plan_id === Number(el.dataset.id));
      el.querySelector(".delete").addEventListener("click", async () => {
        if (!confirm(`#${plan.plan_id} 세션을 삭제할까요?`)) return;
        try { await api(`/api/plans/${plan.plan_id}`, { method: "DELETE" }); planToast(`#${plan.plan_id} 세션을 삭제했어요.`); loadPlans(); }
        catch (err) { planToast(err.message, true); }
      });
      el.querySelector(".edit").addEventListener("click", () => {
        const slot = el.querySelector(".edit-slot");
        if (slot.innerHTML) { slot.innerHTML = ""; return; }
        slot.innerHTML = planForm(plan);
        slot.querySelector(".cancel").addEventListener("click", () => { slot.innerHTML = ""; });
        slot.querySelector("form").addEventListener("submit", async (e) => {
          e.preventDefault();
          const f = new FormData(e.target);
          const body = { ...plan, play_date: f.get("play_date"), start_time: f.get("start_time"), end_time: f.get("end_time"),
            estimated_games: f.get("estimated_games") === "" ? null : Number(f.get("estimated_games")),
            decks: f.get("decks").split(",").map((s) => s.trim()).filter(Boolean), memo: f.get("memo") || null };
          try {
            const res = await api(`/api/plans/${plan.plan_id}`, { method: "PUT", body: JSON.stringify(body) });
            planToast(res.overlaps.length
              ? `#${plan.plan_id} 수정함. 같은 날 겹치는 세션: ${res.overlaps.map((o) => `#${o.plan_id} ${o.start_time}~${o.end_time}`).join(", ")}`
              : `#${plan.plan_id} 세션을 수정했어요.`, res.overlaps.length > 0);
            loadPlans();
          } catch (err) { planToast(err.message, true); }
        });
      });
    });
  } catch (err) {
    box.innerHTML = `<div class="empty">${esc(err.message)}</div>`;
  }
}
$("#reload-plans").addEventListener("click", loadPlans);

// ── 실행 기록 ─────────────────────────────────────────────────
async function loadLogs() {
  const list = $("#log-sessions");
  try {
    const sessions = await api("/api/logs");
    if (!sessions.length) { list.innerHTML = `<div class="empty">아직 기록이 없어요. 작전 회의에서 요청을 보내 보세요.</div>`; return; }
    list.innerHTML = sessions.map((s) => `
      <button class="log-item" data-id="${esc(s.session_id)}">
        <div class="first">${esc(s.first_message || s.session_id)}</div>
        <div class="stats">${esc(s.last_at.replace("T", " ").slice(5, 16))}, 요청 ${s.run_count}건, Tool ${s.tool_call_count}회${s.replan_count ? `, 재계획 ${s.replan_count}회` : ""}</div>
      </button>`).join("");
    list.querySelectorAll(".log-item").forEach((b) => b.addEventListener("click", () => {
      list.querySelectorAll(".log-item").forEach((x) => x.classList.toggle("active", x === b));
      showLog(b.dataset.id);
    }));
  } catch (err) {
    list.innerHTML = `<div class="empty">${esc(err.message)}</div>`;
  }
}

async function showLog(id) {
  const box = $("#log-detail");
  try {
    const [events, evals] = await Promise.all([
      api(`/api/logs/${encodeURIComponent(id)}`),
      api(`/api/logs/${encodeURIComponent(id)}/evaluations`).catch(() => []),
    ]);
    const runs = [];
    for (const e of events) {
      if (!runs.length || runs[runs.length - 1].id !== e.run_id) runs.push({ id: e.run_id, events: [] });
      runs[runs.length - 1].events.push(e);
    }
    box.innerHTML = `<div class="log-detail-head"><span>이벤트 ${events.length}개</span><button class="ghost danger" id="del-log">이 기록 삭제</button></div>
      ${runs.map((r, i) => {
        const fin = evals.find((v) => v.run_id === r.id && v.checkpoint === "final");
        return `<div class="run-head">요청 ${i + 1}</div>
          ${fin ? `<div class="verdicts"><span class="tag ${fin.verdict === "anomaly" ? "err" : fin.verdict === "normal" ? "ok" : ""}">로깅 Agent 판정: ${esc(VERDICT_LABEL[fin.verdict])}</span>
            ${fin.warnings.map((w) => `<span class="tag replan">${esc(w.message)}</span>`).join("")}</div>
            ${fin.diagnosis ? `<div class="diagnosis">${esc(fin.diagnosis)}</div>` : ""}` : ""}
          ${renderTimeline(r.events)}`;
      }).join("")}`;
    $("#del-log").addEventListener("click", async () => {
      if (!confirm("이 대화의 실행 기록을 삭제할까요?")) return;
      await api(`/api/logs/${encodeURIComponent(id)}`, { method: "DELETE" });
      box.innerHTML = `<p class="muted">삭제했어요.</p>`;
      loadLogs();
    });
  } catch (err) {
    box.innerHTML = `<p class="muted">${esc(err.message)}</p>`;
  }
}
$("#reload-logs").addEventListener("click", loadLogs);

checkServer();
loadAssets();
