// Santorini: the board, the turns, and what the hints and reviews look like on it.
addGame("santorini", (Site, $) => {
"use strict";
let game = null, from = null, to = null, busy = false, sending = false, round = 0;
const {api} = Site;
const same = (a, b) => a && b && a[0] === b[0] && a[1] === b[1];
const has = (list, c) => list.some(x => same(x, c));
const name = c => "ABCDE"[c[1]] + (c[0] + 1);

// Send your action (if any), then let the computer play if it is its turn.
// Starting a new game raises "round", so late answers to an old game are ignored.
async function run(path, body) {
  const mine = round;
  busy = true;
  try {
    if (path) {
      sending = true;                     // too early to undo it
      drawUndo();
      let next;
      try { next = await api(path, body); }
      finally { if (mine === round) sending = false; }
      if (mine !== round) return;
      game = next;
      Site.save("id", game.id);
      from = to = null;
    }
    render();
    await askRating(false);               // before the computer needs the processor
    if (mine !== round) return;
    if (!game.winner && game.turn === "cpu") {
      const next = await api("cpu", {id: game.id, seconds: Number($("think").value)});
      if (mine !== round) return;
      game = next;
    }
    busy = false;
    render();
    askRating(true);                      // look again, deeper, while you think
  } catch (error) {
    if (mine !== round) return;
    busy = false;
    render();
    Site.status(error.message, game && !game.winner ? ["Try again", () => run("state", {id: game.id})]  // as the server has it
      : !game ? ["Try again", () => start(first)] : null);
  }
}

let first = "human";                      // who started the latest game
function start(who) {
  first = who;
  const old = game && game.id;
  round++;
  sending = false;
  game = from = to = null;
  run("new", {first, old});
}

function options() {
  if (busy || !game || game.winner || game.turn !== "human") return [];
  const taken = [...game.workers.human, ...game.workers.cpu];
  if (game.placing) {
    const free = [];
    for (let r = 0; r < 5; r++)
      for (let c = 0; c < 5; c++)
        if (!has(taken, [r, c])) free.push([r, c]);
    return free;
  }
  if (!from) return game.legal.map(t => t[0]);
  if (!to) return game.legal.filter(t => same(t[0], from)).map(t => t[1]);
  return game.legal.filter(t => same(t[0], from) && same(t[1], to)).map(t => t[2]);
}

function click(cell) {
  if (busy || !game) return;
  const legal = options();
  if (game.placing) {
    if (has(legal, cell)) run("place", {id: game.id, cell});
    return;
  }
  // Clicking your other worker before moving switches the selection.
  if (!to && game.legal.some(t => same(t[0], cell))) { from = cell; return render(); }
  if (same(cell, to)) return undo();      // clicking the moved worker takes it back
  if (!has(legal, cell)) return;
  if (!from) from = cell;
  else if (!to) {
    to = cell;
    if (game.legal.some(t => same(t[0], from) && same(t[1], to) && t[2] === null))
      return run("turn", {id: game.id, from, to, build: null});
  } else return run("turn", {id: game.id, from, to, build: cell});
  render();
}

// Take back one step: first the move, then the choice of worker. Nothing is
// sent to the server until you build, so this only changes the page.
function undo() {
  if (busy || !from) return;
  if (to) to = null; else from = null;
  render();
}

// Take back your whole last turn, and the computer's reply. This works while it
// is thinking and after the game has ended, too.
async function undoTurn() {
  if (!game || !game.undo || sending) return;
  const mine = ++round;                   // ignore answers still on their way
  busy = sending = true;
  from = to = null;
  let failed = "";
  render();
  try {
    const next = await api("undo", {id: game.id});
    if (mine !== round) return;
    game = next;
  } catch (error) {
    if (mine !== round) return;
    failed = error.message;
  }
  busy = sending = false;
  render();
  if (failed) Site.status(failed, !game.winner && game.turn === "cpu" ? ["Try again", () => run()] : null);
  else askRating(true);
}

function drawUndo() {
  $("undo").disabled = sending || !(game && game.undo);
}

function message() {
  if (!game) return "Starting…";
  if (game.winner) return game.winner === "human" ? "You win!" : "The computer wins.";
  if (game.turn === "cpu") return "Computer is thinking…";
  if (game.placing) return "Place your worker (" + (game.workers.human.length + 1) + " of 2).";
  if (!from) return "Your turn: pick a worker.";
  return to ? "Now build." : "Now move.";
}

function reason() {
  const won = game.winner === "human";
  if (game.last && game.last.build === null) return `${won ? "You" : "It"} moved up onto level 3.`;
  return `${won ? "It" : "You"} had no way to move and build.`;
}

function detail() {
  if (!game || game.turn === "cpu" && !game.winner) return "";
  const last = game.last, thought = game.thought;
  if (!last || last.player !== "cpu" || !thought) return "";
  let text = `Computer moved ${name(last.from)} to ${name(last.to)}`;
  text += last.build ? ` and built on ${name(last.build)}.` : ".";
  if (game.winner) return text;
  text += ` It looked ${thought.depth} ${thought.depth === 1 ? "move" : "moves"} ahead.`;
  if (thought.forced === "win") text += " It has found a forced win.";
  if (thought.forced === "loss") text += " It sees that you can force a win.";
  return text;
}

// A solid see-through arrow, as on chess sites. Each square is 100 units wide.
// It starts near the edge of the square it leaves and stops at the worker's new spot.
function drawArrow(a, b, kind) {
  const dx = b[1] - a[1], dy = b[0] - a[0], long = Math.hypot(dx, dy);
  const from = long * 31, tip = long * 76, neck = tip - 25;
  const shape = `${from},-11 ${neck},-11 ${neck},-24 ${tip},0 ${neck},24 ${neck},11 ${from},11`;
  const turn = Math.atan2(dy, dx) * 180 / Math.PI;
  $("board").insertAdjacentHTML("beforeend", `<svg class="arrow ${kind}" viewBox="0 0 500 500" aria-hidden="true">
    <polygon points="${shape}" transform="translate(${a[1] * 100 + 50} ${a[0] * 100 + 50}) rotate(${turn})"/></svg>`);
}

// The labels beside the two names, like the clocks on a chess site.
function drawTags() {
  const over = game && game.winner, playing = game && !over && game.turn;
  $("cputag").textContent = over === "cpu" ? "Winner" : playing === "cpu" ? "Thinking…" : "Waiting";
  $("youtag").textContent = over === "human" ? "Winner" : playing === "human" ? "Your turn" : "Waiting";
  $("cputag").classList.toggle("on", over === "cpu" || playing === "cpu");
  $("youtag").classList.toggle("on", over === "human" || playing === "human");
}

function render() {
  const board = $("board"), legal = options();
  const focused = document.activeElement && document.activeElement.dataset.cell;
  board.innerHTML = '<span></span>' + [..."ABCDE"].map(x => `<span class="edge">${x}</span>`).join("");
  for (let r = 0; r < 5; r++) {
    board.insertAdjacentHTML("beforeend", `<span class="edge">${r + 1}</span>`);
    for (let c = 0; c < 5; c++) {
      const here = [r, c], h = game ? game.heights[r][c] : 0;
      const el = document.createElement("button");
      const option = has(legal, here), picked = same(here, to || from);
      const last = game && game.last && game.last.player === "cpu" ? game.last : {};
      const trail = same(last.build, here);
      // Your own squares are not marked. Moves get a dot; builds and placing get an outline.
      const mark = !option || !from && !game.placing ? "" : to || game.placing ? " site" : " dot l" + h;
      el.className = "cell" + (option ? " option" : picked && to ? " back" : "") + mark + (trail ? " trail" : "");
      el.dataset.cell = r + "," + c;
      let html = "";
      for (let i = 1; i <= Math.min(h, 3); i++) html += `<span class="tier t${i}"></span>`;
      if (h === 4) html += '<span class="dome">DOME</span>';
      else html += `<span class="level">${h}</span>`;
      let who = null;
      if (game) for (const p of ["human", "cpu"]) if (has(game.workers[p], here)) who = p;
      // Preview your move before you choose where to build.
      if (to && same(here, from)) who = null;
      if (to && same(here, to)) who = "human";
      if (who) html += `<span class="worker face ${who}${picked ? " lifted" : ""}">${who === "human" ? "YOU" : "CPU"}</span>`;
      el.innerHTML = html;
      el.setAttribute("aria-label", name(here) + (h === 4 ? ", dome" : ", level " + h) +
        (who ? who === "human" ? ", your worker" : ", computer's worker" : "") +
        (picked ? to ? ", moved here, click to undo" : ", selected" : option ? ", available" : "") + (same(last.from, here) ? ", computer moved from here" : "") +
        (same(last.to, here) ? ", computer moved here" : "") + (trail ? ", computer built here" : ""));
      if (!option && !picked) el.setAttribute("aria-disabled", "true");
      el.onclick = () => click(here);
      board.appendChild(el);
      if (focused === el.dataset.cell) el.focus();
    }
  }
  if (game && game.last && game.last.player === "cpu") drawArrow(game.last.from, game.last.to, "last");
  Site.history((game ? game.log : []).map(t =>
    [t.player === "cpu" ? 1 : 0, `${t.player === "cpu" ? "Computer" : "You"}: ${describe(t)}`]));
  Site.status(message(), game && game.winner ? ["Play again", newGame]
    : from && !busy ? [to ? "Cancel move" : "Cancel selection", undo] : null);
  Site.over(game && game.winner ? {winner: game.winner === "human" ? 0 : 1, detail: reason(), again: newGame} : null);
  $("detail").textContent = detail();
  drawUndo();
  drawTags();
  drawHints();
  drawRating();
}

// ---- Hints: your best turns so far, updated live ----
let hint = null, hintError = "", asked = null;

const current = h => h && h.game === game && h.from === from && h.to === to;

const pinger = Site.pinger(async live => {
  const now = asked;
  let done = false;
  try {
    const next = await api("hint", {id: game.id, from, to});
    // Ignore answers about a position or selection that has since changed.
    if (!live() || !current(now)) return true;
    hintError = "";
    if (next.player === game.turn) { hint = {...next, ...now}; done = next.done; }
  } catch (error) {                       // say so, and try again next time
    if (!live() || !current(now)) return true;
    hintError = error.message;
  }
  drawHints();
  return done;
});
// Start again whenever the position or your selection changes.
function followHints() {
  if (!Site.hintsOn || !game || game.winner) { asked = null; pinger.stop(); }
  else if (!current(asked)) {
    asked = {game, from, to};
    hintError = "";
    // On your turn, for 15 seconds. On the computer's, you can follow all of its thinking.
    pinger.start(game.turn === "human" ? undefined : Infinity);
  }
}

function describe(line) {
  if (line.place) return "Place on " + line.place.map(name).join(" and ");
  return `${name(line.from)} to ${name(line.to)}` + (line.build ? `, build ${name(line.build)}` : "");
}

function markHint(cell, kind, art = "") {
  Site.root.querySelector(`[data-cell="${cell[0]},${cell[1]}"]`)
    .insertAdjacentHTML("beforeend", `<span class="hint ${kind}">${art}</span>`);
}

// Only adds and removes the hint marks, so the squares stay clickable.
function drawHints() {
  Site.root.querySelectorAll(".hint, .arrow.best").forEach(x => x.remove());
  followHints();
  if (!Site.hintsOn) return;
  const playing = game && !game.winner;
  // Until fresh hints arrive, keep the old ones that fit your selection.
  const lines = playing && hint && hint.game === game ? hint.lines.filter(x =>
    x.place || (!from || same(x.from, from)) && (!to || same(x.to, to))) : [];
  const mine = playing && game.turn === "human", best = lines[0];
  const score = x => x.forced === "win" ? "wins" : x.forced === "loss" ? "loses" : (x.score > 0 ? "+" : "") + x.score.toFixed(1);
  // The light part of the balance bar is your share, the dark part the computer's.
  let share = 50;
  if (best) {
    share = best.forced ? best.forced === "win" ? 100 : 0 : 100 / (1 + Math.exp(-best.score / 3));
    if (!mine) share = 100 - share;
  }
  const moves = n => n + (n === 1 ? " move" : " moves");
  Site.hint({score: best ? score(best) : "–", share,
    depth: best ? `${mine ? "You" : "Computer"}: ${moves(hint.depth)} ahead` : "",
    best: !playing ? "Hints appear during a game." : hintError || (best ? (mine ? "Best: " : "") + describe(best) : "Looking…"),
    others: lines.slice(1).map((x, i) => [`${i + 2}. ${describe(x)}`, score(x)])});
  if (mine && best && !busy) markTurn(best);
}

// Show a turn (or squares to place workers on) on the board.
function markTurn(best) {
  const down = '<svg viewBox="0 0 24 24"><path d="M12 4V20M5 13L12 20L19 13"/></svg>';
  if (best.place) return best.place.forEach(c => markHint(c, "place", down));
  if (!to) drawArrow(best.from, best.to, "best");
  if (best.build) markHint(best.build, "build");
}

// ---- Review: rate your last turn, and show nothing else ----
let ratingError = "";

async function askRating(deep) {
  if (!Site.reviewOn || !game || !game.mine || game.rating && (game.rating.final || !deep)) return;
  const id = game.id, turn = JSON.stringify(game.mine), mine = round;
  ratingError = "";
  drawRating();
  try {
    const next = await api("rate", {id, deep, seconds: Number($("think").value)});
    // The computer may have replied meanwhile, but your last turn must be the same.
    if (mine === round && game && game.id === id && JSON.stringify(game.mine) === turn) game.rating = next.rating;
  } catch (error) {
    ratingError = error.message;
  }
  drawRating();
}

function drawRating() {
  Site.root.querySelectorAll(".cell > .badge").forEach(x => x.remove());
  if (!Site.reviewOn) return;
  const turn = game && game.mine, rating = turn && game.rating;
  if (!rating) return Site.verdict(!turn ? "Make a move and I'll rate it." : ratingError || "Reviewing your move…");
  const score = rating.forced === "win" ? "wins" : rating.forced === "loss" ? "loses" : (rating.score > 0 ? "+" : "") + rating.score.toFixed(1);
  Site.verdict("", rating.label, score, [describe(turn) + (rating.final || ratingError ? "" : " · checking…"),
    rating.label === "lost" ? "No move could have saved the game." : ""]);
  // On the board, the symbol sits on the square you moved to until you pick a worker.
  if (!from) Site.badge(rating.label, Site.root.querySelector(`[data-cell="${turn.to[0]},${turn.to[1]}"]`)).setAttribute("aria-hidden", "true");
}

// Hints would give the answer away, so only one of the two modes is on.
Site.modes({changed() {
  drawHints();
  drawRating();
  if (!busy) askRating(true);
}});
const newGame = () => Site.ask(start, {back: !!game});
Site.remember("colors", "viridis", value => { document.documentElement.dataset.colors = value; });
Site.remember("dome", "navy", value => { document.documentElement.dataset.dome = value; });
$("new").onclick = newGame;
$("undo").onclick = undoTurn;
Site.onEscape(undo);
(async () => {                            // Go on with the last game, if the server still has it.
  const id = Site.load("id");
  try { if (id) game = await api("state", {id}); } catch {}
  if (!game) { newGame(); return render(); }
  run();
})();
});
