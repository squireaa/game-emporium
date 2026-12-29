// Toy Skirmish: the board, the hands, and the turns.
addGame("toy_battle", (Site, $) => {
"use strict";
const C = Site.config, api = Site.api;
const SVG = "http://www.w3.org/2000/svg", nodeEls = {}, plotEls = {};
let state = null, sel = null, busy = false;

function el(tag, cls, parent) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (parent) parent.append(e);
  return e;
}
function shape(tag, attrs, svg) {
  const e = document.createElementNS(SVG, tag);
  for (const k in attrs) e.setAttribute(k, attrs[k]);
  svg.append(e);
  return e;
}
function face(e, unit) {
  const u = C.units[unit];
  el("span", "", e).textContent = u.icon;
  el("em", "", e).textContent = u.strength || "?";
}
function build() {
  const board = el("div", "map", $("board"));
  const svg = shape("svg", {viewBox: "0 0 100 100", preserveAspectRatio: "none", "aria-hidden": "true"}, board);
  const put = (e, x, y) => { e.style.left = x + "%"; e.style.top = y + "%"; };
  for (const p of C.plots) {
    const mid = i => p.nodes.reduce((sum, n) => sum + C.nodes[n][i], 0) / p.nodes.length;
    const poly = shape("polygon", {points: p.nodes.map(n => C.nodes[n]).join(" ")}, svg), text = el("div", "worth", board);
    text.replaceChildren(el("span", "star"), String(p.value));
    const tuck = p.nodes.length === 3 ? Math.sign(mid(1) - 50) * 2.5 : 0;  // clear of the middle spots' strips
    put(text, mid(0), mid(1) + tuck);
    plotEls[p.id] = {poly, text};
  }
  for (const [a, b] of C.edges) shape("polyline", {points: C.nodes[a] + " " + C.nodes[b]}, svg);
  for (const n in C.labels) if (C.labels[n][1] === "1") {
    const e = el("div", "row", board);
    e.textContent = C.labels[n][0];
    e.style.top = C.nodes[n][1] + "%";
  }
  board.append(...$("board").querySelectorAll(".player,.stock"));  // beside the castles
  el("div", "panel", board).id = "peek";
  for (const p of [0, 1]) for (let i = 0; i < C.goal; i++) el("i", "", $("b" + p));
  for (const n in C.nodes) {
    const e = nodeEls[n] = el("button", "node", board);
    put(e, ...C.nodes[n]);
    if (C.nodes[n][1] > 85) e.classList.add("low");
    if (C.outposts.includes(n)) e.classList.add("outpost");
    if (C.nests.includes(n)) {
      const mine = n === C.nest;
      e.classList.add("nest", mine ? "p0" : "p1");
      el("i", "", e).textContent = "🏰";
    }
    e.onclick = () => { if (target(n)) pickNode(n); else peek(n); };
    e.onmouseenter = e.onfocus = () => peek(n);
    e.onmouseleave = e.onblur = () => peek(null);
    e.ondragover = ev => { if (target(n)) { ev.preventDefault(); e.classList.add("over"); } };
    e.ondragleave = () => e.classList.remove("over");
    e.ondrop = ev => { ev.preventDefault(); e.classList.remove("over"); pickNode(n); };
  }
  for (const k in C.units) {
    face(el("dt", "tile t0", $("units")), k);
    const dd = el("dd", "", $("units"));
    el("b", "", dd).textContent = C.units[k].name + ". ";
    dd.append(C.units[k].power);
  }
}
const kind = k => state.moves.find(m => m.kind === k);
const target = n => !busy && state.moves.find(m => m.node === n &&
  (m.kind === "swat" || m.kind === "recall" || (m.kind === "play" && sel && m.unit === sel.unit)));

function pickNode(n) { const m = target(n); if (m) send(m); }
function pickCard(card) { sel = sel && sel.key === card.key ? null : card; draw(); }

// Under the top tile: the next piece's number, then "…" for anything deeper.
function drawUnder(e, stack) {
  const old = e.querySelector(".under"), next = stack[stack.length - 2], deep = stack.length > 2;
  if (old) old.remove();
  e.classList.toggle("stacked", !!next);
  e.style.setProperty("--k", next ? 1 + deep : 0);
  if (!next) return;
  const box = el("div", "under", e);
  el("i", "t" + next.owner, box).textContent = C.units[next.unit].strength || "?";
  if (deep) el("i", "more", box).textContent = "…";
}
// The whole stack on a spot, top piece first.
let peeking = null;
function peek(n) {
  const box = $("peek"), stack = n && state && state.stacks[n] || [];
  peeking = stack.length > 1 ? n : null;
  box.classList.toggle("show", !!peeking);
  if (!peeking) return;
  box.replaceChildren(...stack.slice().reverse().map((p, i) => {
    const row = el("div"), text = el("span");
    face(el("div", "tile t" + p.owner, row), p.unit);
    text.append(C.units[p.unit].name + " ");
    el("small", "", text).textContent = (p.owner ? "computer's" : "yours") + (i ? "" : ", on top");
    row.append(text);
    return row;
  }));
  // Beside the spot, kept inside the board.
  const map = box.parentElement, node = nodeEls[n], x = node.offsetLeft, gap = node.offsetWidth / 2 + 10;
  const right = x < map.clientWidth / 2 - 1, limit = map.clientWidth - box.offsetWidth - 4;
  box.style.left = Math.max(4, Math.min(limit, right ? x + gap : x - gap - box.offsetWidth)) + "px";
  box.style.top = Math.max(4, Math.min(map.clientHeight - box.offsetHeight - 4, node.offsetTop - box.offsetHeight / 2)) + "px";
}
function drawFoe() {
  const box = $("foe"), n = state.counts[1];
  let deck = box.querySelector(".draw");
  if (state.mode === "or") {  // lines up with your own draw button
    if (!deck) { deck = el("div", "draw"); box.prepend(deck); }
    deck.innerHTML = `Deck<br><small>${state.decks[1]} left</small>`;
  } else if (deck) deck.remove();
  const tiles = box.getElementsByClassName("tile");
  while (tiles.length > n) tiles[tiles.length - 1].remove();
  while (tiles.length < n) { const e = el("div", "tile t1", box); el("span", "", e); el("em", "", e); }
  box.setAttribute("aria-label", `The computer holds ${n} hidden piece${n === 1 ? "" : "s"}`);
}

function draw() {
  const s = state;
  for (const p of [0, 1]) {
    $("s" + p).replaceChildren(Site.el("span", "star"), String(s.stars[p]));
    [...$("b" + p).children].forEach((e, i) => e.classList.toggle("on", i < s.stars[p]));
    $("i" + p).replaceChildren(el("span"), el("span"));
    $("i" + p).firstChild.textContent = `${s.counts[p]} in hand`;
    $("i" + p).lastChild.textContent = `${s.decks[p]} in deck`;
  }
  for (const id in plotEls) {
    const owner = s.claimed[id];
    plotEls[id].poly.setAttribute("class", owner === undefined ? "" : "own" + owner);
    plotEls[id].text.style.opacity = owner === undefined ? 1 : 0;
  }
  let any = false;
  for (const n in nodeEls) {
    const e = nodeEls[n], stack = s.stacks[n] || [], top = stack[stack.length - 1];
    const key = stack.map(p => p.unit + p.owner).join();
    if (stack && !C.nests.includes(n) && e.dataset.key !== key) {
      e.replaceChildren();
      if (top) face(el("div", "tile t" + top.owner, e), top.unit);
      e.dataset.key = key;
    }
    drawUnder(e, stack);
    const ok = !!target(n);
    any = any || ok;
    e.classList.toggle("ok", ok);
    e.classList.toggle("last", !!s.last && s.last.player === 1 && s.last.node === n);
    const what = C.nests.includes(n) ? (n === C.nest ? "Your castle" : "Enemy castle")
      : top ? "Spot " + C.labels[n] + ": " + stack.map(p => (p.owner ? "enemy " : "your ") + C.units[p.unit].name).reverse().join(", on top of ")
      : "Spot " + C.labels[n] + ": empty";
    e.title = stack.length > 1 ? "" : what + (top ? ". " + C.units[top.unit].power : "");
    e.setAttribute("aria-label", what + (ok ? ", available" : ""));
    e.tabIndex = ok ? 0 : -1;
  }
  $("board").classList.toggle("picking", any);
  drawLog();
  $("undo").disabled = busy || !s.undo;
  showMode(s.mode);
  if (peeking) peek(peeking);
  drawFoe();
  drawHand();
  drawStatus();
  drawReview();
  followHints();
}
const drawLog = () => Site.history(state.log.map(m => [m.player, `${m.player ? "Computer" : "You"} ${m.text}`]));
function drawHand() {
  const old = {}, seen = {}, list = [];
  for (const b of $("hand").children) old[b.dataset.key] = b;
  const card = (key, make) => {
    const b = old[key] || make(el("button"));
    b.dataset.key = key;
    list.push(b);
    return b;
  };
  if (state.mode === "or") {
    const d = card("draw", b => { b.className = "draw"; b.onclick = () => send(kind("draw")); return b; });
    d.innerHTML = `Draw 2<br><small>${state.decks[0]} left</small>`;
    d.disabled = busy || !kind("draw");
  }
  for (const unit of state.hand) {
    seen[unit] = (seen[unit] || 0) + 1;
    const key = unit + seen[unit], u = C.units[unit];
    const b = card(key, b => {
      b.className = "tile t0";
      face(b, unit);
      b.title = u.name + ": " + u.power;
      b.setAttribute("aria-label", `${u.name}, ${u.strength || "joker"}. ${u.power}`);
      b.onclick = () => pickCard({key, unit});
      b.ondragstart = ev => { ev.dataTransfer.setData("text", unit); setTimeout(() => { sel = {key, unit}; draw(); }); };
      b.ondragend = () => { if (!busy) { sel = null; draw(); } };
      return b;
    });
    b.disabled = busy || !state.moves.some(m => m.unit === unit);
    b.draggable = !b.disabled;
    b.classList.toggle("sel", !!sel && sel.key === key);
    b.setAttribute("aria-pressed", !!sel && sel.key === key);
  }
  for (const key in old) if (!list.includes(old[key])) old[key].remove();
  // Only move cards that are out of place, which keeps focus and animations intact.
  list.forEach((b, i) => { if ($("hand").children[i] !== b) $("hand").insertBefore(b, $("hand").children[i] || null); });
}
function drawStatus() {
  const s = state, bold = text => Site.el("b", "", text), skip = ["Skip", () => send(kind("skip"))];
  const last = s.last ? `${s.last.player ? "Computer" : "You"} ${s.last.text}. ` : "";
  // The last move may still be under review, and only after that can a new game start.
  Site.over(s.over && !busy ? {winner: s.winner, detail: s.reason + ".", again: () => newGame()} : null);
  if (s.over) Site.status([bold(s.winner === 0 ? "You win! " : s.winner === 1 ? "Computer wins. " : "It's a draw. "), s.reason + "."], busy ? null : ["Play again", () => newGame()]);
  else if (busy) Site.status([last, bold(reviewing ? "Reviewing your move…" : s.waiting ? "Computer is thinking…" : "")]);
  else if (s.phase === "swat") Site.status("Knight: pick a neighbouring enemy to remove.", skip);
  else if (s.phase === "recall") Site.status("Brown square: pick one of your other pieces to return to your hand.", skip);
  else if (sel) Site.status([bold(C.units[sel.unit].name + ". "), C.units[sel.unit].power], s.phase === "extra" ? skip : null);
  else if (s.phase === "extra") Site.status("Soldier: play one more piece.", skip);
  else Site.status([last + (s.drawn ? `You drew ${C.units[s.drawn].name}. ` : ""), bold(kind("draw") ? "Draw 2 or play a piece." : "Play a piece.")]);
}
// ---- Review: a grade for each move you make ----
let reviewing = false;
// Grades your latest turn, as a whole, in the panel and on the last piece you placed.
function drawReview() {
  const log = state ? state.log : [];
  const end = log.map(m => m.player).lastIndexOf(0) + 1, turn = [];
  for (let i = end - 1; i >= 0 && log[i].player === 0; i--) turn.unshift(log[i]);
  for (const e of Site.root.querySelectorAll(".node>.badge")) e.remove();
  if (!Site.reviewOn) return;
  const review = turn.length && turn[turn.length - 1].review;
  if (!review) {
    const midway = !busy && state && !state.over && state.phase !== "turn";
    return Site.verdict(reviewing ? "Reviewing your move…" : midway ? "Finish your move to see its grade." : "Your next move will be graded here.");
  }
  const best = review.grade === "best", now = Math.round(review.win * 100), top = Math.round(review.best_win * 100);
  Site.verdict("", review.grade, "", [best ? `${now}% to win` : `${now}% to win, best was ${top}%`, best ? "" : "Best: " + review.best]);
  // The badge goes once the computer lands on the spot.
  const placed = turn.filter(m => /^(played|stormed)/.test(m.text)).pop();
  if (placed && !log.slice(end).some(m => m.node === placed.node)) Site.badge(review.grade, nodeEls[placed.node]);
}
async function gradeMove() {
  reviewing = true;
  draw();
  try {
    const review = await api("review");
    if (review) state.log[state.log.length - 1].review = review;
  } catch (e) {}  // no grade this time; the game goes on
  reviewing = false;
  draw();
}

// ---- Hints: ask for the best move so far until the analysis ends ----
let hint = null, hintFor = null, hintError = "";
// Review mode analyses your turn too, unseen, so that grades are quicker and better founded.
const hinting = () => (Site.hintsOn || Site.reviewOn) && state && !state.unstarted && !busy && !state.over && !state.waiting;
const percent = m => m.win === null ? "" : Math.round(m.win * 100) + "%";
function describe(m) {
  if (m.kind === "draw") return "Draw 2";
  if (m.kind === "skip" || m.kind === "pass") return m.kind === "skip" ? "Skip" : "Pass";
  const spot = C.labels[m.node] || "enemy castle";
  if (m.kind === "play") return `${C.units[m.unit].name} to ${spot}`;
  const top = state.stacks[m.node].slice(-1)[0];
  return `${m.kind === "swat" ? "Remove" : "Take back"} ${C.units[top.unit].name} at ${spot}`;
}
// Restart whenever the position changes; draw() calls this every time.
function followHints() {
  if (!hinting()) { hintFor = null; hint = null; pinger.stop(); }
  else if (hintFor !== state) { hintFor = state; hint = null; hintError = ""; pinger.start(); }
  showHint();
}
const pinger = Site.pinger(async live => {
  let answer = null, error = "";
  try { answer = await api("hint"); } catch (e) { error = e.message; }
  if (!live()) return true;
  hintError = error;
  if (answer && answer.moves.length) hint = answer;
  showHint();
  return !!answer && answer.done;
});
// Marks what is already on screen instead of redrawing, so an update can't swallow a click.
function showHint() {
  const found = hint && hint.moves[0], best = Site.hintsOn && found, unit = best && best.kind === "play" ? best.unit : null;
  const other = sel && best && sel.unit !== unit;  // you are trying a different piece
  for (const n in nodeEls) nodeEls[n].classList.toggle("hint", !!best && best.node === n && !other);
  let marked = false;
  for (const b of $("hand").children) {
    const mine = !!best && !marked && (b.dataset.key === "draw" ? best.kind === "draw" : !!unit && b.dataset.key.replace(/\d+$/, "") === unit);
    b.classList.toggle("hint", mine);
    marked = marked || mine;
  }
  $("action").classList.toggle("hint", !!best && best.kind === "skip");
  if (!Site.hintsOn) return;
  const idle = !state || state.over ? "No move to suggest" : "Waiting for your turn";
  Site.hint({
    score: best && best.win !== null ? percent(best) : "–",
    depth: !best ? "" : best.win === null ? "Your only move" : hint.lines
      ? `to win · ${hint.depth} steps deep · ${hint.done ? "done" : hint.seconds + "s"}` : "Wins on the spot",
    best: best ? `Best: ${describe(best)}` : hintError || (hinting() ? "Analysing…" : idle),
    others: (best ? hint.moves.slice(1) : []).map((m, i) => [`${i + 2}. ${describe(m)}`, percent(m)]),
    share: best && best.win !== null ? best.win * 100 : null,
  });
}

async function call(action, body) {
  if (busy) return;
  busy = true;
  followHints();
  sel = null;
  try {
    let frames = await api(action, body);
    if (frames[0].review) { state = frames[0]; await gradeMove(); }  // your turn is complete
    if (frames[0].waiting) {  // show your move at once, then ask for the computer's
      state = frames[0];
      draw();
      const steps = await api("reply", {seconds: +$("think").value});
      // The first step repeats what is shown, unless this page was opened while the computer was
      // thinking: then its turn is over by now, and the only step is the outcome.
      frames = steps.length > 1 ? steps.slice(1) : steps;
    }
    for (let i = 0; i < frames.length; i++) {
      state = frames[i];
      if (i < frames.length - 1) { draw(); await new Promise(f => setTimeout(f, 900)); }
    }
    busy = false;
    draw();
  } catch (e) {
    busy = false;
    if (state) draw();
    Site.status(e.message, ["Try again", open]);
  }
}
const send = m => m && call("move", {version: state.version, move: state.moves.indexOf(m), review: Site.reviewOn});
function newGame(mode = state.mode) {
  if (!state || busy) return;
  showMode(mode);
  Site.ask(first => call("new", {mode, first}), {back: !state.unstarted, cancel: () => showMode(state.mode)});
}
const showMode = Site.segment("mode", newGame);
// The game so far, or if there is none, the question who goes first.
const open = async () => { await call("state"); if (state && state.unstarted) newGame(); };
const meadow = on => Site.root.classList.toggle("meadow", on);
$("fieldboard").checked = Site.load("fieldboard") !== "off";
$("fieldboard").onchange = () => { Site.save("fieldboard", $("fieldboard").checked ? "on" : "off"); meadow($("fieldboard").checked); };
meadow($("fieldboard").checked);
// Hints or review, never both: switching one on switches the other off.
Site.modes({changed() { drawReview(); followHints(); }});
$("new").onclick = () => { if (state) newGame(); };
$("undo").onclick = () => call("undo");
Site.onEscape(() => { if (sel && !busy) { sel = null; draw(); } });
build();
drawReview();
open();
});
