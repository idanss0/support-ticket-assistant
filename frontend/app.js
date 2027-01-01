// ArteriQ Support - single page app, no framework.
// Every piece of text from the server goes into the page with textContent (via h()), never innerHTML.

const API = (window.API_URL || "http://localhost:8000").replace(/\/$/, "");

const L = {
  status: { new: "חדשה", open: "בטיפול", pending: "ממתינה ללקוח", escalated: "הועברה לדרג 2", resolved: "נפתרה" },
  urgency: { critical: "קריטית", high: "גבוהה", medium: "בינונית", low: "נמוכה" },
  category: {
    dicom_images: "DICOM ותמונות", licensing: "רישוי", installation_update: "התקנה ועדכון",
    performance_crash: "ביצועים וקריסות", access: "גישה והרשאות", analysis_reports: "ניתוח ודוחות",
    clinical_question: "שאלה קלינית", other: "אחר",
  },
  channel: { phone: "טלפון", email: "מייל", portal: "פורטל" },
  reason: {
    not_in_docs: "אין תשובה במסמכים", clinical: "שאלה קלינית (לרופא המטפל)",
    needs_remote_access: "דרושה גישה מרחוק", bug_suspected: "חשד לבאג", other: "אחר",
  },
};
const URGENCY_RANK = { critical: 0, high: 1, medium: 2, low: 3 };
const state = {
  modelConnected: false,
  agents: [],
  sites: [],
  versions: [],       // product versions a new ticket can pick (settings)
  siteVersions: {},   // site -> version on its newest ticket, to fill in the new-ticket form
  answerStatuses: {},
  resolutionCodes: {},  // how a ticket was resolved: code -> Hebrew label (/meta)
  showDemo: localStorage.getItem("showDemo") !== "0",  // the "show demo tickets" switch, on by default
  inboxLimit: 100,
  inboxFilters: null,  // set below, after INBOX_DEFAULTS
  dashFilters: { range: "30" },
  docs: [],           // the knowledge base documents (/kb/docs): language, whether it can go to a customer
};
// Until /kb/docs answers, the English documents still get their Hebrew names.
const DOC_FALLBACK = { guide: "מדריך משתמש ושירות", release_notes: "הערות גרסה", it_guide: "מדריך IT ורשת", articles: "מאמרי ידע" };
const docInfo = (id) => state.docs.find((d) => d.id === id) || { id, short_he: DOC_FALLBACK[id] || id, language: "en" };
const docLabel = (id) => docInfo(id).short_he || id;
const absUrl = (path) => new URL(path, location.href).href;
// The badges a document or a search result carries: its language, and whether it can be sent to a customer.
const docBadges = (x) => [
  x.language === "he" ? h("span", { class: "badge lang" }, "עברית") : h("span", { class: "badge lang" }, "English"),
  x.customer_ok && h("span", { class: "badge customer" }, "אפשר לשלוח ללקוח")];
const agentName = (id) => (state.agents.find((a) => a.id === id) || {}).name || id;
// For picking an opener or handler: active agents only (plus keep, the ticket's current agent, if inactive).
// For filters over the history: every agent, inactive ones marked.
const agentLabel = (a) => `${a.name} (דרג ${a.tier})${a.active === false ? " · לא פעיל/ה" : ""}`;
const agentOptions = (keep = "") => Object.fromEntries(state.agents
  .filter((a) => a.active !== false || a.id === keep).map((a) => [a.id, agentLabel(a)]));
// The agent a "who did it" menu (closed by, note written by) starts on: the given one only while active, because the
// server takes only active agents there. "" leaves the menu on "בחירת נציג/ה".
const activeAgentOr = (id) => (id && state.agents.some((a) => a.id === id && a.active !== false) ? id : "");
const allAgentOptions = () =>Object.fromEntries(state.agents.map((a) => [a.id, agentLabel(a)]));
const VERSION_RE = /^\d{1,3}\.\d{1,3}\.\d{1,3}$/;
const vkey = (v) => v.split(".").map(Number);
const vcmp = (a, b) => { const x = vkey(a), y = vkey(b); return x[0] - y[0] || x[1] - y[1] || x[2] - y[2]; };
// For filters: every version in the list, plus "unknown" (tickets with no version)
const versionFilterOptions = () => ({ ...Object.fromEntries(state.versions.map((v) => [v, v])), unknown: "גרסה לא ידועה" });
// Same basic checks as the server (backend/app/tickets.py)
const PHONE_RE = /^[0-9+()\-. ]*$/;
const EMAIL_RE = /^[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}$/;
function contactError(phone, email) {
  const digits = (phone.match(/\d/g) || []).length;
  if (phone && (!PHONE_RE.test(phone) || digits < 7 || digits > 15)) return "מספר הטלפון לא תקין (7 עד 15 ספרות)";
  if (email && !EMAIL_RE.test(email)) return "כתובת המייל לא תקינה";
  return "";
}

// ---------- helpers ----------

// Text direction for mixed Hebrew/English text. The browser's dir="auto" looks only at the first letter, so
// "DICOM ותמונות" or "ArteriQ לא נפתח" became left-to-right (words flipped, pushed to the left edge) and a
// version like 4.2.0, with no letters at all, went left. Here Hebrew wins when it is at least a fifth of the
// letters; text with letters but no Hebrew, or with digits only, is left-to-right. Empty text follows the page (RTL).
const RTL_LETTERS = /[\u0590-\u05FF\u0600-\u06FF\u0750-\u077F\uFB1D-\uFDFF\uFE70-\uFEFF]/g;
const LTR_LETTERS = /[A-Za-z\u00C0-\u024F\u0370-\u03FF\u0400-\u04FF]/g;
function bidiDir(text) {
  const str = String(text ?? "");
  const rtl = (str.match(RTL_LETTERS) || []).length;
  const ltr = (str.match(LTR_LETTERS) || []).length;
  if (rtl && rtl * 4 >= ltr) return "rtl";
  if (ltr || /\d/.test(str)) return "ltr";
  return "rtl";
}
// An input or textarea made with dir "auto" follows its text as it is typed (listener below) or set in code.
function syncDir(el) { if (el) el.dir = bidiDir(el.value); return el; }
document.addEventListener("input", (e) => { if (e.target.dataset && e.target.dataset.bidi) syncDir(e.target); });

// dir: "auto" means "by the text" (bidiDir), worked out from the element's own text once its children are in.
// How the two directions line up on screen is in style.css ("Mixed Hebrew and English").
function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "value") el.value = v;
    else if (k === "dir" && v === "auto") continue;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) {
    if (c === null || c === undefined || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  if (attrs && attrs.dir === "auto") {
    if (tag === "input" || tag === "textarea") { el.dataset.bidi = "1"; syncDir(el); }
    else el.dir = bidiDir(el.textContent);
  }
  return el;
}

// opts.body: sent as JSON. opts.file: a File sent as the raw body (uploads), with a longer wait for slow phones.
async function api(path, opts = {}) {
  const { file, ...rest } = opts;
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), file ? 180000 : 30000);
  const slow = setTimeout(() => setServerState("waking"), 2500);
  try {
    const res = await fetch(API + path, {
      ...rest,
      signal: ctrl.signal,
      headers: { ...(file ? { "Content-Type": file.type || "application/octet-stream" }
        : opts.body ? { "Content-Type": "application/json" } : {}), ...(opts.headers || {}) },
      body: file || (opts.body ? JSON.stringify(opts.body) : undefined),
    });
    setServerState("ok");
    if (!res.ok) {
      let msg = `שגיאה מהשרת (${res.status})`;
      if (res.status === 404) msg = "לא נמצא";
      if (res.status === 422) msg = "הנתונים ששלחת לא תקינים";
      if (res.status === 413) msg = "הקובץ גדול מדי (עד 10MB)";
      const detail = res.status >= 400 && res.status !== 422 ? (await res.json().catch(() => ({}))).detail : "";
      const known = {
        "wrong admin code": "קוד המנהל שגוי",
        "too many wrong admin codes, try again in 10 minutes": "יותר מדי קודים שגויים. נסו שוב בעוד 10 דקות.",
        "admin code not set on the server (ADMIN_KEY, 8+ characters)": "קוד מנהל לא הוגדר בשרת (ADMIN_KEY)",
        "at least one agent must stay active": "צריך להשאיר לפחות נציג/ה פעיל/ה אחד/ת",
        "too many agents": "הגעתם למספר הנציגים המרבי (50)",
        "too many templates": "הגעתם למספר התבניות המרבי (30)",
      };
      if (known[detail]) msg = known[detail];
      else if (typeof detail === "string" && /[\u0590-\u05FF]/.test(detail)) msg = detail;  // the server already wrote it in Hebrew
      const err = new Error(msg);
      err.status = res.status;
      throw err;
    }
    return await res.json();
  } catch (e) {
    if (e.name === "AbortError" || e instanceof TypeError) {
      setServerState("down");
      throw new Error("השרת לא זמין כרגע. נסו שוב בעוד רגע.");
    }
    throw e;
  } finally {
    clearTimeout(timer);
    clearTimeout(slow);
  }
}

function setServerState(s) {
  const el = document.getElementById("server-state");
  el.className = `server-state ${s}`;
  el.textContent = { ok: "השרת מחובר", waking: "השרת מתעורר…", down: "השרת לא זמין" }[s] || s;
}

function toast(text, kind = "ok") {
  const el = h("div", { class: `toast ${kind}` }, text);
  document.getElementById("toasts").append(el);
  setTimeout(() => el.classList.add("out"), 2600);
  setTimeout(() => el.remove(), 3000);
}

function timeAgo(iso) {
  const min = Math.round((Date.now() - new Date(iso)) / 60000);
  if (min < 1) return "עכשיו";
  if (min < 60) return `לפני ${min} דק'`;
  const hrs = Math.round(min / 60);
  if (hrs < 24) return hrs === 1 ? "לפני שעה" : `לפני ${hrs} שעות`;
  const days = Math.round(hrs / 24);
  return days === 1 ? "אתמול" : `לפני ${days} ימים`;
}

// The calendar day of a timestamp in Israel, YYYY-MM-DD (en-CA formats dates that way); fmtDay shortens it.
function ilDay(iso) {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Jerusalem" }).format(new Date(iso));
}

function fmtTime(iso) {
  return new Date(iso).toLocaleString("he-IL", { day: "numeric", month: "numeric", hour: "2-digit", minute: "2-digit" });
}

function debounce(fn, ms = 300) {
  let t;
  return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); };
}

function badge(kind, value) {
  if (!value) return h("span", { class: "badge muted" }, kind === "urgency" ? "דחיפות: טרם סווג" : "טרם סווג");
  return h("span", { class: `badge ${kind}-${value}` }, L[kind][value] || value);
}

function pageLabel(r) {
  return r.page_end && r.page_end !== r.page ? `עמ' ${r.page}-${r.page_end}` : `עמ' ${r.page}`;
}

// Wrap words that start with one of the search terms in <mark>. Builds DOM nodes, no HTML strings.
function highlight(text, terms) {
  const clean = (terms || []).filter((t) => t.length > 1).map((t) => t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  if (!clean.length) return [text];
  // a word that starts with a term; a Hebrew word may also have a one- or two-letter prefix (ו, ה, ב, ל, מ, ש, כ)
  const re = new RegExp(`(?<![\\p{L}\\p{N}])[והבלמשכ]{0,2}(?:${clean.join("|")})[\\p{L}\\p{N}-]*`, "giu");
  const out = [];
  let last = 0;
  for (const m of text.matchAll(re)) {
    out.push(text.slice(last, m.index), h("mark", {}, m[0]));
    last = m.index + m[0].length;
  }
  out.push(text.slice(last));
  return out;
}

// replaceChildren() would print "null" for skipped parts, so drop them first
function mount(root, ...children) {
  root.replaceChildren(...children.flat().filter((c) => c !== null && c !== undefined && c !== false));
}

function loading() {
  return h("div", { class: "loading" }, h("span", { class: "spinner" }), "טוען…");
}

function errorBox(err, retry) {
  return h("div", { class: "empty error" }, h("p", {}, err.message), retry && h("button", { class: "btn", onclick: retry }, "נסו שוב"));
}

function modelNotice() {
  if (state.modelConnected) return null;
  return h("div", { class: "notice" },
    h("strong", {}, "המודל עוד לא מחובר. "),
    "בשרת הזה לא מוגדר מפתח למודל, ולכן אין סיווג ותשובה מוצעת. אפשר לסווג ידנית, והחיפוש במאגר עובד בחיפוש מילים.");
}

// ---------- modal: show a manual page ----------

async function openPage(docId, page, terms) {
  const root = document.getElementById("modal-root");
  const close = () => { root.replaceChildren(); document.removeEventListener("keydown", onKey); };
  const onKey = (e) => { if (e.key === "Escape") close(); };
  document.addEventListener("keydown", onKey);
  const body = h("div", { class: "modal-body" }, loading());
  const dialog = h("div", { class: "modal", role: "dialog", "aria-modal": "true" },
    h("div", { class: "modal-head" }, h("h3", {}, "עמוד מהמדריך"), h("button", { class: "icon-btn", onclick: close, "aria-label": "סגירה" }, "✕")),
    body);
  mount(root, h("div", { class: "overlay", onclick: (e) => { if (e.target === e.currentTarget) close(); } }, dialog));
  try {
    const p = await api(`/kb/pages/${encodeURIComponent(docId)}/${page}`);
    dialog.querySelector("h3").textContent = `${p.doc}, עמוד ${p.page} מתוך ${p.pages}`;
    const nav = h("div", { class: "modal-actions" },
      h("button", { class: "btn", disabled: p.page <= 1, onclick: () => openPage(docId, p.page - 1, terms) }, "→ עמוד קודם"),
      h("a", { class: "btn", href: `${p.pdf}#page=${p.page}`, target: "_blank", rel: "noopener" }, "פתיחת ה-PDF"),
      h("button", { class: "btn", disabled: p.page >= p.pages, onclick: () => openPage(docId, p.page + 1, terms) }, "עמוד הבא ←"));
    body.replaceChildren(h("pre", { class: "page-text prose", dir: docInfo(docId).language === "he" ? "rtl" : "ltr" }, ...highlight(p.text, terms)), nav);
  } catch (e) {
    body.replaceChildren(errorBox(e));
  }
}

// ---------- knowledge base result card ----------

function kbResult(r, terms, onInsert) {
  const he = r.language === "he";
  const dir = he ? "rtl" : "ltr";
  return h("article", { class: `kb-result${he ? " he" : ""}` },
    h("div", { class: "kb-result-head" },
      h("span", { class: "kb-title", dir }, r.title),
      h("span", { class: "kb-source" }, `${docLabel(r.doc_id)} · ${pageLabel(r)}`)),
    h("div", { class: "kb-badges" }, ...docBadges(r)),
    r.title !== r.section && h("div", { class: "kb-section", dir }, r.section),
    h("p", { class: "kb-snippet prose", dir }, ...highlight(r.snippet, terms)),
    h("div", { class: "kb-actions" },
      h("button", { class: "btn small", onclick: () => openPage(r.doc_id, r.page, terms) }, "הצגת העמוד"),
      // a Hebrew customer guide goes to the customer as a link to its PDF, not pasted into the answer
      onInsert && h("button", { class: "btn small", onclick: () => onInsert(r) }, he ? "הוספת קישור לתשובה" : "הוספה לתשובה")));
}

function kbResultsList(data, onInsert) {
  if (!data.results.length) {
    return h("div", { class: "empty" }, h("p", {}, "לא נמצא במאגר."),
      h("p", { class: "muted" }, "אם התשובה לא במסמכים, זו פנייה שמעבירים לדרג 2."));
  }
  return h("div", { class: "kb-list" },
    data.glossary_terms.length > 0 && h("p", { class: "muted small" }, "חיפוש בעברית תורגם למונחים: ", h("span", { dir: "ltr" }, data.glossary_terms.join(", "))),
    data.results.map((r) => kbResult(r, data.terms, onInsert)));
}

// ---------- shared filters (inbox and dashboard) ----------

const INBOX_DEFAULTS = { q: "", status: "", urgency: "", category: "", assigned_to: "", opened_by: "", site: "", version: "", channel: "",
  language: "", from: "", to: "", resolved_from: "", resolved_to: "", sla: "", escalated: "", answer_status: "", resolution: "",
  complaint: "", reply: "", evaluation: "", sort: "newest" };
// Filters that only the dashboard sets; the inbox shows them as chips that can be removed.
const CHIP_KEYS = ["from", "to", "resolved_from", "resolved_to", "sla", "escalated", "answer_status", "resolution", "reply", "evaluation"];
const REPLY_OUTCOME = { as_is: "נשלחה כמו שהיא", edited: "נערכה", discarded: "נזרקה" };

// The evaluation set (app/evaluation.py): kept out of SLA and workload on the team screen, and marked wherever it shows.
const EVAL_TITLE = "פנייה מסט ההערכה, שקיים כדי לבדוק את תשובות ה-AI. במסך ניהול הצוות היא לא נספרת ב-SLA ובעומס.";
const evalBadge = (t) => t.evaluation && h("span", { class: "badge eval", title: EVAL_TITLE }, "הערכה");

function demoParam() { return state.showDemo ? "1" : "0"; }

function qs(obj) {
  return new URLSearchParams(Object.entries({ ...obj, demo: demoParam() }).filter(([, v]) => v !== "" && v != null));
}

function fmtDay(iso) {
  const [y, m, d] = iso.split("-");
  return `${Number(d)}.${Number(m)}${y !== String(new Date().getFullYear()) ? `.${y.slice(2)}` : ""}`;
}

function chipLabel(key, f) {
  if (key === "from" || key === "to") return null;  // shown together below
  if (key === "resolved_from" || key === "resolved_to") return null;
  if (key === "sla") return f.sla === "breached" ? "חרגו מה-SLA" : "עמדו ב-SLA";
  if (key === "escalated") return f.escalated === "1" ? "הועברו לדרג 2 (בשלב כלשהו)" : "לא הועברו לדרג 2";
  if (key === "answer_status") return `מצב תשובה: ${state.answerStatuses[f.answer_status] || f.answer_status}`;
  if (key === "resolution") return `סוג פתרון: ${resolutionLabel(f.resolution)}`;
  if (key === "reply") return `טיוטת ה-AI: ${REPLY_OUTCOME[f.reply] || f.reply}`;
  if (key === "evaluation") return f.evaluation === "1" ? "רק פניות הערכה" : "בלי פניות הערכה";
  return null;
}

function demoSwitch(onChange) {
  return h("label", { class: "switch" },
    h("input", { type: "checkbox", checked: state.showDemo, onchange: (e) => {
      state.showDemo = e.target.checked;
      localStorage.setItem("showDemo", state.showDemo ? "1" : "0");
      onChange();
    } }),
    h("span", {}, "להציג פניות דמו"));
}

// Light / dark / follow-the-device switch. The choice lives in this browser only (theme.js), so it needs no admin code.
const THEME_LABELS = { auto: "אוטומטי", light: "בהיר", dark: "כהה" };
function themeSwitch() {
  const group = h("div", { class: "theme-switch", role: "radiogroup", "aria-label": "מראה" });
  const draw = () => {
    const cur = window.Theme ? window.Theme.get() : "auto";
    group.replaceChildren(...Object.entries(THEME_LABELS).map(([v, text]) =>
      h("button", { type: "button", role: "radio", "aria-checked": String(cur === v), class: cur === v ? "on" : null,
        title: v === "auto" ? "לפי הגדרת המכשיר" : null,
        onclick: () => { if (window.Theme) window.Theme.set(v); } }, text)));
  };
  draw();
  const onChange = () => { if (group.isConnected) draw(); else document.removeEventListener("themechange", onChange); };
  document.addEventListener("themechange", onChange);
  return group;
}

// ---------- views ----------

async function viewInbox(root) {
  await ensureMeta();
  const f = state.inboxFilters;
  const statsEl = h("div", { class: "stats" });
  const chipsEl = h("div", { class: "chips filter-chips" });
  const listEl = h("div", { class: "ticket-list" }, loading());
  const select = (key, labels, allLabel, cls = "") =>
    h("select", { "aria-label": allLabel, class: cls, onchange: (e) => { f[key] = e.target.value; load(); } },
      h("option", { value: "" }, allLabel),
      Object.entries(labels).map(([v, t]) => h("option", { value: v, selected: f[key] === v }, t)));

  // The sort menu and the table headers share f.sort. A header click that has no name in the menu
  // shows there as "לפי <column> ▲/▼" until the agent picks a named order again.
  const sortSelect = h("select", { "aria-label": "מיון", onchange: (e) => { f.sort = e.target.value; load(); } });
  const drawSortOptions = () => {
    const col = colSort(f.sort);
    const named = Object.entries(SORT_NAMES).map(([v, text]) => h("option", { value: v, selected: f.sort === v }, text));
    const extra = col && !SORT_NAMES[f.sort]
      ? [h("option", { value: f.sort, selected: true }, `לפי ${col.label} ${col.dir === "asc" ? "▲" : "▼"}`)]
      : [];
    sortSelect.replaceChildren(...named, ...extra);
  };
  drawSortOptions();
  const onHeaderSort = (key) => {
    f.sort = nextColSort(f.sort, key);
    drawSortOptions();
    load();
  };

  // Search, status and sort are always shown. Urgency and category show on a wide screen; the rest wait behind
  // "more filters", which opens by itself when one of them is set (for example after a dashboard drill-down).
  const wide = window.matchMedia("(min-width: 721px)").matches;
  const hiddenKeys = ["assigned_to", "opened_by", "site", "version", "channel", "language", "complaint", ...(wide ? [] : ["urgency", "category"])];
  const hiddenOn = hiddenKeys.filter((k) => f[k]).length;
  // The count on "עוד מסננים" follows every filter change (drawn again in renderChips), not only a full redraw.
  const moreLabel = () => { const n = hiddenKeys.filter((k) => f[k]).length; return n ? `עוד מסננים (${n})` : "עוד מסננים"; };
  const filtersEl = h("div", { class: `filters${hiddenOn ? "" : " closed"}` },
    h("input", { type: "search", dir: "auto", placeholder: "חיפוש בפניות (טקסט, מספר פנייה, פונה, טלפון או מייל)", value: f.q,
      oninput: debounce((e) => { f.q = e.target.value.trim(); load(); }) }),
    select("status", { active: "פתוחות (חדשה, בטיפול, ממתינה)", open_now: "פתוחות כולל דרג 2", ...L.status }, "כל הסטטוסים"),
    select("urgency", { ...L.urgency, unclassified: "טרם סווג" }, "כל רמות הדחיפות", "mid"),
    select("category", { ...L.category, unclassified: "ממתינות לסיווג" }, "כל הקטגוריות", "mid"),
    sortSelect,
    h("button", { class: "btn more-filters", type: "button", "aria-expanded": hiddenOn ? "true" : "false",
      onclick: (e) => {
        const closed = filtersEl.classList.toggle("closed");
        e.currentTarget.setAttribute("aria-expanded", closed ? "false" : "true");
      } }, moreLabel()),
    select("assigned_to", { none: "לא משויכות", ...allAgentOptions() }, "כל המטפלים", "sec"),
    select("opened_by", allAgentOptions(), "נפתחה על ידי: כולם", "sec"),
    select("site", Object.fromEntries(state.sites.map((s) => [s, s])), "כל בתי החולים", "sec"),
    select("version", versionFilterOptions(), "כל הגרסאות", "sec"),
    select("channel", L.channel, "כל הערוצים", "sec"),
    select("language", { he: "עברית", en: "English" }, "כל השפות", "sec"),
    select("complaint", COMPLAINT_FILTER, "תלונה אפשרית: הכל", "sec"));

  mount(root,
    h("header", { class: "page-head" },
      h("div", {}, h("h1", {}, "תיבת פניות"), h("p", { class: "muted" }, "כל הפניות שנכנסו, לפי הסינון שבחרת.")),
      h("div", { class: "head-actions" }, demoSwitch(() => viewInbox(root)),
        h("a", { class: "btn primary", href: "#/new" }, "＋ פנייה חדשה"))),
    modelNotice(),
    statsEl,
    filtersEl,
    chipsEl,
    listEl);

  function renderChips() {
    const chips = [];
    const remove = (...keys) => () => { keys.forEach((k) => { f[k] = ""; }); renderChips(); load(); };
    if (f.from || f.to) {
      chips.push(h("button", { class: "chip on", onclick: remove("from", "to"), "aria-label": "הסרת טווח התאריכים" },
        `נפתחו ${f.from ? fmtDay(f.from) : ""}${f.from && f.to ? " עד " : ""}${f.to ? fmtDay(f.to) : ""} ✕`));
    }
    if (f.resolved_from || f.resolved_to) {
      chips.push(h("button", { class: "chip on", onclick: remove("resolved_from", "resolved_to") },
        `נפתרו ${fmtDay(f.resolved_from || f.resolved_to)}${f.resolved_to && f.resolved_to !== f.resolved_from ? ` עד ${fmtDay(f.resolved_to)}` : ""} ✕`));
    }
    for (const k of CHIP_KEYS) {
      const label = f[k] && chipLabel(k, f);
      if (label) chips.push(h("button", { class: "chip on", onclick: remove(k) }, `${label} ✕`));
    }
    const busy = Object.entries(INBOX_DEFAULTS).some(([k, v]) => k !== "sort" && (f[k] || "") !== v);
    if (busy) {
      chips.push(h("button", { class: "chip clear-all", onclick: () => {
        Object.assign(f, { ...INBOX_DEFAULTS, sort: f.sort }); viewInbox(root);
      } }, "ניקוי כל הסינונים"));
    }
    chipsEl.hidden = !chips.length;
    mount(chipsEl, chips);
    const more = filtersEl.querySelector(".more-filters");
    if (more) more.textContent = moreLabel();
  }
  renderChips();

  const { status: _s, category: _c, sort: _o, ...cardFilters } = f;
  api(`/stats?${qs(cardFilters)}`).then((s) => {
    const by = s.by_status;
    const open = (by.new || 0) + (by.open || 0) + (by.pending || 0);
    const unclassified = s.by_category.unclassified || 0;
    // Each card sets both status and category, so a card never keeps a filter left over from another card.
    // Pressing the card that is already on clears it and shows every ticket again.
    const card = (n, label, cls, filter) => {
      const on = f.status === filter.status && f.category === filter.category;
      return h("button", { class: `stat ${cls}${on ? " on" : ""}`, "aria-pressed": on ? "true" : "false",
        onclick: () => { Object.assign(f, on ? { status: "", category: "" } : filter); viewInbox(root); } },
        h("strong", {}, n), h("span", {}, label));
    };
    mount(statsEl,
      card(open, "פתוחות", "", { status: "active", category: "" }),
      card(by.new || 0, "חדשות", "accent", { status: "new", category: "" }),
      card(by.escalated || 0, "בדרג 2 עכשיו", "warn", { status: "escalated", category: "" }),
      card(by.resolved || 0, "נפתרו", "good", { status: "resolved", category: "" }),
      card(unclassified, "ממתינות לסיווג", "muted", { status: "", category: "unclassified" }));
  }).catch(() => statsEl.replaceChildren());

  async function load() {
    // Every filter change comes through here, so the chips and "ניקוי כל הסינונים" follow it. Before, only
    // a full redraw drew them, and a filter picked in the bar left the button hidden.
    renderChips();
    const { sort, ...params } = f;
    try {
      let items = await api(`/tickets?${qs(params)}`);
      // The server sends the newest first; any other order is sorted here, over every ticket, before the first 100 are shown.
      const col = colSort(sort);
      if (col) items = sortTickets(items, col.key, col.dir);
      if (!items.length) {
        listEl.replaceChildren(h("div", { class: "empty" }, "אין פניות שמתאימות לסינון."));
        return;
      }
      const shown = items.slice(0, state.inboxLimit);
      const asTable = tableQuery.matches;
      listEl.replaceChildren(
        h("p", { class: "muted small list-count" }, `${items.length} פניות`),
        ...(asTable ? [ticketTable(shown, colSort(sort), onHeaderSort)] : shown.map(ticketRow)),
        ...(items.length > shown.length
          ? [h("button", { class: "btn more", onclick: () => { state.inboxLimit += 100; load(); } },
              `להציג עוד (${items.length - shown.length} נוספות)`)]
          : []));
    } catch (e) {
      listEl.replaceChildren(errorBox(e, load));
    }
  }
  state.inboxLimit = 100;
  // A table on a wide screen, cards on a phone. Turning the phone or resizing the window redraws the list.
  // Eight columns need about 1280px before the subject gets too narrow (with the 236px sidebar beside it).
  const tableQuery = window.matchMedia("(min-width: 1280px)");
  tableQuery.onchange = () => { if (listEl.isConnected) load(); };
  load();
}

// ---------- inbox sort (menu and table headers) ----------
// A click on a column header sorts by that column, and another click on the same header flips the order.
// "first" is the order of the first click: A to Z for text, most urgent first, workflow order for status
// (new, open, pending, escalated, resolved), least SLA time left first, newest opened or updated first.
// Text sorts with the Hebrew collation: Hebrew א to ת, then English A to Z, numbers by value (T5 before T10).
// Tickets with nothing in the column (no urgency yet, no running SLA clock, not assigned) stay at the bottom
// in both directions, and equal values keep the server's order (newest first).
const STATUS_ORDER = { new: 0, open: 1, pending: 2, escalated: 3, resolved: 4 };
const HE_COLLATOR = new Intl.Collator("he", { numeric: true, sensitivity: "base" });
const TABLE_COLS = [
  { key: "id", label: "מס'", first: "asc", text: true, value: (t) => t.id },
  { key: "subject", label: "נושא", first: "asc", text: true, value: (t) => t.subject },
  { key: "urgency", label: "דחיפות", first: "asc", value: (t) => URGENCY_RANK[t.urgency] },
  { key: "status", label: "סטטוס", first: "asc", value: (t) => STATUS_ORDER[t.status] },
  { key: "sla", label: "SLA", first: "asc", value: (t) => (t.sla && t.sla.next && t.status !== "resolved" ? t.sla.left_min : null) },
  { key: "assigned_to", label: "מטפל/ת", first: "asc", text: true, value: (t) => (t.assigned_to ? agentName(t.assigned_to) : null) },
  { key: "created", label: "נפתחה", first: "desc", value: (t) => Date.parse(t.created_at) },
  { key: "updated", label: "עודכנה", first: "desc", value: (t) => Date.parse(t.updated_at) },
];
// The menu's named orders are column sorts too, so the header shows the arrow when one of them is picked.
const SORT_NAMES = { newest: "החדשות קודם", urgency: "הדחופות קודם", updated: "עודכנו לאחרונה", sla: "הכי קרובות לחריגת SLA" };
const SORT_AS_COL = { newest: "created:desc", urgency: "urgency:asc", updated: "updated:desc", sla: "sla:asc" };

function sortTickets(items, key, dir) {
  const col = TABLE_COLS.find((c) => c.key === key);
  if (!col) return items;
  const empty = (v) => v === null || v === undefined || v === "" || Number.isNaN(v);
  const cmp = col.text ? (a, b) => HE_COLLATOR.compare(String(a), String(b)) : (a, b) => a - b;
  const sign = dir === "desc" ? -1 : 1;
  return items.map((t) => [t, col.value(t)])
    .sort(([, a], [, b]) => (empty(a) || empty(b) ? empty(a) - empty(b) : sign * cmp(a, b)))
    .map(([t]) => t);
}

// f.sort is a menu name ("newest", "urgency", ...) or "col:<key>:<dir>". Returns { key, dir, label } or null (server order).
function colSort(sort) {
  const m = /^col:([a-z_]+):(asc|desc)$/.exec(SORT_AS_COL[sort] ? `col:${SORT_AS_COL[sort]}` : sort || "");
  const col = m && TABLE_COLS.find((c) => c.key === m[1]);
  return col ? { key: col.key, dir: m[2], label: col.label } : null;
}

function nextColSort(sort, key) {
  const col = TABLE_COLS.find((c) => c.key === key);
  const cur = colSort(sort);
  const dir = cur && cur.key === key ? (cur.dir === "asc" ? "desc" : "asc") : col.first;
  const named = Object.keys(SORT_AS_COL).find((n) => SORT_AS_COL[n] === `${key}:${dir}`);
  return named || `col:${key}:${dir}`;
}

// The inbox as a table: one line per ticket, columns to scan down. Each row is a link to the ticket.
// Each header is a button that sorts by its column (see sortTickets).
function ticketTable(items, sort, onSort) {
  return h("div", { class: "ticket-table", role: "table", "aria-label": "פניות" },
    h("div", { class: "trow thead", role: "row" }, TABLE_COLS.map((c) => {
      const on = sort && sort.key === c.key;
      return h("span", { role: "columnheader", "aria-sort": on ? (sort.dir === "asc" ? "ascending" : "descending") : "none" },
        h("button", { type: "button", class: `sort-btn${on ? " on" : ""}`, onclick: () => onSort(c.key),
          title: on ? "לחיצה הופכת את סדר המיון" : `מיון לפי ${c.label}` },
          c.label, h("span", { class: "sort-arrow", "aria-hidden": "true" }, on ? (sort.dir === "asc" ? "▲" : "▼") : "")));
    })),
    items.map((t) => {
      const who = [t.requester, t.requester_site].filter(Boolean).join(", ");
      return h("a", { class: `trow urg-${t.urgency || "none"}`, href: `#/ticket/${t.id}`, role: "row" },
        h("span", { class: "tid", role: "cell" }, t.id),
        h("span", { class: "tsubject", role: "cell" },
          h("span", { class: "subject" }, h("span", { dir: "auto" }, t.subject),
            t.files > 0 && h("span", { class: "muted small", title: `${t.files} קבצים מצורפים` }, ` 📎${t.files > 1 ? t.files : ""}`),
            t.demo && h("span", { class: "badge demo" }, "דמו"), evalBadge(t), complaintRowBadge(t)),
          who && h("span", { class: "muted small who", dir: "auto" }, who)),
        h("span", { role: "cell" }, t.urgency ? badge("urgency", t.urgency) : h("span", { class: "muted small" }, "טרם סווג")),
        h("span", { role: "cell" }, badge("status", t.status)),
        h("span", { role: "cell" }, slaBadge(t) || h("span", { class: "muted small" }, "–")),
        h("span", { class: `small ${t.assigned_to ? "" : "muted"}`, role: "cell" }, t.assigned_to ? agentName(t.assigned_to) : "לא משויכת"),
        h("span", { class: "small", role: "cell", title: fmtTime(t.created_at) }, fmtDay(ilDay(t.created_at))),
        h("span", { class: "muted small", role: "cell", title: fmtTime(t.updated_at) }, timeAgo(t.updated_at)));
    }));
}

// Two lines: what it is (number, subject, age), then how urgent, where it stands, who asked and who has it.
// Channel and language live on the ticket page; urgency comes first so a critical ticket stands out in a long list.
function ticketRow(t) {
  const who = [t.requester, t.requester_site].filter(Boolean).join(", ");
  return h("a", { class: `ticket-row urg-${t.urgency || "none"}`, href: `#/ticket/${t.id}` },
    h("div", { class: "row-top" },
      h("span", { class: "tid" }, t.id),
      h("span", { class: "subject", dir: "auto" }, t.subject),
      t.files > 0 && h("span", { class: "muted small", title: `${t.files} קבצים מצורפים` }, `📎${t.files > 1 ? t.files : ""}`),
      t.demo && h("span", { class: "badge demo" }, "דמו"),
      evalBadge(t),
      complaintRowBadge(t),
      h("span", { class: "row-time muted small" }, timeAgo(t.created_at))),
    h("div", { class: "row-meta" },
      badge("urgency", t.urgency),
      badge("status", t.status),
      slaBadge(t),
      t.status === "resolved" && t.resolution_code && h("span", { class: "badge resolution" }, resolutionLabel(t.resolution_code)),
      t.category && badge("category", t.category),
      who && h("span", { class: "muted small who", dir: "auto" }, who),
      h("span", { class: `agent small ${t.assigned_to ? "" : "unassigned"}` },
        t.assigned_to ? `מטפל/ת: ${agentName(t.assigned_to)}` : "לא משויכת",
        t.opened_by && h("span", { class: "muted" }, ` · נפתחה ע"י ${agentName(t.opened_by)}`))));
}

// ---------- dashboard (docs/DASHBOARD_SPEC.md) ----------

const RANGES = { 7: "7 ימים", 30: "30 ימים", 90: "90 ימים", 180: "חצי שנה", custom: "טווח אחר" };
const DASH_KEYS = ["assigned_to", "site", "version", "urgency", "category", "status", "channel", "language"];

function ilToday() {
  // YYYY-MM-DD in Israel time (en-CA formats dates that way)
  return new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Jerusalem" }).format(new Date());
}

function addDays(iso, n) {
  const d = new Date(`${iso}T12:00:00Z`);
  d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
}

function dashRange(f) {
  if (f.range === "custom") return { from: f.from || addDays(ilToday(), -29), to: f.to || ilToday() };
  return { from: addDays(ilToday(), 1 - Number(f.range)), to: ilToday() };
}

function fmtMinutes(m) {
  if (m == null) return "–";
  if (m < 60) return `${Math.round(m)} דק'`;
  if (m < 48 * 60) return `${(m / 60).toFixed(1)} שע'`;
  return `${(m / 1440).toFixed(1)} ימים`;
}

const pct = (v) => (v == null ? "–" : `${Math.round(v)}%`);

// Open the inbox on exactly the tickets behind a dashboard number. The server sends that query with each
// number ("drill"), and tests/test_drill.py checks the inbox lists that many tickets.
function drill(params) {
  if (!params) return;
  state.inboxFilters = { ...INBOX_DEFAULTS, ...params };
  location.hash = "#/inbox";
}

function countCell(n, params) {
  return h("td", {}, params && n ? h("button", { class: "link-btn", onclick: () => drill(params) }, n) : n);
}

function barList(items, { labels = {}, cls = () => "", empty = "אין נתונים" }) {
  if (!items.length || !items.some((i) => i.count)) return h("p", { class: "muted small" }, empty);
  const max = Math.max(...items.map((i) => i.count), 1);
  return h("div", { class: "bars" }, items.map((i) =>
    h("button", { class: "bar-row", disabled: !i.drill, onclick: () => drill(i.drill), title: `${labels[i.key] || i.key}: ${i.count}` },
      h("span", { class: "bar-label", dir: "auto" }, labels[i.key] || i.key),
      h("span", { class: "bar-track" }, h("span", { class: `bar-fill ${cls(i.key)}`, style: `width:${(100 * i.count / max).toFixed(1)}%` })),
      h("span", { class: "bar-value" }, i.count))));
}

const SVG = "http://www.w3.org/2000/svg";
function s(tag, attrs = {}, ...children) {
  const el = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs)) if (v != null) el.setAttribute(k, v);
  for (const c of children.flat()) if (c != null && c !== false) el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  return el;
}

// Opened vs resolved over time. Time runs left to right; hover shows the values, a click opens the inbox.
// The drawing is as wide as the page on screen, so its labels stay at their real size on a phone too.
// When the last point is a day (or week) that is not over yet, its segment is dashed and a note says so.
function lineChart(series) {
  const pts = series.points;
  const view = document.getElementById("view");
  const cs = view && getComputedStyle(view);
  const inner = view ? view.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight) : 640;
  const W = Math.round(Math.min(Math.max(inner - 34, 300), 1100)); // 34: the card's padding and border
  const H = 220, L = 34, R = 12, T = 12, B = 30;
  const today = ilToday();
  const lastP = pts[pts.length - 1];
  const partial = pts.length > 1 && lastP && lastP.start <= today && (lastP.end || lastP.start) >= today;
  const max = Math.max(4, ...pts.map((p) => Math.max(p.opened, p.resolved)));
  const step = Math.ceil(max / 4);
  const top = step * 4;
  const x = (i) => L + (pts.length === 1 ? (W - L - R) / 2 : i * (W - L - R) / (pts.length - 1));
  const y = (v) => T + (H - T - B) * (1 - v / top);
  const label = (p) => (p.start === p.end ? fmtDay(p.start) : `${fmtDay(p.start)}-${fmtDay(p.end)}`);
  const grid = [0, 1, 2, 3, 4].map((g) => s("g", {},
    s("line", { x1: L, x2: W - R, y1: y(g * step), y2: y(g * step), class: g ? "grid" : "axis" }),
    s("text", { x: L - 6, y: y(g * step) + 4, class: "tick", "text-anchor": "end" }, g * step)));
  const every = Math.ceil(pts.length / 6);
  const xt = pts.map((p, i) => (i % every === 0 || i === pts.length - 1) &&
    s("text", { x: x(i), y: H - 8, class: "tick", "text-anchor": i === pts.length - 1 && i ? "end" : "middle" }, fmtDay(p.start)));
  const path = (key, from, to) => pts.slice(from, to).map((p, j) =>
    `${j ? "L" : "M"}${x(from + j).toFixed(1)},${y(p[key]).toFixed(1)}`).join(" ");
  const line = (key) => partial
    ? [s("path", { d: path(key, 0, pts.length - 1), class: `series ${key}` }),
       s("path", { d: path(key, pts.length - 2, pts.length), class: `series ${key} partial` })]
    : [s("path", { d: path(key, 0, pts.length), class: `series ${key}` })];
  const cross = s("line", { class: "cross off", y1: T, y2: H - B, x1: L, x2: L });
  const dots = ["opened", "resolved"].map((k) => s("circle", { r: 4.5, class: `dot ${k} off`, cx: L, cy: T }));
  const tip = h("div", { class: "chart-tip", hidden: true });
  const slot = (W - L - R) / Math.max(pts.length - 1, 1);
  const hits = pts.map((p, i) => s("rect", {
    x: x(i) - slot / 2, y: T, width: slot, height: H - T - B, class: "hit",
    tabindex: 0, role: "button", "aria-label": `${label(p)}: נפתחו ${p.opened}, נפתרו ${p.resolved}`,
  }));
  const svg = s("svg", { viewBox: `0 0 ${W} ${H}`, class: "line-chart", role: "img",
    "aria-label": "פניות שנפתחו מול פניות שנפתרו לאורך זמן" },
    grid, xt, line("opened"), line("resolved"),
    cross, dots, hits);
  const wrap = h("div", { class: "chart-wrap", dir: "ltr" }, svg, tip);
  const show = (i) => {
    const p = pts[i];
    cross.setAttribute("x1", x(i)); cross.setAttribute("x2", x(i));
    [cross, ...dots].forEach((el) => el.classList.remove("off"));
    dots[0].setAttribute("cx", x(i)); dots[0].setAttribute("cy", y(p.opened));
    dots[1].setAttribute("cx", x(i)); dots[1].setAttribute("cy", y(p.resolved));
    tip.replaceChildren(h("strong", {}, label(p)), h("span", { class: "k opened" }, `נפתחו ${p.opened}`),
      h("span", { class: "k resolved" }, `נפתרו ${p.resolved}`), h("small", {}, "לחיצה פותחת את הפניות שנפתחו"));
    tip.hidden = false;
    const left = (x(i) / W) * 100;
    tip.style.left = `${Math.min(Math.max(left, 14), 86)}%`;
  };
  const hide = () => { tip.hidden = true; [cross, ...dots].forEach((el) => el.classList.add("off")); };
  hits.forEach((r, i) => {
    r.addEventListener("pointerenter", () => show(i));
    r.addEventListener("focus", () => show(i));
    r.addEventListener("click", () => drill(pts[i].drill_opened));
    r.addEventListener("keydown", (e) => { if (e.key === "Enter") drill(pts[i].drill_opened); });
  });
  svg.addEventListener("pointerleave", hide);
  return h("div", {},
    h("div", { class: "legend" }, h("span", { class: "k opened" }, "נפתחו"), h("span", { class: "k resolved" }, "נפתרו"),
      h("span", { class: "muted small" }, series.unit === "day" ? "לפי יום" : "לפי שבוע"),
      partial && h("span", { class: "muted small" }, series.unit === "day" ? "· הקו המקווקו: היום עוד לא נגמר" : "· הקו המקווקו: השבוע עוד לא נגמר")),
    wrap);
}

async function viewDashboard(root) {
  await ensureMeta();
  const f = state.dashFilters;
  const body = h("div", { class: "dash-body" }, loading());
  const rangeNote = h("p", { class: "muted" });
  const select = (key, labels, allLabel) =>
    h("label", { class: "dash-field" }, h("span", {}, allLabel),
      h("select", { onchange: (e) => { f[key] = e.target.value; load(); } },
        h("option", { value: "" }, "הכול"),
        Object.entries(labels).map(([v, t]) => h("option", { value: v, selected: f[key] === v }, t))));
  const custom = h("div", { class: "custom-range", hidden: f.range !== "custom" },
    h("label", { class: "dash-field" }, h("span", {}, "מתאריך"),
      h("input", { type: "date", value: dashRange(f).from, onchange: (e) => { f.from = e.target.value; load(); } })),
    h("label", { class: "dash-field" }, h("span", {}, "עד תאריך"),
      h("input", { type: "date", value: dashRange(f).to, onchange: (e) => { f.to = e.target.value; load(); } })));
  const wide = window.matchMedia("(min-width: 721px)").matches;

  mount(root,
    h("header", { class: "page-head" },
      h("div", {}, h("h1", {}, "דשבורד"), rangeNote),
      h("div", { class: "head-actions" }, demoSwitch(load))),
    h("details", { class: "card dash-filters", open: wide || null },
      h("summary", {}, "סינון"),
      h("div", { class: "dash-grid" },
        h("label", { class: "dash-field" }, h("span", {}, "טווח תאריכים"),
          h("select", { onchange: (e) => { f.range = e.target.value; custom.hidden = f.range !== "custom"; load(); } },
            Object.entries(RANGES).map(([v, t]) => h("option", { value: v, selected: String(f.range) === v }, t)))),
        select("assigned_to", Object.fromEntries(state.agents.map((a) => [a.id, a.name])), "נציג/ה"),
        select("site", Object.fromEntries(state.sites.map((x) => [x, x])), "בית חולים"),
        select("version", versionFilterOptions(), "גרסה"),
        select("urgency", L.urgency, "דחיפות"),
        select("category", L.category, "קטגוריה"),
        select("status", L.status, "סטטוס"),
        select("channel", L.channel, "ערוץ"),
        select("language", { he: "עברית", en: "English" }, "שפה"),
        h("div", { class: "dash-field reset" },
          h("button", { class: "btn small", onclick: () => { state.dashFilters = { range: "30" }; viewDashboard(root); } }, "ניקוי הסינון"))),
      custom),
    body);

  async function load() {
    const range = dashRange(f);
    const params = { ...Object.fromEntries(DASH_KEYS.map((k) => [k, f[k] || ""])), ...range };
    rangeNote.textContent = `${fmtDay(range.from)} עד ${fmtDay(range.to)} · לפי שעון ישראל`;
    try {
      const d = await api(`/dashboard?${qs(params)}`);
      render(d, params);
    } catch (e) {
      body.replaceChildren(errorBox(e, load));
    }
  }

  function render(d, params) {
    const k = d.kpis;
    const kpi = (value, label, sub, onclick, cls = "") =>
      h("button", { class: `kpi ${cls}`, onclick }, h("span", { class: "kpi-label" }, label), h("strong", {}, value),
        h("span", { class: "kpi-sub" }, sub));
    const card = (title, sub, ...content) => h("section", { class: "card dash-card" },
      h("div", { class: "dash-card-head" }, h("h2", {}, title), sub && h("span", { class: "muted small" }, sub)), ...content);
    const ai = d.ai;
    const r = ai.routing;
    const agentRows = d.agents.filter((a) => a.total || a.open_now);

    mount(body,
      h("div", { class: "kpis" },
        kpi(k.open_now, "פתוחות עכשיו", "כולל דרג 2, לא תלוי בתאריכים", () => drill(k.drill_open_now)),
        kpi(pct(k.sla_pct), "עמידה ב-SLA", `${k.sla_breached} חריגות ${inRange(d.range)}, מתוך ${k.sla_met + k.sla_breached}`,
          () => drill(k.drill_sla_breached), k.sla_pct != null && k.sla_pct < 80 ? "bad" : "good"),
        kpi(fmtMinutes(k.avg_first_response_min), "זמן תגובה ראשונה", "ממוצע, בלי המתנה ללקוח", () => drill(d.drill_total)),
        kpi(pct(k.escalation_pct), "הועברו לדרג 2", `${k.escalated} מתוך ${d.total} שנפתחו בטווח`, () => drill(k.drill_escalated))),
      dashEvalNote(d.evaluation_left_out),
      card("נפתחו מול נפתרו", `${d.total} פניות נפתחו בטווח`, lineChart(d.series)),
      h("div", { class: "dash-cols" },
        card("לפי דחיפות", null, barList(d.by_urgency, { labels: { ...L.urgency, unclassified: "טרם סווג" },
          cls: (key) => `u-${key}` })),
        card("לפי קטגוריה", null, barList(d.by_category, { labels: { ...L.category, unclassified: "טרם סווג" } })),
        card("בתי החולים עם הכי הרבה פניות", "8 המובילים", barList(d.top_sites, {})),
        card("לפי גרסה מותקנת", "מהישנה לחדשה", barList(d.by_version, { labels: { unknown: "לא ידועה" } })),
        card("נפתרו לפי סוג פתרון", "מהפניות שנפתחו בטווח ונסגרו", barList(d.by_resolution || [],
          { labels: { ...state.resolutionCodes, none: "לא תועד (נסגרה לפני חובת התיעוד)" }, cls: (key) => key === "none" ? "muted" : "",
            empty: "אין פניות שנסגרו בטווח" }))),
      card("נציגים", "לחיצה על מספר פותחת את הפניות שמאחוריו",
        agentRows.length ? h("div", { class: "table-wrap" }, h("table", { class: "agents" },
          h("thead", {}, h("tr", {}, ["נציג/ה", "נפתחו בטווח", "פתוחות עכשיו", "נפתרו", "עמידה ב-SLA", "תגובה ראשונה"]
            .map((c) => h("th", {}, c)))),
          h("tbody", {}, agentRows.map((a) => h("tr", {},
            h("td", {}, h("span", { class: "agent-name" }, a.name),
              h("span", { class: "muted small" }, ` דרג ${a.tier}${a.active === false ? " · לא פעיל/ה" : ""}`)),
            countCell(a.total, a.drill_total), countCell(a.open_now, a.drill_open), countCell(a.resolved, a.drill_resolved),
            h("td", { class: a.sla_pct != null && a.sla_pct < 80 ? "bad" : "" }, pct(a.sla_pct)),
            h("td", {}, fmtMinutes(a.avg_first_response_min)))))))
          : h("p", { class: "muted small" }, "אין פניות בטווח")),
      card("ה-AI בעבודה", `${ai.analyzed} פניות נותחו`,
        h("div", { class: "ai-tiles" },
          h("div", { class: "ai-tile" }, h("strong", {}, pct(ai.grounded_pct)), h("span", {}, "קיבלו תשובה מהמדריך (מלאה או חלקית)")),
          h("button", { class: "ai-tile", onclick: () => drill(ai.drill_not_in_docs) },
            h("strong", {}, pct(ai.not_in_docs_pct)), h("span", {}, "בלי תשובה במסמכים")),
          h("div", { class: "ai-tile" }, h("strong", {}, pct(ai.helpful_pct)), h("span", {}, `סומנו "עזרה" מתוך ${ai.rated} משובים`)),
          h("div", { class: "ai-tile" }, h("strong", {}, pct(r.agreement_pct)),
            h("span", {}, `ניתוב נכון לדרג 2, מתוך ${r.closed} שנסגרו או הועברו`))),
        h("p", { class: "muted small routing-note" },
          `המלצה להעביר והועברה: ${r.suggested_and_escalated} · המלצה להעביר ולא הועברה: ${r.suggested_not_escalated} · `
          + `הועברה בלי המלצה: ${r.escalated_not_suggested}`),
        h("h3", { class: "sub-title" }, "קטגוריות עם הכי הרבה \"אין תשובה במסמכים\""),
        barList(ai.not_in_docs_by_category, { labels: { ...L.category, unclassified: "טרם סווג" }, cls: () => "warn",
          empty: "אין פניות כאלה בטווח" })),
      replyCard(ai.replies, card),
      complaintCard(d.complaints, card),
      gapsCard(params, f));
  }

  load();
}

// ---------- Team manager screen (app/team.py): what needs the manager's action now ----------

function fmtLeft(m) {
  if (m == null) return "–";
  return m < 0 ? `חריגה של ${fmtSpan(-m)}` : `נותרו ${fmtSpan(m)}`;
}

// A missed first response stays a breach even while the resolution clock still has time, so it reads first.
function timeCell(x) {
  if (x.response_missed && x.part === "resolution" && x.left_min >= 0) {
    return h("td", { class: "bad" }, `תגובה ראשונה חרגה ב-${fmtSpan(x.response_over_min || 0)}`,
      h("span", { class: "muted small time-sub" }, `לפתרון ${fmtLeft(x.left_min)}`));
  }
  return h("td", { class: x.left_min < 0 ? "bad" : "soon" }, fmtLeft(x.left_min));
}

function ticketLink(x) {
  return h("a", { class: "team-ticket", href: `#/ticket/${x.id}` }, h("span", { class: "tid" }, x.id), " ",
    h("span", { dir: "auto" }, x.subject), x.demo && h("span", { class: "badge demo" }, "דמו"));
}

// Reassign in place: the same PATCH as the ticket page. Demo tickets can be reassigned too (no model call).
function reassignSelect(x, done) {
  const sel = h("select", { class: "reassign", "aria-label": `שיוך מחדש של ${x.id}`,
    onchange: async (e) => {
      const to = e.target.value;
      sel.disabled = true;
      try {
        await api(`/tickets/${encodeURIComponent(x.id)}`, { method: "PATCH", body: { assigned_to: to } });
        toast(to ? `${x.id} שויכה ל${agentName(to)}` : `השיוך של ${x.id} הוסר`);
        done();
      } catch (err) { toast(err.message, "err"); sel.disabled = false; sel.value = x.assigned_to || ""; }
    } },
    h("option", { value: "" }, "ללא שיוך"),
    Object.entries(agentOptions(x.assigned_to)).map(([v, t]) => h("option", { value: v, selected: x.assigned_to === v }, t)));
  return sel;
}

function teamCard(title, sub, ...content) {
  return h("section", { class: "card dash-card team-card" },
    h("div", { class: "dash-card-head" }, h("h2", {}, title), sub && h("span", { class: "muted small" }, sub)), ...content);
}

function slaRiskCard(q, refresh) {
  const share = Math.round(q.risk_share * 100);
  const sub = `${q.breached} חורגות עכשיו · ${q.at_risk} בסיכון (נותר פחות מ-${share}% מהיעד)${evalOut(q.evaluation_left_out)}`;
  if (!q.items.length) return teamCard("בסיכון SLA", sub, h("p", { class: "muted small" }, "אין פניות פתוחות שחרגו או קרובות לחריגה"));
  return teamCard("בסיכון SLA", sub,
    h("p", { class: "muted small" }, "פניות פתוחות, מהקרובה ביותר לחריגה. פניות שממתינות ללקוח לא כאן, כי השעון שלהן עוצר."),
    limitedTable(q.items, ["פנייה", "דחיפות", "שעון", "זמן", "בית חולים", "משויכת ל"], (x) => h("tr", { class: x.state === "breached" ? "is-over" : "is-soon" },
        h("td", { class: "wrap" }, ticketLink(x)),
        h("td", {}, badge("urgency", x.urgency)),
        h("td", {}, SLA_PART[x.part]),
        timeCell(x),
        h("td", { dir: "auto" }, x.requester_site || "–"),
        h("td", {}, reassignSelect(x, refresh)))));
}

// A queue shows its first rows; a button shows the rest (a long list hides the cards under it).
const TEAM_ROWS = 10;
function limitedTable(items, heads, row) {
  const tbody = h("tbody", {}, items.slice(0, TEAM_ROWS).map(row));
  const more = items.length > TEAM_ROWS && h("button", { class: "btn small team-more", onclick: () => {
    tbody.replaceChildren(...items.map(row)); more.remove();
  } }, `להציג את כל ${items.length}`);
  return h("div", {}, h("div", { class: "table-wrap" }, h("table", { class: "agents team-table queue" },
    h("thead", {}, h("tr", {}, heads.map((c) => h("th", {}, c)))), tbody)), more);
}

function workloadCard(w) {
  const rows = [...w.agents, ...(w.unassigned.open ? [{ ...w.unassigned, name: "ללא שיוך" }] : [])];
  const maxOpen = Math.max(1, ...rows.map((r) => r.open));
  const age = (m) => (m == null ? "–" : fmtSpan(m));
  return teamCard("עומס לפי נציג", `${w.open} פניות פתוחות עכשיו, כולל ממתינות ללקוח${evalOut(w.evaluation_left_out)}`,
    h("div", { class: "table-wrap" }, h("table", { class: "agents team-table" },
      h("thead", {}, h("tr", {}, ["נציג/ה", "פתוחות", "ממתינות ללקוח", "גיל ממוצע", "הוותיקה", "חורגות עכשיו", "בסיכון", "תלונות"]
        .map((c) => h("th", {}, c)))),
      h("tbody", {}, rows.map((r) => h("tr", {},
        h("td", {}, h("span", { class: "agent-name" }, r.name),
          r.tier && h("span", { class: "muted small" }, ` דרג ${r.tier}${r.active === false ? " · לא פעיל/ה" : ""}`)),
        h("td", { class: "load-cell" }, h("span", { class: "load-bar", style: `width:${(100 * r.open / maxOpen).toFixed(0)}%` }),
          r.open ? h("button", { class: "link-btn", onclick: () => drill(r.drill_open) }, r.open) : h("span", {}, "0")),
        h("td", {}, r.pending),
        h("td", {}, age(r.avg_age_min)),
        h("td", {}, age(r.oldest_age_min)),
        h("td", { class: r.breached ? "bad" : "" }, r.breached ? h("button", { class: "link-btn", onclick: () => drill(r.drill_breached) }, r.breached) : "0"),
        h("td", { class: r.at_risk ? "soon" : "" }, r.at_risk),
        h("td", {}, r.complaints)))))),
    w.unknown_agent ? h("p", { class: "muted small" }, `${w.unknown_agent} פניות משויכות לנציג/ה שכבר לא ברשימה`) : null);
}

// Eight small bars, one per rolling week. Time runs left to right, as in the dashboard's chart; the newest is colored.
function weekBars(weeks, rising) {
  const max = Math.max(1, ...weeks);
  const w = 8, gap = 3, H = 26;
  return s("svg", { class: `spark${rising ? " rising" : ""}`, viewBox: `0 0 ${weeks.length * (w + gap)} ${H}`, width: weeks.length * (w + gap), height: H,
    role: "img", "aria-label": `לפי שבוע, מהישן לחדש: ${weeks.join(", ")}` },
    weeks.map((n, i) => {
      const bh = n ? Math.max(2, (H - 2) * n / max) : 1;
      return s("rect", { x: i * (w + gap), y: H - bh, width: w, height: bh, rx: 1.5,
        class: i === weeks.length - 1 ? "now" : "" });
    }));
}

function trendTable(rows, labels = {}) {
  if (!rows.length) return h("p", { class: "muted small" }, "אין פניות ב-8 השבועות האחרונים");
  return h("div", { class: "table-wrap" }, h("table", { class: "agents team-table" },
    h("thead", {}, h("tr", {}, ["", "8 שבועות", "בשבוע האחרון", "ממוצע 4 קודמים", "שינוי"].map((c) => h("th", {}, c)))),
    h("tbody", {}, rows.map((r) => h("tr", {},
      h("td", { dir: "auto" }, labels[r.key] || r.key, r.rising && h("span", { class: "badge rise" }, "עלייה")),
      h("td", {}, weekBars(r.weeks, r.rising)),
      h("td", {}, r.last ? h("button", { class: "link-btn", onclick: () => drill(r.drill) }, r.last) : "0"),
      h("td", {}, r.base_avg),
      h("td", { class: r.rising ? "bad" : "" }, r.change_pct == null ? (r.last ? "חדש" : "–") : h("span", { dir: "ltr" }, `${r.change_pct > 0 ? "+" : ""}${r.change_pct}%`)))))));
}

function trendsCard(d) {
  const w = d.weeks;
  const ru = d.rule;
  return teamCard("מגמות לפי בית חולים וגרסה", `${fmtDay(w[0].from)} עד ${fmtDay(w[w.length - 1].to)} · שבועות של 7 ימים`,
    h("p", { class: "muted small" }, `"עלייה" = לפחות ${ru.min} פניות בשבוע האחרון, ופי ${ru.ratio} או יותר מהממוצע של ${ru.base_weeks} השבועות שלפניו.`),
    h("h3", { class: "sub-title" }, d.sites_total > d.sites.length ? `בתי חולים (${d.sites.length} מתוך ${d.sites_total})` : "בתי חולים"),
    trendTable(d.sites),
    h("h3", { class: "sub-title" }, "גרסאות, מהחדשה לישנה"),
    trendTable(d.versions, { unknown: "לא ידועה" }),
    h("p", { class: "muted small" }, "עלייה בגרסה חדשה יכולה לנבוע גם מעוד אתרים שעברו אליה, לא רק מבאג. כדאי לפתוח את הפניות ולבדוק אם הן על אותה בעיה."));
}

function complaintQueueCard(q, refresh) {
  const sub = `${q.total} ממתינות להחלטה · ${q.reportable} מהן "ייתכן אירוע מדווח"`;
  if (!q.items.length) return teamCard("תלונות שממתינות להחלטה", sub, h("p", { class: "muted small" }, "אין סימוני תלונה שממתינים להחלטה"));
  return teamCard("תלונות שממתינות להחלטה", sub,
    h("p", { class: "muted small" }, "סימונים שעוד אין עליהם החלטה של דרג 2, מהסימון הוותיק ביותר. אי אפשר לסגור פנייה כזו בלי החלטה."),
    limitedTable(q.items, ["פנייה", "סימון", "מטופל", "ממתינה", "בית חולים", "משויכת ל"], (x) => h("tr", { class: x.level === "potentially_reportable" ? "is-over" : "is-soon" },
        h("td", { class: "wrap" }, ticketLink(x)),
        h("td", { class: x.level === "potentially_reportable" ? "bad" : "" }, COMPLAINT_LEVEL[x.level] || x.level),
        h("td", {}, PATIENT_IMPACT[x.patient_impact] || "–"),
        h("td", { title: fmtTime(x.flagged_at) }, fmtSpan(x.age_min)),
        h("td", { dir: "auto" }, x.requester_site || "–"),
        h("td", {}, reassignSelect(x, refresh)))));
}

// The team screen in three tabs by what the manager does: act now (SLA queue and complaints), the team, the trends.
const TEAM_TABS = [
  { id: "now", label: "דורש טיפול עכשיו" },
  { id: "team", label: "צוות" },
  { id: "trends", label: "מגמות" },
];
// The numbers above the tabs and on each tab, from GET /team.
function teamCounts(d) {
  const q = d.sla_risk, c = d.complaints;
  return {
    breached: q.breached, at_risk: q.at_risk, complaints: c.total,
    // "צוות" shows no count: the number of open tickets is not something to act on, unlike the other two.
    tabs: { now: q.breached + q.at_risk + c.total, team: null,
      trends: [...d.trends.sites, ...d.trends.versions].filter((r) => r.rising).length },
  };
}
const teamTabFor = () => (TEAM_TABS.some((x) => x.id === state.teamTab) ? state.teamTab : TEAM_TABS[0].id);

function teamTabs(panels, counts) {
  const bar = h("div", { class: "ticket-tabs team-tabs", role: "tablist", "aria-label": "חלקי מסך ניהול הצוות" });
  const btns = {}, panes = {};
  let current = null;
  for (const tab of TEAM_TABS) {
    btns[tab.id] = h("button", { class: "ticket-tab", type: "button", role: "tab", id: `mt-${tab.id}`, "aria-controls": `mp-${tab.id}`,
      onclick: () => select(tab.id, true) }, tabLabel(tab.label, counts[tab.id]));
    panes[tab.id] = h("div", { class: "team-body tab-panel", role: "tabpanel", id: `mp-${tab.id}`, "aria-labelledby": `mt-${tab.id}` },
      panels[tab.id]);
    bar.append(btns[tab.id]);
  }
  bar.addEventListener("keydown", (e) => {
    const i = TEAM_TABS.findIndex((x) => x.id === current);
    const j = nextTabIndex(i, e.key, TEAM_TABS.length, document.documentElement.dir !== "ltr");
    if (j === i) return;
    e.preventDefault();
    select(TEAM_TABS[j].id, true);
  });
  function select(tabId, focus) {
    current = tabId;
    state.teamTab = tabId;  // kept when the screen reloads after a reassign or the demo switch
    for (const tab of TEAM_TABS) {
      const on = tab.id === tabId;
      btns[tab.id].classList.toggle("on", on);
      btns[tab.id].setAttribute("aria-selected", on ? "true" : "false");
      btns[tab.id].tabIndex = on ? 0 : -1;
      panes[tab.id].hidden = !on;
    }
    if (focus) btns[tabId].focus();
  }
  select(teamTabFor(), false);
  return { nodes: [bar, ...TEAM_TABS.map((x) => panes[x.id])], select };
}

// Three numbers above the tabs; each opens the first tab, where those tickets are listed.
const evalOut = (lo) => (lo && lo.count ? ` · בלי ${lo.count} פניות הערכה` : "");

// Said on screen, next to the counts, so leaving the evaluation set out never looks like hiding it.
function evalNote(lo) {
  if (!lo || !lo.count) return null;
  return h("p", { class: "muted small eval-note" },
    h("span", { class: "badge eval" }, "הערכה"),
    ` ${lo.count} פניות הערכה פתוחות (${lo.breached} מהן חורגות עכשיו מה-SLA) לא נספרות כאן: הן קיימות כדי לבדוק את תשובות ה-AI, ואף לקוח לא מחכה להן. `,
    h("button", { class: "link-btn", type: "button", onclick: () => drill(lo.drill) }, "לפתוח אותן"));
}

// The team screen counts tickets over SLA now; the dashboard counts every ticket opened in its range. The labels say
// which, so "6" there and "18" here do not read as a contradiction.
function inRange(range) {
  const days = Math.round((Date.parse(range.to) - Date.parse(range.from)) / 864e5) + 1;
  return days === 1 ? "ביום אחד" : `ב-${days} ימים`;
}

// The dashboard follows the team screen's rule for the evaluation set, and says which numbers it applies to.
function dashEvalNote(lo) {
  if (!lo || !lo.in_range) return null;
  return h("p", { class: "muted small eval-note" },
    h("span", { class: "badge eval" }, "הערכה"),
    ` ${lo.in_range} פניות הערכה בטווח (${lo.open_now} מהן פתוחות עכשיו) לא נספרות בפתוחות עכשיו, ב-SLA ובזמן התגובה הראשונה, כמו במסך ניהול הצוות. שאר המספרים כוללים אותן, כי הן פניות שנכנסו ובהן התשובות האמיתיות של ה-AI. `,
    h("button", { class: "link-btn", type: "button", onclick: () => drill(lo.drill_in_range) }, "לפתוח אותן"));
}

function teamStrip(c, onOpen) {
  const tile = (n, label, cls) => h("button", { class: `kpi team-kpi ${n ? cls : "good"}`, type: "button", onclick: onOpen },
    h("span", { class: "kpi-label" }, label), h("strong", {}, n));
  return h("div", { class: "kpis team-strip" },
    tile(c.breached, "חורגות עכשיו", "bad"), tile(c.at_risk, "בסיכון לחריגה", "warn"), tile(c.complaints, "תלונות שממתינות להחלטה", "warn"));
}

async function viewTeam(root) {
  await ensureMeta();
  const body = h("div", { class: "team-body" }, loading());
  mount(root,
    h("header", { class: "page-head" },
      h("div", {}, h("h1", {}, "ניהול צוות"),
        h("p", { class: "muted" }, "מה דורש פעולה עכשיו. התורים כאן לא תלויים בטווח תאריכים.")),
      h("div", { class: "head-actions" }, demoSwitch(load))),
    body);

  async function load() {
    try {
      const d = await api(`/team?demo=${demoParam()}`);
      const c = teamCounts(d);
      const tabs = teamTabs({ now: [slaRiskCard(d.sla_risk, load), complaintQueueCard(d.complaints, load)],
        team: [workloadCard(d.workload)], trends: [trendsCard(d.trends)] }, c.tabs);
      mount(body, teamStrip(c, () => tabs.select("now", true)), evalNote(d.sla_risk.evaluation_left_out), ...tabs.nodes);
    } catch (e) {
      body.replaceChildren(errorBox(e, load));
    }
  }

  load();
}

// AI reliability (app/reply_outcome.py): what became of the model's draft, judged when the ticket was resolved.
function replyCard(r, card) {
  const sub = `${r.judged} פניות שנסגרו עם טיוטה של המודל`;
  const note = h("p", { class: "muted small" }, "נמדד כשהפנייה נסגרת: התשובה שבפנייה מושווית לטיוטה שהמודל כתב. "
    + "\"נערכה\" = נשאר רוב הנוסח, \"נזרקה\" = נמחקה או נכתבה תשובה אחרת. שאלות קליניות לא נספרות, כי התשובה שם קבועה.",
    r.not_judged === 1 ? " פנייה אחת נסגרה לפני שהתחלנו למדוד ולא נספרת."
      : r.not_judged ? ` ${r.not_judged} פניות נסגרו לפני שהתחלנו למדוד ולא נספרות.` : "");
  if (!r.judged) return card("אמינות הטיוטות של ה-AI", sub, note, h("p", { class: "muted small" }, "אין עדיין פניות שנסגרו עם טיוטה בטווח"));
  const cell = (row, o) => h("td", { class: o === "discarded" && row.discarded_pct >= 30 ? "bad" : "" },
    row[o] ? h("button", { class: "link-btn", onclick: () => drill(row[`drill_${o}`]) }, row[o]) : "0",
    h("span", { class: "muted small" }, ` (${pct(row[`${o}_pct`])})`));
  const table = (rows, labels) => h("div", { class: "table-wrap" }, h("table", { class: "agents team-table" },
    h("thead", {}, h("tr", {}, ["", "נמדדו", ...Object.values(REPLY_OUTCOME)].map((c) => h("th", {}, c)))),
    h("tbody", {}, rows.map((row) => h("tr", {},
      h("td", { dir: "auto" }, labels[row.key] || row.key), h("td", {}, row.judged),
      ...Object.keys(REPLY_OUTCOME).map((o) => cell(row, o)))))));
  return card("אמינות הטיוטות של ה-AI", sub,
    h("div", { class: "ai-tiles reply-tiles" }, Object.entries(REPLY_OUTCOME).map(([o, label]) =>
      h("button", { class: `ai-tile reply-${o}`, onclick: () => drill(r[`drill_${o}`]) },
        h("strong", {}, pct(r[`${o}_pct`])), h("span", {}, `${label} · ${r[o]}`)))),
    note,
    h("h3", { class: "sub-title" }, "לפי קטגוריה"),
    table(r.by_category, { ...L.category, unclassified: "טרם סווג" }),
    h("h3", { class: "sub-title" }, "לפי גרסה, מהישנה לחדשה"),
    table(r.by_version, { unknown: "לא ידועה" }));
}

// ---------- Knowledge gaps (app/gaps.py): what the manuals don't answer, grouped by topic ----------

const GAPS_NAMES = {
  model_off: "הצעות המאמר דורשות חיבור למודל. הקבוצות כאן לפי קטגוריה.",
  unavailable: "הצעות המאמר לא זמינות כרגע (מכסת המודל). אפשר לרענן בעוד דקה.",
  later: "לקבוצות חדשות עוד אין הצעה. הן יופיעו בטעינה הבאה, בעוד כחצי דקה.",
  warming: "השרת עלה עכשיו ועוד בונה את ההשוואה בין הפניות, אז הקבוצות כאן לפי קטגוריה ובלי הצעת מאמר. בעוד דקה אפשר לרענן.",
};

function gapsCard(params, f) {
  const list = h("div", { class: "gaps-list" }, loading());
  const note = h("p", { class: "muted small" });
  const partialBox = h("input", { type: "checkbox", checked: !!f.gapPartial,
    onchange: (e) => { f.gapPartial = e.target.checked; load(); } });
  const refreshBtn = h("button", { class: "btn small", type: "button", onclick: () => load(true) }, "רענון ההצעות");
  const card = h("section", { class: "card dash-card gaps-card" },
    h("div", { class: "dash-card-head" }, h("h2", {}, "פערי ידע"), h("span", { class: "badge ai" }, "AI")),
    h("p", { class: "muted small" }, "פניות אמיתיות שלא קיבלו תשובה מהמסמכים, מקובצות לפי נושא, עם הצעה למאמר שחסר במאגר. ההצעה היא נקודת פתיחה לצוות המוצר: היא לא כוללת שלבים או ערכים."),
    h("div", { class: "gaps-tools" },
      h("label", { class: "switch" }, partialBox, h("span", {}, "לצרף גם פניות עם תשובה חלקית")),
      refreshBtn),
    note, list);
  async function load(refresh = false) {
    const q = qs({ ...params, partial: f.gapPartial ? "1" : "0" });
    mount(list, loading());
    try {
      const d = refresh ? await api(`/dashboard/gaps/refresh?${q}`, { method: "POST" }) : await api(`/dashboard/gaps?${q}`);
      refreshBtn.disabled = !d.can_refresh;
      const parts = [`${d.total} פניות בטווח`];
      if (d.shown < d.total) parts.push(`מוצגות ${d.shown} ב-${d.groups.length} הקבוצות הגדולות`);
      if (d.demo_left_out) parts.push(`${d.demo_left_out} פניות דמו לא נכללות, כי הטקסט שלהן קבוע`);
      note.textContent = [parts.join(" · "), GAPS_NAMES[d.names] || ""].filter(Boolean).join(". ");
      if (!d.groups.length) { mount(list, h("p", { class: "muted small" }, "אין פערים בטווח הזה.")); return; }
      mount(list, d.groups.map(gapItem));
    } catch (e) {
      list.replaceChildren(errorBox(e, () => load()));
    }
  }
  load();
  return card;
}

function gapItem(g) {
  const s = g.suggestion;
  const cats = g.categories.map((c) => L.category[c] || c).join(", ");
  return h("article", { class: "gap-item" },
    h("div", { class: "gap-head" },
      h("strong", { dir: "auto" }, s ? s.topic : cats),
      h("span", { class: "gap-count" }, g.count === 1 ? "פנייה אחת" : `${g.count} פניות`),
      g.partial > 0 && h("span", { class: "muted small" }, g.count === 1 ? "עם תשובה חלקית" : `${g.partial} עם תשובה חלקית`)),
    s && h("div", { class: "gap-article" },
      h("span", { class: "res-label" }, "מאמר מוצע"),
      h("p", { dir: "auto" }, s.article_title),
      s.questions.length > 0 && h("ul", { class: "small" }, s.questions.map((x) => h("li", { dir: "auto" }, x))),
      s.mixed && h("p", { class: "muted small" }, "הקבוצה כוללת כמה בעיות שונות. ההצעה מתייחסת לנפוצה שבהן.")),
    h("details", { class: "gap-tickets" },
      h("summary", { class: "small" }, `הפניות (${cats})`),
      h("ul", {}, g.tickets.map((t) => h("li", {},
        h("a", { href: `#/ticket/${t.id}` }, h("span", { class: "tid" }, t.id), " ",
          h("span", { dir: "auto" }, t.subject)),
        h("span", { class: "muted small" }, ` · ${timeAgo(t.created_at)}`))))));
}

// ---------- ticket page tabs ----------
// The ticket page in three tabs, by what the agent does there: answer the ticket, follow the work, look for help.
// The header, the requester card, the details panel and every banner (complaint, Tier 2, clinical question,
// resolution) stay outside the tabs: a complaint flag must never hide behind a tab.
const TICKET_TABS = [
  { id: "reply", label: "פנייה ותשובה" },
  { id: "activity", label: "פעילות" },
  { id: "helpers", label: "עזרים" },
];
const tabLabel = (label, count) => (count === null || count === undefined ? label : `${label} (${count})`);
// Arrow keys follow the page's direction: in RTL the next tab is the one to the left. Home and End jump to the ends.
function nextTabIndex(i, key, n, rtl = true) {
  if (key === "Home") return 0;
  if (key === "End") return n - 1;
  if (key === (rtl ? "ArrowLeft" : "ArrowRight")) return (i + 1) % n;
  if (key === (rtl ? "ArrowRight" : "ArrowLeft")) return (i - 1 + n) % n;
  return i;
}
// When the same ticket re-renders (after a note, a file, a status) the agent stays on their tab;
// any other ticket opens on the first tab.
function ticketTabFor(id) {
  const s = state.ticketTab;
  return s && s.id === id && TICKET_TABS.some((x) => x.id === s.tab) ? s.tab : TICKET_TABS[0].id;
}

// panels: tab id -> its cards. counts: tab id -> number shown next to the label (none for a tab left out).
function ticketTabs(id, panels, counts = {}) {
  const bar = h("div", { class: "ticket-tabs", role: "tablist", "aria-label": "חלקי הפנייה" });
  const btns = {};
  const panes = {};
  let current = null;
  for (const tab of TICKET_TABS) {
    btns[tab.id] = h("button", { class: "ticket-tab", type: "button", role: "tab", id: `tt-${tab.id}`, "aria-controls": `tp-${tab.id}`,
      onclick: () => select(tab.id, true) }, tabLabel(tab.label, counts[tab.id]));
    panes[tab.id] = h("div", { class: "col tab-panel", role: "tabpanel", id: `tp-${tab.id}`, "aria-labelledby": `tt-${tab.id}` },
      panels[tab.id]);
    bar.append(btns[tab.id]);
  }
  bar.addEventListener("keydown", (e) => {
    const i = TICKET_TABS.findIndex((x) => x.id === current);
    const j = nextTabIndex(i, e.key, TICKET_TABS.length, document.documentElement.dir !== "ltr");
    if (j === i) return;
    e.preventDefault();
    select(TICKET_TABS[j].id, true);
  });
  function select(tabId, focus) {
    current = tabId;
    state.ticketTab = { id, tab: tabId };
    for (const tab of TICKET_TABS) {
      const on = tab.id === tabId;
      btns[tab.id].classList.toggle("on", on);
      btns[tab.id].setAttribute("aria-selected", on ? "true" : "false");
      btns[tab.id].tabIndex = on ? 0 : -1;
      panes[tab.id].hidden = !on;
    }
    if (focus) btns[tabId].focus();
  }
  select(ticketTabFor(id), false);
  return {
    nodes: [bar, ...TICKET_TABS.map((x) => panes[x.id])],
    select,
    setCount: (tabId, n) => { btns[tabId].textContent = tabLabel(TICKET_TABS.find((x) => x.id === tabId).label, n); },
  };
}

// A refresh after a change on the page (a note, a file, a status) keeps the agent where they were
// on the page, instead of jumping back to the top behind a loading line.
// draft: the answer box's text when it had unsaved edits, so a refresh after another action keeps them.
async function viewTicket(root, id, keepScroll = false, draft = null) {
  const y = window.scrollY;
  // The agent may have moved to another page while this one was loading (a slow first load, a cold start, a
  // synchronous analysis): checked after every await, so a late answer never draws over the page they went to.
  const stillHere = () => decodeURIComponent(location.hash.replace(/^#\/ticket\//, "").split("?")[0]) === id;
  if (!keepScroll) root.replaceChildren(loading());
  let t;
  try {
    await ensureMeta();
    if (!stillHere()) return;
    t = await api(`/tickets/${encodeURIComponent(id)}`);
  } catch (e) {
    if (stillHere()) root.replaceChildren(errorBox(e, () => viewTicket(root, id)));
    return;
  }
  if (!stillHere()) return;
  // What the agent typed in the answer box and did not save yet (null when the box holds the saved draft).
  const unsaved = () => (answer.value !== (t.answer || "") ? answer.value : null);
  const refresh = () => viewTicket(root, id, true, unsaved());
  // A new analysis writes a new draft, so it is the one refresh that does not keep the old edits.
  const reanalyze = async (e) => {
    if (e && e.target) { e.target.disabled = true; e.target.textContent = "מנתח..."; }
    const after = () => viewTicket(root, id, true);
    try { await api(`/tickets/${id}/analyze`, { method: "POST" }); after(); } catch (err) { toast(err.message, "err"); refresh(); }
  };
  const patch = async (body, msg) => {
    try { await api(`/tickets/${id}`, { method: "PATCH", body }); toast(msg); refresh(); } catch (e) { toast(e.message, "err"); }
  };

  // reply editor
  const answer = h("textarea", { class: "answer", rows: 9, dir: "auto", placeholder: "כאן כותבים את התשובה ללקוח. אפשר להוסיף קטעים מהמאגר בכפתור \"הוספה לתשובה\"." }, );
  answer.value = t.answer || "";
  // unsaved edits from before the refresh win over the saved draft (they are still unsaved: "שמירת טיוטה" saves them)
  const keptDraft = draft !== null && draft !== answer.value;
  if (keptDraft) answer.value = draft;
  syncDir(answer);
  const terms = (t.related && t.related.terms) || [];
  const answerBox = h("div", { class: "answer-box" });
  const editBtn = h("button", { class: "btn", type: "button" });
  let editing = !answer.value.trim() || keptDraft;
  const showAnswer = () => {
    editBtn.textContent = editing ? "תצוגת קריאה" : "עריכה";
    editBtn.hidden = !answer.value.trim() && editing;
    answerBox.replaceChildren(editing ? answer : answerView(answer.value, terms));
  };
  editBtn.addEventListener("click", () => { editing = !editing; showAnswer(); if (editing) answer.focus(); });
  answer.addEventListener("input", () => { editBtn.hidden = !answer.value.trim(); });
  showAnswer();
  // The snippets and similar tickets sit in the "עזרים" tab; what the agent adds from there goes to the draft
  // in the first tab, so the page moves there to show it.
  let tabs = null;
  const toReply = () => { if (tabs) tabs.select("reply", false); };
  const insert = (r) => {
    const guide = r.language === "he" && docInfo(r.doc_id).pdf;
    const cite = guide ? `${docInfo(r.doc_id).title}: ${absUrl(docInfo(r.doc_id).pdf)}`
      : `${r.snippet}\n(${r.doc}, ${pageLabel(r).replace("עמ'", "p.")})`;
    answer.value = (answer.value.trim() ? answer.value.trim() + "\n\n" : "") + cite; syncDir(answer);
    editing = true; showAnswer();
    toReply();
    answer.focus();
    toast("הקטע נוסף לטיוטה. לא לשכוח לשמור.");
  };

  // "insert template": the server fits the template to this ticket; the agent edits and saves it
  const undoBar = h("div", { class: "notice template-undo", hidden: true });
  const putTemplate = (out, tpl) => {
    const before = answer.value;
    answer.value = out.text; syncDir(answer);
    editing = true; showAnswer(); answer.focus();
    const how = out.by === "model" ? "המודל התאים את התבנית לפנייה. כדאי לקרוא ולתקן לפני השמירה."
      : TEMPLATE_CODE_NOTE[out.reason] || TEMPLATE_CODE_NOTE.model_off;
    const parts = [h("span", {}, `נוספה התבנית "${tpl.title}". ${how}`)];
    if (before.trim()) parts.push(h("button", { class: "link", type: "button", onclick: () => {
      answer.value = before; syncDir(answer); showAnswer(); undoBar.hidden = true; toast("הטיוטה הקודמת הוחזרה");
    } }, "החזרת הטיוטה הקודמת"));
    undoBar.replaceChildren(...parts);
    undoBar.hidden = false;
  };

  const fb = t.feedback.helpful;
  const feedback = h("div", { class: "feedback" },
    h("span", { class: "muted" }, "ההצעות של המערכת עזרו?"),
    h("button", { class: `btn small ${fb === true ? "on" : ""}`, "aria-pressed": fb === true, onclick: () => sendFeedback(true) }, "👍 עזרו"),
    h("button", { class: `btn small ${fb === false ? "on" : ""}`, "aria-pressed": fb === false, onclick: () => sendFeedback(false) }, "👎 לא עזרו"));
  async function sendFeedback(helpful) {
    try { await api(`/tickets/${id}/feedback`, { method: "POST", body: { helpful } }); toast("תודה, המשוב נשמר"); refresh(); }
    catch (e) { toast(e.message, "err"); }
  }

  // related articles + search inside the ticket
  const relatedEl = h("div", {}, kbResultsList(t.related, insert));
  const kbSearch = h("input", { type: "search", dir: "auto", placeholder: "חיפוש נוסף במאגר (למשל AQ-104)",
    oninput: debounce(async (e) => {
      const q = e.target.value.trim();
      if (q.length < 2) { relatedEl.replaceChildren(kbResultsList(t.related, insert)); return; }
      try { relatedEl.replaceChildren(kbResultsList(await api(`/kb/search?${new URLSearchParams({ q })}`), insert)); }
      catch (err) { relatedEl.replaceChildren(errorBox(err)); }
    }, 350) });

  const selectField = (key, labels, value) =>
    h("select", { onchange: (e) => patch({ [key]: e.target.value }, "נשמר") },
      !value && h("option", { value: "", selected: true, disabled: true }, "טרם סווג"),
      Object.entries(labels).map(([v, txt]) => h("option", { value: v, selected: v === value }, txt)));

  // Status: closing asks for the resolution, "waiting on customer" for what we wait for, reopening for why, and
  // Tier 2 opens the same escalation dialog as the header button (the escalation record, never a bare status).
  // A cancelled dialog puts the select back on the current status.
  const statusSelect = h("select", { "aria-label": "סטטוס", onchange: (e) => {
    const to = e.target.value;
    const back = () => { e.target.value = t.status; };
    if (to === "escalated") escalateDialog(t, refresh, back);
    else if (to === "resolved") resolveDialog(t, refresh, back, unsaved);
    else if (to === "pending") statusNoteDialog(t, to, "על מה מחכים מהלקוח?", "למשל: ביקשנו צילום מסך של הודעת השגיאה", refresh, back);
    else if (t.status === "resolved") statusNoteDialog(t, to, "למה הפנייה נפתחת מחדש?", "למשל: הלקוח דיווח שהתקלה חזרה", refresh, back);
    else patch({ status: to }, "נשמר");
  } }, Object.entries(L.status).map(([v, txt]) => h("option", { value: v, selected: v === t.status }, txt)));
  const assignSelect = h("select", { "aria-label": "מטפל/ת",
    onchange: (e) => patch({ assigned_to: e.target.value }, e.target.value ? `שויכה ל${agentName(e.target.value)}` : "השיוך הוסר") },
    h("option", { value: "", selected: !t.assigned_to }, "לא משויכת"),
    Object.entries(agentOptions(t.assigned_to)).map(([v, txt]) => h("option", { value: v, selected: v === t.assigned_to }, txt)));

  // The subject is the ticket's title in the inbox; the agent can fix it here.
  const title = h("div", { class: "subject-line" });
  const showTitle = () => mount(title,
    h("h1", { dir: "auto" }, t.subject),
    h("button", { class: "icon-btn edit-subject", type: "button", title: "עריכת הנושא", "aria-label": "עריכת הנושא",
      onclick: editTitle }, "✎"));
  function editTitle() {
    const input = h("input", { type: "text", value: t.subject, maxlength: 150, dir: "auto", "aria-label": "נושא" });
    const save = async () => {
      const v = input.value.replace(/\s+/g, " ").trim();
      if (v.length < 3) { toast("הנושא קצר מדי (לפחות 3 תווים)", "err"); input.focus(); return; }
      if (v === t.subject) { showTitle(); return; }
      await patch({ subject: v }, "הנושא עודכן");
    };
    input.addEventListener("keydown", (e) => {
      if (e.key === "Enter") { e.preventDefault(); save(); }
      if (e.key === "Escape") showTitle();
    });
    mount(title, h("div", { class: "subject-edit" }, input,
      h("button", { class: "btn primary small", type: "button", onclick: save }, "שמירה"),
      h("button", { class: "btn small", type: "button", onclick: showTitle }, "ביטול")));
    input.focus(); input.select();
  }
  showTitle();

  // The installed version, changed in place like status and urgency (options from the settings list).
  const versionField = versionSelect(t.product_version);
  versionField.setAttribute("aria-label", "גרסה");
  versionField.removeAttribute("dir"); // same side as the other selects in the panel
  versionField.addEventListener("change", (e) => {
    const v = e.target.value;
    if (!v || v === t.product_version) return;
    // the draft was written for the old version (fixed in a later version, known issues)
    patch({ product_version: v }, t.analyzed_at && t.answer_by === "model"
      ? "הגרסה עודכנה. הטיוטה נכתבה לפי הגרסה הקודמת, ואפשר להריץ ניתוח מחדש."
      : "הגרסה עודכנה");
  });

  // One panel with every field of the ticket, as in Zendesk's and Jira's side bar.
  const field = (label, control) => h("div", { class: "prop" }, h("span", { class: "prop-label muted small" }, label), control);
  const details = h("section", { class: "card details-panel" },
    h("h2", {}, "פרטי הפנייה"),
    slaBox(t),
    h("div", { class: "props" },
      field("סטטוס", statusSelect),
      field("מטפל/ת", assignSelect),
      field("דחיפות", selectField("urgency", L.urgency, t.urgency)),
      field("קטגוריה", selectField("category", L.category, t.category)),
      field("נפתחה על ידי", h("span", {}, t.opened_by ? agentName(t.opened_by) : "לא ידוע")),
      field("ערוץ", h("span", {}, L.channel[t.channel] || t.channel)),
      field("גרסה", versionField),
      field("שפה", h("span", {}, t.language === "he" ? "עברית" : "English")),
      field("התקבלה", h("span", {}, fmtTime(t.created_at))),
      field("עדכון אחרון", h("span", { title: fmtTime(t.updated_at) }, timeAgo(t.updated_at)))));

  // ticket text and the answer (first tab)
  const ticketCard = h("section", { class: "card" }, h("h2", {}, "הפנייה"), h("p", { class: "ticket-text prose", dir: "auto" }, t.text),
    privacyBox(t.privacy),
    complaintLink(t, refresh),
    attachmentsBox(t, refresh));
  const answerCard = h("section", { class: "card answer-card" },
    h("div", { class: "card-head" },
      h("h2", {}, "תשובה ללקוח"),
      // Demo tickets carry answer_by "model" in their data, but their answers were
      // written in advance, so the page must not call them model drafts.
      t.demo ? h("span", { class: "badge demo" }, "תשובה לדוגמה")
        : t.answer_by === "model" && h("span", { class: "badge ai" }, "טיוטה של המודל")),
    t.demo ? h("p", { class: "muted small" }, "תשובה שנכתבה מראש לנתוני הדמו, בלי מודל.")
      : t.answer_by === "model" && h("p", { class: "muted small" }, "כדאי לבדוק מול המקורות לפני שליחה. לחיצה על עמוד פותחת אותו."),
    // why there is no draft: no model on this server, or the analysis failed. Next to the draft, not in a tab.
    modelNotice(),
    t.analysis_error && h("div", { class: "notice warn" }, h("span", {}, t.analysis_error), " ",
      h("button", { class: "btn small", onclick: reanalyze }, "ניסיון נוסף")),
    answerStatusNotice(t),
    undoBar,
    answerBox,
    t.sources.length > 0 && h("div", { class: "sources" }, h("span", { class: "muted small" }, "מקורות:"),
      t.sources.map((s) => h("button", { class: "cite", type: "button", onclick: () => openPage(s.doc_id || docIdOf(s.doc), s.page, terms),
        title: s.section || "" }, h("span", { dir: "auto" }, `${s.section || s.doc}`), ` · עמ' ${s.page}`))),
    customerDocsBox(t.customer_docs),
    h("div", { class: "editor-actions" },
      h("button", { class: "btn primary", onclick: () => patch({ answer: answer.value }, "הטיוטה נשמרה") }, "שמירת טיוטה"),
      editBtn,
      h("button", { class: "btn", type: "button", onclick: () => templateDialog(t, putTemplate) }, "הכנסת תבנית"),
      h("button", { class: "btn", onclick: async () => {
        try { await navigator.clipboard.writeText(answer.value); toast("התשובה הועתקה"); } catch { toast("ההעתקה לא הצליחה", "err"); }
      } }, "העתקה")),
    feedback);

  // help for the answer (third tab): the manual snippets, similar tickets, how the system read the ticket
  const kbCard = h("section", { class: "card" },
    h("h2", {}, "מהמאגר: קטעים שעשויים לעזור"),
    h("p", { class: "muted small" }, t.related.mode === "hybrid"
      ? "הקטעים שהמערכת שלפה מהמדריכים (חיפוש סמנטי וחיפוש מילים), והמודל ענה רק מהם."
      : "חיפוש אוטומטי לפי טקסט הפנייה."),
    kbSearch, relatedEl);
  const similar = similarCard(t, (text) => {
    answer.value = (answer.value.trim() ? answer.value.trim() + "\n\n" : "") + text; syncDir(answer);
    editing = true; showAnswer(); toReply(); answer.focus();
    toast("התשובה מהפנייה הדומה נוספה לטיוטה. כדאי להתאים אותה לפנייה הזו ולשמור.");
  }, (n) => { if (tabs) tabs.setCount("helpers", n); });
  const analysisCard = h("section", { class: "card" },
    h("h2", {}, "ניתוח המערכת"),
    (t.classification_reason || t.search_query) ? h("details", { class: "how" },
      h("summary", {}, "איך המערכת הבינה את הפנייה"),
      t.classification_reason && h("div", { class: "kv" }, h("span", { class: "muted small" }, "סיכום המודל"),
        h("span", { class: "small prose", dir: "auto" }, t.classification_reason)),
      t.search_query && h("div", { class: "kv" }, h("span", { class: "muted small" }, "מה חיפשה במדריכים"),
        h("span", { class: "small", dir: "auto" }, t.search_query)))
      : h("p", { class: "muted small" }, t.analysis_error ? "הניתוח נכשל. הפרטים ליד התשובה ללקוח." : "הפנייה עוד לא נותחה."),
    state.modelConnected && t.analyzed_at && !t.demo && h("div", { class: "editor-actions" },
      h("button", { class: "btn small", onclick: reanalyze }, "ניתוח מחדש")));

  // "עזרים" counts the similar tickets once they load (the snippets are always there, so counting them says nothing)
  tabs = ticketTabs(t.id, {
    reply: [ticketCard, answerCard],
    activity: [activityCard(t, refresh)],
    helpers: [kbCard, similar, analysisCard],
  }, { activity: activityStream(t).length });

  mount(root,
    h("a", { class: "back", href: "#/inbox" }, "→ חזרה לתיבת הפניות"),
    h("header", { class: "page-head ticket-head" },
      h("div", { class: "head-main" },
        h("div", { class: "row-top" }, h("span", { class: "tid" }, t.id), badge("status", t.status), t.urgency && badge("urgency", t.urgency),
          t.demo && h("span", { class: "badge demo", title: "פנייה מהיסטוריית הדמו של הדשבורד. התשובה נכתבה מראש, בלי מודל." }, "דמו"),
          evalBadge(t)),
        title,
        // who opened it is in the requester card below; this line keeps only when it came in
        h("p", { class: "muted small", title: fmtTime(t.created_at) }, `התקבלה ${timeAgo(t.created_at)}`)),
      h("div", { class: "head-buttons" },
        t.status !== "resolved" && h("button", { class: "btn good", onclick: () => resolveDialog(t, refresh, null, unsaved) }, "סימון כנפתרה"),
        t.status !== "escalated" && h("button", { class: "btn warn", onclick: () => escalateDialog(t, refresh) }, "העברה לדרג 2"))),
    t.escalation && h("div", { class: "notice warn" },
      h("strong", {}, `הועברה לדרג 2 · ${L.reason[t.escalation.reason]}`),
      t.escalation.note && h("p", { class: "prose", dir: "auto" }, t.escalation.note),
      h("small", { class: "muted" }, fmtTime(t.escalation.at))),
    metaNotice(),
    complaintBox(t, refresh),
    t.category === "clinical_question" && h("p", { class: "notice warn" }, "שאלה קלינית לא נענית על ידי התמיכה. מעבירים לרופא המטפל."),
    t.status === "resolved" && resolutionNotice(t, refresh),
    h("div", { class: "ticket-layout" },
      h("div", { class: "area-details" }, details),
      h("div", { class: "col area-main" },
        // who opened it, above the tabs (on a phone, above the details panel too: style.css)
        requesterCard(t, patch),
        tabs.nodes)));
  if (keepScroll) window.scrollTo(0, y);
}


// ---------- possible regulatory complaints (backend app/complaints.py, decision 18) ----------
// The model says whether the ticket alleges a fault in ArteriQ and what happened to the patient; the server's code
// turns that into a level. Only a Tier 2 agent decides whether it is a complaint and whether it must be reported,
// with a reason. The flag is a suggestion and never the decision.
const COMPLAINT_LEVEL = { possible_complaint: "תלונה אפשרית", potentially_reportable: "ייתכן אירוע מדווח" };
const COMPLAINT_DECISION = { complaint_reportable: "תלונה, נדרש דיווח לרגולטור", complaint_not_reportable: "תלונה, לא נדרש דיווח",
  not_complaint: "לא תלונה" };
const PATIENT_IMPACT = { none: "לא צוין מטופל", delay: "עיכוב בטיפול במטופל", possible_harm: "ייתכן נזק למטופל",
  reported_harm: "דווח על נזק למטופל" };
const COMPLAINT_FILTER = { awaiting: "ממתינות להחלטת תלונה", flagged: "סומנו כתלונה אפשרית", reportable: "הוחלט: נדרש דיווח",
  decided: "יש החלטת תלונה" };
const MIN_COMPLAINT_RATIONALE = 20;  // same as the server (app/complaints.py)
const complaintFlagged = (t) => !!(t.complaint_ai && t.complaint_ai.level && t.complaint_ai.level !== "none");
const lastComplaintDecision = (t) => { const d = t.complaint_decisions || []; return d.length ? d[d.length - 1] : null; };
const tier2Agents = () => state.agents.filter((a) => a.tier === 2 && a.active !== false);

// In the inbox: the rows the server marks "awaiting" (flagged, no decision yet) or "reportable".
function complaintRowBadge(t) {
  if (t.complaint === "awaiting") return h("span", { class: "badge complaint", title: "סומנה כתלונה אפשרית וממתינה להחלטה של דרג 2" }, "תלונה לבדיקה");
  if (t.complaint === "reportable") return h("span", { class: "badge complaint decided", title: COMPLAINT_DECISION.complaint_reportable }, "לדיווח");
  return null;
}

// On the ticket page, above everything: what the system saw, and the decisions people recorded.
function complaintBox(t, refresh) {
  const flagged = complaintFlagged(t);
  const decisions = t.complaint_decisions || [];
  if (!flagged && !decisions.length) return null;
  const c = t.complaint_ai || {};
  const last = lastComplaintDecision(t);
  const head = last
    ? `החלטה: ${COMPLAINT_DECISION[last.decision] || last.decision}`
    : "ממתינה להחלטה של נציג/ת דרג 2";
  return h("section", { class: `notice complaint-box${last ? " decided" : ""}` },
    h("div", { class: "resolution-head" },
      h("div", {},
        flagged && h("span", { class: "badge complaint" }, COMPLAINT_LEVEL[c.level] || c.level), " ",
        h("strong", {}, head)),
      !t.demo && h("button", { class: "btn small", onclick: () => complaintDialog(t, refresh) }, last ? "עדכון ההחלטה" : "תיעוד החלטה")),
    flagged && h("div", { class: "complaint-why small" },
      h("p", {}, `מה המערכת זיהתה: ${!c.alleges_deficiency ? "מילים שמחייבות בדיקה של אדם"
        : c.clinical_data_affected ? "תקלה במוצר שפגעה בנתונים קליניים (תמונות, מדידות, דוח או זיהוי המטופל)"
        : "תקלה או ליקוי במוצר"}`
        + ` · ${PATIENT_IMPACT[c.patient_impact] || PATIENT_IMPACT.none}`),
      c.evidence && h("blockquote", { class: "prose", dir: "auto" }, c.evidence),
      c.warning_words && c.warning_words.length > 0 && h("p", { class: "muted" }, `מילים שזוהו: ${c.warning_words.join(", ")}`)),
    !last && h("p", { class: "muted small" }, "הסימון הוא הצעה של המערכת. נציג/ת דרג 2 מחליט/ה אם זו תלונה ואם נדרש דיווח, ומתעד/ת נימוק. "
      + "אי אפשר לסגור את הפנייה לפני כן."),
    decisions.length > 0 && h("ol", { class: "complaint-history small" }, decisions.slice().reverse().map((d) => h("li", {},
      h("strong", {}, COMPLAINT_DECISION[d.decision] || d.decision),
      h("span", { class: "muted" }, ` · ${agentName(d.by)} · ${fmtTime(d.at)}`),
      h("p", { class: "prose", dir: "auto" }, d.rationale)))));
}

// Under the ticket text, when the system raised nothing: a person can still record a complaint.
function complaintLink(t, refresh) {
  if (t.demo || complaintFlagged(t) || (t.complaint_decisions || []).length) return null;
  return h("p", { class: "complaint-link small" },
    h("button", { class: "link", type: "button", onclick: () => complaintDialog(t, refresh) }, "יש כאן תלונה על המוצר? תיעוד החלטה"));
}

function complaintDialog(t, done) {
  const tier2 = tier2Agents();
  const keep = tier2.some((a) => a.id === t.assigned_to) ? t.assigned_to : "";
  const by = h("select", {}, h("option", { value: "", disabled: true, selected: !keep }, "בחירת נציג/ה"),
    tier2.map((a) => h("option", { value: a.id, selected: a.id === keep }, a.name)));
  const last = lastComplaintDecision(t);
  const choice = { value: "" };
  const radios = Object.entries(COMPLAINT_DECISION).map(([v, txt]) => h("label", { class: "radio" },
    h("input", { type: "radio", name: "complaint-decision", value: v, onchange: () => { choice.value = v; err.textContent = ""; } }), " ", txt));
  const text = h("textarea", { rows: 4, dir: "auto", maxlength: 2000,
    placeholder: "למה: מה נבדק, למשל אם הבעיה במוצר או בהגדרה באתר, ואם הייתה או יכלה להיות השפעה על מטופל." });
  const count = h("span", { class: "muted small" });
  const err = h("p", { class: "field-error", role: "alert" });
  const upd = () => { const n = text.value.trim().length; count.textContent = n < MIN_COMPLAINT_RATIONALE ? `עוד ${MIN_COMPLAINT_RATIONALE - n} תווים לפחות` : ""; };
  text.addEventListener("input", () => { syncDir(text); upd(); err.textContent = ""; });
  upd();
  const btn = h("button", { class: "btn primary" }, "שמירת ההחלטה");
  btn.addEventListener("click", async () => {
    if (!by.value) { err.textContent = "צריך לבחור מי מחליט/ה (נציג/ת דרג 2)"; by.focus(); return; }
    if (!choice.value) { err.textContent = "צריך לבחור החלטה"; return; }
    if (text.value.trim().length < MIN_COMPLAINT_RATIONALE) {
      err.textContent = `צריך נימוק (לפחות ${MIN_COMPLAINT_RATIONALE} תווים)`; text.focus(); return;
    }
    btn.disabled = true;
    try {
      await api(`/tickets/${encodeURIComponent(t.id)}/complaint-decision`, { method: "POST",
        body: { decision: choice.value, rationale: text.value.trim(), by: by.value } });
      m.done(); toast("ההחלטה נשמרה בפנייה"); done();
    } catch (e) { err.textContent = e.message; btn.disabled = false; }
  });
  const m = modal(last ? `עדכון החלטת התלונה ב-${t.id}` : `החלטת תלונה ב-${t.id}`, [
    h("p", { class: "muted small" }, "רק נציג/ת דרג 2 מתעד/ת את ההחלטה. ההחלטה נשמרת בפנייה ולא נמחקת, ועדכון מוסיף החלטה חדשה."),
    tier2.length ? h("label", {}, "מי מחליט/ה", by) : h("p", { class: "notice warn small" }, "אין נציגים פעילים בדרג 2. אפשר להוסיף בהגדרות."),
    h("fieldset", { class: "radios" }, h("legend", {}, "ההחלטה"), radios),
    h("label", {}, "נימוק", text, count),
    err,
    h("div", { class: "modal-actions" }, h("button", { class: "btn", onclick: () => m.close() }, "ביטול"), tier2.length && btn),
  ]);
}

// Closing a flagged ticket before the decision: say why, and offer the decision form instead.
function complaintBlocksClose(t, done, cancelled) {
  const m = modal(`סגירת ${t.id}`, [
    h("p", {}, "הפנייה סומנה כ", h("strong", {}, COMPLAINT_LEVEL[t.complaint_ai.level] || "תלונה אפשרית"),
      ". לפני הסגירה נציג/ת דרג 2 צריך/ה לתעד אם זו תלונה ואם נדרש דיווח לרגולטור."),
    h("div", { class: "modal-actions" },
      h("button", { class: "btn", onclick: () => m.close() }, "ביטול"),
      h("button", { class: "btn primary", onclick: () => { m.done(); if (cancelled) cancelled(); complaintDialog(t, done); } }, "תיעוד החלטה")),
  ], cancelled);
}

// The dashboard card. Numbers count tickets opened in the range; each one opens the inbox on its tickets.
function complaintCard(c, card) {
  if (!c) return null;
  const tile = (n, label, params, cls = "") => params && n
    ? h("button", { class: `ai-tile ${cls}`, onclick: () => drill(params) }, h("strong", {}, n), h("span", {}, label))
    : h("div", { class: `ai-tile ${cls}` }, h("strong", {}, n), h("span", {}, label));
  return card("תלונות אפשריות", "סימון של המערכת והחלטה של דרג 2",
    h("div", { class: "ai-tiles" },
      tile(c.flagged, "סומנו כתלונה אפשרית", c.drill_flagged),
      tile(c.awaiting, "ממתינות להחלטה של דרג 2", c.drill_awaiting, c.awaiting ? "warn" : ""),
      tile(c.reportable, "הוחלט שנדרש דיווח", c.drill_reportable),
      tile(pct(c.confirmed_pct), `מהסימונים אושרו כתלונה, מתוך ${c.decided_flagged} שהוחלטו`, null)),
    h("p", { class: "muted small routing-note" },
      `תלונות שהמערכת לא סימנה ונציג/ה תיעד/ה: ${c.missed}. מספר גבוה כאן אומר שהסימון מפספס.`));
}


// ---------- attachments (backend app/attachments.py) ----------
// Pictures show as thumbnails, other files as a row to download. The server checks every file again; these checks
// only save the agent a wasted upload. Files are never sent to the model.
const FILE_MAX = 10 * 1024 * 1024;
const FILES_PER_TICKET = 10;
const FILE_EXTS = ["png", "jpg", "jpeg", "gif", "webp", "pdf", "docx", "xlsx", "pptx", "txt", "log", "csv", "zip", "mp4"];
const FILE_ACCEPT = FILE_EXTS.map((x) => `.${x}`).join(",");
const FILE_KIND_ICON = { image: "🖼", pdf: "📄", office: "📝", text: "📃", zip: "🗜", video: "🎞" };
const fileExt = (name) => (name.includes(".") ? name.split(".").pop().toLowerCase() : "");
const fileUrl = (tid, a, download = false) =>
  `${API}/tickets/${encodeURIComponent(tid)}/attachments/${a.id}${download ? "?download=1" : ""}`;

function fmtSize(n) {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${Math.round(n / 1024)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

// Why a picked file can't go up, or "" when it can.
function fileProblem(file) {
  if (!FILE_EXTS.includes(fileExt(file.name))) return "סוג קובץ שלא נתמך";
  if (file.size === 0) return "הקובץ ריק";
  if (file.size > FILE_MAX) return "גדול מ-10MB";
  return "";
}

// Sends the files one by one. Returns the names that failed with the server's reason.
async function uploadFiles(tid, files, by, onStep = () => {}) {
  const failed = [];
  for (const [i, file] of files.entries()) {
    onStep(i, file);
    try {
      await api(`/tickets/${encodeURIComponent(tid)}/attachments?${new URLSearchParams({ name: file.name, by })}`,
        { method: "POST", file });
    } catch (e) { failed.push(`${file.name}: ${e.message}`); }
  }
  return failed;
}

// A list of picked files with a remove button each, for the new-ticket form.
function filePicker() {
  const picked = [];
  const input = h("input", { type: "file", multiple: true, accept: FILE_ACCEPT, hidden: true });
  const list = h("ul", { class: "file-list" });
  const render = () => mount(list, picked.map((f, i) => h("li", { class: "file-item" },
    h("span", { class: "file-ico", "aria-hidden": "true" }, "📎"),
    h("span", { class: "file-name", dir: "auto" }, f.name),
    h("span", { class: "muted small" }, fmtSize(f.size)),
    h("button", { class: "chip-x", type: "button", "aria-label": `הסרת ${f.name}`,
      onclick: () => { picked.splice(i, 1); render(); } }, "✕"))));
  input.addEventListener("change", () => {
    const bad = [];
    for (const f of input.files) {
      const why = fileProblem(f);
      if (why) bad.push(`${f.name}: ${why}`);
      else if (picked.length >= FILES_PER_TICKET) bad.push(`${f.name}: עד ${FILES_PER_TICKET} קבצים לפנייה`);
      else picked.push(f);
    }
    input.value = "";
    render();
    if (bad.length) toast(bad.join(" · "), "err");
  });
  const el = h("div", { class: "file-picker" },
    h("div", { class: "file-picker-head" },
      h("button", { class: "btn", type: "button", onclick: () => input.click() }, "📎 צירוף קבצים"),
      h("small", { class: "muted" }, "צילומי מסך, לוגים, PDF, Office, ZIP או וידאו. עד 10MB לקובץ.")),
    h("p", { class: "muted small" }, "לא לצרף קבצים עם פרטי מטופלים."),
    input, list);
  return { el, files: () => picked.slice() };
}

// The files on a ticket page: thumbnails for pictures, rows for the rest, add and remove.
function attachmentsBox(t, refresh) {
  const files = t.attachments || [];
  const input = h("input", { type: "file", multiple: true, accept: FILE_ACCEPT, hidden: true });
  const addBtn = h("button", { class: "btn small", type: "button", onclick: () => input.click(),
    disabled: files.length >= FILES_PER_TICKET }, "📎 צירוף קובץ");
  // the agent this browser opens tickets as; the server falls back to the handler when it is empty
  const saved = localStorage.getItem("agent") || "";
  const by = state.agents.some((x) => x.id === saved && x.active !== false) ? saved : "";
  input.addEventListener("change", async () => {
    const chosen = [...input.files];
    input.value = "";
    const room = FILES_PER_TICKET - files.length;
    const bad = chosen.map((f) => fileProblem(f) && `${f.name}: ${fileProblem(f)}`).filter(Boolean);
    const ok = chosen.filter((f) => !fileProblem(f)).slice(0, room);
    if (chosen.filter((f) => !fileProblem(f)).length > room) bad.push(`עד ${FILES_PER_TICKET} קבצים לפנייה`);
    if (!ok.length) { if (bad.length) toast(bad.join(" · "), "err"); return; }
    addBtn.disabled = true;
    const failed = await uploadFiles(t.id, ok, by,
      (i) => { addBtn.textContent = `מעלה ${i + 1} מתוך ${ok.length}...`; });
    const all = [...bad, ...failed];
    if (all.length) toast(all.join(" · "), "err");
    else toast(ok.length > 1 ? `${ok.length} קבצים צורפו` : "הקובץ צורף");
    refresh();
  });
  const remove = async (a) => {
    if (!confirm(`למחוק את ${a.name}?`)) return;
    try {
      await api(`/tickets/${encodeURIComponent(t.id)}/attachments/${a.id}?${new URLSearchParams({ by })}`, { method: "DELETE" });
      toast("הקובץ נמחק"); refresh();
    } catch (e) { toast(e.message, "err"); }
  };
  const meta = (a) => `${fmtSize(a.size)} · ${a.by ? agentName(a.by) + " · " : ""}${fmtTime(a.at)}`;
  const images = files.filter((a) => a.kind === "image");
  const others = files.filter((a) => a.kind !== "image");
  return h("div", { class: "attachments" },
    h("div", { class: "attachments-head" },
      h("span", { class: "muted small" }, files.length ? `קבצים מצורפים (${files.length})` : "אין קבצים מצורפים"),
      addBtn, input),
    images.length > 0 && h("div", { class: "thumbs" }, images.map((a) => h("figure", { class: "thumb" },
      h("a", { href: fileUrl(t.id, a), target: "_blank", rel: "noopener noreferrer", title: a.name },
        h("img", { src: fileUrl(t.id, a), alt: a.name, loading: "lazy" })),
      h("figcaption", { class: "small" },
        h("span", { class: "file-name", dir: "auto", title: meta(a) }, a.name),
        h("a", { class: "icon-link", href: fileUrl(t.id, a, true), "aria-label": `הורדת ${a.name}`, title: "הורדה" }, "⤓"),
        h("button", { class: "chip-x", type: "button", "aria-label": `מחיקת ${a.name}`, title: "מחיקה",
          onclick: () => remove(a) }, "✕"))))),
    others.length > 0 && h("ul", { class: "file-list" }, others.map((a) => h("li", { class: "file-item" },
      h("span", { class: "file-ico", "aria-hidden": "true" }, FILE_KIND_ICON[a.kind] || "📎"),
      h("a", { class: "file-name", href: fileUrl(t.id, a, true), dir: "auto" }, a.name),
      h("span", { class: "muted small" }, meta(a)),
      h("button", { class: "chip-x", type: "button", "aria-label": `מחיקת ${a.name}`, title: "מחיקה",
        onclick: () => remove(a) }, "✕")))));
}

// ---------- SLA on the ticket (backend app/sla.py ticket_clock) ----------

// 200 -> "3 שע' 20 דק'", 3000 -> "2 ימים 2 שע'"
function fmtSpan(m) {
  m = Math.max(0, Math.round(m));
  if (m < 60) return `${m} דק'`;
  const d = Math.floor(m / 1440), hrs = Math.floor((m % 1440) / 60), min = m % 60;
  const hw = hrs === 1 ? "שעה" : hrs === 2 ? "שעתיים" : `${hrs} שע'`;
  if (d) return `${d === 1 ? "יום" : d === 2 ? "יומיים" : `${d} ימים`}${hrs ? ` ו${hw}` : ""}`;
  return `${hw}${min ? ` ו-${min} דק'` : ""}`;
}

const SLA_PART = { response: "תגובה ראשונה", resolution: "פתרון" };

// What the clock says now, in one line, and how worried to be: ok, soon (under a quarter left), over, paused, done.
function slaLine(sla) {
  if (!sla) return null;
  if (!sla.next) return sla.overall === "breached"
    ? { tone: "over", text: "נפתרה מעבר ליעד ה-SLA" } : { tone: "done", text: "נפתרה בתוך יעד ה-SLA" };
  const part = sla[sla.next];
  const left = sla.left_min;
  if (left < 0) return { tone: "over", part: SLA_PART[sla.next], text: `חריגה של ${fmtSpan(-left)}` };
  if (sla.paused) return { tone: "paused", part: SLA_PART[sla.next], text: `השעון עצור, נותרו ${fmtSpan(left)}` };
  return { tone: left < part.target_min / 4 ? "soon" : "ok", part: SLA_PART[sla.next], text: `נותרו ${fmtSpan(left)}` };
}

function slaBox(t) {
  const line = slaLine(t.sla);
  if (!line) return h("div", { class: "sla-box none" }, h("span", { class: "muted small" }, "יעד SLA ייקבע אחרי הסיווג לפי הדחיפות"));
  const row = (key) => {
    const p = t.sla[key];
    const state = p.state === "met" ? "עמדה ביעד" : p.state === "breached" ? (p.left_min == null ? "חרגה" : "בחריגה") : "בזמן";
    return h("div", { class: `sla-part ${p.state}` },
      h("span", {}, SLA_PART[key]),
      h("span", { class: "muted small" }, `יעד ${fmtSpan(p.target_min)} · ${state}`));
  };
  return h("div", { class: `sla-box tone-${line.tone}` },
    h("div", { class: "sla-now" },
      h("span", { class: "sla-label small" }, line.part ? `SLA · ${line.part}` : "SLA"),
      h("strong", {}, line.text)),
    t.sla.paused && line.tone !== "over" && h("p", { class: "small muted" }, "הפנייה ממתינה ללקוח, והזמן הזה לא נספר."),
    h("div", { class: "sla-parts" }, row("response"), row("resolution")));
}

// Small badge for an inbox row: only open tickets, only when there's something to say.
function slaBadge(t) {
  const line = slaLine(t.sla);
  if (!line || !t.sla.next || t.status === "resolved") return null;
  // one unit only, so the badge fits a table cell: 45 דק', 3 שע', 2 ימים
  // Hebrew says one and two hours or days as words (שעה, שעתיים, יום, יומיים), not as "1 שע'".
  const m = Math.abs(t.sla.left_min);
  const unit = (n, one, two, many) => (n === 1 ? one : n === 2 ? two : `${n} ${many}`);
  const rough = m < 60 ? unit(m, "דקה", "2 דק'", "דק'")
    : m < 1440 ? unit(Math.floor(m / 60), "שעה", "שעתיים", "שע'")
    : unit(Math.floor(m / 1440), "יום", "יומיים", "ימים");
  const short = line.tone === "over" ? `חריגה ${rough}` : line.tone === "paused" ? "⏸ עצור" : `נותרו ${rough}`;
  return h("span", { class: `badge sla tone-${line.tone}`, title: `SLA ${line.part}: ${line.text}` }, short);
}

// ---------- activity: work notes and history in one stream ----------

const ACTIVITY_TABS = { all: "הכל", notes: "הערות", history: "היסטוריה" };

// Notes and history in one list, newest first; consecutive re-analyses fold into one line.
// The ticket page's "פעילות" tab counts the same list, so its number matches the inner "הכל" count.
function activityStream(t) {
  const items = [
    ...(t.notes || []).map((n) => ({ note: true, at: n.at, by: n.by, text: n.text, kind: n.kind })),
    ...(t.events || []).map((ev) => ({ note: false, at: ev.at, text: ev, type: ev.type })),
  ].sort((a, b) => new Date(b.at) - new Date(a.at));
  const stream = [];
  for (const it of items) {
    const prev = stream[stream.length - 1];
    if (prev && !it.note && !prev.note && it.type === "analyzed" && prev.type === "analyzed") { prev.count += 1; continue; }
    stream.push({ ...it, count: 1 });
  }
  return stream;
}

function activityCard(t, refresh) {
  // starts on the handler (else the opener) only while active: the server takes notes only from active agents
  const who = activeAgentOr(t.assigned_to || t.opened_by);
  const by = h("select", { "aria-label": "נכתבה על ידי" },
    h("option", { value: "", disabled: true, selected: !who }, "בחירת נציג/ה"),
    Object.entries(agentOptions()).map(([v, txt]) => h("option", { value: v, selected: v === who }, txt)));
  const text = h("textarea", { rows: 3, dir: "auto", maxlength: 2000,
    placeholder: "הערה פנימית: מה נבדק, מה נוסה, מה הלקוח אמר. לא נשלחת ללקוח." });
  const btn = h("button", { class: "btn primary" }, "הוספת הערה");
  btn.addEventListener("click", async () => {
    if (!text.value.trim()) { text.focus(); return; }
    if (!by.value) { toast("מי כותב/ת את ההערה?", "err"); by.focus(); return; }
    btn.disabled = true;
    try {
      await api(`/tickets/${encodeURIComponent(t.id)}/notes`, { method: "POST", body: { by: by.value, text: text.value.trim() } });
      toast("ההערה נשמרה"); refresh();
    } catch (e) { toast(e.message, "err"); btn.disabled = false; }
  });

  const stream = activityStream(t);
  const counts = { all: stream.length, notes: stream.filter((x) => x.note).length, history: stream.filter((x) => !x.note).length };
  const list = h("ol", { class: "activity" });
  const tabs = h("div", { class: "seg", role: "tablist" });
  function show(tab) {
    state.activityTab = tab;
    mount(tabs, Object.entries(ACTIVITY_TABS).map(([k, label]) => h("button", {
      class: `seg-btn${k === tab ? " on" : ""}`, role: "tab", "aria-selected": k === tab ? "true" : "false",
      onclick: () => show(k) }, `${label} (${counts[k]})`)));
    const shown = stream.filter((x) => tab === "all" || (tab === "notes") === x.note);
    if (!shown.length) {
      mount(list, h("li", { class: "muted small empty-line" }, tab === "notes"
        ? "אין עדיין הערות. כאן מתעדים את שלבי הטיפול, כדי שמי שממשיך יראה מה כבר נעשה." : "אין עדיין אירועים."));
      return;
    }
    mount(list, shown.map((x) => x.note
      ? h("li", { class: `act note kind-${x.kind}` },
        h("div", { class: "note-meta small" },
          h("strong", {}, agentName(x.by)),
          h("span", { class: "badge internal" }, "הערה פנימית"),
          NOTE_KIND[x.kind] && h("span", { class: "badge note-kind" }, NOTE_KIND[x.kind]),
          h("span", { class: "muted" }, fmtTime(x.at))),
        h("p", { class: "prose", dir: "auto" }, x.text))
      : h("li", { class: `act event type-${x.type}` },
        h("span", {}, eventText(x.text), x.count > 1 && h("span", { class: "muted small" }, ` (נותחה ${x.count} פעמים, זו האחרונה)`)),
        h("small", { class: "muted" }, fmtTime(x.at)))));
  }
  show(state.activityTab || "all");
  return h("section", { class: "card activity-card" },
    h("div", { class: "card-head" }, h("h2", {}, "פעילות"), tabs),
    h("div", { class: "note-compose" }, text,
      h("div", { class: "editor-actions" }, h("label", { class: "inline small" }, "נכתבה על ידי ", by), btn)),
    list);
}

// ---------- similar tickets (backend app/similar.py) ----------
// Earlier real tickets about the same problem and what was done in them. Loaded after the ticket, so the ticket
// opens at once. Demo tickets are left out: their answers were written in advance.
const RESOLUTION_LABEL = {
  documented: "הפתרון שתועד בסגירה",
  resolved: "התשובה שנשלחה כשהפנייה נסגרה",
  agent: "תשובה שכתב/ה נציג/ה",
  draft: "טיוטה של ה-AI, עוד לא נשלחה",
  none: "אין עדיין תשובה",
};
const SIMILAR_EMPTY = {
  none: "לא נמצאו פניות דומות מספיק.",
  not_analyzed: "יופיעו אחרי שהפנייה תנותח.",
  unavailable: "החיפוש לא זמין כרגע (מכסת המודל). אפשר לנסות שוב בעוד דקה.",
  warming: "השרת עלה עכשיו ובונה את רשימת הפניות להשוואה. אפשר לנסות שוב בעוד דקה.",
  model_off: "דורש חיבור למודל.",
};

// ---------- reply templates on the ticket page ----------
const TEMPLATE_CODE_NOTE = {
  demo: "בפניית דמו התבנית מולאה בלי מודל: מה שבסוגריים מרובעים צריך להשלים ידנית.",
  model_off: "המודל לא מחובר, אז התבנית מולאה בלי מודל: מה שבסוגריים מרובעים צריך להשלים ידנית.",
  busy: "היו הרבה בקשות בדקה האחרונה, אז התבנית מולאה בלי מודל: מה שבסוגריים מרובעים צריך להשלים ידנית.",
  model_error: "המודל לא זמין כרגע, אז התבנית מולאה בלי מודל: מה שבסוגריים מרובעים צריך להשלים ידנית.",
  model_bad: "התשובה של המודל לא עברה את הבדיקה, אז התבנית מולאה בלי מודל: מה שבסוגריים מרובעים צריך להשלים ידנית.",
};

// The picker shows the body on one flowing line: its line breaks would use up the preview
// with the greeting alone.
function previewText(body) {
  const flat = body.replace(/\s+/g, " ").trim();
  return flat.length > 140 ? flat.slice(0, 139) + "…" : flat;
}

async function templateDialog(t, onPick) {
  const root = document.getElementById("modal-root");
  const close = () => root.replaceChildren();
  const list = h("div", { class: "template-pick" }, loading());
  mount(root, h("div", { class: "overlay", onclick: (e) => { if (e.target === e.currentTarget) close(); } },
    h("div", { class: "modal", role: "dialog", "aria-modal": "true", "aria-label": "הכנסת תבנית" },
      h("div", { class: "modal-head" }, h("h3", {}, "הכנסת תבנית"),
        h("button", { type: "button", class: "icon-btn", onclick: close, "aria-label": "סגירה" }, "✕")),
      h("div", { class: "modal-body" },
        h("p", { class: "muted small" }, t.demo || !state.modelConnected
          ? "התבנית תמולא בלי מודל: מה שהשרת לא יודע יופיע בסוגריים מרובעים להשלמה. היא תחליף את הטיוטה בעורך, ואפשר להחזיר את הקודמת."
          : "המודל ממלא את שם הפונה, הנציג/ה, הגרסה ומספר הפנייה, ושלבים רק מהמקורות של הפנייה. התבנית תחליף את הטיוטה בעורך, ואפשר להחזיר את הקודמת."),
        list))));
  let items;
  try { items = (await api("/templates")).filter((x) => x.active); }
  catch (e) { mount(list, errorBox(e)); return; }
  if (!items.length) { mount(list, h("p", { class: "muted" }, "אין תבניות פעילות. אפשר להוסיף בניהול > תבניות.")); return; }
  // the ticket's language first; a template in the other language is translated when the model fills it
  items.sort((a, b) => (a.language !== t.language) - (b.language !== t.language));
  mount(list, items.map((x) => h("button", { class: "template-option", type: "button", onclick: async (e) => {
    const btn = e.currentTarget;
    list.querySelectorAll("button").forEach((b) => { b.disabled = true; });
    btn.classList.add("busy");
    btn.querySelector(".template-meta").textContent = "ממלא את התבנית...";
    try {
      const out = await api(`/tickets/${encodeURIComponent(t.id)}/templates/${encodeURIComponent(x.id)}/fill`, { method: "POST" });
      close();
      onPick(out, x);
    } catch (err) {
      toast(err.message, "err");
      list.querySelectorAll("button").forEach((b) => { b.disabled = false; });
      btn.classList.remove("busy");
      btn.querySelector(".template-meta").textContent = templateMeta(x, t);
    }
  } },
    h("strong", { dir: "auto" }, x.title),
    h("span", { class: "muted small template-meta" }, templateMeta(x, t)),
    h("span", { class: "template-preview", dir: "auto" }, previewText(x.body)))));
}

function templateMeta(x, t) {
  const lang = x.language === "he" ? "עברית" : "English";
  return x.language === t.language || t.demo || !state.modelConnected ? lang : `${lang} · יתורגם לשפת הפנייה`;
}

function similarCard(t, onUse, onCount) {
  if (t.demo) return null;
  const list = h("div", { class: "similar-list" }, loading());
  const card = h("section", { class: "card similar-card" },
    h("div", { class: "card-head" }, h("h2", {}, "פניות דומות"), h("span", { class: "badge ai" }, "AI")),
    h("p", { class: "muted small" }, "פניות אחרות על אותה בעיה, לפי משמעות ולא לפי מילים, גם בין עברית לאנגלית."),
    list);
  const load = async () => {
    try {
      const d = await api(`/tickets/${encodeURIComponent(t.id)}/similar`);
      if (onCount) onCount(d.items.length);
      if (!d.items.length) {
        mount(list, h("p", { class: "muted small" }, SIMILAR_EMPTY[d.reason] || SIMILAR_EMPTY.none),
          (d.reason === "unavailable" || d.reason === "warming") && h("button", { class: "btn small", onclick: () => { mount(list, loading()); load(); } }, "ניסיון נוסף"));
        return;
      }
      mount(list, d.items.map((x) => similarItem(x, onUse)));
    } catch (e) {
      list.replaceChildren(errorBox(e, load));
    }
  };
  load();
  return card;
}

function similarItem(x, onUse) {
  const r = x.resolution;
  return h("article", { class: `similar-item res-${r.kind}` },
    h("a", { class: "similar-head", href: `#/ticket/${x.id}` },
      h("span", { class: "tid" }, x.id),
      h("span", { class: "subject", dir: "auto" }, x.subject),
      h("span", { class: "sim-score", title: "מידת הדמיון בין הפניות" }, `${Math.round(x.score * 100)}% דמיון`)),
    h("div", { class: "row-meta" },
      badge("status", x.status),
      x.category && badge("category", x.category),
      x.product_version && h("span", { class: "muted small", dir: "ltr" }, x.product_version),
      h("span", { class: "muted small" }, timeAgo(x.created_at)),
      x.helpful === true && h("span", { class: "muted small" }, "· סומנה \"עזרה\""),
      x.helpful === false && h("span", { class: "muted small" }, "· סומנה \"לא עזרה\"")),
    h("div", { class: "similar-res" },
      h("span", { class: "res-label" }, RESOLUTION_LABEL[r.kind] || "",
        r.kind === "documented" && r.code && ` · ${resolutionLabel(r.code)}`),
      r.text && h("p", { class: "small prose", dir: "auto" }, r.text),
      (x.sources.length > 0 || (r.text && onUse)) && h("div", { class: "similar-actions" },
        x.sources.map((s) => h("button", { class: "cite", type: "button", onclick: () => openPage(s.doc_id || docIdOf(s.doc), s.page, []),
          title: s.section || "" }, h("span", { dir: "auto" }, s.section || s.doc), ` · עמ' ${s.page}`)),
        r.text && onUse && h("button", { class: "btn small", type: "button", onclick: async () => {
          try {
            const full = await api(`/tickets/${encodeURIComponent(x.id)}`);
            onUse(full.answer || r.text);
          } catch (e) { toast(e.message, "err"); }
        } }, "שימוש בתשובה ללקוח"))));
}


// ---------- Hebrew customer guides for the sections the answer cites ----------
// The answer itself always comes from the English documents. When a cited section has a Hebrew customer
// guide (data/manuals/catalog.json "covers"), the agent can open it or copy its link for the customer.

// Patient details found in the ticket and hidden before the text went to the model (backend app/phi.py).
// The ticket keeps what the customer wrote; only kinds and counts are shown here, the model's copy on request.
function privacyBox(p) {
  if (!p || !p.found || !p.found.length) return null;
  const parts = p.found.map((f) => (f.count > 1 ? `${f.label} (${f.count})` : f.label)).join(", ");
  return h("details", { class: "privacy" },
    h("summary", {}, h("span", { class: "badge privacy-badge" }, "פרטי מטופל הוסתרו"), " ",
      h("span", { class: "muted small" }, `לפני השליחה למודל הוסתרו: ${parts}`)),
    h("p", { class: "muted small" }, "הפנייה נשמרת כפי שנכתבה. זה הטקסט שהמודל קיבל. ההסתרה נעשית לפי כללים ויכולה לפספס פרט שנכתב בצורה לא רגילה."),
    h("p", { class: "ticket-text prose small model-copy", dir: "auto" }, p.model_text));
}

function customerDocsBox(docs) {
  if (!docs || !docs.length) return null;
  return h("div", { class: "customer-docs" },
    h("span", { class: "muted small" }, "מסמך ללקוח בעברית:"),
    docs.map((d) => h("div", { class: "customer-doc" },
      h("a", { class: "btn small", href: d.pdf, target: "_blank", rel: "noopener" }, `📄 ${d.title}`),
      h("button", { class: "btn small", type: "button", onclick: async () => {
        try { await navigator.clipboard.writeText(absUrl(d.pdf)); toast("הקישור למסמך הועתק"); } catch { toast("ההעתקה לא הצליחה", "err"); }
      } }, "העתקת קישור"))));
}


// ---------- the draft answer: a read view built from the plain text ----------
// The model writes one paragraph with "(User and Service Guide, p. 15)" citations and inline "1. 2. 3." steps.
// For reading, each step goes on its own line and each citation becomes a small page chip. The saved and
// copied text stays exactly as written. Everything is built with h() (textContent), never innerHTML.

const CITE_RE = /\(([^()]*\b(?:p\.|page)\s?\d+[^()]*)\)/g;
// "User and Service Guide", "Release Notes 4.2", "IT and Network Deployment Guide", "Knowledge Articles"
const docIdOf = (name) => (/release/i.test(name || "") ? "release_notes"
  : /deployment|\bIT and network/i.test(name || "") ? "it_guide"
  : /knowledge articles?/i.test(name || "") ? "articles" : "guide");

function citeRefs(inner) {
  // "User and Service Guide, p. 15; Release Notes 4.2, p. 3" -> [{doc_id, page}]
  return inner.split(";").map((part) => {
    const m = part.match(/(?:p\.|page)\s?(\d+)/);
    return m && { doc_id: docIdOf(part), page: Number(m[1]) };
  }).filter(Boolean);
}

function answerSegments(text) {
  // Lines: real line breaks first, then a new line before each inline step number. A number counts as a step
  // only when it continues the count (1, 2, 3...), so "set it to 5. Then..." stays one sentence.
  const out = [];
  let next = 1;
  for (const line of String(text || "").split(/\n+/)) {
    let rest = line.trim();
    if (/^1\.\s/.test(rest)) next = 1;
    let current = null; // the step that the text being read belongs to
    while (rest) {
      const m = rest.match(new RegExp(`(^|\\s)${next}\\.\\s`));
      if (!m) { out.push({ step: current, text: rest }); break; }
      const head = rest.slice(0, m.index).trim();
      if (head) out.push({ step: current, text: head });
      rest = rest.slice(m.index + m[0].length);
      current = String(next);
      next += 1;
    }
  }
  return out.filter((p) => p.text);
}

function withCitations(text, terms) {
  // "...the catheter size (Guide, p. 15)." -> "...the catheter size. [p. 15]", so a lone full stop never wraps after the chip
  text = text.replace(new RegExp(`\\s*(${CITE_RE.source})([.,;:])`, "g"), "$3 $1");
  const out = [];
  let last = 0;
  for (const m of text.matchAll(CITE_RE)) {
    const refs = citeRefs(m[1]);
    if (!refs.length) continue;
    out.push(text.slice(last, m.index).replace(/\s+$/, ""));
    out.push(...refs.map((r) => h("button", { class: "cite", type: "button", dir: "rtl", title: "הצגת העמוד במדריך",
      onclick: () => openPage(r.doc_id, r.page, terms) }, `${r.doc_id === "guide" ? "מדריך" : docLabel(r.doc_id)} · עמ' ${r.page}`)));
    last = m.index + m[0].length;
  }
  out.push(text.slice(last));
  return out.filter((x) => x !== "");
}

function answerView(text, terms) {
  const segs = answerSegments(text);
  // Direction from the answer's own words: the page chips are Hebrew labels and would tip an English answer to RTL.
  const dir = bidiDir(String(text || "").replace(new RegExp(CITE_RE.source, "g"), " "));
  return h("div", { class: "answer-view prose", dir }, segs.map((sg) =>
    sg.step
      ? h("div", { class: "answer-step" }, h("span", { class: "step-num" }, sg.step), h("p", {}, ...withCitations(sg.text, terms)))
      : h("p", {}, ...withCitations(sg.text, terms))));
}

// ---------- history: Hebrew labels ----------

// Only the events the server writes with codes in them (analysis, a manual category or urgency change).
function eventText(ev) {
  const text = String(ev.text || "");
  if (!["analyzed", "category", "urgency"].includes(ev.type)) return text;
  return text.replace(/\b([a-z_]+)\b/g, (w) => L.category[w] || L.urgency[w] || w);
}

// ---------- product version (a pick from the settings list) ----------

// current: the ticket's version, kept as an option even if it was taken off the list since.
function versionSelect(current = "") {
  const list = [...state.versions];
  if (current && !list.includes(current)) list.push(current);
  list.sort(vcmp);
  return h("select", {},
    !current && h("option", { value: "", selected: true, disabled: true }, "בחירת גרסה"),
    list.slice().reverse().map((v) => h("option", { value: v, selected: v === current }, v)));
}

// ---------- requester details on the ticket page (view, edit) ----------

function requesterCard(t, patch) {
  const card = h("section", { class: "card requester-card" });
  const tel = (p) => "tel:" + p.replace(/[^0-9+]/g, "");
  const row = (label, value, href, none = "לא נמסר") => h("div", { class: "kv" }, h("span", { class: "muted" }, label),
    value ? (href ? h("a", { href, dir: "ltr" }, value) : h("span", { dir: "auto" }, value)) : h("span", { class: "muted" }, none));
  function show() {
    mount(card,
      h("div", { class: "card-head" }, h("h2", {}, "פרטי הפונה"), h("button", { class: "btn small", onclick: edit }, "עריכה")),
      h("div", { class: "kv-grid" },
        row("שם", t.requester),
        row("בית חולים / אתר", t.requester_site),
        row("גרסה מותקנת", t.product_version, null, "לא ידועה"),
        row("טלפון", t.requester_phone, t.requester_phone && tel(t.requester_phone)),
        row("מייל", t.requester_email, t.requester_email && `mailto:${t.requester_email}`)));
  }
  function edit() {
    const inp = (value, attrs) => h("input", { value: value || "", dir: "auto", ...attrs });
    const name = inp(t.requester, { type: "text", maxlength: 120 });
    const site = inp(t.requester_site, { type: "text", maxlength: 120 });
    const phone = inp(t.requester_phone, { type: "tel", maxlength: 30, dir: "ltr" });
    const email = inp(t.requester_email, { type: "email", maxlength: 254, dir: "ltr" });
    const version = versionSelect(t.product_version);
    const save = () => {
      const err = contactError(phone.value.trim(), email.value.trim());
      if (err) { toast(err, "err"); return; }
      const body = { requester: name.value, requester_site: site.value, requester_phone: phone.value.trim(),
        requester_email: email.value.trim() };
      // sent only when changed: a version taken off the list stays on the tickets that have it
      if (version.value && version.value !== t.product_version) body.product_version = version.value;
      // the draft was written for the old version (fixed in a later version, known issues)
      patch(body, body.product_version && t.analyzed_at && t.answer_by === "model"
        ? "הגרסה עודכנה. הטיוטה נכתבה לפי הגרסה הקודמת, ואפשר להריץ ניתוח מחדש."
        : "פרטי הפונה נשמרו");
    };
    mount(card, h("h2", {}, "פרטי הפונה"),
      h("div", { class: "fields" }, h("label", {}, "שם", name), h("label", {}, "בית חולים / אתר", site)),
      h("div", { class: "fields" }, h("label", {}, "גרסה מותקנת", version), h("span", {})),
      h("div", { class: "fields" }, h("label", {}, "טלפון", phone), h("label", {}, "מייל", email)),
      h("div", { class: "editor-actions" }, h("button", { class: "btn primary", onclick: save }, "שמירה"),
        h("button", { class: "btn", onclick: show }, "ביטול")));
    name.focus();
  }
  show();
  return card;
}

const ANSWER_STATUS = {
  partial: ["info", "המסמכים עונים רק על חלק מהפנייה. כדאי להשלים לפני שליחה."],
  not_in_docs: ["warn", "המדריכים לא עונים על הפנייה. מומלץ להעביר לדרג 2 ולא לנחש."],
  needs_more_info: ["info", "הפנייה לא מספיק מפורטת. הטיוטה מבקשת מהלקוח את הפרטים החסרים."],
};

// Plain text: the one escalate action lives in the ticket header. Demo answers already
// state their status in their own text, so the notice would only repeat it.
function answerStatusNotice(t) {
  const st = ANSWER_STATUS[t.answer_status];
  if (!st || t.demo) return null;
  return h("div", { class: `notice ${st[0]}` }, st[1]);
}

// ---------- resolution and work notes ----------

const resolutionLabel = (code) => state.resolutionCodes[code] || (code === "none" ? "לא תועד" : code);
const MIN_RESOLUTION = 10;  // same as the server (app/main.py)
const NOTE_KIND = { waiting: "מחכים מהלקוח", reopen: "נפתחה מחדש" };

function modal(title, body, onClose) {
  const root = document.getElementById("modal-root");
  const close = () => { root.replaceChildren(); if (onClose) onClose(); };
  mount(root, h("div", { class: "overlay", onclick: (e) => { if (e.target === e.currentTarget) close(); } },
    h("div", { class: "modal small", role: "dialog", "aria-modal": "true", "aria-label": title },
      h("div", { class: "modal-head" }, h("h3", {}, title), h("button", { class: "icon-btn", onclick: close, "aria-label": "סגירה" }, "✕")),
      h("div", { class: "modal-body form" }, ...body))));
  return { close, done: () => root.replaceChildren() };
}

// Close a ticket (or fix the documented resolution of a closed one): what fixed it, how, and who closed it.
// unsaved (ticket page): the answer box's unsaved text, or null. A close saves it with the same request, so the
// reply outcome is worked out from the draft as it stands, not from the last saved one.
function resolveDialog(t, done, cancelled, unsaved = null) {
  const editing = t.status === "resolved";
  if (!editing && complaintFlagged(t) && !lastComplaintDecision(t)) { complaintBlocksClose(t, done, cancelled); return; }
  const text = h("textarea", { rows: 5, dir: "auto", maxlength: 2000,
    placeholder: "מה תיקן את הבעיה, כך שנציג אחר יוכל לחזור על זה. למשל: הוגדר מחדש ה-AE Title בתחנה, הסדרה נשלחה שוב והגיעה." });
  text.value = t.resolution || ""; syncDir(text);
  const code = h("select", {}, h("option", { value: "", disabled: true, selected: !t.resolution_code }, "בחירת סוג פתרון"),
    Object.entries(state.resolutionCodes).map(([v, txt]) => h("option", { value: v, selected: v === t.resolution_code }, txt)));
  if (!t.resolution_code && t.category === "clinical_question") code.value = "referred";
  // A fix of a documented resolution keeps its recorded closer (sent again only if changed). A close starts on the
  // handler (else the opener) only while active: the server takes only active agents.
  const keep = editing ? t.resolved_by : "";
  const who = keep || activeAgentOr(t.assigned_to || t.opened_by);
  const by = h("select", {}, h("option", { value: "", disabled: true, selected: !who }, "בחירת נציג/ה"),
    Object.entries(agentOptions(keep)).map(([v, txt]) => h("option", { value: v, selected: v === who }, txt)));
  const err = h("p", { class: "field-error", role: "alert" });
  const count = h("span", { class: "muted small" });
  const upd = () => { const n = text.value.trim().length; count.textContent = n < MIN_RESOLUTION ? `עוד ${MIN_RESOLUTION - n} תווים לפחות` : ""; };
  text.addEventListener("input", () => { upd(); err.textContent = ""; });
  upd();
  const btn = h("button", { class: "btn good" }, editing ? "שמירת הפתרון" : "סגירת הפנייה");
  const submit = async () => {
    if (text.value.trim().length < MIN_RESOLUTION) { err.textContent = `צריך לתאר את הפתרון (לפחות ${MIN_RESOLUTION} תווים)`; text.focus(); return; }
    if (!code.value) { err.textContent = "צריך לבחור סוג פתרון"; code.focus(); return; }
    if (!editing && !by.value) { err.textContent = "צריך לבחור מי סגר/ה את הפנייה"; by.focus(); return; }
    btn.disabled = true;
    try {
      const body = { resolution: text.value.trim(), resolution_code: code.value };
      if (by.value && by.value !== t.resolved_by) body.resolved_by = by.value;
      if (!editing) {
        body.status = "resolved";
        const draft = unsaved ? unsaved() : null;
        if (draft !== null) body.answer = draft;
      }
      await api(`/tickets/${encodeURIComponent(t.id)}`, { method: "PATCH", body });
      m.done(); toast(editing ? "הפתרון עודכן" : "הפנייה נסגרה והפתרון נשמר"); done();
    } catch (e) { err.textContent = e.message; btn.disabled = false; }
  };
  btn.addEventListener("click", submit);
  const m = modal(editing ? `עריכת הפתרון של ${t.id}` : `סגירת ${t.id}`, [
    !editing && h("p", { class: "muted small" }, "הפתרון נשמר בפנייה ומופיע בפניות דומות בעתיד. הוא לא נשלח ללקוח."),
    !editing && unsaved && unsaved() !== null && h("p", { class: "notice info small" }, "בטיוטת התשובה יש שינויים שלא נשמרו. הם יישמרו יחד עם הסגירה."),
    h("label", {}, "מה היה הפתרון", text, count),
    h("label", {}, "סוג הפתרון", code),
    h("label", {}, "נסגרה על ידי", by),
    err,
    h("div", { class: "modal-actions" }, h("button", { class: "btn", onclick: () => m.close() }, "ביטול"), btn),
  ], cancelled);
  text.focus();
}

// A status change that can carry a short note: what the customer was asked for (pending), why it was reopened.
// The note is optional and becomes a work note.
function statusNoteDialog(t, to, label, placeholder, done, cancelled) {
  const note = h("textarea", { rows: 3, dir: "auto", maxlength: 2000, placeholder });
  const btn = h("button", { class: "btn primary" }, t.status === "resolved" ? "פתיחה מחדש" : "עדכון הסטטוס");
  btn.addEventListener("click", async () => {
    btn.disabled = true;
    try {
      await api(`/tickets/${encodeURIComponent(t.id)}`, { method: "PATCH", body: { status: to, status_note: note.value.trim() || null } });
      m.done(); toast(`סטטוס: ${L.status[to]}`); done();
    } catch (e) { toast(e.message, "err"); btn.disabled = false; }
  });
  const m = modal(`${t.id}: ${L.status[to]}`, [
    h("label", {}, h("span", {}, label, h("span", { class: "muted small" }, " (לא חובה, נשמר בהערות העבודה)")), note),
    h("div", { class: "modal-actions" }, h("button", { class: "btn", onclick: () => m.close() }, "ביטול"), btn),
  ], cancelled);
  note.focus();
}

function resolutionNotice(t, refresh) {
  const edit = h("button", { class: "btn small", onclick: () => resolveDialog(t, refresh) }, t.resolution_code ? "עריכה" : "תיעוד הפתרון");
  if (!t.resolution_code) {
    return h("div", { class: "notice resolution-box missing" },
      h("div", { class: "resolution-head" }, h("strong", {}, "נפתרה בלי פתרון מתועד"), edit),
      h("p", { class: "small" }, "הפנייה נסגרה לפני שתיעוד הפתרון היה חובה. אפשר להוסיף אותו עכשיו, והוא יופיע בפניות דומות."));
  }
  return h("div", { class: "notice resolution-box" },
    h("div", { class: "resolution-head" }, h("strong", {}, `הפתרון · ${resolutionLabel(t.resolution_code)}`), edit),
    h("p", { class: "prose", dir: "auto" }, t.resolution),
    h("small", { class: "muted" }, [t.resolved_by && `נסגרה על ידי ${agentName(t.resolved_by)}`, t.resolved_at && fmtTime(t.resolved_at)]
      .filter(Boolean).join(" · ")));
}

// cancelled: called when the dialog closes without an escalation (the status menu goes back).
function escalateDialog(t, done, cancelled) {
  const root = document.getElementById("modal-root");
  const close = () => { root.replaceChildren(); if (cancelled) cancelled(); };
  const reasonSel = h("select", {}, Object.entries(L.reason).map(([v, txt]) => h("option", { value: v }, txt)));
  if (t.escalation_suggested) reasonSel.value = t.escalation_suggested;
  else if (t.category === "clinical_question") reasonSel.value = "clinical";
  else if (!t.related.results.length) reasonSel.value = "not_in_docs";
  const note = h("textarea", { rows: 4, dir: "auto", placeholder: "מה כבר נבדק, ומה דרג 2 צריך לדעת" });
  const submit = async () => {
    try {
      await api(`/tickets/${t.id}/escalate`, { method: "POST", body: { reason: reasonSel.value, note: note.value } });
      root.replaceChildren(); toast("הפנייה הועברה לדרג 2"); done();
    } catch (e) { toast(e.message, "err"); }
  };
  mount(root, h("div", { class: "overlay", onclick: (e) => { if (e.target === e.currentTarget) close(); } },
    h("div", { class: "modal small", role: "dialog", "aria-modal": "true" },
      h("div", { class: "modal-head" }, h("h3", {}, `העברת ${t.id} לדרג 2`), h("button", { class: "icon-btn", onclick: close, "aria-label": "סגירה" }, "✕")),
      h("div", { class: "modal-body form" },
        h("label", {}, "סיבה", reasonSel),
        h("label", {}, "הערה לדרג 2", note),
        h("div", { class: "modal-actions" }, h("button", { class: "btn", onclick: close }, "ביטול"), h("button", { class: "btn warn", onclick: submit }, "העברה"))))));
  note.focus();
}

async function viewNew(root) {
  await ensureMeta();
  // Subject and description apart, as in any ticketing system. The subject is the ticket's title in the inbox.
  const subject = h("input", { type: "text", dir: "auto", required: true, minlength: 3, maxlength: 150,
    placeholder: "לדוגמה: תמונות מהאנגיו לא מגיעות ל-ArteriQ" });
  const text = h("textarea", { rows: 8, dir: "auto", required: true, minlength: 5, maxlength: 4000,
    placeholder: "מה קרה, ממתי, באיזה חדר או תחנה, ומה כבר נוסה. אפשר להדביק את מה שהלקוח כתב." });
  const files = filePicker();
  const requester = h("input", { type: "text", dir: "auto", maxlength: 120, required: true, placeholder: "שם מלא" });
  const site = h("input", { type: "text", dir: "auto", maxlength: 120, placeholder: "למשל: מרכז רפואי הדרים, צנתורים" });
  const phone = h("input", { type: "tel", maxlength: 30, dir: "ltr", placeholder: "03-000-1234" });
  const email = h("input", { type: "email", maxlength: 254, dir: "ltr", placeholder: "name@hospital.org" });
  const channel = h("select", {}, Object.entries(L.channel).map(([v, txt]) => h("option", { value: v, selected: v === "phone" }, txt)));
  // The version installed at the site. Filled in from the site's newest ticket until the agent picks one.
  const version = versionSelect("");
  version.required = true;
  const versionHint = h("small", { class: "muted" });
  let versionTouched = false;
  version.addEventListener("change", () => { versionTouched = true; versionHint.textContent = ""; });
  site.addEventListener("input", () => {
    if (versionTouched) return;
    const v = state.siteVersions[site.value.trim()];
    version.value = v && state.versions.includes(v) ? v : "";
    versionHint.textContent = version.value ? "לפי הפנייה האחרונה מבית החולים. כדאי לוודא מול הפונה." : "";
  });
  // No login: the agent picks their name once, the browser remembers it for the next ticket.
  const saved = localStorage.getItem("agent") || "";
  const lastAgent = state.agents.some((a) => a.id === saved && a.active !== false) ? saved : "";
  const openedBy = h("select", { required: true },
    h("option", { value: "", selected: !lastAgent, disabled: true }, "בחירת נציג/ה"),
    Object.entries(agentOptions()).map(([v, txt]) => h("option", { value: v, selected: v === lastAgent }, txt)));
  const assigned = h("select", {},
    h("option", { value: "" }, "לא משויכת"),
    Object.entries(agentOptions()).map(([v, txt]) => h("option", { value: v, selected: v === lastAgent }, txt)));
  let assignedTouched = false;
  assigned.addEventListener("change", () => { assignedTouched = true; });
  openedBy.addEventListener("change", () => { if (!assignedTouched) assigned.value = openedBy.value; });
  const suggest = h("div", {}, h("p", { class: "muted small" }, "תוך כדי הקלדה יופיעו כאן קטעים מהמאגר. אולי הפתרון כבר שם."));
  const counter = h("small", { class: "muted" }, "0 / 4000");
  const button = h("button", { class: "btn primary", type: "submit" }, "יצירת פנייה");

  text.addEventListener("input", () => { counter.textContent = `${text.value.length} / 4000`; });
  const searchKb = debounce(async () => {
    const q = `${subject.value} ${text.value}`.trim();
    if (q.length < 4) return;
    try { suggest.replaceChildren(kbResultsList(await api(`/kb/search?${new URLSearchParams({ q: q.slice(0, 300), limit: 4, mode: "keyword" })}`))); }
    catch { /* suggestions are optional */ }
  }, 500);
  subject.addEventListener("input", searchKb);
  text.addEventListener("input", searchKb);

  const form = h("form", { class: "card form", onsubmit: async (e) => {
    e.preventDefault();
    // checked in the order the fields appear: the requester first, then the ticket itself
    if (!requester.value.trim()) { toast("חסר שם הפונה", "err"); requester.focus(); return; }
    if (!phone.value.trim() && !email.value.trim()) { toast("צריך טלפון או מייל של הפונה", "err"); phone.focus(); return; }
    const err = contactError(phone.value.trim(), email.value.trim());
    if (err) { toast(err, "err"); return; }
    if (!version.value) { toast("איזו גרסה מותקנת אצל הפונה?", "err"); version.focus(); return; }
    if (subject.value.trim().length < 3) { toast("חסר נושא לפנייה", "err"); subject.focus(); return; }
    if (text.value.trim().length < 5) { toast("התיאור קצר מדי", "err"); text.focus(); return; }
    if (!openedBy.value) { toast("מי פותח/ת את הפנייה?", "err"); openedBy.focus(); return; }
    localStorage.setItem("agent", openedBy.value);
    button.disabled = true;
    if (state.modelConnected) button.textContent = "מסווג ומנסח טיוטה...";
    try {
      const t = await api("/tickets", { method: "POST", body: { subject: subject.value, text: text.value, requester: requester.value,
        requester_site: site.value, requester_phone: phone.value.trim(), requester_email: email.value.trim(),
        product_version: version.value, channel: channel.value, opened_by: openedBy.value, assigned_to: assigned.value } });
      // Files go up after the ticket exists, one by one; a file that fails doesn't undo the ticket.
      const picked = files.files();
      const failed = await uploadFiles(t.id, picked, openedBy.value,
        (i) => { button.textContent = `מעלה קובץ ${i + 1} מתוך ${picked.length}...`; });
      if (failed.length) toast(`פנייה ${t.id} נוצרה, אבל ${failed.length === 1 ? "קובץ אחד לא צורף" : `${failed.length} קבצים לא צורפו`}: ${failed.join(" · ")}`, "err");
      else toast(`פנייה ${t.id} נוצרה`);
      location.hash = `#/ticket/${t.id}`;
    } catch (err) { toast(err.message, "err"); button.disabled = false; button.textContent = "יצירת פנייה"; }
  } },
    // Who is calling comes first: the agent takes it down at the start of the call, before the story.
    h("fieldset", {}, h("legend", {}, "הפונה"),
      h("div", { class: "fields" }, h("label", {}, "שם *", requester), h("label", {}, "בית חולים / אתר", site)),
      h("div", { class: "fields" }, h("label", {}, "גרסת ArteriQ מותקנת *", version, versionHint), h("span", {})),
      h("div", { class: "fields" }, h("label", {}, "טלפון", phone), h("label", {}, "מייל", email)),
      h("p", { class: "muted small" }, "צריך לפחות טלפון או מייל, כדי שאפשר יהיה לחזור לפונה.")),
    h("label", { class: "main-field" }, "נושא *", subject),
    h("label", { class: "main-field" }, "תיאור הפנייה *", text, counter),
    files.el,
    h("div", { class: "fields three" }, h("label", {}, "ערוץ", channel), h("label", {}, "נפתחה על ידי *", openedBy),
      h("label", {}, "שיוך לנציג/ה", assigned)),
    h("div", { class: "editor-actions" }, button));

  mount(root,
    h("header", { class: "page-head" }, h("div", {}, h("h1", {}, "פנייה חדשה"), h("p", { class: "muted" }, "פרטי הפונה, נושא קצר, תיאור מלא, וקבצים אם יש."))),
    metaNotice(),
    h("div", { class: "ticket-grid" }, h("div", { class: "col" }, form),
      h("aside", { class: "col side" }, h("section", { class: "card" }, h("h2", {}, "אולי זה כבר במאגר"), suggest))));
  requester.focus();
}

async function viewKb(root, initialQuery = "") {
  const results = h("div", {});
  const docsEl = h("div", { class: "docs" }, loading());
  let lastQuery = "";
  // all / English / Hebrew / can go to a customer: filters both the search and the document list
  const FILTERS = { all: "הכל", en: "אנגלית", he: "עברית", customer: "אפשר לשלוח ללקוח" };
  let filter = "all";
  const filterBar = h("div", { class: "kb-filter", role: "group", "aria-label": "סינון לפי שפה" });
  const drawFilters = () => filterBar.replaceChildren(...Object.entries(FILTERS).map(([k, label]) =>
    h("button", { class: `btn small${filter === k ? " on" : ""}`, type: "button", "aria-pressed": filter === k,
      onclick: () => { filter = k; drawFilters(); drawDocs(); if (lastQuery) run(lastQuery); } }, label)));
  const input = h("input", { type: "search", class: "big-search", dir: "auto", value: initialQuery, autofocus: true,
    placeholder: "חיפוש במסמכים: קוד שגיאה, תקלה או נושא", oninput: debounce((e) => run(e.target.value), 350) });
  const chips = ["AQ-104", "license expired", "רישיון", "איטי", "firewall", "גיבוי", "PACS", "הדיסק מלא"];
  const docOk = (d) => filter === "all" || (filter === "customer" ? d.customer_ok : d.language === filter);

  async function run(q) {
    q = q.trim();
    lastQuery = q;
    history.replaceState(null, "", q ? `#/kb?q=${encodeURIComponent(q)}` : "#/kb");
    if (q.length < 2) { results.replaceChildren(); docsEl.hidden = false; return; }
    docsEl.hidden = true;
    results.replaceChildren(loading());
    const params = { q, limit: 12 };
    if (filter === "en" || filter === "he") params.lang = filter;
    if (filter === "customer") params.customer = "true";
    try {
      const data = await api(`/kb/search?${new URLSearchParams(params)}`);
      if (q !== lastQuery) return;  // a newer search already started
      results.replaceChildren(h("p", { class: "muted small" }, `${data.results.length} תוצאות`), kbResultsList(data));
    } catch (e) { results.replaceChildren(errorBox(e, () => run(q))); }
  }

  function drawDocs() {
    const docs = state.docs.filter(docOk);
    docsEl.replaceChildren(h("h2", {}, `המסמכים במאגר (${docs.length})`), ...docs.map((d) => {
      const dir = d.language === "he" ? "rtl" : "ltr";
      return h("section", { class: "card doc" },
        h("div", { class: "doc-head" },
          h("div", {}, h("h3", { dir }, d.title),
            h("div", { class: "kb-badges" }, ...docBadges(d),
              !d.rag && h("span", { class: "badge muted" }, "לא בשימוש בתשובות ה-AI")),
            h("span", { class: "muted small" }, `${d.short_he} · ${d.pages} עמודים · ${d.sections.length} סעיפים`)),
          h("a", { class: "btn small", href: d.pdf, target: "_blank", rel: "noopener" }, "פתיחת PDF")),
        h("details", {}, h("summary", {}, "תוכן העניינים"),
          h("ul", { class: `toc${d.language === "he" ? " he" : ""}` }, d.sections.map((s) =>
            h("li", { class: /^\d+\.\s|^Appendix/.test(s.section) && d.language !== "he" ? "chapter" : "" },
              h("button", { class: "link", dir, onclick: () => openPage(d.id, s.page, []) }, s.section),
              h("span", { class: "muted toc-page" }, `עמ' ${s.page}`))))));
    }));
  }

  drawFilters();
  mount(root,
    h("header", { class: "page-head" }, h("div", {}, h("h1", {}, "מאגר ידע"),
      h("p", { class: "muted" }, "המסמכים באנגלית הם המקור של תשובות ה-AI. מדריכי הלקוח בעברית מבוססים עליהם ונשלחים ללקוחות. אפשר לחפש בעברית ובאנגלית."))),
    h("div", { class: "card search-card" }, input, filterBar,
      h("div", { class: "chips" }, chips.map((c) => h("button", { class: "chip", onclick: () => { input.value = c; run(c); } }, c)))),
    results, docsEl);

  if (initialQuery) run(initialQuery);
  await ensureMeta();
  if (!state.docs.length) {
    try { state.docs = await api("/kb/docs"); } catch (e) { docsEl.replaceChildren(errorBox(e)); return; }
  }
  drawDocs();
}


// ---------- admin: agents and settings ----------
// Viewing is open. Every change needs the admin code (ADMIN_KEY on the server). The code is asked once,
// checked with /admin/check and kept for this browser tab only (sessionStorage).

function askAdminKey() {
  return new Promise((resolve) => {
    const root = document.getElementById("modal-root");
    const close = (v) => { root.replaceChildren(); resolve(v); };
    const input = h("input", { type: "password", autocomplete: "current-password", dir: "ltr", maxlength: 200 });
    const msg = h("p", { class: "muted small" }, "השמירה במסכי הניהול דורשת קוד מנהל. הקוד נשמר רק בלשונית הזו.");
    const submit = async (e) => {
      e.preventDefault();
      const key = input.value.trim();
      if (!key) { input.focus(); return; }
      try {
        await api("/admin/check", { method: "POST", headers: { "X-Admin-Key": key } });
        sessionStorage.setItem("adminKey", key);
        close(key);
      } catch (err) { msg.textContent = err.message; msg.className = "small error-text"; input.select(); }
    };
    mount(root, h("div", { class: "overlay", onclick: (e) => { if (e.target === e.currentTarget) close(null); } },
      h("form", { class: "modal small", role: "dialog", "aria-modal": "true", onsubmit: submit },
        h("div", { class: "modal-head" }, h("h3", {}, "קוד מנהל"),
          h("button", { type: "button", class: "icon-btn", onclick: () => close(null), "aria-label": "סגירה" }, "✕")),
        h("div", { class: "modal-body form" }, h("label", {}, "קוד", input), msg,
          h("div", { class: "modal-actions" }, h("button", { type: "button", class: "btn", onclick: () => close(null) }, "ביטול"),
            h("button", { class: "btn primary", type: "submit" }, "אישור"))))));
    input.focus();
  });
}

async function adminApi(path, opts) {
  const key = sessionStorage.getItem("adminKey") || await askAdminKey();
  if (!key) return null;  // cancelled
  try {
    return await api(path, { ...opts, headers: { "X-Admin-Key": key } });
  } catch (e) {
    if (e.status === 401) sessionStorage.removeItem("adminKey");
    throw e;
  }
}

async function viewAdmin(root, tab) {
  const body = h("div", {}, loading());
  const tabLink = (id, text) => h("a", { class: `chip${tab === id ? " on" : ""}`, href: `#/admin/${id}`,
    "aria-current": tab === id ? "page" : null }, text);
  const lockBtn = sessionStorage.getItem("adminKey") && h("button", { class: "btn small", onclick: () => {
    sessionStorage.removeItem("adminKey"); toast("יצאת ממצב מנהל"); viewAdmin(root, tab);
  } }, "יציאה ממצב מנהל");
  mount(root,
    h("header", { class: "page-head" },
      h("div", {}, h("h1", {}, "ניהול"), h("p", { class: "muted" }, "צפייה פתוחה לכולם. שמירת שינויים דורשת קוד מנהל.")),
      h("div", { class: "head-actions" }, h("div", { class: "theme-field" }, h("span", { class: "muted small" }, "מראה"), themeSwitch()), lockBtn)),
    h("nav", { class: "chips admin-tabs", "aria-label": "מסכי ניהול" }, tabLink("agents", "נציגים"), tabLink("templates", "תבניות"), tabLink("settings", "הגדרות")),
    body);
  const reload = () => viewAdmin(root, tab);
  try {
    if (tab === "settings") {
      const settings = await api("/settings");
      mount(body, settingsView(settings, reload), versionsView(settings, reload));
    }
    else if (tab === "templates") mount(body, templatesView(await api("/templates"), reload));
    else mount(body, agentsView(await api("/agents"), reload));
  } catch (e) { mount(body, errorBox(e, reload)); }
}

function agentsView(agents, reload) {
  const name = h("input", { type: "text", dir: "auto", maxlength: 60, required: true, placeholder: "שם מלא" });
  const tier = h("select", {}, h("option", { value: "1" }, "דרג 1"), h("option", { value: "2" }, "דרג 2"));
  const email = h("input", { type: "email", maxlength: 254, dir: "ltr", placeholder: "name@arteriq-support.example" });
  const after = async (p, text) => {
    try {
      const out = await p;
      if (out === null) return;
      toast(text);
      await loadMeta().catch(() => {});
      reload();
    } catch (e) { toast(e.message, "err"); }
  };
  const add = (e) => {
    e.preventDefault();
    if (name.value.trim().length < 2) { toast("חסר שם", "err"); name.focus(); return; }
    if (email.value.trim() && !EMAIL_RE.test(email.value.trim())) { toast("כתובת המייל לא תקינה", "err"); return; }
    after(adminApi("/agents", { method: "POST", body: { name: name.value, tier: Number(tier.value), email: email.value.trim() } }),
      `${name.value.trim()} נוסף/ה`);
  };
  const toggle = (a) => {
    if (a.active && a.open_tickets &&
      !confirm(`ל${a.name} יש ${a.open_tickets} פניות פתוחות. הן יישארו משויכות. להשבית בכל זאת?`)) return;
    after(adminApi(`/agents/${a.id}`, { method: "PATCH", body: { active: !a.active } }),
      a.active ? `${a.name} הושבת/ה` : `${a.name} הופעל/ה`);
  };
  const active = agents.filter((a) => a.active).length;
  return [
    h("form", { class: "card form", onsubmit: add },
      h("h2", {}, "הוספת נציג/ה"),
      h("div", { class: "fields three" }, h("label", {}, "שם *", name), h("label", {}, "דרג", tier), h("label", {}, "מייל", email)),
      h("div", { class: "editor-actions" }, h("button", { class: "btn primary", type: "submit" }, "הוספה"))),
    h("section", { class: "card" },
      h("div", { class: "card-head" }, h("h2", {}, "הצוות"), h("span", { class: "muted small" }, `${active} פעילים מתוך ${agents.length}`)),
      h("p", { class: "muted small" }, "נציג/ה לא נמחק/ת, רק מושבת/ת: הפניות וההיסטוריה בדשבורד נשארות. נציג/ה מושבת/ת לא מופיע/ה בבחירת נציג בפנייה חדשה."),
      h("div", { class: "table-wrap" }, h("table", { class: "agents admin-table team" },
        h("thead", {}, h("tr", {}, ["שם", "דרג", "מייל", "פניות פתוחות", "מצב", ""].map((c) => h("th", {}, c)))),
        h("tbody", {}, agents.map((a) => h("tr", { class: a.active ? "" : "inactive" },
          h("td", { class: "c-name" }, h("span", { class: "agent-name" }, a.name)),
          h("td", { class: "c-tier" }, `דרג ${a.tier}`),
          h("td", { class: "c-email", dir: "ltr" }, a.email || "—"),
          h("td", { class: "c-open" }, h("span", { class: "only-phone" }, "פניות פתוחות: "), String(a.open_tickets)),
          h("td", { class: "c-status" }, h("span", { class: `badge ${a.active ? "status-resolved" : "muted"}` }, a.active ? "פעיל/ה" : "מושבת/ת")),
          h("td", { class: "c-actions" }, h("div", { class: "row-actions" },
            h("button", { class: "btn small", onclick: () => editAgentDialog(a, after) }, "עריכה"),
            h("button", { class: `btn small ${a.active ? "warn" : "good"}`, onclick: () => toggle(a) }, a.active ? "השבתה" : "הפעלה"))))))))),
  ];
}

const PLACEHOLDER_HELP = "אפשר לכתוב בתבנית: {requester} שם הפונה, {agent} הנציג/ה, {version} הגרסה, {ticket_id} מספר הפנייה, "
  + "{steps} שלבים מהמדריך שהמודל כותב מהמקורות של הפנייה (פעם אחת לכל היותר).";
const TEMPLATE_PLACEHOLDERS = ["requester", "agent", "version", "ticket_id", "steps"];

function templateProblem(title, body) {
  if (title.trim().length < 2) return "חסרה כותרת";
  if (body.trim().length < 10) return "התבנית קצרה מדי";
  const unknown = [...body.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).filter((p) => !TEMPLATE_PLACEHOLDERS.includes(p));
  if (unknown.length) return `שדה לא מוכר בתבנית: {${unknown[0]}}`;
  if ((body.match(/\{steps\}/g) || []).length > 1) return "{steps} יכול להופיע פעם אחת";
  return "";
}

function templateFields(x) {
  const title = h("input", { type: "text", dir: "auto", maxlength: 60, required: true, value: x ? x.title : "", placeholder: "למשל: אישור קבלת פנייה" });
  const language = h("select", {}, [["he", "עברית"], ["en", "English"]].map(([v, txt]) =>
    h("option", { value: v, selected: x ? x.language === v : v === "he" }, txt)));
  const body = h("textarea", { rows: 9, maxlength: 2000, dir: "auto", required: true });
  body.value = x ? x.body : ""; syncDir(body);
  return { title, language, body };
}

function templatesView(items, reload) {
  const f = templateFields(null);
  const after = async (p, text) => {
    try {
      const out = await p;
      if (out === null) return;
      toast(text);
      reload();
    } catch (e) { toast(e.message, "err"); }
  };
  const add = (e) => {
    e.preventDefault();
    const problem = templateProblem(f.title.value, f.body.value);
    if (problem) { toast(problem, "err"); return; }
    after(adminApi("/templates", { method: "POST", body: { title: f.title.value, language: f.language.value, body: f.body.value } }),
      "התבנית נוספה");
  };
  const toggle = (x) => after(adminApi(`/templates/${x.id}`, { method: "PATCH", body: { active: !x.active } }),
    x.active ? "התבנית הושבתה" : "התבנית הופעלה");
  const active = items.filter((x) => x.active).length;
  return [
    h("form", { class: "card form", onsubmit: add },
      h("h2", {}, "הוספת תבנית"),
      h("div", { class: "fields" }, h("label", {}, "כותרת *", f.title), h("label", {}, "שפה", f.language)),
      h("label", {}, "נוסח *", f.body),
      h("p", { class: "muted small", dir: "auto" }, PLACEHOLDER_HELP),
      h("div", { class: "editor-actions" }, h("button", { class: "btn primary", type: "submit" }, "הוספה"))),
    h("section", { class: "card" },
      h("div", { class: "card-head" }, h("h2", {}, "התבניות"), h("span", { class: "muted small" }, `${active} פעילות מתוך ${items.length}`)),
      h("p", { class: "muted small" }, "תבנית לא נמחקת, רק מושבתת. תבנית מושבתת לא מופיעה בכפתור \"הכנסת תבנית\" בפנייה."),
      h("div", { class: "template-list" }, items.map((x) => h("article", { class: `template-item${x.active ? "" : " inactive"}` },
        h("div", { class: "template-head" },
          h("strong", { dir: "auto" }, x.title),
          h("span", { class: "badge" }, x.language === "he" ? "עברית" : "English"),
          h("span", { class: `badge ${x.active ? "status-resolved" : "muted"}` }, x.active ? "פעילה" : "מושבתת")),
        h("p", { class: "template-body", dir: "auto" }, x.body),
        h("div", { class: "row-actions" },
          h("button", { class: "btn small", onclick: () => editTemplateDialog(x, after) }, "עריכה"),
          h("button", { class: `btn small ${x.active ? "warn" : "good"}`, onclick: () => toggle(x) }, x.active ? "השבתה" : "הפעלה")))))),
  ];
}

function editTemplateDialog(x, after) {
  const root = document.getElementById("modal-root");
  const close = () => root.replaceChildren();
  const f = templateFields(x);
  const submit = (e) => {
    e.preventDefault();
    const problem = templateProblem(f.title.value, f.body.value);
    if (problem) { toast(problem, "err"); return; }
    close();
    after(adminApi(`/templates/${x.id}`, { method: "PATCH", body: { title: f.title.value, language: f.language.value, body: f.body.value } }),
      "התבנית נשמרה");
  };
  mount(root, h("div", { class: "overlay", onclick: (e) => { if (e.target === e.currentTarget) close(); } },
    h("form", { class: "modal", role: "dialog", "aria-modal": "true", onsubmit: submit },
      h("div", { class: "modal-head" }, h("h3", { dir: "auto" }, `עריכת ${x.title}`),
        h("button", { type: "button", class: "icon-btn", onclick: close, "aria-label": "סגירה" }, "✕")),
      h("div", { class: "modal-body form" }, h("label", {}, "כותרת", f.title), h("label", {}, "שפה", f.language),
        h("label", {}, "נוסח", f.body), h("p", { class: "muted small", dir: "auto" }, PLACEHOLDER_HELP),
        h("div", { class: "modal-actions" }, h("button", { type: "button", class: "btn", onclick: close }, "ביטול"),
          h("button", { class: "btn primary", type: "submit" }, "שמירה"))))));
  f.title.focus();
}

function editAgentDialog(a, after) {
  const root = document.getElementById("modal-root");
  const close = () => root.replaceChildren();
  const name = h("input", { type: "text", dir: "auto", maxlength: 60, value: a.name });
  const tier = h("select", {}, [1, 2].map((n) => h("option", { value: String(n), selected: a.tier === n }, `דרג ${n}`)));
  const email = h("input", { type: "email", maxlength: 254, dir: "ltr", value: a.email });
  const submit = (e) => {
    e.preventDefault();
    if (name.value.trim().length < 2) { toast("חסר שם", "err"); return; }
    if (email.value.trim() && !EMAIL_RE.test(email.value.trim())) { toast("כתובת המייל לא תקינה", "err"); return; }
    close();
    after(adminApi(`/agents/${a.id}`, { method: "PATCH", body: { name: name.value, tier: Number(tier.value), email: email.value.trim() } }),
      "הפרטים נשמרו");
  };
  mount(root, h("div", { class: "overlay", onclick: (e) => { if (e.target === e.currentTarget) close(); } },
    h("form", { class: "modal small", role: "dialog", "aria-modal": "true", onsubmit: submit },
      h("div", { class: "modal-head" }, h("h3", {}, `עריכת ${a.name}`),
        h("button", { type: "button", class: "icon-btn", onclick: close, "aria-label": "סגירה" }, "✕")),
      h("div", { class: "modal-body form" }, h("label", {}, "שם", name), h("label", {}, "דרג", tier), h("label", {}, "מייל", email),
        h("div", { class: "modal-actions" }, h("button", { type: "button", class: "btn", onclick: close }, "ביטול"),
          h("button", { class: "btn primary", type: "submit" }, "שמירה"))))));
  name.focus();
}

const SLA_DEFAULTS = { critical: [60, 480], high: [240, 1440], medium: [480, 4320], low: [1440, 7200] };

function settingsView(settings, reload) {
  // shown in hours (quarter hours allowed), kept in minutes
  const hours = (m) => String(Math.round(m / 15) / 4);
  const inputs = {};
  const rows = Object.keys(L.urgency).map((u) => {
    const t = settings.sla[u];
    const mk = (m, what) => h("input", { type: "number", min: "0.25", max: "720", step: "0.25", value: hours(m), dir: "ltr",
      inputmode: "decimal", "aria-label": `${what}, ${L.urgency[u]}` });
    inputs[u] = [mk(t.response_min, "תגובה ראשונה"), mk(t.resolution_min, "פתרון")];
    return h("tr", {}, h("td", {}, h("span", { class: `badge urgency-${u}` }, L.urgency[u])),
      h("td", {}, inputs[u][0]), h("td", {}, inputs[u][1]));
  });
  const save = async (e) => {
    e.preventDefault();
    const sla = {};
    for (const [u, [r, s]] of Object.entries(inputs)) {
      const rm = Math.round(Number(r.value) * 60), sm = Math.round(Number(s.value) * 60);
      if (!(rm >= 5 && sm >= 5 && rm <= 43200 && sm <= 43200)) { toast(`${L.urgency[u]}: בין 5 דקות ל-30 ימים`, "err"); r.focus(); return; }
      if (rm > sm) { toast(`${L.urgency[u]}: זמן התגובה ארוך מזמן הפתרון`, "err"); r.focus(); return; }
      sla[u] = { response_min: rm, resolution_min: sm };
    }
    try {
      const out = await adminApi("/settings", { method: "PUT", body: { sla } });
      if (out === null) return;
      toast("יעדי ה-SLA נשמרו"); reload();
    } catch (err) { toast(err.message, "err"); }
  };
  const defaults = () => {
    for (const [u, [r, s]] of Object.entries(SLA_DEFAULTS)) { inputs[u][0].value = hours(r); inputs[u][1].value = hours(s); }
  };
  return h("form", { class: "card form", onsubmit: save },
    h("h2", {}, "יעדי SLA"),
    h("p", { class: "muted small" }, "בשעות, 24/7, בלי הזמן שהפנייה ממתינה ללקוח. שינוי חל גם על ההיסטוריה: הדשבורד מחשב מחדש את כל הפניות לפי היעדים החדשים."),
    h("div", { class: "table-wrap" }, h("table", { class: "agents admin-table sla-table" },
      h("thead", {}, h("tr", {}, ["דחיפות", "תגובה ראשונה (שעות)", "פתרון (שעות)"].map((c) => h("th", {}, c)))),
      h("tbody", {}, rows))),
    h("div", { class: "editor-actions" },
      h("button", { class: "btn", type: "button", onclick: defaults }, "החזרת ברירת המחדל"),
      h("button", { class: "btn primary", type: "submit" }, "שמירה")));
}

function versionsView(settings, reload) {
  let list = [...settings.versions];
  const listEl = h("div", { class: "version-list" });
  const input = h("input", { type: "text", maxlength: 11, dir: "ltr", inputmode: "decimal", placeholder: "4.3.0",
    "aria-label": "גרסה חדשה" });
  const draw = () => mount(listEl, list.slice().sort(vcmp).reverse().map((v) =>
    h("span", { class: "chip on version-chip" }, v,
      h("button", { type: "button", class: "chip-x", "aria-label": `הסרת גרסה ${v}`,
        onclick: () => { if (list.length > 1) { list = list.filter((x) => x !== v); draw(); } else toast("צריך להשאיר לפחות גרסה אחת", "err"); } }, "✕"))));
  const add = () => {
    const v = input.value.trim();
    if (!VERSION_RE.test(v)) { toast("גרסה במבנה של שלושה מספרים, למשל 4.3.0", "err"); input.focus(); return; }
    if (list.includes(v)) { toast("הגרסה כבר ברשימה", "err"); return; }
    if (list.length >= 30) { toast("עד 30 גרסאות", "err"); return; }
    list.push(v); input.value = ""; draw(); input.focus();
  };
  input.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); add(); } });
  const save = async (e) => {
    e.preventDefault();
    try {
      const out = await adminApi("/settings", { method: "PUT", body: { versions: list } });
      if (out === null) return;
      await loadMeta().catch(() => {});
      toast("רשימת הגרסאות נשמרה"); reload();
    } catch (err) { toast(err.message, "err"); }
  };
  draw();
  return h("form", { class: "card form", onsubmit: save },
    h("h2", {}, "גרסאות המוצר"),
    h("p", { class: "muted small" }, "הגרסאות שאפשר לבחור בפנייה חדשה. גרסה שמוסרים מהרשימה נשארת בפניות שכבר יש להן אותה."),
    listEl,
    h("div", { class: "add-version" }, input, h("button", { class: "btn", type: "button", onclick: add }, "הוספה")),
    h("div", { class: "editor-actions" }, h("button", { class: "btn primary", type: "submit" }, "שמירה")));
}

// ---------- router ----------

function route() {
  const root = document.getElementById("view");
  const [path, query] = location.hash.replace(/^#/, "").split("?");
  const parts = path.split("/").filter(Boolean);
  const name = parts[0] || "inbox";
  document.querySelectorAll("[data-nav]").forEach((a) => a.classList.toggle("active", a.dataset.nav === (name === "ticket" ? "inbox" : name)));
  document.getElementById("modal-root").replaceChildren();
  if (name === "ticket" && parts[1]) viewTicket(root, decodeURIComponent(parts[1]));
  else if (name === "new") viewNew(root);
  else if (name === "dashboard") viewDashboard(root);
  else if (name === "team") viewTeam(root);
  else if (name === "admin") viewAdmin(root, ["settings", "templates"].includes(parts[1]) ? parts[1] : "agents");
  else if (name === "kb") viewKb(root, new URLSearchParams(query || "").get("q") || "");
  else viewInbox(root);
  window.scrollTo(0, 0);
}

// The support agents come from /meta (a fixed list, the app has no login). Views wait for it.
// Views wait for both, so the "model not connected" notice never shows just because /health had not answered yet.
function loadMeta() {
  return api("/meta").then((m) => {
    state.agents = m.agents || [];
    state.sites = m.sites || [];
    state.versions = m.versions || [];
    state.siteVersions = m.site_versions || {};
    state.answerStatuses = m.answer_statuses || {};
    state.resolutionCodes = m.resolution_codes || {};
  });
}

// Each part is loaded once and kept. A part that failed is asked again by the next view that waits for it, so one
// bad answer on the first load (a cold start, a dropped connection) does not leave empty menus until a full reload.
// ensureMeta never rejects: a view still draws, and state.metaFailed says the agents and versions are missing.
const META_PARTS = {
  meta: loadMeta,
  health: () => api("/health").then((hl) => { state.modelConnected = !!hl.model_connected; }),
  docs: () => api("/kb/docs").then((d) => { state.docs = d || []; }),
};
const metaCache = {};
function ensureMeta() {
  return Promise.all(Object.entries(META_PARTS).map(([key, load]) => {
    if (!metaCache[key]) {
      metaCache[key] = load().then(() => true, () => { delete metaCache[key]; return false; });
    }
    return metaCache[key];
  })).then(([meta]) => { state.metaFailed = !meta; });
}

// On a form that needs the agents and versions: a short line with a retry, instead of empty menus.
function metaNotice() {
  if (!state.metaFailed) return null;
  return h("div", { class: "notice warn" },
    h("span", {}, "רשימת הנציגים והגרסאות לא נטענה מהשרת, ולכן חלק מהתפריטים ריקים. "),
    h("button", { class: "btn small", type: "button", onclick: route }, "נסו שוב"));
}

state.inboxFilters = { ...INBOX_DEFAULTS };
const themeSlot = document.getElementById("theme-slot");
if (themeSlot) themeSlot.replaceChildren(themeSwitch());
window.addEventListener("hashchange", route);
route();
