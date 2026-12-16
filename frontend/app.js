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
  inboxFilters: { q: "", status: "", urgency: "", category: "", assigned_to: "", opened_by: "", sort: "newest" },
};
const agentName = (id) => (state.agents.find((a) => a.id === id) || {}).name || id;
const agentOptions = () => Object.fromEntries(state.agents.map((a) => [a.id, `${a.name} (דרג ${a.tier})`]));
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

function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "value") el.value = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) {
    if (c === null || c === undefined || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return el;
}

async function api(path, opts = {}) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), 30000);
  const slow = setTimeout(() => setServerState("waking"), 2500);
  try {
    const res = await fetch(API + path, {
      ...opts,
      signal: ctrl.signal,
      headers: opts.body ? { "Content-Type": "application/json" } : undefined,
      body: opts.body ? JSON.stringify(opts.body) : undefined,
    });
    setServerState("ok");
    if (!res.ok) {
      let msg = `שגיאה מהשרת (${res.status})`;
      if (res.status === 404) msg = "לא נמצא";
      if (res.status === 422) msg = "הנתונים ששלחת לא תקינים";
      throw new Error(msg);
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
  const re = new RegExp(`\\b(${clean.join("|")})[a-z0-9-]*`, "gi");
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
    body.replaceChildren(h("pre", { class: "page-text", dir: "ltr" }, ...highlight(p.text, terms)), nav);
  } catch (e) {
    body.replaceChildren(errorBox(e));
  }
}

// ---------- knowledge base result card ----------

function kbResult(r, terms, onInsert) {
  return h("article", { class: "kb-result" },
    h("div", { class: "kb-result-head" },
      h("span", { class: "kb-title", dir: "ltr" }, r.title),
      h("span", { class: "kb-source" }, `${r.doc === "ArteriQ User and Service Guide" ? "מדריך משתמש ושירות" : "Release Notes"} · ${pageLabel(r)}`)),
    r.title !== r.section && h("div", { class: "kb-section", dir: "ltr" }, r.section),
    h("p", { class: "kb-snippet", dir: "ltr" }, ...highlight(r.snippet, terms)),
    h("div", { class: "kb-actions" },
      h("button", { class: "btn small", onclick: () => openPage(r.doc_id, r.page, terms) }, "הצגת העמוד"),
      onInsert && h("button", { class: "btn small", onclick: () => onInsert(r) }, "הוספה לתשובה")));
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

// ---------- views ----------

async function viewInbox(root) {
  await metaReady;
  const f = state.inboxFilters;
  const statsEl = h("div", { class: "stats" });
  const listEl = h("div", { class: "ticket-list" }, loading());
  const select = (key, labels, allLabel) =>
    h("select", { "aria-label": allLabel, onchange: (e) => { f[key] = e.target.value; load(); } },
      h("option", { value: "" }, allLabel),
      Object.entries(labels).map(([v, t]) => h("option", { value: v, selected: f[key] === v }, t)));

  mount(root,
    h("header", { class: "page-head" },
      h("div", {}, h("h1", {}, "תיבת פניות"), h("p", { class: "muted" }, "כל הפניות שנכנסו, לפי הסינון שבחרת.")),
      h("a", { class: "btn primary", href: "#/new" }, "＋ פנייה חדשה")),
    modelNotice(),
    statsEl,
    h("div", { class: "filters" },
      h("input", { type: "search", placeholder: "חיפוש בפניות (טקסט, מספר פנייה, פונה, טלפון או מייל)", value: f.q,
        oninput: debounce((e) => { f.q = e.target.value.trim(); load(); }) }),
      select("status", { active: "פתוחות (חדשה, בטיפול, ממתינה)", ...L.status }, "כל הסטטוסים"),
      select("urgency", L.urgency, "כל רמות הדחיפות"),
      select("category", { ...L.category, unclassified: "ממתינות לסיווג" }, "כל הקטגוריות"),
      select("assigned_to", { none: "לא משויכות", ...agentOptions() }, "כל המטפלים"),
      select("opened_by", agentOptions(), "נפתחה על ידי: כולם"),
      h("select", { "aria-label": "מיון", onchange: (e) => { f.sort = e.target.value; load(); } },
        h("option", { value: "newest", selected: f.sort === "newest" }, "החדשות קודם"),
        h("option", { value: "urgency", selected: f.sort === "urgency" }, "הדחופות קודם"))),
    listEl);

  api("/stats").then((s) => {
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
      card(by.escalated || 0, "הועברו לדרג 2", "warn", { status: "escalated", category: "" }),
      card(by.resolved || 0, "נפתרו", "good", { status: "resolved", category: "" }),
      card(unclassified, "ממתינות לסיווג", "muted", { status: "", category: "unclassified" }));
  }).catch(() => statsEl.replaceChildren());

  async function load() {
    const qs = new URLSearchParams(Object.entries({ q: f.q, status: f.status, urgency: f.urgency, category: f.category,
      assigned_to: f.assigned_to, opened_by: f.opened_by }).filter(([, v]) => v));
    try {
      let items = await api(`/tickets?${qs}`);
      if (f.sort === "urgency") {
        items = items.slice().sort((a, b) => (URGENCY_RANK[a.urgency] ?? 9) - (URGENCY_RANK[b.urgency] ?? 9));
      }
      if (!items.length) {
        listEl.replaceChildren(h("div", { class: "empty" }, "אין פניות שמתאימות לסינון."));
        return;
      }
      listEl.replaceChildren(...items.map((t) =>
        h("a", { class: `ticket-row urg-${t.urgency || "none"}`, href: `#/ticket/${t.id}` },
          h("div", { class: "row-main" },
            h("div", { class: "row-top" }, h("span", { class: "tid" }, t.id), h("span", { class: "subject", dir: "auto" }, t.subject)),
            h("div", { class: "row-meta" },
              badge("status", t.status), badge("category", t.category), t.urgency && badge("urgency", t.urgency),
              h("span", { class: "muted small" }, `${L.channel[t.channel]} · ${t.language === "he" ? "עברית" : "English"}`),
              t.requester && h("span", { class: "muted small", dir: "auto" }, `· ${t.requester}${t.requester_site ? `, ${t.requester_site}` : ""}`),
              t.sample && h("span", { class: "muted small" }, "· פנייה לדוגמה")),
            h("div", { class: "row-meta" },
              h("span", { class: `agent ${t.assigned_to ? "" : "unassigned"}` }, t.assigned_to ? `מטפל/ת: ${agentName(t.assigned_to)}` : "לא משויכת"),
              t.opened_by && h("span", { class: "muted small" }, `נפתחה על ידי ${agentName(t.opened_by)}`))),
          h("span", { class: "row-time muted small" }, timeAgo(t.created_at)))));
    } catch (e) {
      listEl.replaceChildren(errorBox(e, load));
    }
  }
  load();
}

async function viewTicket(root, id) {
  root.replaceChildren(loading());
  let t;
  try {
    await metaReady;
    t = await api(`/tickets/${encodeURIComponent(id)}`);
  } catch (e) {
    root.replaceChildren(errorBox(e, () => viewTicket(root, id)));
    return;
  }
  const refresh = () => viewTicket(root, id);
  const reanalyze = async (e) => {
    if (e && e.target) { e.target.disabled = true; e.target.textContent = "מנתח..."; }
    try { await api(`/tickets/${id}/analyze`, { method: "POST" }); refresh(); } catch (err) { toast(err.message, "err"); refresh(); }
  };
  const patch = async (body, msg) => {
    try { await api(`/tickets/${id}`, { method: "PATCH", body }); toast(msg); refresh(); } catch (e) { toast(e.message, "err"); }
  };

  // reply editor
  const answer = h("textarea", { class: "answer", rows: 9, dir: "auto", placeholder: "כאן כותבים את התשובה ללקוח. אפשר להוסיף קטעים מהמאגר בכפתור \"הוספה לתשובה\"." }, );
  answer.value = t.answer || "";
  const insert = (r) => {
    const cite = `${r.snippet}\n(${r.doc}, ${pageLabel(r).replace("עמ'", "page")})`;
    answer.value = (answer.value.trim() ? answer.value.trim() + "\n\n" : "") + cite;
    answer.focus();
    toast("הקטע נוסף לטיוטה. לא לשכוח לשמור.");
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
  const kbSearch = h("input", { type: "search", placeholder: "חיפוש נוסף במאגר (למשל AQ-104)",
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

  mount(root,
    h("a", { class: "back", href: "#/inbox" }, "→ חזרה לתיבת הפניות"),
    h("header", { class: "page-head ticket-head" },
      h("div", {},
        h("div", { class: "row-top" }, h("span", { class: "tid" }, t.id), badge("status", t.status), t.urgency && badge("urgency", t.urgency)),
        h("h1", { dir: "auto" }, t.subject),
        h("p", { class: "muted small" }, `התקבלה ${fmtTime(t.created_at)} · ${L.channel[t.channel]} · ${t.language === "he" ? "עברית" : "English"}`,
          t.requester && ` · ${t.requester}`, t.opened_by && ` · נפתחה על ידי ${agentName(t.opened_by)}`)),
      h("div", { class: "head-actions" },
        h("label", { class: "inline" }, "סטטוס ", selectField("status", L.status, t.status)),
        h("label", { class: "inline" }, "מטפל/ת ",
          h("select", { onchange: (e) => patch({ assigned_to: e.target.value }, e.target.value ? `שויכה ל${agentName(e.target.value)}` : "השיוך הוסר") },
            h("option", { value: "", selected: !t.assigned_to }, "לא משויכת"),
            Object.entries(agentOptions()).map(([v, txt]) => h("option", { value: v, selected: v === t.assigned_to }, txt)))),
        t.status !== "escalated" && h("button", { class: "btn warn", onclick: () => escalateDialog(t, refresh) }, "העברה לדרג 2"),
        t.status !== "resolved" && h("button", { class: "btn good", onclick: () => patch({ status: "resolved" }, "הפנייה סומנה כנפתרה") }, "סימון כנפתרה"))),
    t.escalation && h("div", { class: "notice warn" },
      h("strong", {}, `הועברה לדרג 2 · ${L.reason[t.escalation.reason]}`),
      t.escalation.note && h("p", { dir: "auto" }, t.escalation.note),
      h("small", { class: "muted" }, fmtTime(t.escalation.at))),
    h("div", { class: "ticket-grid" },
      h("div", { class: "col" },
        h("section", { class: "card" }, h("h2", {}, "הפנייה"), h("p", { class: "ticket-text", dir: "auto" }, t.text)),
        requesterCard(t, patch),
        h("section", { class: "card" },
          h("h2", {}, "ניתוח"),
          modelNotice(),
          h("div", { class: "fields" },
            h("label", {}, "קטגוריה", selectField("category", L.category, t.category)),
            h("label", {}, "דחיפות", selectField("urgency", L.urgency, t.urgency))),
          t.category === "clinical_question" && h("p", { class: "notice warn" }, "שאלה קלינית לא נענית על ידי התמיכה. מעבירים לרופא המטפל."),
          t.analysis_error && h("div", { class: "notice warn" }, h("span", {}, t.analysis_error), " ",
            h("button", { class: "btn small", onclick: reanalyze }, "ניסיון נוסף")),
          t.classification_reason && h("p", { class: "muted small", dir: "ltr" }, `Model: ${t.classification_reason}`),
          t.search_query && h("p", { class: "muted small", dir: "ltr" }, `Search query: ${t.search_query}`),
          state.modelConnected && t.analyzed_at && h("div", { class: "editor-actions" },
            h("button", { class: "btn small", onclick: reanalyze }, "ניתוח מחדש"))),
        h("section", { class: "card" },
          h("h2", {}, "תשובה ללקוח"),
          t.answer_by === "model" && h("p", { class: "muted small" }, "טיוטה שהמודל הציע. כדאי לבדוק מול המקורות לפני שליחה."),
          answerStatusNotice(t, refresh),
          answer,
          t.sources.length > 0 && h("ul", { class: "sources" }, t.sources.map((s) => h("li", { dir: "ltr" }, `${s.doc}, p. ${s.page}`))),
          h("div", { class: "editor-actions" },
            h("button", { class: "btn primary", onclick: () => patch({ answer: answer.value }, "הטיוטה נשמרה") }, "שמירת טיוטה"),
            h("button", { class: "btn", onclick: async () => {
              try { await navigator.clipboard.writeText(answer.value); toast("התשובה הועתקה"); } catch { toast("ההעתקה לא הצליחה", "err"); }
            } }, "העתקה")),
          feedback),
        h("section", { class: "card" }, h("h2", {}, "היסטוריה"),
          h("ol", { class: "timeline" }, t.events.slice().reverse().map((ev) =>
            h("li", {}, h("span", {}, ev.text), h("small", { class: "muted" }, fmtTime(ev.at))))))),
      h("aside", { class: "col side" },
        h("section", { class: "card sticky" },
          h("h2", {}, "מהמאגר: קטעים שעשויים לעזור"),
          h("p", { class: "muted small" }, t.related.mode === "hybrid"
            ? "הקטעים שהמערכת שלפה מהמדריכים (חיפוש סמנטי וחיפוש מילים), והמודל ענה רק מהם."
            : "חיפוש אוטומטי לפי טקסט הפנייה."),
          kbSearch, relatedEl))));
}

// ---------- requester details on the ticket page (view, edit) ----------

function requesterCard(t, patch) {
  const card = h("section", { class: "card" });
  const tel = (p) => "tel:" + p.replace(/[^0-9+]/g, "");
  const row = (label, value, href) => h("div", { class: "kv" }, h("span", { class: "muted" }, label),
    value ? (href ? h("a", { href, dir: "ltr" }, value) : h("span", { dir: "auto" }, value)) : h("span", { class: "muted" }, "לא נמסר"));
  function show() {
    mount(card,
      h("div", { class: "card-head" }, h("h2", {}, "פרטי הפונה"), h("button", { class: "btn small", onclick: edit }, "עריכה")),
      h("div", { class: "kv-grid" },
        row("שם", t.requester),
        row("בית חולים / אתר", t.requester_site),
        row("טלפון", t.requester_phone, t.requester_phone && tel(t.requester_phone)),
        row("מייל", t.requester_email, t.requester_email && `mailto:${t.requester_email}`)));
  }
  function edit() {
    const inp = (value, attrs) => h("input", { value: value || "", ...attrs });
    const name = inp(t.requester, { type: "text", maxlength: 120 });
    const site = inp(t.requester_site, { type: "text", maxlength: 120 });
    const phone = inp(t.requester_phone, { type: "tel", maxlength: 30, dir: "ltr" });
    const email = inp(t.requester_email, { type: "email", maxlength: 254, dir: "ltr" });
    const save = () => {
      const err = contactError(phone.value.trim(), email.value.trim());
      if (err) { toast(err, "err"); return; }
      patch({ requester: name.value, requester_site: site.value, requester_phone: phone.value.trim(),
        requester_email: email.value.trim() }, "פרטי הפונה נשמרו");
    };
    mount(card, h("h2", {}, "פרטי הפונה"),
      h("div", { class: "fields" }, h("label", {}, "שם", name), h("label", {}, "בית חולים / אתר", site)),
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

function answerStatusNotice(t, refresh) {
  const st = ANSWER_STATUS[t.answer_status];
  if (!st) return null;
  return h("div", { class: `notice ${st[0]}` }, h("span", {}, st[1]),
    t.answer_status === "not_in_docs" && t.status !== "escalated" &&
      h("button", { class: "btn small warn", onclick: () => escalateDialog(t, refresh) }, "העברה לדרג 2"));
}

function escalateDialog(t, done) {
  const root = document.getElementById("modal-root");
  const close = () => root.replaceChildren();
  const reasonSel = h("select", {}, Object.entries(L.reason).map(([v, txt]) => h("option", { value: v }, txt)));
  if (t.escalation_suggested) reasonSel.value = t.escalation_suggested;
  else if (t.category === "clinical_question") reasonSel.value = "clinical";
  else if (!t.related.results.length) reasonSel.value = "not_in_docs";
  const note = h("textarea", { rows: 4, dir: "auto", placeholder: "מה כבר נבדק, ומה דרג 2 צריך לדעת" });
  const submit = async () => {
    try {
      await api(`/tickets/${t.id}/escalate`, { method: "POST", body: { reason: reasonSel.value, note: note.value } });
      close(); toast("הפנייה הועברה לדרג 2"); done();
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
  await metaReady;
  const text = h("textarea", { rows: 8, dir: "auto", required: true, minlength: 5, maxlength: 4000,
    placeholder: "לדוגמה: התמונות מהאנגיו לא מגיעות ל-ArteriQ מאז הבוקר" });
  const requester = h("input", { type: "text", maxlength: 120, required: true, placeholder: "שם מלא" });
  const site = h("input", { type: "text", maxlength: 120, placeholder: "למשל: מרכז רפואי הדרים, צנתורים" });
  const phone = h("input", { type: "tel", maxlength: 30, dir: "ltr", placeholder: "03-000-1234" });
  const email = h("input", { type: "email", maxlength: 254, dir: "ltr", placeholder: "name@hospital.org" });
  const channel = h("select", {}, Object.entries(L.channel).map(([v, txt]) => h("option", { value: v, selected: v === "phone" }, txt)));
  // No login: the agent picks their name once, the browser remembers it for the next ticket.
  const lastAgent = localStorage.getItem("agent") || "";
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
  text.addEventListener("input", debounce(async () => {
    const q = text.value.trim();
    if (q.length < 4) return;
    try { suggest.replaceChildren(kbResultsList(await api(`/kb/search?${new URLSearchParams({ q: q.slice(0, 300), limit: 4, mode: "keyword" })}`))); }
    catch { /* suggestions are optional */ }
  }, 500));

  const form = h("form", { class: "card form", onsubmit: async (e) => {
    e.preventDefault();
    if (text.value.trim().length < 5) { toast("הפנייה קצרה מדי", "err"); return; }
    if (!requester.value.trim()) { toast("חסר שם הפונה", "err"); requester.focus(); return; }
    if (!phone.value.trim() && !email.value.trim()) { toast("צריך טלפון או מייל של הפונה", "err"); phone.focus(); return; }
    const err = contactError(phone.value.trim(), email.value.trim());
    if (err) { toast(err, "err"); return; }
    if (!openedBy.value) { toast("מי פותח/ת את הפנייה?", "err"); openedBy.focus(); return; }
    localStorage.setItem("agent", openedBy.value);
    button.disabled = true;
    if (state.modelConnected) button.textContent = "מסווג ומנסח טיוטה...";
    try {
      const t = await api("/tickets", { method: "POST", body: { text: text.value, requester: requester.value,
        requester_site: site.value, requester_phone: phone.value.trim(), requester_email: email.value.trim(),
        channel: channel.value, opened_by: openedBy.value, assigned_to: assigned.value } });
      toast(`פנייה ${t.id} נוצרה`);
      location.hash = `#/ticket/${t.id}`;
    } catch (err) { toast(err.message, "err"); button.disabled = false; button.textContent = "יצירת פנייה"; }
  } },
    h("fieldset", {}, h("legend", {}, "הפונה"),
      h("div", { class: "fields" }, h("label", {}, "שם *", requester), h("label", {}, "בית חולים / אתר", site)),
      h("div", { class: "fields" }, h("label", {}, "טלפון", phone), h("label", {}, "מייל", email)),
      h("p", { class: "muted small" }, "צריך לפחות טלפון או מייל, כדי שאפשר יהיה לחזור לפונה.")),
    h("label", {}, "טקסט הפנייה", text, counter),
    h("div", { class: "fields three" }, h("label", {}, "ערוץ", channel), h("label", {}, "נפתחה על ידי *", openedBy),
      h("label", {}, "שיוך לנציג/ה", assigned)),
    h("div", { class: "editor-actions" }, button));

  mount(root,
    h("header", { class: "page-head" }, h("div", {}, h("h1", {}, "פנייה חדשה"), h("p", { class: "muted" }, "מדביקים את מה שהלקוח כתב או אמר."))),
    h("div", { class: "ticket-grid" }, h("div", { class: "col" }, form),
      h("aside", { class: "col side" }, h("section", { class: "card" }, h("h2", {}, "אולי זה כבר במאגר"), suggest))));
  text.focus();
}

async function viewKb(root, initialQuery = "") {
  const results = h("div", {});
  const docsEl = h("div", { class: "docs" }, loading());
  const input = h("input", { type: "search", class: "big-search", value: initialQuery, autofocus: true,
    placeholder: "חיפוש במדריכים: קוד שגיאה, תקלה או נושא", oninput: debounce((e) => run(e.target.value), 350) });
  const chips = ["AQ-104", "license expired", "רישיון", "איטי", "firewall", "גיבוי", "PACS"];

  async function run(q) {
    q = q.trim();
    history.replaceState(null, "", q ? `#/kb?q=${encodeURIComponent(q)}` : "#/kb");
    if (q.length < 2) { results.replaceChildren(); docsEl.hidden = false; return; }
    docsEl.hidden = true;
    results.replaceChildren(loading());
    try {
      const data = await api(`/kb/search?${new URLSearchParams({ q, limit: 12 })}`);
      results.replaceChildren(h("p", { class: "muted small" }, `${data.results.length} תוצאות`), kbResultsList(data));
    } catch (e) { results.replaceChildren(errorBox(e, () => run(q))); }
  }

  mount(root,
    h("header", { class: "page-head" }, h("div", {}, h("h1", {}, "מאגר ידע"),
      h("p", { class: "muted" }, "חיפוש במדריך המשתמש והשירות וב-Release Notes של ArteriQ 4.2. המסמכים באנגלית, אפשר לחפש גם בעברית."))),
    h("div", { class: "card search-card" }, input,
      h("div", { class: "chips" }, chips.map((c) => h("button", { class: "chip", onclick: () => { input.value = c; run(c); } }, c)))),
    results, docsEl);

  if (initialQuery) run(initialQuery);
  try {
    const docs = await api("/kb/docs");
    docsEl.replaceChildren(h("h2", {}, "המסמכים במאגר"), ...docs.map((d) =>
      h("section", { class: "card doc" },
        h("div", { class: "doc-head" },
          h("div", {}, h("h3", { dir: "ltr" }, d.title), h("span", { class: "muted small" }, `${d.pages} עמודים · ${d.sections.length} סעיפים`)),
          h("a", { class: "btn small", href: d.pdf, target: "_blank", rel: "noopener" }, "פתיחת PDF")),
        h("details", {}, h("summary", {}, "תוכן העניינים"),
          h("ul", { class: "toc", dir: "ltr" }, d.sections.map((s) =>
            h("li", { class: /^\d+\.\s|^Appendix/.test(s.section) ? "chapter" : "" },
              h("button", { class: "link", onclick: () => openPage(d.id, s.page, []) }, s.section), h("span", { class: "muted" }, `p. ${s.page}`))))))));
  } catch (e) { docsEl.replaceChildren(errorBox(e)); }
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
  else if (name === "kb") viewKb(root, new URLSearchParams(query || "").get("q") || "");
  else viewInbox(root);
  window.scrollTo(0, 0);
}

// The support agents come from /meta (a fixed list, the app has no login). Views wait for it.
// Views wait for both, so the "model not connected" notice never shows just because /health had not answered yet.
const metaReady = Promise.all([
  api("/meta").then((m) => { state.agents = m.agents || []; }).catch(() => {}),
  api("/health").then((hl) => { state.modelConnected = !!hl.model_connected; }).catch(() => {}),
]);

window.addEventListener("hashchange", route);
route();
