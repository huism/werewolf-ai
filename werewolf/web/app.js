"use strict";

const $ = (selector) => document.querySelector(selector);
const suit = ["feather", "leaf", "flame", "bird", "sprout", "mountain", "sun", "moon", "home"];
const roleStyles = {
  "狼人": ["wolf", "wolf", "夜间袭击"], "预言家": ["seer", "eye", "查验阵营"],
  "女巫": ["witch", "flask", "解药与毒药"], "猎人": ["hunter", "mountain", "出局反击"],
  "村民": ["villager", "home", "发言与投票"],
};
const titles = {
  setup: "开局", night: "入夜", dawn: "黎明", hunt: "狼队商议", hunt_result: "袭击目标",
  inspect: "预言家查验", witch_info: "女巫夜讯", witch: "女巫行动", ballot: "投票",
  exile: "放逐", tie: "平票", result: "终局", service: "模型服务", lock: "封票", cue: "夜间指令", shot: "猎人技能",
};
let state;
let view = "public";
let busy = false;
let auto = false;
let timer;
let clockAnimation;
let followingLog = true;

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  const use = document.createElementNS(svg.namespaceURI, "use");
  use.setAttribute("href", "#" + name);
  svg.setAttribute("aria-hidden", "true");
  svg.append(use);
  return svg;
}

function notice(message = "") {
  $("#notice").textContent = message;
}

function controls() {
  const ended = !state || Boolean(state.winner);
  const spectator = state?.mode === "spectator";
  const readOnly = state?.mode === "audience";
  const pending = Boolean(state?.pending);
  $(".views").hidden = !spectator;
  $("#join").hidden = !spectator;
  $("#my-view").hidden = !state || spectator;
  $("#step").disabled = ended || auto || busy || pending || readOnly;
  $("#auto").disabled = ended || readOnly || (busy && (!auto || pending));
  $("#new").disabled = !state || busy || (readOnly && !ended);
  $("#join").disabled = !state || busy;
  $("#submit-action").disabled = !pending || busy;
  $("#auto span").textContent = pending ? "我的回合" : auto ? "暂停推演" : "自动推演";
  $("#auto use").setAttribute("href", pending ? "#speech" : auto ? "#pause" : "#play");
  $("#step span").textContent = busy && !auto ? "处理中…" : "单步推进";
  $("#step").title = state ? state.next : "";
  document.querySelectorAll("[data-view]").forEach((button) => {
    button.disabled = busy || !spectator;
    button.setAttribute("aria-pressed", String(button.dataset.view === view));
  });
}

function seatName(seat) {
  return seat + "号 · " + state.players[seat - 1].name;
}

function lineupDescription(config) {
  return Object.entries(config.roles).map(([role, count]) => role + " × " + count).join("、");
}

function renderLineup(config) {
  const heading = element("div", "lineup-heading");
  heading.append(element("h2", "", "本局阵容"), element("small", "", config.players + " 人 · " + config.name));
  const roles = Object.entries(config.roles).map(([role, count]) => {
    const [color, symbol, description] = roleStyles[role];
    const card = element("div", "role " + color);
    const label = element("span", "", role + " ");
    label.append(element("b", "", "× " + count), element("small", "", description));
    card.append(icon(symbol), label);
    return card;
  });
  $("#lineup").style.setProperty("--role-count", roles.length);
  $("#lineup").replaceChildren(heading, ...roles);
}

function actionText(event) {
  return event.sealedTarget ? event.actor + "号已封票，选择" + event.sealedTarget + "号。" : event.text;
}

function decisionNote(event) {
  return element("div", "decision-note", "私密依据 · " + event.reason);
}

function visibleEvents() {
  return view === "public" ? state.events.filter((event) => !event.private) : state.events;
}

function render() {
  controls();
  const {players, phase, winner, day} = state;
  const events = visibleEvents();
  const alive = players.filter((p) => p.alive).length;
  $("#population").textContent = alive + " / " + players.length + " 存活";
  $("#round").textContent = day ? "第 " + day + " 轮" : "游戏准备";
  $("#phase").textContent = winner ? winner + "阵营胜" : phase === "ready" ? "等待入夜" : state.phaseLabel;
  $("#engine").textContent = "决策引擎 · " + state.engine + (state.fallback ? "（模型已回退）" : "");
  const me = state.players.find((p) => p.seat === state.mySeat);
  $("#my-view").textContent = me ? "我的座位 · " + seatName(me.seat) + " · " + me.role + " · " + me.personality : "本桌观众";
  $("h1").textContent = me ? "我的牌桌" : "对局观战台";
  $("#seed-info").textContent = state.seed == null ? "" : "对局种子 " + state.seed;
  $("#visibility").textContent = me ? "桌上消息与我的私讯" : view === "all" ? "身份、私密行动与决策依据" : "全桌公开的信息";
  $("#progress-label").textContent = "第 " + state.version + " 步 · " + state.progress;
  $("#next-label").textContent = winner ? "本局已结束" : "下一步 · " + state.next;
  renderLineup(state.config);
  $("#event-count").textContent = events.length + " 条";
  const table = $("#seats");
  if (table.dataset.game !== state.id) {
    table.replaceChildren();
    table.dataset.game = state.id;
  }
  players.forEach((p, index) => {
    const seat = table.children[index] || element("button");
    const latest = events.filter((e) => e.step === state.version && e.actor === p.seat).at(-1);
    const myTurn = state.pending && p.seat === state.mySeat;
    seat.className = "seat";
    seat.classList.toggle("out", !p.alive);
    seat.classList.toggle("speaking", Boolean(latest || myTurn));
    seat.classList.toggle("mine", p.seat === state.mySeat);
    seat.dataset.seat = p.seat;
    const left = p.seat <= Math.ceil(players.length / 2);
    if (!left) seat.classList.add("right");
    seat.style.gridColumn = left ? 1 : 2;
    seat.style.gridRow = left ? p.seat : players.length - p.seat + 1;
    seat.setAttribute("aria-label", p.seat + "号" + p.name + "，查看玩家记录");
    const emblem = element("span", "emblem");
    emblem.append(icon(suit[p.seat - 1]));
    const info = element("span", "seat-info");
    info.append(element("small", "", String(p.seat).padStart(2, "0") + (!p.alive ? " 出局" : p.seat === state.mySeat ? " · 你" : " 席")),
                element("strong", "", p.name));
    info.append(element("small", "seat-role", p.role || p.personality));
    seat.replaceChildren(emblem, info);
    if (latest || myTurn) {
      const bubble = element("span", "seat-bubble");
      const message = myTurn ? "轮到你了" : actionText(latest);
      bubble.append(element("span", "", message));
      if (view === "all" && latest?.reason) {
        bubble.append(element("span", "bubble-reason", "私密依据 · " + latest.reason));
      }
      seat.append(bubble);
    }
    seat.onclick = () => showSeat(p);
    if (!seat.parentNode) table.append(seat);
  });
  const log = $("#log");
  // Reuse the visible entries so screen readers announce only newly added records.
  const context = state.id + view;
  if (log.dataset.context !== context) {
    log.replaceChildren();
    log.dataset.context = context;
    followingLog = true;
  }
  for (const event of events.slice(log.children.length)) {
    const item = element("article", "entry" + (event.private ? " private" : ""));
    item.dataset.kind = event.kind;
    const head = element("header");
    const title = event.kind === "speech" ? event.actor + "号 · " + players[event.actor - 1].name : titles[event.kind];
    head.append(element("b", "", title), element("small", "",
      (event.day ? "第 " + event.day + " 轮" : "准备") + (event.private ? " · 私密" : "")));
    item.append(head, element("p", "", actionText(event)));
    if (event.reason) item.append(decisionNote(event));
    log.append(item);
  }
  if (followingLog) log.scrollTop = log.scrollHeight;
  $("#latest").hidden = followingLog;
  renderTurn();
}

$("#log").onscroll = () => {
  const log = $("#log");
  followingLog = log.scrollHeight - log.scrollTop - log.clientHeight <= 3;
  $("#latest").hidden = followingLog;
};
$("#latest").onclick = () => {
  followingLog = true;
  $("#log").scrollTop = $("#log").scrollHeight;
  $("#latest").hidden = true;
};

async function sync(route = "game", extra = {}, wantedView = view) {
  if (busy) return false;
  busy = true;
  controls();
  notice();
  try {
    const mutation = route !== "game";
    const response = await fetch("/api/" + route + "?view=" + wantedView, mutation ? {
      method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({id: state.id, version: state.version, ...extra}),
    } : {cache: "no-store"});
    const data = await response.json();
    if (!response.ok && response.status !== 409) throw new Error(data.error || "无法读取对局。");
    const firstLoad = !state;
    state = data;
    view = data.mode === "spectator" ? (wantedView === "all" ? "all" : "public") : data.mode;
    if (response.status === 409) {
      pause();
      notice("其他窗口已推进对局，观战台已同步。");
    }
    if (firstLoad && state.mode !== "audience" && sessionStorage.getItem("playingTable") === state.id) {
      auto = true;
      const duration = sessionStorage.getItem("stepDuration");
      if ([...$("#speed").options].some((o) => o.value === duration)) $("#speed").value = duration;
    }
    if (state.winner) pause();
    render();
    return true;
  } catch (error) {
    pause();
    const message = error.message || "无法连接牌桌，请重试。";
    notice(message);
    if ($("#turn-dialog").open) $("#turn-error").textContent = message;
    return false;
  } finally {
    busy = false;
    controls();
  }
}

function pause() {
  auto = false;
  sessionStorage.removeItem("playingTable");
  clearTimeout(timer);
  clockAnimation?.cancel();
  controls();
}

function schedule() {
  clearTimeout(timer);
  clockAnimation?.cancel();
  if (!auto || busy || state?.pending) return;
  const duration = Number($("#speed").value);
  clockAnimation = $(".step-clock i").animate([{transform: "scaleX(0)"}, {transform: "scaleX(1)"}], duration);
  timer = setTimeout(advance, duration);
}

async function advance() {
  if (!auto || state?.pending) return;
  await sync("step");
  schedule();
}

function openDialog(title) {
  if (!state?.pending) pause();
  $("#dialog-title").textContent = title;
  const body = $("#dialog-body");
  body.replaceChildren();
  $("#dialog").showModal();
  return body;
}

function showSeat(player) {
  const body = openDialog(player.seat + "号 · " + player.name);
  body.append(element("p", "", (player.alive ? "仍在场上" : "已出局") + " · " + (player.role || "身份未公开")));
  body.append(element("p", "", "性格 · " + player.personality + "　" + player.approach));
  const records = visibleEvents().filter((e) => e.actor === player.seat);
  for (const e of records) {
    const actor = e.actor ? e.actor + "号 · " : "";
    body.append(element("p", "", "第 " + e.day + " 轮 · " + actor + (titles[e.kind] || "发言") + "　" + actionText(e)));
    if (e.reason) body.append(decisionNote(e));
  }
  if (!records.length) body.append(element("p", "", "当前视角下，这位玩家还没有行动记录。"));
}

$("#rules").onclick = () => {
  const body = openDialog("规则手册");
  const rules = [
    ["身份与信息", lineupDescription(state.config) + "。本桌无警长。狼人互认，发动技能的猎人亮牌，终局公布全部身份。"],
    ["夜间行动", "狼人依次提议袭击，同票时由裁判随机选定。预言家每晚查验一名未验过的存活玩家。女巫各有一瓶解药和毒药，每晚至多用一瓶，仅首夜可以自救。解药用完后不再获知袭击目标。夜间行动在黎明同时结算。"],
    ["发言与投票", "存活玩家依次发言，随后同时投票，不能投自己。最高票者出局。平票时由其余存活玩家在同票者中加投一次，再平票或无人可加投时，当天无人出局。"],
    ["胜负 · " + state.config.name, state.config.description + "所有狼人出局则好人获胜。同夜双方都达成胜利条件时，依狼刀、女巫毒药的生效顺序判定。"],
    ["观战", "夜间按固定次序发出指令。发言逐席进行，全员封票后逐张公开。点击头像可回看该玩家的完整记录；上帝视角另可查看每次选择的简短依据。"],
  ];
  if (state.config.roles["猎人"]) rules.splice(2, 0, ["猎人", "被狼袭或放逐后，如对局仍在进行，可亮牌带走一名存活玩家，也可放弃。被毒出局不能发动技能。"]);
  for (const [label, description] of rules) {
    const p = element("p");
    p.append(element("b", "", label), element("br"), description);
    body.append(p);
  }
};
function newTable(initialMode) {
  const body = openDialog("新开一局");
  const form = element("form");
  const modeField = element("label", "", "参与方式");
  const mode = element("select");
  mode.add(new Option("观战 · 全部由 AI 扮演", "spectator"));
  mode.add(new Option("亲自入座 · 与 AI 同桌", "player"));
  mode.value = initialMode;
  modeField.append(mode);
  const population = element("select");
  const condition = element("select");
  const boardField = element("label", "", "人数与阵容");
  const ruleField = element("label", "", "胜利条件");
  for (const board of state.boards) population.add(new Option(board.players + " 人 · " +
    (board.roles["猎人"] ? "预女猎" : "预女"), board.players));
  for (const [key, rule] of Object.entries(state.rules)) condition.add(new Option(rule.name, key));
  population.value = state.config.players;
  condition.value = state.config.rule;
  boardField.append(population);
  ruleField.append(condition);
  const summary = element("p", "config-summary");
  function preview(changeBoard) {
    const board = state.boards.find((b) => b.players === Number(population.value));
    if (changeBoard) condition.value = board.rule;
    summary.textContent = lineupDescription(board) + "。 " + state.rules[condition.value].description;
  }
  population.onchange = () => preview(true);
  condition.onchange = () => preview(false);
  preview(false);
  const field = element("label", "", "对局种子（可选）");
  const input = element("input");
  Object.assign(input, {type: "number", min: "0", max: "4294967295", step: "1", placeholder: "留空以随机分配"});
  field.append(input);
  const submit = element("button", "dialog-action", "重新发牌");
  const description = element("p");
  function previewMode() {
    field.hidden = mode.value === "player";
    input.disabled = field.hidden;
    description.textContent = field.hidden ? "裁判将为你随机分配座位、身份和性格。轮到你时会停表，等待确认。开局会替换当前记录。" : "重新发牌会替换当前对局和记录。";
    submit.textContent = field.hidden ? "入座并发牌" : "重新发牌";
  }
  mode.onchange = previewMode;
  previewMode();
  form.append(modeField, boardField, ruleField, summary, field, description, submit);
  form.onsubmit = async (event) => {
    event.preventDefault();
    pause();
    $("#dialog").close();
    await sync("new", {seed: field.hidden || input.value === "" ? null : Number(input.value),
      players: Number(population.value), rule: condition.value, mode: mode.value});
  };
  body.append(form);
}
$("#new").onclick = () => newTable(state.mode === "player" ? "player" : "spectator");
$("#join").onclick = () => newTable("player");

const turnLabels = {speak: "发言", vote: "投票", hunt: "提议袭击", inspect: "查验", witch: "用药", shot: "发动猎人技能"};
function choiceText(action, value, pending) {
  if (value === 0) return action === "shot" ? "放弃技能" : "不点名";
  if (value === "pass") return "不用药";
  if (value === "save") return "使用解药救下" + pending.victim + "号";
  if (typeof value === "string") return "使用毒药 · " + seatName(Number(value.split(":")[1]));
  return seatName(value);
}

function renderTurn() {
  const dialog = $("#turn-dialog");
  const pending = state.pending;
  if (!pending) {
    if (dialog.open) dialog.close();
    delete dialog.dataset.turn;
    return;
  }
  const turn = state.id + "/" + state.version;
  if (dialog.dataset.turn === turn) return;
  dialog.dataset.turn = turn;
  const me = state.players[state.mySeat - 1];
  $("#turn-title").textContent = "轮到你" + turnLabels[pending.action];
  $("#turn-seat").textContent = me.seat + "号 · " + me.role;
  $("#turn-hint").textContent = (pending.victim ? "今晚" + pending.victim + "号遭到袭击。 " : "") + "倒计时已暂停。你可以先查看牌桌，确认后继续。";
  $("#speech-field").hidden = pending.action !== "speak";
  $("#my-speech").required = pending.action === "speak";
  $("#my-speech").value = $("#my-reason").value = $("#turn-error").textContent = "";
  $("#choice-label").textContent = pending.action === "speak" ? "公开怀疑的座位" : "选择你的行动";
  const select = $("#my-choice");
  select.replaceChildren(new Option("请选择", ""));
  for (const value of pending.options) select.add(new Option(choiceText(pending.action, value, pending), JSON.stringify(value)));
  if (pending.action === "speak") select.value = "0";
  else if (pending.options.length === 1) select.selectedIndex = 1;
  $("#submit-action").textContent = "确认" + turnLabels[pending.action];
  if (!$("#dialog").open && !dialog.open) dialog.showModal();
}

$("#look-table").onclick = () => $("#turn-dialog").close();
$("#turn-form").onsubmit = async (event) => {
  event.preventDefault();
  if (busy || !state.pending) return;
  const body = {choice: JSON.parse($("#my-choice").value), reason: $("#my-reason").value.trim()};
  if (state.pending.action === "speak") body.text = $("#my-speech").value.trim();
  if (await sync("action", body)) schedule();
};
$("#close").onclick = () => $("#dialog").close();
$("#dialog").onclick = (event) => {
  if (event.target !== $("#dialog")) return;
  const rect = $("#dialog").getBoundingClientRect();
  if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom)
    $("#dialog").close();
};
$("#auto").onclick = () => {
  if (state.pending) return $("#turn-dialog").showModal();
  if (auto) return pause();
  auto = true;
  sessionStorage.setItem("playingTable", state.id);
  sessionStorage.setItem("stepDuration", $("#speed").value);
  controls();
  advance();
};
$("#step").onclick = () => sync("step");
$("#speed").onchange = () => {
  sessionStorage.setItem("stepDuration", $("#speed").value);
  schedule();
};
document.querySelectorAll("[data-view]").forEach((button) => {
  button.onclick = async () => {
    if (button.dataset.view === view) return;
    clearTimeout(timer);
    await sync("game", {}, button.dataset.view);
    schedule();
  };
});
sync().then(schedule);

// A second window can follow the same table without taking over its controls.
let refreshing = false;
setInterval(async () => {
  if (document.hidden || busy || refreshing || !state || (auto && !state.pending)) return;
  refreshing = true;
  const before = state;
  try {
    const response = await fetch("/api/game?view=" + view, {cache: "no-store"});
    if (!response.ok) return;
    const update = await response.json();
    if (state !== before || busy || (auto && !state.pending)) return;
    if (before.id === update.id && before.version === update.version && before.mode === update.mode) return;
    if (before.id !== update.id) {
      pause();
      if ($("#dialog").open) $("#dialog").close();
    }
    state = update;
    view = update.mode === "spectator" ? (view === "all" ? "all" : "public") : update.mode;
    if (update.winner || update.mode === "audience") pause();
    render();
    schedule();
  } catch {
    // Keep the last visible transcript while the local server reconnects.
  } finally {
    refreshing = false;
  }
}, 1500);
