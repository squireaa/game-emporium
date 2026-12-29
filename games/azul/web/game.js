// Viridis Tiles: the table, the boards, and the turns.
addGame("azul", (Site, $) => {
"use strict";
// Symbols are SVG paths on a 24 x 24 grid.
const SIMPLE = [
  "M12 5a7 7 0 1 0 .01 0z", "M12 5l8 14H4z", "M12 3l9 9-9 9-9-9z", "M6 6h12v12H6z", "M9 4h6v5h5v6h-5v5H9v-5H4V9h5z"];
// Thin-line patterns for the classic theme; null leaves a tile solid.
const PATTERNS = [
  null,
  "M6 4v4M4 6h4M18 4v4M16 6h4M12 10v4M10 12h4M6 16v4M4 18h4M18 16v4M16 18h4",          // small crosses
  null,
  "M0 12L12 0l12 12-12 12zM6 12l6-6 6 6-6 6zM0 5l5-5M19 0l5 5M24 19l-5 5M5 24l-5-5",  // lattice
  "M0 5q3-3 6 0t6 0 6 0 6 0M0 12q3-3 6 0t6 0 6 0 6 0M0 19q3-3 6 0t6 0 6 0 6 0"];      // ripples
// Each color is [name, tile color, symbol color], in the order of the top wall row.
const THEMES = {
  bold:    {symbols:SIMPLE, colors:[["blue","#2b66b8","#fff"], ["yellow","#f2bd2c","#000"], ["red","#c8322f","#fff"], ["black","#1b1d20","#fff"], ["white","#ffffff","#000"]]},
  classic: {symbols:PATTERNS, lines:true, colors:[["blue","#2a5fae","#fff"], ["yellow","#efb93a","#c4281f"], ["red","#c23a32","#fff"], ["black","#1d1f24","#5b9bea"], ["cyan","#35b3c4","#fff"]]},
  viridis: {symbols:SIMPLE, colors:[["purple","#440154","#fff"], ["blue","#3b528b","#fff"], ["teal","#21918c","#fff"], ["green","#5ec962","#000"], ["yellow","#fde725","#000"]]},
  magma:   {symbols:SIMPLE, colors:[["black","#000004","#fff"], ["purple","#51127c","#fff"], ["magenta","#b73779","#fff"], ["orange","#fc8961","#000"], ["cream","#fcfdbf","#000"]]},
  rainbow: {symbols:SIMPLE, colors:[["red","#d93a3a","#fff"], ["yellow","#f5cb30","#000"], ["green","#3fa757","#fff"], ["blue","#2f74d0","#fff"], ["violet","#8a45b5","#fff"]]}};
let COLORS = THEMES.bold.colors, SYMBOLS = THEMES.bold.symbols, LINES = false, showSymbols = false;
const PENALTY = [1,1,2,2,2,3,3];
const {el, api} = Site;
const wait = ms => new Promise(r => setTimeout(r, ms));
let id = null, state = null, pick = null, busy = false, session = 0;

function tile(c, parent, cls = "", tag = "span") {
  if (c === null) return el(tag, "tile empty " + cls, "", parent);
  if (c === -1) { const m = el(tag, "tile first " + cls, "1", parent); m.title = "First player marker"; return m; }
  const [name, bg, fg] = COLORS[c], e = el(tag, "tile " + cls, "", parent);
  e.style.setProperty("--c", bg); e.style.setProperty("--t", fg);
  if (showSymbols && SYMBOLS[c]) e.innerHTML = `<svg class="${LINES ? "lines" : ""}" viewBox="0 0 24 24" aria-hidden="true"><path fill-rule="evenodd" d="${SYMBOLS[c]}"/></svg>`;
  e.title = name;
  return e;
}
const legal = (s, c, r) => state.moves.some(m => m[0] === s && m[1] === c && m[2] === r);
const place = r => r < 0 ? "the floor" : "row " + (r + 1);

function drawSource(tiles, s) {
  const last = state.last && state.last.source === s;
  const box = el("div", `source ${s >= 0 ? "factory" : ""} ${tiles.length || s < 0 ? "" : "used"} ${last ? "last" : ""}`, null, $("table"));
  if (s < 0) { box.id = "center"; el("span", "label", "Center", box); if (state.marker) tile(-1, box); }
  for (const c of tiles) {
    const b = tile(c, box, pick && pick.s === s && pick.c === c ? "picked" : "", "button");
    b.dataset.take = s + "," + c;
    b.disabled = busy || state.over;
    b.setAttribute("aria-label", `Take ${COLORS[c][0]} from ${s < 0 ? "center" : "factory " + (s + 1)}`);
    b.onclick = () => { pick = pick && pick.s === s && pick.c === c ? null : {s, c}; draw(); };
  }
}
function target(box, p, r) {
  if (p !== 0) return;
  box.dataset.row = r;
  const ok = !busy && pick && legal(pick.s, pick.c, r);
  box.disabled = !ok; box.classList.toggle("ok", !!ok);
  box.setAttribute("aria-label", "Place in " + place(r));
  box.onclick = () => move(r);
}
function drawBoard(p) {
  const d = state.players[p], card = el("div", "card p" + p, null, $("boards")), top = el("div", "top", null, card);
  el("h2", "", p ? "Computer" : "You", top);
  el("span", "score", d.score, top);
  const tag = p ? "div" : "button";
  const fresh = state.last && state.last.player === p;  // outline only the tiles just added
  for (let r = 0; r < 5; r++) {
    const row = el("div", "row", null, card), line = el(tag, "line", null, row), wall = el("div", "wall", null, row);
    for (let i = r; i >= 0; i--) {
      const n = d.lines[r].length, added = fresh && state.last.row === r && i < n && i >= n - state.last.placed;
      tile(d.lines[r][i] ?? null, line, added ? "new" : "");
    }
    target(line, p, r);
    for (let c = 0; c < 5; c++) tile((c - r + 5) % 5, wall, d.wall[r][c] ? "" : "ghost");
  }
  const isNew = floorCell => fresh && floorCell >= d.floor.length - state.last.floored && floorCell < d.floor.length;
  const floor = el(tag, "floor", null, card);
  PENALTY.forEach((n, i) => { const s = el("span", "slot", null, floor); tile(d.floor[i] ?? null, s, isNew(i) ? "new" : ""); el("span", "", "−" + n, s); });
  target(floor, p, -1);
}
function score() {
  const [a, b] = state.players.map(p => p.score), bonus = state.bonus.map(x => x.rows + x.columns + x.colors);
  return `${a} to ${b}. End bonuses: you +${bonus[0]}, computer +${bonus[1]}.`;
}
function status() {
  if (state.over) {
    const w = state.winners;
    return `${w.length > 1 ? "It's a tie" : w[0] ? "The computer wins" : "You win"}, ${score()}`;
  }
  let s = "";
  if (state.last) {
    const l = state.last;
    s = `${l.player ? "Computer" : "You"} took ${l.count} ${COLORS[l.color][0]} for ${place(l.row)}. `;
  }
  if (state.turn) return s + "Computer is thinking…";
  if (pick) return `Now choose a highlighted row for the ${COLORS[pick.c][0]} tiles, or the floor.`;
  return s + (busy ? "" : "Your turn: pick a color from a factory or the center.");
}
function draw() {
  $("table").replaceChildren(); $("boards").replaceChildren();
  state.factories.forEach(drawSource); drawSource(state.center, -1);
  drawBoard(0); drawBoard(1);
  markHint();
  showDetail();
  Site.status(status(), state.over ? ["Play again", newGame] : null);
  Site.over(state.over ? {winner: state.winners.length > 1 ? null : state.winners[0], detail: score(), again: newGame} : null);
  showEngine();
  Site.history(state.log.map(t => [/Computer/.test(t) ? 1 : /You/.test(t) ? 0 : null, t]));
}
// ---- Move ratings ----
let rating = null, ratingAsk = 0;  // rating: a review, a message or null
function showRating() {
  if (!Site.reviewOn) return;
  if (!rating || typeof rating === "string") return Site.verdict(rating || "Make a move and I'll rate it.");
  const [s, c, r] = rating.best, percent = x => Math.round(x * 100) + "%", best = rating.rating === "best";
  Site.verdict("", rating.rating, best || rating.lost === null ? "" : `−${rating.lost.toFixed(1)} pts`, [
    `${percent(rating.after)} to win` + (best ? "" : `, best was ${percent(rating.before)}`),
    best ? "" : `Best: ${COLORS[c][0]} from ${s < 0 ? "center" : "factory " + (s + 1)} to ${place(r)}`]);
}
async function askRating() {  // rates your latest move, if there is one
  const ask = ++ratingAsk;
  rating = null;
  if (Site.reviewOn && undos) {
    rating = "Reviewing your move…"; showRating();
    let answer;
    try { answer = (await api("review", {id})).review; }
    catch (e) { answer = e.message; }
    if (ask !== ratingAsk) return;  // undone, or another move was made
    rating = answer;
  }
  showRating();
}

// ---- Hints ----
let analysis = null, hintPly = null, hintError = "";
const hinting = () => Site.hintsOn && begun && state && !busy && !state.over && state.turn === 0;
const current = () => hinting() && analysis && analysis.ply === state.ply;

// Marks existing elements instead of redrawing, so an update can't swallow a click.
function markHint() {
  const [s, c, r] = current() ? analysis.move : [];
  for (const e of Site.root.querySelectorAll("[data-take],[data-row]"))
    e.classList.toggle("hint", e.dataset.take ? e.dataset.take === s + "," + c : e.dataset.row === String(r));
  if (hinting() && hintPly !== state.ply) startHint();  // a new turn
}
function showEngine() {
  if (!state) return;
  const a = analysis;
  let share = 50, text = "–", depth = "", best = hintError, line = [];
  if (state.over) {
    const w = state.winners;
    share = w.length > 1 ? 50 : w[0] ? 0 : 100;
    text = w.length > 1 ? "Tie" : w[0] ? "Lost" : "Won";
  } else if (a) {
    share = a.won ? (a.won > 0 ? 100 : 0) : 100 / (1 + Math.exp(-a.points / 8));
    if (!a.won) share = Math.min(96, Math.max(4, share));
    const signed = (a.points < 0 ? "−" : "+") + Math.abs(a.points).toFixed(1);
    text = a.won ? (a.won > 0 ? "+inf" : "−inf") : signed;  // the result is already certain
    depth = `Depth ${a.depth}${a.solved ? " (round end)" : ""}`;
    if (current()) {
      const [s, c, r] = a.move, me = state.players[0];
      const count = (s < 0 ? state.center : state.factories[s]).filter(t => t === c).length;
      const extra = r < 0 ? 0 : Math.max(0, count - (r + 1 - me.lines[r].length));
      best = `Best: ${COLORS[c][0]} from ${s < 0 ? "the center" : "factory " + (s + 1)} to ${place(r)}${extra ? `, ${extra} to the floor` : ""}`;
      line = a.line;
    }
  }
  if (!best && !state.over) best = hinting() ? "Thinking…" : "Waiting for your turn.";
  // The moves expected next: how many tiles go to which row.
  const next = el("div", "next");
  next.append(...line.map(([who, c, n, r]) => {
    const e = el("span"), dot = el("i", "", null, e);
    dot.style.setProperty("--c", COLORS[c][1]);
    e.append(`${n}→${r < 0 ? "floor" : r + 1}`);
    e.title = `${who ? "Computer" : "You"}: ${n} ${COLORS[c][0]} to ${place(r)}`;
    return e;
  }));
  Site.hint({score:text, depth, best, others:[next], share, stale:!state.over && !current()});
}
const pinger = Site.pinger(async live => {
  const ply = hintPly, wanted = () => live() && hintPly === ply && hinting();
  if (!wanted()) return true;
  try {
    const a = (await api("hint", {id, ply})).analysis;
    if (!wanted()) return true;
    hintError = "";
    if (a) analysis = a;
  } catch (e) {
    if (!wanted()) return true;
    hintError = e.message;  // and try again at the next ping
  }
  markHint(); showEngine();
  return current() && analysis.solved;  // searched to the end of the round: nothing left to find
});
// A new turn to analyze: its best move so far, updated live.
function startHint() {
  hintPly = state.ply; hintError = "";
  pinger.start();
  markHint(); showEngine();
}

// Requests that change your moves; undo is off until the server has answered.
let undos = 0;  // how many of your moves can be undone
async function change(path, body) {
  const mine = session;
  $("undo").disabled = true;
  try {
    const d = await api(path, body);
    if (mine === session) { undos = d.undos; askRating(); }
    return d;
  } finally {
    if (mine === session) $("undo").disabled = !undos;
  }
}
// `session` changes with each new game or undo, so late answers for an old one are ignored.
async function replay(frames, mine) {
  pick = null;
  for (let i = 0; i < frames.length; i++) {
    if (i) await wait(1000);
    if (mine !== session) return;
    state = frames[i]; busy = i < frames.length - 1 || state.turn === 1; draw();
  }
}
let search = "";  // what the computer's latest search looked at
function showSearch(s) {
  search = !s ? "" : `Looked ${s.depth} turn${s.depth > 1 ? "s" : ""} ahead` +
    `${s.solved ? ", to the end of the round" : ""}. Checked ${s.positions.toLocaleString()} positions.`;
  showDetail();
}
function showDetail() {
  if (state) $("detail").textContent = `Round ${state.round} · ${state.bag} tiles in bag. ${search}`;
}
async function run(request) {
  const mine = session;
  busy = true;
  try {
    await replay((await request()).frames, mine);
    while (mine === session && state.turn === 1 && !state.over) {
      const [d] = await Promise.all([api("computer", {id, ply:state.ply, seconds:+$("think").value}), wait(900)]);
      if (mine !== session) return;
      if (d.search) showSearch(d.search);
      await replay(d.frames, mine);
    }
  } catch (e) {
    if (mine !== session) return;
    busy = false; if (state) draw();
    Site.status(e.message, ["Try again", () => location.reload()]);
  }
}
const move = row => { if (!busy) run(() => change("move", {id, source:pick.s, color:pick.c, row})); };
const leave = () => { session++; showSearch(null); analysis = hintPly = null; };
const undo = () => { leave(); return run(() => change("undo", {id})); };
let begun = false;  // until then, the game on the page only fills the board behind the question who goes first
const start = first => {
  leave();
  begun = true;
  const mine = session;
  return run(async () => {
    const d = await change("new", {replaces:id, first});
    if (mine === session) { id = d.id; Site.save("id", id); }
    return d;
  });
};
const newGame = () => Site.ask(start, {back:begun});
function fillBoard() {
  newGame();
  const mine = session;
  run(async () => { const d = await change("new", {first:"human"}); if (mine === session) id = d.id; return d; });
}
// ---- Looks ----
function applyLook() {
  ({colors:COLORS, symbols:SYMBOLS, lines:LINES = false} = THEMES[$("colors").value]);
  showSymbols = $("symbols").checked;
  if (state) { draw(); showRating(); }
}
// Unified colors start on the classic tiles with their patterns, and keep their own choice of both.
const symbolsKey = () => Site.unified() ? "unified.symbols" : "symbols";
const setSymbols = on => { $("symbols").checked = on; Site.save(symbolsKey(), on ? "on" : "off"); };
$("symbols").onchange = () => { setSymbols($("symbols").checked); applyLook(); };
Site.remember("colors", "bold", (value, chosen) => {
  if (!chosen) $("symbols").checked = (Site.load(symbolsKey()) ?? (Site.unified() ? "on" : "off")) === "on";
  else if (value === "classic") setSymbols(true);
  applyLook();
}, {start:"classic", key:"azul.unified.colors"});

let reviewed = false;
Site.modes({changed() {
  if (!Site.hintsOn) { pinger.stop(); analysis = hintPly = null; hintError = ""; }
  if (state) { markHint(); showEngine(); }
  if (Site.reviewOn !== reviewed) askRating();
  reviewed = Site.reviewOn;
}});
reviewed = Site.reviewOn;
showRating();
$("undo").onclick = undo;
$("new").onclick = newGame;
Site.onEscape(() => { if (pick && !busy) { pick = null; draw(); } });
(async () => {  // Resume the game after a page reload, if the server still has it.
  id = Site.load("id");
  let saved = null;
  if (id) try { saved = await api("state", {id}); } catch (e) {}
  if (saved) { begun = true; undos = saved.undos; $("undo").disabled = !undos; run(async () => saved); askRating(); } else fillBoard();
})();
});
