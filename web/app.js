"use strict";

/* ================================================================ data */

const state = { questions: [], byId: new Map(), original: new Map(), keyHandler: null, timer: null, flush: null };

const MODES = {
  full: { label: "Full test", size: Infinity },
  exam: { label: "Exam simulation", size: 65, minutes: 130 }, // real SAA-C03: 65 questions, 130 minutes
  short: { label: "10-question test", size: 10 },
};
localStorage.removeItem("saa-quiz:quick"); // session from the old 50-question test
const PASS_PCT = 72; // AWS scaled passing score 720/1000

const $ = (sel, el = document) => el.querySelector(sel);
const $$ = (sel, el = document) => [...el.querySelectorAll(sel)];
const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
const sameSet = (a, b) => a.length === b.length && a.every((x) => b.includes(x));
const clock = (ms) => {
  const t = Math.max(0, Math.round(ms / 1000));
  const h = Math.floor(t / 3600), m = Math.floor((t % 3600) / 60), sec = t % 60;
  return `${h}:${String(m).padStart(2, "0")}:${String(sec).padStart(2, "0")}`;
};
const snippet = (text, n = 120) => {
  const flat = text.replace(/\s+/g, " ").trim();
  return flat.length > n ? flat.slice(0, n - 1) + "…" : flat;
};

/** Questions with a complete answer and no parse warnings are the only ones tested. */
function exclusionReasons(q) {
  const reasons = [];
  if (!q.answer.length) reasons.push("no answer");
  else if (q.answer.length !== q.choose) reasons.push(`${q.answer.length} of ${q.choose} answers`);
  if (q.warnings.length) reasons.push(plural(q.warnings.length, "warning"));
  return reasons;
}
const isReady = (q) => exclusionReasons(q).length === 0;

/* Edits are kept in this browser only, as whole question records keyed by id,
   laid over the server's questions.json. Removing one restores the original. */
const EDITS_KEY = "saa-quiz:edits";

function loadEdits() {
  try {
    const edits = JSON.parse(localStorage.getItem(EDITS_KEY));
    return edits && typeof edits === "object" ? edits : {};
  } catch {
    return {};
  }
}

function storeEdits(edits) {
  if (Object.keys(edits).length) localStorage.setItem(EDITS_KEY, JSON.stringify(edits));
  else localStorage.removeItem(EDITS_KEY);
}

/** The question as this browser sees it: the original, or the local edit of it. */
function withEdit(id, edits) {
  const original = state.original.get(id);
  const edit = edits[id];
  return edit ? { ...original, ...edit, id, edited: true } : { ...original, edited: false };
}

function setQuestion(q) {
  state.questions[state.questions.findIndex((x) => x.id === q.id)] = q;
  state.byId.set(q.id, q);
}

async function loadQuestions() {
  const res = await fetch("/api/questions", { cache: "no-store" });
  if (!res.ok) throw new Error(`The server answered ${res.status} when loading questions.`);
  const originals = await res.json();
  state.original = new Map(originals.map((q) => [q.id, q]));
  const edits = loadEdits();
  state.questions = originals.map((q) => withEdit(q.id, edits));
  state.byId = new Map(state.questions.map((q) => [q.id, q]));
}

/* ================================================================ sessions */

const sessionKey = (mode) => `saa-quiz:${mode}`;

function shuffle(list) {
  const a = [...list];
  for (let i = a.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [a[i], a[j]] = [a[j], a[i]];
  }
  return a;
}

/** A fresh session. Pass `sameIds` to retake an earlier set: same questions, new order. */
function newSession(mode, sameIds = null) {
  const ids = sameIds
    ? shuffle(sameIds.filter((id) => isReady(state.byId.get(id))))
    : shuffle(state.questions.filter(isReady).map((q) => q.id)).slice(0, MODES[mode].size);
  const s = { mode, ids, idx: 0, picks: {}, checked: {}, finished: false, elapsedMs: 0, timeUp: false };
  saveSession(s);
  return s;
}

function loadSession(mode) {
  try {
    const s = JSON.parse(localStorage.getItem(sessionKey(mode)));
    if (!s || !Array.isArray(s.ids)) return null;
    s.ids = s.ids.filter((id) => state.byId.has(id));
    s.idx = Math.min(s.idx, Math.max(s.ids.length - 1, 0));
    return s;
  } catch {
    return null;
  }
}

const saveSession = (s) => localStorage.setItem(sessionKey(s.mode), JSON.stringify(s));

function tally(s) {
  const checked = s.ids.filter((id) => s.checked[id]);
  const correct = checked.filter((id) => sameSet(s.picks[id] || [], state.byId.get(id).answer));
  return { checked: checked.length, correct: correct.length };
}

/* ================================================================ shell */

const app = () => $("#app");

function setView(html, nav) {
  state.flush?.(); // bank time spent on a timed test before leaving or redrawing it
  state.flush = null;
  clearInterval(state.timer);
  state.timer = null;
  state.keyHandler = null;
  app().innerHTML = html;
  $$(".topnav a").forEach((a) => a.dataset.nav === nav ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current"));
  window.scrollTo(0, 0);
}

let toastTimer;
function toast(message, isError = false) {
  const el = $("#toast");
  el.textContent = message;
  el.classList.toggle("error", isError);
  el.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove("show"), isError ? 5000 : 2200);
}

document.addEventListener("keydown", (e) => {
  if (!state.keyHandler || e.metaKey || e.ctrlKey || e.altKey) return;
  const t = e.target;
  const choice = t.matches?.('input[type="radio"], input[type="checkbox"]');
  if (t.closest("textarea, select") || (t.matches?.("input") && !choice)) return; // typing in a field
  if (choice && e.key.startsWith("Arrow")) return; // arrows move between radio buttons natively
  state.keyHandler(e);
});

/* ================================================================ home */

function renderHome() {
  const ready = state.questions.filter(isReady).length;
  const broken = state.questions.length - ready;
  const row = (mode, letter, title, desc) => `
      <li class="sheet-row">
        <span class="oval" aria-hidden="true">${letter}</span>
        <div>
          <h2>${title}</h2>
          <p>${desc}</p>
          <div class="actions"><button class="btn" data-start="${mode}">Start test</button></div>
        </div>
      </li>`;
  setView(
    `<section class="page">
      <h1>SAA-C03 practice</h1>
      <p class="lede">${ready} questions are ready for tests and come in a new random order every time you start.
        ${broken ? `${plural(broken, "question")} need fixing before they show up in tests.` : ""}</p>
      <ul class="sheet">
        ${row("exam", "A", "Exam simulation", `65 questions in 130 minutes, the same as the real exam. Unanswered questions count as wrong.`)}
        ${row("short", "B", "10-question test", `A quick round of 10 questions, no time limit.`)}
        ${row("full", "C", "Full test", `All ${ready} ready questions, no time limit.`)}
        <li class="sheet-row">
          <span class="oval" aria-hidden="true">D</span>
          <div>
            <h2>Fix questions</h2>
            <p>Search by number or text to correct a question or fill in a missing answer. Your changes are saved in this browser only.${broken ? ` ${broken} need attention.` : ""}</p>
            <div class="actions"><a class="btn secondary" href="#/edit">Open the editor</a></div>
          </div>
        </li>
      </ul>
    </section>`,
    "home",
  );
  $$("[data-start]").forEach((b) =>
    b.addEventListener("click", () => {
      const mode = b.dataset.start;
      newSession(mode);
      location.hash = `#/test/${mode}`;
    }),
  );
}

/* ================================================================ options */

/**
 * Options as real form controls: radio buttons when the question has one
 * answer, checkboxes when it asks for several. Once checked, rows are marked
 * correct / wrong and the inputs are disabled.
 */
function optionsHtml(q, picks, checked, interactive = true) {
  const type = q.choose > 1 ? "checkbox" : "radio";
  return q.options
    .map((o) => {
      const picked = picks.includes(o.key);
      const isAns = q.answer.includes(o.key);
      let cls = "", tag = "";
      if (checked && isAns) { cls = "is-correct"; tag = picked ? "Your answer, correct" : "Correct answer"; }
      else if (checked && picked) { cls = "is-wrong"; tag = "Your answer"; }
      const id = `opt-${q.id}-${o.key}${interactive ? "" : "-r"}`;
      return `<li><label class="option ${cls}" for="${id}">
          <input type="${type}" id="${id}" name="q${q.id}${interactive ? "" : "-r"}" value="${o.key}"
            ${picked ? "checked" : ""} ${checked || !interactive ? "disabled" : ""}>
          <span class="opt-key">${o.key}.</span>
          <span class="opt-text"><span class="opt-body">${esc(o.text)}</span>${tag ? `<span class="verdict-tag">${tag}</span>` : ""}</span>
        </label></li>`;
    })
    .join("");
}

/* ================================================================ test */

function renderTest(mode) {
  let s = loadSession(mode);
  if (!s || s.finished) s = newSession(mode);
  if (!s.ids.length) {
    setView(
      `<section class="page"><h1>${MODES[mode].label}</h1>
        <p class="empty">No questions are ready for tests yet. <a href="#/edit">Fix some questions</a> first.</p></section>`,
      "home",
    );
    return;
  }

  const limitMs = (MODES[mode].minutes || 0) * 60000;

  const finish = (timeUp = false) => {
    state.flush?.();
    // A complete pick counts as an answer even if "Check answer" was never pressed.
    s.ids.forEach((qid) => {
      if (!s.checked[qid] && (s.picks[qid] || []).length === state.byId.get(qid).choose) s.checked[qid] = true;
    });
    s.finished = true;
    s.timeUp = timeUp;
    saveSession(s);
    location.hash = `#/results/${mode}`;
  };

  /** Count time only while this page shows the test; bank it on every redraw, navigation and page close. */
  const startTimer = () => {
    if (!limitMs) return;
    let last = Date.now();
    const accrue = () => {
      const now = Date.now();
      s.elapsedMs = (s.elapsedMs || 0) + (now - last);
      last = now;
    };
    let ticks = 0;
    const tick = () => {
      accrue();
      const left = limitMs - s.elapsedMs;
      const el = $("#timer");
      if (el) {
        el.textContent = `${clock(left)} left`;
        el.classList.toggle("low", left < 10 * 60000);
      }
      if (left <= 0) {
        clearInterval(state.timer);
        state.timer = null;
        finish(true);
      } else if (++ticks % 5 === 0) saveSession(s);
    };
    state.flush = () => { accrue(); saveSession(s); };
    state.timer = setInterval(tick, 1000);
  };

  const draw = () => {
    const id = s.ids[s.idx];
    const q = state.byId.get(id);
    const picks = s.picks[id] || [];
    const checked = !!s.checked[id];
    const t = tally(s);
    const right = checked && sameSet(picks, q.answer);
    const multi = q.choose > 1;
    const last = s.idx === s.ids.length - 1;

    const options = optionsHtml(q, picks, checked);

    setView(
      `<section>
        <div class="test-head">
          <span><strong>${MODES[mode].label}</strong>, question ${s.idx + 1} of ${s.ids.length}</span>
          ${limitMs ? `<span class="timer" id="timer">${clock(limitMs - (s.elapsedMs || 0))} left</span>` : ""}
          <span>${t.correct} of ${t.checked} correct</span>
          <button class="btn quiet" id="end">End test</button>
        </div>
        <div class="progress" aria-hidden="true"><span style="width:${(t.checked / s.ids.length) * 100}%"></span></div>

        <p class="qnum">Question #${q.id}<a href="#/edit/${q.id}">Fix this question</a></p>
        <p class="qtext">${esc(q.question)}</p>
        ${multi ? `<p class="choose-hint" id="hint">Choose ${q.choose}.</p>` : ""}
        <ul class="options" aria-label="${multi ? `Choose ${q.choose} options` : "Choose one option"}">${options}</ul>

        ${checked ? `
          <p class="verdict ${right ? "right" : "wrong"}">${right ? "Correct" : `Not quite. The answer is ${q.answer.join(" and ")}.`}</p>
          <div class="explanation ${q.explanation ? "" : "none"}">${q.explanation ? esc(q.explanation) : "No explanation for this question yet."}</div>` : ""}

        <div class="test-actions">
          <button class="btn secondary" id="prev" ${s.idx === 0 ? "disabled" : ""}>Previous</button>
          <span class="spacer"></span>
          ${checked
            ? `<button class="btn" id="next">${last ? "See results" : "Next question"}</button>`
            : `<button class="btn" id="check" ${picks.length === q.choose ? "" : "disabled"}>Check answer</button>`}
        </div>
        <p class="keys-help">Keys: <kbd>A</kbd>–<kbd>${q.options.at(-1).key}</kbd> pick, <kbd>Enter</kbd> check or continue, <kbd>←</kbd> <kbd>→</kbd> move between questions.</p>
      </section>`,
      "home",
    );

    const pick = (key) => {
      if (checked || !q.options.some((o) => o.key === key)) return;
      let next;
      if (!multi) next = [key];
      else if (picks.includes(key)) next = picks.filter((k) => k !== key);
      else if (picks.length >= q.choose) {
        draw(); // undo the tick the browser already made
        $(`#opt-${q.id}-${key}`)?.focus();
        const hint = $("#hint");
        hint.classList.remove("nudge"); void hint.offsetWidth; hint.classList.add("nudge");
        return;
      } else next = [...picks, key];
      s.picks[id] = next;
      saveSession(s);
      draw();
      $(`#opt-${q.id}-${key}`)?.focus();
    };
    const check = () => {
      if (checked || picks.length !== q.choose) return;
      s.checked[id] = true;
      saveSession(s);
      draw();
      $("#next")?.focus();
    };
    const go = (delta) => {
      const idx = s.idx + delta;
      if (idx < 0) return;
      if (idx >= s.ids.length) return finish();
      s.idx = idx;
      saveSession(s);
      draw();
    };
    $$(".option input").forEach((inp) => inp.addEventListener("change", () => pick(inp.value)));
    $("#check")?.addEventListener("click", check);
    $("#next")?.addEventListener("click", () => go(1));
    $("#prev").addEventListener("click", () => go(-1));
    $("#end").addEventListener("click", () => {
      if (confirm("End the test now? Questions you have not answered will count as not answered.")) finish();
    });
    startTimer();

    state.keyHandler = (e) => {
      const k = e.key.toUpperCase();
      if (/^[A-H]$/.test(k)) pick(k);
      else if (/^[1-8]$/.test(k)) pick(String.fromCharCode(64 + Number(k)));
      else if (e.key === "Enter") { e.preventDefault(); checked ? go(1) : check(); }
      else if (e.key === "ArrowRight" && checked) go(1);
      else if (e.key === "ArrowLeft") go(-1);
    };
  };
  draw();
}

/* ================================================================ results */

function renderResults(mode) {
  const s = loadSession(mode);
  if (!s) { location.hash = "#/"; return; }
  const t = tally(s);
  const timed = !!MODES[mode].minutes;
  // Timed exam: unanswered questions count as wrong, like the real exam.
  const out = timed ? s.ids.length : t.checked;
  const pct = out ? Math.round((t.correct / out) * 100) : 0;
  const skipped = s.ids.length - t.checked;
  const timeNote = !timed ? "" : s.timeUp
    ? " Time ran out."
    : ` Time used ${clock(s.elapsedMs || 0)} of ${clock(MODES[mode].minutes * 60000)}.`;
  const missed = s.ids.filter((id) => s.checked[id] && !sameSet(s.picks[id] || [], state.byId.get(id).answer));

  const review = missed
    .map((id) => {
      const q = state.byId.get(id);
      const mine = s.picks[id] || [];
      const opts = optionsHtml(q, mine, true, false);
      return `<li><details>
        <summary><span class="id">#${q.id}</span><span><span class="snippet">${esc(snippet(q.question, 140))}</span>
          <span class="mine">You picked ${mine.join(" and ")}, the answer is ${q.answer.join(" and ")}</span></span></summary>
        <div class="review">
          <p class="qtext">${esc(q.question)}</p>
          <ul class="options">${opts}</ul>
          <div class="explanation ${q.explanation ? "" : "none"}">${q.explanation ? esc(q.explanation) : "No explanation for this question yet."}</div>
          <a href="#/edit/${q.id}">Fix this question</a>
        </div>
      </details></li>`;
    })
    .join("");

  setView(
    `<section class="page">
      <h1>${MODES[mode].label} results</h1>
      <div class="score"><span class="pct ${pct >= PASS_PCT ? "pass" : "fail"}">${pct}%</span>
        <span>${t.correct} of ${out} correct${skipped ? `, ${skipped} not answered${timed ? " (counted as wrong)" : ""}` : ""}.${timeNote} The exam pass mark is about ${PASS_PCT}%.</span></div>
      <div class="test-actions" style="margin:1.5rem 0 0">
        <button class="btn" id="again">Start a new ${MODES[mode].label.toLowerCase()}</button>
        ${s.finished ? `<button class="btn secondary" id="retake">Retake the same ${plural(s.ids.length, "question")}</button>` : ""}
        <a class="btn secondary" href="#/">Back to tests</a>
      </div>
      ${missed.length ? `<h2>Questions you missed (${missed.length})</h2><ul class="missed">${review}</ul>`
        : t.checked ? `<h2>No missed questions</h2>` : ""}
    </section>`,
    "home",
  );
  $("#again").addEventListener("click", () => { newSession(mode); location.hash = `#/test/${mode}`; });
  $("#retake")?.addEventListener("click", () => { newSession(mode, s.ids); location.hash = `#/test/${mode}`; });
}

/* ================================================================ edit */

const editState = { query: "", filter: "attention", selected: null, draft: null };

function filterQuestions() {
  const raw = editState.query.trim();
  const needle = raw.toLowerCase().replace(/^#/, "");
  let list = state.questions;
  if (editState.filter === "attention") list = list.filter((q) => !isReady(q));
  else if (editState.filter === "noanswer") list = list.filter((q) => !q.answer.length);
  else if (editState.filter === "edited") list = list.filter((q) => q.edited);
  if (!needle) return list;
  if (/^\d+$/.test(needle)) {
    const exact = state.byId.get(Number(needle));
    // A number searches the whole set, whatever the filter, so any question can be opened.
    return exact ? [exact] : [];
  }
  return list.filter((q) =>
    [q.question, q.explanation || "", ...q.options.map((o) => o.text)].some((t) => t.toLowerCase().includes(needle)),
  );
}

function tagsFor(q) {
  const tags = [];
  if (!q.answer.length) tags.push(`<span class="tag bad">No answer</span>`);
  else if (q.answer.length !== q.choose) tags.push(`<span class="tag bad">${q.answer.length} of ${q.choose} answers</span>`);
  if (q.warnings.length) tags.push(`<span class="tag warn">${plural(q.warnings.length, "warning")}</span>`);
  if (q.edited) tags.push(`<span class="tag edited">Edited</span>`);
  if (!tags.length || (q.edited && isReady(q))) tags.unshift(`<span class="tag ok">Ready</span>`);
  return tags.join("");
}

function renderEdit(id) {
  if (id && state.byId.has(id)) editState.selected = id;
  const attention = state.questions.filter((q) => !isReady(q)).length;
  setView(
    `<section>
      <h1>Fix questions</h1>
      <p class="lede">${attention ? `${plural(attention, "question")} are kept out of tests until they have a full answer and no warnings.` : "Every question is ready for tests."}
        Changes are saved in this browser only; nobody else sees them, and Reset brings back the original.</p>
      <div class="edit-layout">
        <div>
          <div class="search" role="search">
            <input id="q" type="search" placeholder="Question number or words" aria-label="Search by question number or text" value="${esc(editState.query)}">
            <select id="filter" aria-label="Show">
              <option value="attention">Needs attention</option>
              <option value="noanswer">No answer</option>
              <option value="edited">Edited by you</option>
              <option value="all">All questions</option>
            </select>
          </div>
          <p class="result-count" id="count"></p>
          <p class="reset-all" id="resetall"></p>
          <ul class="qlist" id="list"></ul>
        </div>
        <div class="editor" id="editor"></div>
      </div>
    </section>`,
    "edit",
  );
  $("#filter").value = editState.filter;
  $("#q").addEventListener("input", (e) => { editState.query = e.target.value; drawList(); });
  $("#q").addEventListener("keydown", (e) => {
    if (e.key === "Enter") { const first = filterQuestions()[0]; if (first) selectQuestion(first.id); }
  });
  $("#filter").addEventListener("change", (e) => { editState.filter = e.target.value; drawList(); });
  drawList();
  drawEditor();
}

function drawList() {
  const list = filterQuestions();
  $("#count").textContent = list.length
    ? `${plural(list.length, "question")}${list.length > 300 ? ", showing the first 300" : ""}`
    : editState.query.trim() ? "Nothing matches. Try other words, or a question number." : "Nothing here.";
  $("#list").innerHTML = list
    .slice(0, 300)
    .map((q) => `<li><button data-id="${q.id}" ${q.id === editState.selected ? 'aria-current="true"' : ""}>
        <span class="id">#${q.id}</span><span class="snippet">${esc(snippet(q.question, 110))}</span>
        <span class="tags">${tagsFor(q)}</span></button></li>`)
    .join("");
  $$("#list button").forEach((b) => b.addEventListener("click", () => selectQuestion(Number(b.dataset.id))));
  const edited = state.questions.filter((q) => q.edited).length;
  $("#resetall").innerHTML = edited
    ? `${plural(edited, "question")} edited in this browser. <button class="btn quiet" id="resetallbtn">Reset all</button>`
    : "";
  $("#resetallbtn")?.addEventListener("click", resetAll);
}

function selectQuestion(id) {
  if (editState.draft && editState.draft.dirty && !confirm("Discard your unsaved changes to this question?")) return;
  editState.selected = id;
  editState.draft = null;
  history.replaceState(null, "", `#/edit/${id}`);
  drawList();
  drawEditor();
  if (window.matchMedia("(max-width: 820px)").matches) $("#editor").scrollIntoView({ behavior: "smooth" });
}

function makeDraft(q) {
  return {
    id: q.id,
    question: q.question,
    opts: q.options.map((o) => ({ text: o.text, correct: q.answer.includes(o.key) })),
    choose: q.choose,
    explanation: q.explanation || "",
    important: q.important,
    disputed: q.disputed,
    warnings: [...q.warnings],
    clearWarnings: true,
    dirty: false,
  };
}

const keyAt = (i) => String.fromCharCode(65 + i);

function draftProblems(d) {
  const errors = [], notes = [];
  if (!d.question.trim()) errors.push("The question text is empty.");
  if (d.opts.length < 2) errors.push("Add at least two options.");
  d.opts.forEach((o, i) => { if (!o.text.trim()) errors.push(`Option ${keyAt(i)} is empty.`); });
  if (!(d.choose >= 1 && d.choose <= d.opts.length)) errors.push(`"Answers to pick" must be between 1 and ${d.opts.length}.`);
  const picked = d.opts.filter((o) => o.correct).length;
  if (picked > d.choose) errors.push(`${picked} options are marked correct but the question asks for ${d.choose}. Unmark some, or raise "Answers to pick".`);
  else if (picked < d.choose) notes.push(`Mark ${plural(d.choose - picked, "more correct option")} to get this question into tests.`);
  if (d.warnings.length && !d.clearWarnings) notes.push("The warnings stay, so this question stays out of tests.");
  return { errors, notes };
}

function drawEditor() {
  const box = $("#editor");
  const q = state.byId.get(editState.selected);
  if (!q) {
    box.innerHTML = `<p class="empty">Pick a question from the list, or type its number in the search box.</p>`;
    return;
  }
  if (!editState.draft || editState.draft.id !== q.id) editState.draft = makeDraft(q);
  const d = editState.draft;
  const reasons = exclusionReasons(q);
  const { errors, notes } = draftProblems(d);

  box.innerHTML = `
    <h2>Question #${q.id} ${tagsFor(q)}</h2>
    <p class="status-line ${reasons.length ? "excluded" : "ready"}">${reasons.length ? `Kept out of tests: ${reasons.join(", ")}.` : "In tests."}</p>

    ${d.warnings.length ? `<div class="warnings">
        <p>Warnings from the data import</p>
        <ul>${d.warnings.map((w) => `<li>${esc(w)}</li>`).join("")}</ul>
        <label><input type="checkbox" id="clearw" ${d.clearWarnings ? "checked" : ""}> Clear these warnings when I save</label>
      </div>` : ""}

    <div class="field">
      <label for="fq">Question</label>
      <textarea id="fq" rows="6">${esc(d.question)}</textarea>
    </div>

    <div class="field">
      <span class="label">Options</span>
      <span class="hint">Click a letter to mark that option as correct.</span>
      <div class="opt-rows">
        ${d.opts.map((o, i) => `
          <div class="opt-row">
            <button type="button" class="oval" data-correct="${i}" aria-pressed="${o.correct}" aria-label="Option ${keyAt(i)} is correct">${keyAt(i)}</button>
            <textarea data-opt="${i}" rows="2" aria-label="Option ${keyAt(i)} text">${esc(o.text)}</textarea>
            <button type="button" class="btn quiet" data-remove="${i}" aria-label="Remove option ${keyAt(i)}">Remove</button>
          </div>`).join("")}
      </div>
      <div><button type="button" class="btn quiet" id="addopt">Add option</button></div>
    </div>

    <div class="inline">
      <label>Answers to pick <input type="number" id="fchoose" min="1" max="${d.opts.length}" value="${d.choose}"></label>
      <label><input type="checkbox" id="fimp" ${d.important ? "checked" : ""}> Important</label>
      <label><input type="checkbox" id="fdisp" ${d.disputed ? "checked" : ""}> Disputed answer</label>
    </div>

    <div class="field">
      <label for="fexp">Explanation</label>
      <textarea id="fexp" rows="6">${esc(d.explanation)}</textarea>
    </div>

    <div id="problems">${problemsHtml(errors, notes)}</div>
    <div class="save-bar">
      <button class="btn" id="save" ${errors.length ? "disabled" : ""}>Save and go to next</button>
      <button class="btn secondary" id="revert" ${d.dirty ? "" : "disabled"}>Discard changes</button>
      ${q.edited ? `<button class="btn quiet" id="reset">Reset to original</button>` : ""}
    </div>`;

  const grow = (t) => { t.style.height = "auto"; t.style.height = t.scrollHeight + 2 + "px"; };
  $$("textarea", box).forEach(grow);

  const touch = (redraw = false) => {
    d.dirty = true;
    if (redraw) return drawEditor();
    const p = draftProblems(d);
    $("#problems").innerHTML = problemsHtml(p.errors, p.notes);
    $("#save").disabled = p.errors.length > 0;
    $("#revert").disabled = false;
  };

  $("#fq").addEventListener("input", (e) => { d.question = e.target.value; grow(e.target); touch(); });
  $("#fexp").addEventListener("input", (e) => { d.explanation = e.target.value; grow(e.target); touch(); });
  $$("[data-opt]", box).forEach((t) => t.addEventListener("input", (e) => { d.opts[+t.dataset.opt].text = e.target.value; grow(t); touch(); }));
  $$("[data-correct]", box).forEach((b) => b.addEventListener("click", () => {
    const i = +b.dataset.correct;
    if (d.choose === 1 && !d.opts[i].correct) d.opts.forEach((o) => (o.correct = false));
    d.opts[i].correct = !d.opts[i].correct;
    touch(true);
    $(`[data-correct="${i}"]`)?.focus();
  }));
  $$("[data-remove]", box).forEach((b) => b.addEventListener("click", () => {
    d.opts.splice(+b.dataset.remove, 1);
    d.choose = Math.min(d.choose, Math.max(d.opts.length, 1));
    touch(true);
  }));
  $("#addopt").addEventListener("click", () => {
    d.opts.push({ text: "", correct: false });
    touch(true);
    $(`[data-opt="${d.opts.length - 1}"]`)?.focus();
  });
  $("#fchoose").addEventListener("input", (e) => { d.choose = parseInt(e.target.value, 10) || 0; touch(); });
  $("#fimp").addEventListener("change", (e) => { d.important = e.target.checked; touch(); });
  $("#fdisp").addEventListener("change", (e) => { d.disputed = e.target.checked; touch(); });
  $("#clearw")?.addEventListener("change", (e) => { d.clearWarnings = e.target.checked; touch(); });
  $("#revert").addEventListener("click", () => { editState.draft = makeDraft(q); drawEditor(); });
  $("#save").addEventListener("click", () => saveDraft(q));
  $("#reset")?.addEventListener("click", () => resetQuestion(q.id));
}

function resetQuestion(id) {
  if (!confirm(`Reset #${id} to the original version? Your edits to it are removed.`)) return;
  const edits = loadEdits();
  delete edits[id];
  storeEdits(edits);
  setQuestion(withEdit(id, edits));
  editState.draft = null;
  drawList();
  drawEditor();
  toast(`#${id} is back to the original.`);
}

function resetAll() {
  const ids = state.questions.filter((q) => q.edited).map((q) => q.id);
  if (!confirm(`Reset all ${plural(ids.length, "edited question")} to the original versions? Every edit made in this browser is removed.`)) return;
  storeEdits({});
  ids.forEach((id) => setQuestion(withEdit(id, {})));
  editState.draft = null;
  drawList();
  drawEditor();
  toast(`${plural(ids.length, "question")} reset to the original.`);
}

function problemsHtml(errors, notes) {
  return (errors.length ? `<ul class="form-errors">${errors.map((e) => `<li>${esc(e)}</li>`).join("")}</ul>` : "")
    + (notes.length ? `<ul class="form-notes">${notes.map((n) => `<li>${esc(n)}</li>`).join("")}</ul>` : "");
}

function saveDraft(q) {
  const d = editState.draft;
  const body = {
    id: q.id,
    question: d.question.trim(),
    options: d.opts.map((o, i) => ({ key: keyAt(i), text: o.text.trim() })),
    choose: d.choose,
    answer: d.opts.map((o, i) => (o.correct ? keyAt(i) : null)).filter(Boolean),
    explanation: d.explanation.trim() || null,
    important: d.important,
    disputed: d.disputed,
    warnings: d.clearWarnings ? [] : d.warnings,
  };
  try {
    const edits = loadEdits();
    edits[q.id] = body;
    storeEdits(edits); // throws if the browser's storage is full
    const data = withEdit(q.id, edits);
    // Work out the next question from the list as it was before saving: the
    // saved question may drop out of "Needs attention" once it is fixed.
    // A number search lists only that question, so continue through the filter instead.
    if (/^#?\d+$/.test(editState.query.trim())) editState.query = "";
    const before = filterQuestions();
    const pos = before.findIndex((x) => x.id === q.id);
    const next = (pos >= 0 ? before[pos + 1] : null) || before.find((x) => x.id > q.id);

    setQuestion(data);
    editState.draft = null;
    const status = isReady(data) ? "now in tests" : "still kept out of tests";
    if (next) {
      $("#q").value = editState.query;
      selectQuestion(next.id);
      const top = $("#editor").getBoundingClientRect().top;
      if (top < 0) $("#editor").scrollIntoView({ block: "start" });
      toast(`Saved #${q.id} (${status}). Now on #${next.id}.`);
    } else {
      drawList();
      drawEditor();
      toast(`Saved #${q.id} (${status}). That was the last question in this list.`);
    }
  } catch (err) {
    toast(`Not saved: ${err.message}`, true);
  }
}

window.addEventListener("pagehide", () => state.flush?.());

window.addEventListener("beforeunload", (e) => {
  if (editState.draft?.dirty) e.preventDefault();
});

/* ================================================================ router */

function route() {
  const parts = (location.hash.slice(1) || "/").split("/").filter(Boolean);
  if (parts[0] !== "edit" && editState.draft?.dirty) {
    if (!confirm("Leave without saving your changes to this question?")) {
      history.replaceState(null, "", `#/edit/${editState.selected}`);
      return;
    }
    editState.draft = null;
  }
  if (parts[0] === "test" && MODES[parts[1]]) return renderTest(parts[1]);
  if (parts[0] === "results" && MODES[parts[1]]) return renderResults(parts[1]);
  if (parts[0] === "edit") return renderEdit(parts[1] ? Number(parts[1]) : null);
  renderHome();
}

window.addEventListener("hashchange", route);

loadQuestions()
  .then(route)
  .catch((err) => {
    app().innerHTML = `<p class="empty">Could not load questions. ${esc(err.message)} Check that <code>quiz_server.py</code> is running.</p>`;
  });
