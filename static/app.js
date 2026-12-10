/* Documents Intelligence System - front-end logic. All text is inserted with textContent (no HTML injection). */
(function () {
  "use strict";

  const $ = (s) => document.querySelector(s);
  const state = { ws: null, wsList: [], sources: [], selected: new Set(), busy: false, filter: "" };
  const ICON_SAVE = '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 4h12v17l-6-4-6 4z"/></svg>';
  const ICON_COPY = '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="9" y="9" width="11" height="11" rx="3"/><path d="M5 15V6a2 2 0 0 1 2-2h9"/></svg>';
  const ICON_X = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18"/></svg>';
  const ICON_LOGO = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 5.5C4 5.5 7 4 12 6c5-2 8-0.5 8-0.5V18s-3-1.5-8 0.5C7 16.5 4 18 4 18z"/><path d="M12 6v12.5"/></svg>';

  // ---------------------------------------------------------------- helpers
  function el(tag, attrs, ...kids) {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (k === "class") n.className = v;
      else if (k === "text") n.textContent = v;
      else if (k === "html") n.innerHTML = v; // only ever called with the constant icon strings above
      else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
      else n.setAttribute(k, v);
    }
    for (const kid of kids) if (kid != null) n.append(kid);
    return n;
  }

  async function api(path, opts) {
    const o = Object.assign({ credentials: "same-origin" }, opts);
    o.headers = Object.assign({}, o.headers, state.ws ? { "X-Workspace": state.ws } : {});
    const res = await fetch(path, o);
    let data = null;
    try { data = await res.json(); } catch (e) { /* not json */ }
    if (!res.ok) throw new Error((data && data.error) || "Something went wrong (" + res.status + ").");
    return data;
  }
  const post = (path, body) => api(path, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {})
  });
  const selectedList = () => Array.from(state.selected);

  // ---------------------------------------------------------------- theme
  function applyTheme(t) { document.documentElement.setAttribute("data-theme", t); }
  function initTheme() {
    let t = null;
    try { t = localStorage.getItem("di-theme"); } catch (e) { /* storage blocked */ }
    if (t !== "light" && t !== "dark") t = window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
    applyTheme(t);
  }
  function toggleTheme() {
    const next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
    applyTheme(next);
    try { localStorage.setItem("di-theme", next); } catch (e) { /* ignore */ }
  }

  // ---------------------------------------------------------------- home (workspace list)
  const wsName = () => (state.wsList.find((w) => w.id === state.ws) || {}).name || "";
  function showHome() {
    state.ws = null; resetUi();
    $("#app").hidden = true; $("#home").hidden = false;
    loadHome();
  }
  async function loadHome() {
    try { state.wsList = (await api("/api/workspaces")).workspaces; } catch (e) { window.alert(e.message); return; }
    const grid = $("#wsGrid");
    const add = el("button", { type: "button", class: "ws-card ws-add", onclick: newWorkspace },
      el("span", { class: "ws-plus", text: "+" }), el("span", { class: "ws-name", text: "New workspace" }));
    grid.replaceChildren(add, ...state.wsList.map((w) => {
      const card = el("div", { class: "ws-card", role: "button", tabindex: "0", "aria-label": "Open " + w.name });
      const open = () => openWorkspace(w.id);
      card.addEventListener("click", open);
      card.addEventListener("keydown", (e) => { if (e.key === "Enter") open(); });
      const stop = (fn) => (e) => { e.stopPropagation(); fn(w); };
      card.append(
        el("span", { class: "ws-icon", html: ICON_LOGO }),
        el("span", { class: "ws-name", text: w.name }),
        el("span", { class: "ws-meta", text: (w.docs === 1 ? "1 source" : w.docs + " sources") + " · created " + w.created }),
        el("span", { class: "ws-actions" },
          el("button", { type: "button", class: "ws-act", text: "Rename", onclick: stop(renameWorkspace) }),
          el("button", { type: "button", class: "ws-act", text: "Delete", onclick: stop(deleteWorkspace) })));
      return card;
    }));
  }
  async function newWorkspace() {
    const name = window.prompt("Name of the new workspace (a project or subject):");
    if (!name) return;
    try { const w = await post("/api/workspaces", { name }); await loadHome(); await openWorkspace(w.id); }
    catch (e) { window.alert(e.message); }
  }
  async function renameWorkspace(w) {
    const name = window.prompt("New name for this workspace:", w.name);
    if (!name) return;
    try { await api("/api/workspaces/" + w.id, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name }) }); await loadHome(); }
    catch (e) { window.alert(e.message); }
  }
  async function deleteWorkspace(w) {
    if (!window.confirm("Delete the workspace \"" + w.name + "\" with all its files, chats and notes? This cannot be undone.")) return;
    try { await api("/api/workspaces/" + w.id, { method: "DELETE" }); await loadHome(); }
    catch (e) { window.alert(e.message); }
  }

  // ---------------------------------------------------------------- open a workspace
  async function openWorkspace(id) {
    state.ws = id; resetUi();
    $("#home").hidden = true; $("#app").hidden = false;
    $("#wsTitle").textContent = wsName();
    try {
      const me = await api("/api/me");
      $("#modelPill").textContent = "Model: " + me.llm;
      $("#privacyText").textContent = me.remote_llm ? "Remote model, PII masked" : "Private, on this device";
    } catch (e) { /* non-fatal */ }
    await Promise.all([loadSources(true), loadHistory(), loadNotes()]);
  }
  function resetUi() {
    state.sources = []; state.selected = new Set();
    $("#messages").replaceChildren($("#emptyChat"));
    $("#emptyChat").hidden = false;
    renderSources(); renderNotes([]); renderSuggestions();
  }

  // ---------------------------------------------------------------- sources
  async function loadSources(selectAll) {
    const r = await api("/api/sources");
    const known = new Set(state.sources.map((s) => s.name));
    state.sources = r.sources;
    const names = new Set(r.sources.map((s) => s.name));
    state.selected = new Set(Array.from(state.selected).filter((n) => names.has(n)));
    for (const s of r.sources) if (selectAll || !known.has(s.name)) state.selected.add(s.name);
    renderSources();
  }
  function renderSources() {
    const list = $("#srcList");
    const q = state.filter.toLowerCase();
    const shown = state.sources.filter((s) => s.name.toLowerCase().includes(q));
    $("#srcCount").textContent = state.sources.length
      ? state.selected.size + " of " + state.sources.length + " selected" : "";
    if (!shown.length) {
      list.replaceChildren(el("p", { class: "empty small", text: state.sources.length ? "No match." : "No documents yet." }));
      renderSuggestions();
      return;
    }
    list.replaceChildren(...shown.map((s, i) => {
      const id = "src-" + i;
      const box = el("input", { type: "checkbox", id: id, "aria-label": "Use " + s.name });
      box.checked = state.selected.has(s.name);
      box.addEventListener("change", () => {
        if (box.checked) state.selected.add(s.name); else state.selected.delete(s.name);
        renderSources();
      });
      const body = el("label", { class: "src-body", for: id },
        el("span", { class: "src-title", text: s.name }),
        el("span", { class: "small muted", text: (s.pages ? s.pages + (s.pages === 1 ? " page" : " pages") + " · " : "") + s.chunks + " passages · indexed" }));
      const del = el("button", { type: "button", class: "src-del", "aria-label": "Remove " + s.name, html: ICON_X });
      del.addEventListener("click", () => removeSource(s.name));
      return el("div", { class: "src" }, box, body, del);
    }));
    renderSuggestions();
  }
  async function removeSource(name) {
    if (!window.confirm('Remove "' + name + '" and its index?')) return;
    try {
      await api("/api/sources/" + encodeURIComponent(name), { method: "DELETE" });
      await loadSources(false);
    } catch (e) { setStatus(e.message); }
  }
  function setStatus(msg) { $("#uploadStatus").textContent = msg; }
  async function uploadFiles(files) {
    if (!files.length || state.busy) return;
    state.busy = true; $("#addBtn").disabled = true;
    const problems = [];
    let done = 0;
    for (const f of files) {
      setStatus("Indexing " + f.name + " (" + (done + 1) + " of " + files.length + ")... this can take a minute on a laptop.");
      const fd = new FormData();
      fd.append("files", f);
      try {
        const r = await api("/api/sources", { method: "POST", body: fd });
        for (const e of r.errors || []) problems.push(e.name + ": " + e.error);
      } catch (e) { problems.push(f.name + ": " + e.message); }
      done++;
    }
    await loadSources(false);
    setStatus(problems.length ? "Some files failed: " + problems.join("; ") : "Done. " + done + " file(s) indexed.");
    state.busy = false; $("#addBtn").disabled = false;
    $("#fileInput").value = "";
  }

  // ---------------------------------------------------------------- chat
  const messages = () => $("#messages");
  function scrollDown() { const m = messages(); m.scrollTop = m.scrollHeight; }
  function userBubble(text) { return el("div", { class: "bubble-user", text: text }); }

  function renderAnswerText(text, onCite) {
    const wrap = el("div", { class: "reply-text" });
    for (const para of String(text).split(/\n{2,}/)) {
      const p = el("p");
      for (const [i, part] of para.split(/(\[\d+\])/).entries()) {
        const m = /^\[(\d+)\]$/.exec(part);
        if (m) {
          const n = m[1];
          const b = el("button", { type: "button", class: "cite", "aria-label": "Show source " + n, text: n });
          b.addEventListener("click", () => onCite(n));
          p.append(b);
        } else if (part) {
          const lines = part.split("\n");
          lines.forEach((ln, k) => { if (k) p.append(el("br")); p.append(document.createTextNode(ln)); });
        }
      }
      wrap.append(p);
    }
    return wrap;
  }

  function assistantCard(entry) {
    const snippet = el("div", { class: "snippet", hidden: "" });
    const chips = el("div", { class: "chips" });
    const chipFor = {};
    function toggle(n) {
      const s = (entry.sources || []).find((x) => String(x.n) === String(n));
      if (!s) return;
      const open = chipFor[n].getAttribute("aria-expanded") === "true";
      Object.values(chipFor).forEach((c) => c.setAttribute("aria-expanded", "false"));
      if (open) { snippet.hidden = true; return; }
      chipFor[n].setAttribute("aria-expanded", "true");
      snippet.replaceChildren(
        el("b", { text: s.file + " · page " + s.page + (s.heading ? " · " + s.heading : "") +
          (s.via === "graph" ? " · linked through: " + (s.why || []).join(", ") : "") }),
        document.createTextNode(s.snippet + (s.snippet.length >= 400 ? "…" : "")));
      snippet.hidden = false;
    }
    for (const s of entry.sources || []) {
      const c = el("button", { type: "button", class: "chip-src", "aria-expanded": "false" });
      c.append(el("b", { text: String(s.n) }),
        document.createTextNode(" " + s.file + " · p. " + s.page + (s.via === "graph" ? " · linked" : "")));
      c.addEventListener("click", () => toggle(s.n));
      chipFor[s.n] = c; chips.append(c);
    }
    const save = el("button", { type: "button", class: "act", html: ICON_SAVE + " Save to notes" });
    save.addEventListener("click", async () => {
      const first = (entry.sources || [])[0];
      try {
        await post("/api/notes", { text: entry.answer, question: entry.question,
          origin: "From chat" + (first ? " · " + first.file + ", p. " + first.page : "") });
        save.textContent = "Saved"; await loadNotes();
      } catch (e) { save.textContent = e.message; }
    });
    const copy = el("button", { type: "button", class: "act", html: ICON_COPY + " Copy" });
    copy.addEventListener("click", async () => {
      try { await navigator.clipboard.writeText(entry.answer); copy.textContent = "Copied"; }
      catch (e) { copy.textContent = "Copy failed"; }
    });
    const card = el("div", { class: "reply-card" }, renderAnswerText(entry.answer, toggle));
    if (entry.sources && entry.sources.length) card.append(chips, snippet);
    const actions = el("div", { class: "actions" }, save, copy);
    const row = el("div", { class: "reply" }, el("span", { class: "logo", html: ICON_LOGO }), card);
    if (entry.truncated) {
      const cont = el("button", { type: "button", class: "act", text: "Continue answer" });
      cont.addEventListener("click", async () => {
        if (state.busy) return;
        state.busy = true; $("#sendBtn").disabled = true;
        cont.disabled = true; cont.textContent = "Continuing...";
        try {
          row.replaceWith(assistantCard(await post("/api/continue", { id: entry.id })));
        } catch (e) { cont.textContent = e.message; cont.disabled = false; }
        finally { state.busy = false; $("#sendBtn").disabled = false; }
      });
      card.append(el("p", { class: "small muted cut", text: "This answer was cut short by the length limit." }));
      actions.append(cont);
    }
    card.append(actions);
    return row;
  }

  function addEntry(entry) {
    $("#emptyChat").hidden = true;
    messages().append(userBubble(entry.question), assistantCard(entry));
    scrollDown();
  }
  function addThinking(label) {
    $("#emptyChat").hidden = true;
    const card = el("div", { class: "reply-card" }, el("p", { class: "thinking", text: label }));
    const row = el("div", { class: "reply" }, el("span", { class: "logo", html: ICON_LOGO }), card);
    messages().append(row); scrollDown();
    return row;
  }
  async function loadHistory() {
    const r = await api("/api/history");
    messages().replaceChildren($("#emptyChat"));
    $("#emptyChat").hidden = r.history.length > 0;
    for (const h of r.history) messages().append(userBubble(h.question), assistantCard(h));
    scrollDown();
  }

  async function runChat(userText, path, payload) {
    if (state.busy) return;
    state.busy = true; $("#sendBtn").disabled = true; $("#summaryBtn").disabled = true;
    $("#emptyChat").hidden = true;
    messages().append(userBubble(userText));
    const pending = addThinking("Thinking... the first answer can take up to a minute on a laptop.");
    try {
      const entry = await post(path, payload);
      pending.remove();
      messages().append(assistantCard(entry));
    } catch (e) {
      pending.querySelector(".thinking").textContent = e.message;
    } finally {
      state.busy = false; $("#sendBtn").disabled = false; $("#summaryBtn").disabled = false;
      scrollDown();
    }
  }
  function ask(text) {
    const q = (text || "").trim();
    if (!q) return;
    $("#askInput").value = "";
    runChat(q, "/api/ask", { question: q, sources: selectedList() });
  }
  function renderSuggestions() { /* chat box only: no suggestion chips */ }

  // ---------------------------------------------------------------- studio
  async function loadNotes() { renderNotes((await api("/api/notes")).notes); }
  function renderNotes(notes) {
    $("#noteCount").textContent = notes.length ? notes.length + (notes.length === 1 ? " note" : " notes") : "";
    $("#noteList").replaceChildren(...(notes.length ? notes.slice().reverse().map((n) => {
      const del = el("button", { type: "button", class: "src-del", "aria-label": "Delete note", html: ICON_X });
      del.addEventListener("click", async () => { await api("/api/notes/" + n.id, { method: "DELETE" }); loadNotes(); });
      return el("div", { class: "note" },
        el("div", { class: "note-body" },
          n.question ? el("b", { text: n.question }) : null,
          el("span", { text: n.text }), el("span", { class: "small muted", text: n.origin })), del);
    }) : [el("span", { class: "small muted", text: "Save an answer to keep it here." })]));
  }

  // ---------------------------------------------------------------- knowledge graph viewer
  const NS = "http://www.w3.org/2000/svg", GW = 800, GH = 560;
  function svgEl(tag, attrs) {
    const n = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs || {})) n.setAttribute(k, String(v));
    return n;
  }

  // Fruchterman-Reingold layout, run once (about 150 steps on <= 40 nodes): no animation loop, so almost no CPU.
  function layoutGraph(nodes, edges) {
    const n = nodes.length, idx = new Map(nodes.map((nd, i) => [nd.id, i]));
    const pos = nodes.map((_, i) => ({
      x: GW / 2 + Math.cos(2 * Math.PI * i / n) * GW * 0.3,
      y: GH / 2 + Math.sin(2 * Math.PI * i / n) * GH * 0.3, dx: 0, dy: 0 }));
    const k = Math.sqrt((GW * GH) / Math.max(n, 1)) * 0.6;
    let t = GW / 8;
    for (let it = 0; it < 150; it++) {
      for (const p of pos) { p.dx = 0; p.dy = 0; }
      for (let i = 0; i < n; i++) for (let j = i + 1; j < n; j++) {
        let dx = pos[i].x - pos[j].x, dy = pos[i].y - pos[j].y;
        const d = Math.hypot(dx, dy) || 0.01, f = k * k / d;
        dx = dx / d * f; dy = dy / d * f;
        pos[i].dx += dx; pos[i].dy += dy; pos[j].dx -= dx; pos[j].dy -= dy;
      }
      for (const e of edges) {
        const a = pos[idx.get(e.a)], b = pos[idx.get(e.b)];
        let dx = a.x - b.x, dy = a.y - b.y;
        const d = Math.hypot(dx, dy) || 0.01, f = d * d / k * Math.min(3, 1 + Math.log(e.w));
        dx = dx / d * f; dy = dy / d * f;
        a.dx -= dx; a.dy -= dy; b.dx += dx; b.dy += dy;
      }
      for (const p of pos) {  // gentle pull to the centre keeps separate clusters on screen
        p.dx += (GW / 2 - p.x) * 0.08; p.dy += (GH / 2 - p.y) * 0.08;
        const d = Math.hypot(p.dx, p.dy) || 0.01, m = Math.min(d, t);
        p.x = Math.min(GW - 40, Math.max(40, p.x + p.dx / d * m));
        p.y = Math.min(GH - 24, Math.max(24, p.y + p.dy / d * m));
      }
      t *= 0.97;
    }
    // stretch the result to fill the picture (the centre pull otherwise leaves it small)
    const xs = pos.map((p) => p.x), ys = pos.map((p) => p.y);
    const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
    for (const p of pos) {
      p.x = 50 + (p.x - x0) / ((x1 - x0) || 1) * (GW - 200);
      p.y = 30 + (p.y - y0) / ((y1 - y0) || 1) * (GH - 60);
    }
    return pos;
  }

  let graphOpener = null;
  async function openGraph() {
    graphOpener = document.activeElement;
    $("#graphModal").hidden = false;
    $("#graphClose").focus();
    const svg = $("#graphSvg"), side = $("#graphSide");
    svg.replaceChildren(); side.replaceChildren(el("p", { class: "muted", text: "Building the graph..." }));
    let data;
    try { data = await post("/api/graph", { sources: selectedList() }); }
    catch (e) { side.replaceChildren(el("p", { class: "error", text: e.message })); return; }
    const s = data.stats;
    $("#graphStats").textContent = s.documents + (s.documents === 1 ? " document" : " documents") + " · " +
      s.passages + " passages · " + s.concepts + " concepts · " + s.links + " links";
    if (!data.nodes.length) {
      side.replaceChildren(el("p", { class: "muted", text: "Tick at least one indexed source to see its concepts." }));
      return;
    }
    drawGraph(data);
  }
  function closeGraph() {
    $("#graphModal").hidden = true;
    if (graphOpener && graphOpener.focus) graphOpener.focus();
  }

  function drawGraph(data) {
    const svg = $("#graphSvg"), side = $("#graphSide");
    const pos = layoutGraph(data.nodes, data.edges);
    const idx = new Map(data.nodes.map((nd, i) => [nd.id, i]));
    const maxCount = Math.max(...data.nodes.map((n) => n.count));
    const lines = data.edges.map((e) => {
      const a = pos[idx.get(e.a)], b = pos[idx.get(e.b)];
      return { e, el: svgEl("line", { class: "g-edge", x1: a.x, y1: a.y, x2: b.x, y2: b.y,
        "stroke-width": Math.min(4, 0.8 + e.w * 0.6), "stroke-opacity": 0.35 }) };
    });
    svg.replaceChildren(...lines.map((l) => l.el));
    const groups = data.nodes.map((nd, i) => {
      const r = 7 + 9 * Math.sqrt(nd.count / maxCount);
      const g = svgEl("g", { class: "g-node" });
      g.append(svgEl("circle", { r: r, cx: 0, cy: 0 }));
      const label = svgEl("text", { class: "g-label", x: r + 4, y: 4 });
      label.textContent = nd.id;
      g.append(label);
      g.setAttribute("transform", "translate(" + pos[i].x + "," + pos[i].y + ")");
      svg.append(g);
      return g;
    });

    let selected = null;
    function highlight(name) {
      selected = name;
      const nbrs = new Set([name]);
      for (const l of lines) {
        const hot = l.e.a === name || l.e.b === name;
        l.el.classList.toggle("hot", hot);
        l.el.setAttribute("stroke-opacity", hot ? 1 : 0.2);
        if (hot) { nbrs.add(l.e.a); nbrs.add(l.e.b); }
      }
      data.nodes.forEach((nd, i) => {
        groups[i].classList.toggle("sel", nd.id === name);
        groups[i].classList.toggle("nbr", nd.id !== name && nbrs.has(nd.id));
        groups[i].classList.toggle("dim", !nbrs.has(nd.id));
      });
    }
    async function choose(name) {
      highlight(name);
      side.replaceChildren(el("h3", { text: name }), el("p", { class: "muted small", text: "Loading passages..." }));
      try {
        const r = await post("/api/graph/concept", { name: name, sources: selectedList() });
        if (selected !== name) return;
        const ask = el("button", { type: "button", class: "btn btn-primary", text: "Ask about this concept" });
        ask.addEventListener("click", () => { closeGraph(); ask_(name); });
        side.replaceChildren(el("h3", { text: name }),
          el("p", { class: "muted small", text: "Used in " + r.passages.length + (r.passages.length === 6 ? "+" : "") + " passages" }),
          ...r.passages.map((p) => el("div", { class: "pass" },
            el("b", { text: p.file + " · page " + p.page }), document.createTextNode(p.snippet + (p.snippet.length >= 300 ? "…" : "")))),
          ask);
      } catch (e) { side.replaceChildren(el("p", { class: "error", text: e.message })); }
    }
    function ask_(name) { ask('Explain "' + name + '" using my sources'); }

    // drag to rearrange; a click without movement selects
    data.nodes.forEach((nd, i) => {
      const g = groups[i];
      let start = null, moved = false;
      g.addEventListener("pointerdown", (ev) => { start = { x: ev.clientX, y: ev.clientY }; moved = false; g.setPointerCapture(ev.pointerId); });
      g.addEventListener("pointermove", (ev) => {
        if (!start) return;
        if (Math.hypot(ev.clientX - start.x, ev.clientY - start.y) > 4) moved = true;
        if (!moved) return;
        const box = svg.getBoundingClientRect();
        pos[i].x = Math.min(GW - 10, Math.max(10, (ev.clientX - box.left) * GW / box.width));
        pos[i].y = Math.min(GH - 10, Math.max(10, (ev.clientY - box.top) * GH / box.height));
        g.setAttribute("transform", "translate(" + pos[i].x + "," + pos[i].y + ")");
        for (const l of lines) {
          if (l.e.a === nd.id) { l.el.setAttribute("x1", pos[i].x); l.el.setAttribute("y1", pos[i].y); }
          if (l.e.b === nd.id) { l.el.setAttribute("x2", pos[i].x); l.el.setAttribute("y2", pos[i].y); }
        }
      });
      g.addEventListener("pointerup", () => { if (start && !moved) choose(nd.id); start = null; });
    });

    // keyboard-friendly list of the same concepts
    side.replaceChildren(el("h3", { text: "Concepts" }),
      el("p", { class: "muted small", text: "Choose a concept to see where it appears." }),
      el("div", { class: "chips" }, ...data.nodes.map((nd) => {
        const b = el("button", { type: "button", class: "suggest", text: nd.id + " (" + nd.count + ")" });
        b.addEventListener("click", () => choose(nd.id));
        return b;
      })));
  }

  // ---------------------------------------------------------------- privacy
  async function exportData() {
    const btn = $("#exportBtn"); btn.disabled = true;
    try {
      const res = await fetch("/api/export.pdf", { credentials: "same-origin", headers: { "X-Workspace": state.ws } });
      if (!res.ok) throw new Error("Could not create the PDF (" + res.status + ").");
      const url = URL.createObjectURL(await res.blob());
      const a = el("a", { href: url, download: "my-data.pdf" });
      document.body.append(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 5000);
    } catch (e) { window.alert(e.message); }
    btn.disabled = false;
  }
  async function deleteData() {
    if (!window.confirm("Delete all files, index, chats and notes in the workspace \"" + wsName() + "\"? The workspace itself stays. This cannot be undone.")) return;
    try {
      const r = await api("/api/data", { method: "DELETE" });
      resetUi(); setStatus(r.fully_removed ? "Workspace data was deleted." : "Data deleted. Some files may need a restart of the server to be fully removed.");
    } catch (e) { window.alert(e.message); }
  }

  // ---------------------------------------------------------------- wire up
  function init() {
    initTheme();
    $("#themeBtn").addEventListener("click", toggleTheme);
    $("#themeBtn2").addEventListener("click", toggleTheme);
    $("#homeBtn").addEventListener("click", showHome);
    $("#addBtn").addEventListener("click", () => $("#fileInput").click());
    $("#fileInput").addEventListener("change", (e) => uploadFiles(Array.from(e.target.files)));
    $("#srcSearch").addEventListener("input", (e) => { state.filter = e.target.value; renderSources(); });
    $("#askForm").addEventListener("submit", (e) => { e.preventDefault(); ask($("#askInput").value); });
    $("#summaryBtn").addEventListener("click", () =>
      runChat("Summary of the selected sources", "/api/summary", { sources: selectedList() }));
    $("#graphBtn").addEventListener("click", openGraph);
    $("#graphClose").addEventListener("click", closeGraph);
    $("#graphModal").addEventListener("click", (e) => { if (e.target.id === "graphModal") closeGraph(); });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !$("#graphModal").hidden) closeGraph(); });
    $("#exportBtn").addEventListener("click", exportData);
    $("#deleteBtn").addEventListener("click", deleteData);
   
    showHome();
  }
  init();
})();
