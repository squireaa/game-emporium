// Shared by every game: the panels, saved settings, requests, the timing of hints, and switching
// between games. Each game's game.js draws its board and calls Site for the rest.
"use strict";
const GAMES = {};  // name -> {setup, site}; site is made when the game is first opened
let playing = null;  // the game on the page
// Unified colors (data-look "new") are on unless turned off ("original"), for every game at once.
const lookers = [];  // brings menus up to date, when this changes and when a game is opened
const unified = () => document.documentElement.dataset.look === "new";
function setLook(on) {
  document.documentElement.dataset.look = on ? "new" : "original";
  try { localStorage.setItem("unified", on ? "on" : "off"); } catch {}
  for (const f of lookers) f();
}
try { if (localStorage.getItem("unified") === "off") document.documentElement.dataset.look = "original"; } catch {}
const addGame = (name, setup) => { GAMES[name] = {setup, site: null}; };

// Puts a game on the page. The others are taken off it but kept as they are, so a computer turn
// that is under way goes on, and going back shows the game where it is by then.
function openGame(name) {
  if (!name) try { name = localStorage.getItem("game"); } catch {}
  if (!GAMES[name]) name = Object.keys(GAMES)[0];
  if (name === playing) return;
  if (playing) GAMES[playing].site.hide();
  playing = name;
  try { localStorage.setItem("game", name); } catch {}
  for (const link of document.querySelectorAll("link[data-game]")) link.media = link.dataset.game === name ? "all" : "not all";
  const game = GAMES[name];
  if (game.site) return game.site.show();
  const root = document.getElementById("game-" + name).content.firstElementChild.cloneNode(true);
  const $ = id => root.querySelector("#" + id);  // ids repeat between games, so look only in this one
  game.site = makeSite(name, root, $);
  game.site.show();
  game.setup(game.site, $);
}

function makeSite(game, root, $) {
  const HINT_EVERY = 750, HINT_FOR = 15000;  // milliseconds; the server's limits are in games/__init__.py

  // ---- Saved settings, kept apart for each game ----
  const load = key => { try { return localStorage.getItem(game + "." + key); } catch { return null; } };
  const save = (key, value) => { try { localStorage.setItem(game + "." + key, value); } catch {} };
  // A menu that remembers its choice. With unified colors it can start on something else, and it keeps that
  // choice under a name of its own, so that turning them off brings back what was chosen before.
  function remember(id, fallback, changed = () => {}, alone = null) {
    const menu = $(id), own = () => alone && unified();
    const key = () => own() ? alone.key : game + "." + id;
    const choose = () => {
      const start = own() ? alone.start : fallback;
      try { menu.value = localStorage.getItem(key()) ?? start; } catch { menu.value = start; }
      if (!menu.value) menu.value = start;  // an unknown saved choice leaves the menu empty
    };
    choose();
    if (alone) lookers.push(() => { choose(); if (playing === game) changed(menu.value, false); });
    menu.addEventListener("change", () => { try { localStorage.setItem(key(), menu.value); } catch {} changed(menu.value, true); });
    changed(menu.value, false);
  }

  function el(tag, cls, text, parent) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    if (parent) parent.append(e);
    return e;
  }

  async function api(action, body = {}) {
    let response, data;
    try {
      response = await fetch(`/api/${game}/${action}`,
        {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
      data = await response.json();
    } catch { throw new Error("Can't reach the server. Is server.py still running?"); }
    if (!response.ok) throw Object.assign(new Error(data.error), {status: response.status});
    return data;
  }

  // ---- Status box: a message, and sometimes a button ----
  function status(message, action) {
    if (asking && !asking.back) { message = "Choose who goes first."; action = null; }
    $("message").replaceChildren(...[message].flat());
    $("action").hidden = !action;
    if (action) { $("action").textContent = action[0]; $("action").onclick = action[1]; }
  }

  // ---- History ----
  // The game so far as [who, text], oldest first. who: 0 you, 1 the computer, null neither. The newest is kept in view, unless nothing is new: then you may be reading.
  const newest = () => { $("log").scrollTop = $("log").scrollHeight; };
  let logged = "";
  function history(lines) {
    const now = JSON.stringify(lines);
    if (now === logged) return;
    logged = now;
    $("log").replaceChildren(...lines.map(([who, text]) => el("div", who === null ? "" : who ? "theirs" : "mine", text)));
    newest();
  }
  new ResizeObserver(newest).observe($("log"));  // also when the game comes back on the page

  // ---- Game over ----
  // winner: 0 you, 1 the computer, null a tie. over(null) takes the message away.
  let result = null, seen = false;  // seen: you have closed the message, and redrawing must not bring it back
  function over(next) {
    if (!result) seen = false;
    result = next;
    if (next) {
      $("winner").textContent = next.winner === null ? "It's a tie" : next.winner ? "The computer wins" : "You win!";
      $("result").textContent = next.detail;
      $("again").onclick = next.again;
    }
    showOver();
  }
  function showOver() {
    const show = !!result && !seen && !asking;
    if (show && $("over").hidden) { $("over").hidden = false; $("over").firstElementChild.scrollIntoView({block: "nearest"}); }
    $("over").hidden = !show;
  }
  $("look").onclick = () => { seen = true; showOver(); };

  // ---- Who goes first ----
  // Asks before a new game, over a faded board that can't be used meanwhile, and calls choose("human" or "cpu").
  // back: whether there is a game to go back to instead. Until you choose, nothing happens to that game.
  let asking = null;
  function ask(choose, {back = true, cancel = () => {}} = {}) {
    asking = {choose, cancel, back: back && !(asking && !asking.back)};
    for (const p of pingers) p.pause();
    $("keep").hidden = !asking.back;
    $("starter").hidden = false;
    showOver();
    $("undo").inert = root.querySelector("main").inert = true;
    if (!asking.back) status();
    const last = root.querySelector(`#starter [value="${load("first")}"]`) || root.querySelector("#starter [value]");
    if (root.isConnected) { last.focus({focusVisible: false, preventScroll: true}); $("starter").firstElementChild.scrollIntoView({block: "nearest"}); }
  }
  function answer(who) {
    const {choose, cancel} = asking;
    asking = null;
    $("starter").hidden = true;
    $("undo").inert = root.querySelector("main").inert = false;
    if (who) {
      save("first", who);
      choose(who === "random" ? Math.random() < .5 ? "human" : "cpu" : who);
    } else {
      showOver(); cancel();
      for (const p of pingers) p.resume();
    }
  }
  for (const b of root.querySelectorAll("#starter [value]")) b.onclick = () => answer(b.value);
  $("keep").onclick = () => answer(null);

  // ---- Hints ----
  // Calls ask(live) at once and then every 0.75 seconds, until it returns true, stop() is called or
  // 15 seconds are over. live() tells whether an answer that has just arrived is still wanted.
  // While another game is on the page, or you are asked who goes first, it pauses, and starts afresh afterwards.
  const pingers = [];
  function pinger(ask) {
    let run = 0, timer = 0, running = 0, paused = 0;  // running and paused: how long it should last, or 0
    const stop = () => { run++; clearTimeout(timer); running = paused = 0; };
    function start(lasting = HINT_FOR) {
      stop();
      if (playing !== game || asking) { paused = lasting; return; }
      running = lasting;
      const mine = run, live = () => mine === run, ends = Date.now() + lasting;
      (async function ping() {
        const began = Date.now();
        const finished = await ask(live) === true;
        if (!live()) return;
        if (finished || began >= ends) { running = 0; return; }
        timer = setTimeout(ping, Math.max(0, began + HINT_EVERY - Date.now()));
      })();
    }
    pingers.push({pause() { const left = running; if (left) { stop(); paused = left; } },
      resume() { if (paused) start(paused); }});
    return {start, stop};
  }
  // others: a list of [text, value] lines, or of elements.
  function hint({score = "–", depth = "", best = "", others = [], share = null, stale = false}) {
    const set = (id, text) => { if ($(id).textContent !== text) $(id).textContent = text; };
    set("eval", score); set("depth", depth); set("best", best);
    $("others").replaceChildren(...others.map(x => {
      if (x instanceof Element) return x;
      const line = el("div");
      el("span", "", x[0], line); el("span", "", x[1], line);
      return line;
    }));
    for (const id of ["fill", "eval", "depth"]) $(id).classList.toggle("stale", stale);
    if (share === null) return;
    $("bar").style.setProperty("--share", share + "%");
    $("bar").setAttribute("aria-label", share > 55 ? "You are ahead" : share < 45 ? "The computer is ahead" : "About even");
  }

  // ---- Review ----
  const THUMB = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M2 10h4v11H2zM8 21V10l5-8c1.700 0 2.800 1.300 2.400 3L14.500 9H20c1.500 0 2.400 1.300 2 2.700l-2.200 7.600c-.300 1-1.200 1.700-2.200 1.700z"/></svg>';
  const GRADES = {best: ["★", "Best move"], great: [THUMB, "Great"], good: ["✓", "Good"], inaccuracy: ["?!", "Inaccuracy"],
    mistake: ["?", "Mistake"], blunder: ["??", "Blunder"], lost: ["–", "Already lost"]};
  function badge(grade, parent) {
    const e = el("span", "badge g-" + grade, null, parent);
    [e.innerHTML, e.title] = GRADES[grade];
    return e;
  }
  // A message, or a grade with an optional score and lines of explanation.
  function verdict(message, grade, score = "", lines = []) {
    const box = $("verdict");
    box.className = "card" + (grade ? " g-" + grade : "");
    if (!grade) return box.replaceChildren(message);
    const title = el("b");
    badge(grade, title);
    title.append(GRADES[grade][1]);
    if (score) el("span", "", score, title);
    box.replaceChildren(title, ...lines.filter(Boolean).map((text, i) => el(i ? "small" : "span", "", text)));
  }

  // ---- The two modes ----
  const site = {root, hintsOn: false, reviewOn: false};
  // One at a time: turning one on turns the other off. changed() runs after every switch.
  function modes({changed}) {
    const show = () => {
      for (const [id, on] of [["hints", site.hintsOn], ["review", site.reviewOn]]) {
        $(id).setAttribute("aria-pressed", on);
        save(id, on ? "on" : "off");
      }
      $("hints").textContent = site.hintsOn ? "Hide hints" : "Show hints";
      $("hintpanel").hidden = !site.hintsOn;
      $("verdict").hidden = !site.reviewOn;
      root.classList.toggle("hinting", site.hintsOn);
    };
    const flip = (mine, other) => () => {
      site[mine] = !site[mine];
      if (site[mine]) site[other] = false;
      show(); changed();
    };
    $("hints").onclick = flip("hintsOn", "reviewOn");
    $("review").onclick = flip("reviewOn", "hintsOn");
    site.hintsOn = load("hints") === "on";
    site.reviewOn = load("review") === "on" && !site.hintsOn;
    show();
  }

  // ---- A pair of buttons that each lead to a new game ----
  function segment(id, choose) {
    const buttons = [...$(id).children];
    for (const b of buttons) b.onclick = () => { if (b.getAttribute("aria-pressed") !== "true") choose(b.value); };
    return value => buttons.forEach(b => b.setAttribute("aria-pressed", b.value === value));
  }

  // Colors first, before anything is drawn.
  const system = matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  // Unified colors have one theme for all games, dark or light. A game's own extra theme is for its original colors.
  const extra = [...$("theme").options].find(o => o.value === "field");
  const fit = () => {
    $("unified").checked = unified();
    if (extra) unified() ? extra.remove() : $("theme").prepend(extra);
  };
  lookers.push(fit);
  remember("theme", extra ? "field" : system, value => { document.documentElement.dataset.theme = value; }, {start: "dark", key: "unified.theme"});
  fit();
  $("unified").onchange = () => setLook($("unified").checked);
  remember("think", "2");
  $("colorsetting").hidden = !$("colors").options.length;

  $("game").onchange = () => openGame($("game").value);
  $("help").onclick = () => $("rules").showModal();
  $("close").onclick = () => $("rules").close();
  $("rules").onclick = e => { if (e.target === $("rules")) $("rules").close(); };
  $("more").onclick = () => $("more").setAttribute("aria-expanded", $("side").classList.toggle("open"));

  function show() {
    for (const f of lookers) f();
    $("game").value = game;
    Object.assign(document.documentElement.dataset, {theme: $("theme").value, colors: $("colors").value});
    document.body.prepend(root);
    document.title = $("game").selectedOptions[0].textContent + " · Game Emporium";
    if (GAMES[game].site) $("game").focus({focusVisible: false});  // the menu just used was the other game's
    if (!asking) for (const p of pingers) p.resume();
  }
  function hide() {
    for (const p of pingers) p.pause();
    root.remove();
  }

  return Object.assign(site, {show, hide, unified, load, save, remember, el, api, status, history, over, pinger, hint, badge, verdict, modes, segment, ask,
    config: JSON.parse($("config").textContent), onEscape(cancel) {
      document.addEventListener("keydown", e => { if (e.key !== "Escape" || playing !== game || $("rules").open) return;
        if (!asking) cancel(); else if (asking.back) answer(null);
      });
    }});
}
