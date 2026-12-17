(() => {
  const $ = (s) => document.querySelector(s);
  const $$ = (s) => Array.from(document.querySelectorAll(s));

  const SVG = {
    sun: '<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M4.93 4.93l1.41 1.41m11.32 11.32 1.41 1.41M2 12h2m16 0h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/></svg>',
    moon: '<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/></svg>',
    x: '<svg class="ic-sm" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>',
  };

  const state = {
    mode: "auto",
    runId: null,
    result: null,
    activeTab: "lists",
    filterQuery: "",
    lastPick: null,
  };

  function esc(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function toast(msg) {
    const el = $("#toast");
    el.textContent = msg;
    el.classList.remove("hidden");
    clearTimeout(el._t);
    el._t = setTimeout(() => el.classList.add("hidden"), 3000);
  }

  async function api(url, opts = {}) {
    const res = await fetch(url, {
      headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
      ...opts,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || data.error || `HTTP ${res.status}`);
    return data;
  }

  // ── Mode & Rules ────────────────────────────────────────────────────────

  function setMode(mode) {
    state.mode = mode;
    $$(".seg-btn").forEach((b) => b.classList.toggle("active", b.dataset.mode === mode));
    if (mode === "custom") $("#rules-drawer").classList.remove("hidden");
  }

  function addFieldRow(name = "", selector = "") {
    const row = document.createElement("div");
    row.className = "field-rule-row";
    row.innerHTML = `
      <input type="text" class="f-name" placeholder="Field (e.g. title)" value="${esc(name)}" />
      <input type="text" class="f-sel mono" placeholder="CSS selector (e.g. h3 a@title)" value="${esc(selector)}" />
      <button type="button" class="btn btn-ghost btn-xs f-del">${SVG.x}</button>
    `;
    row.querySelector(".f-del").addEventListener("click", () => row.remove());
    $("#fields-container").appendChild(row);
  }

  function readFields() {
    const fields = {};
    $$(".field-rule-row").forEach((row) => {
      const name = row.querySelector(".f-name").value.trim();
      const sel = row.querySelector(".f-sel").value.trim();
      if (name && sel) fields[name] = sel;
    });
    return fields;
  }

  function readFormConfig() {
    return {
      url: $("#url").value.trim(),
      mode: state.mode,
      item_selector: $("#item-selector").value.trim(),
      next_page_selector: $("#next-selector").value.trim(),
      auto_paginate: $("#auto-paginate").checked,
      max_pages: Number($("#max-pages").value) || 1,
      delay_seconds: Number($("#delay").value) || 0,
      respect_robots: $("#respect-robots").checked,
      render_js: $("#render-js").checked,
      fields: readFields(),
    };
  }

  function applyConfig(cfg) {
    $("#url").value = cfg.url || "";
    setMode(cfg.mode || "auto");
    $("#item-selector").value = cfg.item_selector || "";
    $("#next-selector").value = cfg.next_page_selector || "";
    $("#auto-paginate").checked = Boolean(cfg.auto_paginate);
    $("#max-pages").value = cfg.max_pages || 1;
    $("#delay").value = cfg.delay_seconds ?? 0.4;
    $("#respect-robots").checked = cfg.respect_robots !== false;
    $("#render-js").checked = Boolean(cfg.render_js);
    $("#fields-container").innerHTML = "";
    Object.entries(cfg.fields || {}).forEach(([k, v]) => addFieldRow(k, v));
    if (cfg.item_selector || Object.keys(cfg.fields || {}).length) {
      $("#rules-drawer").classList.remove("hidden");
    }
  }

  // ── Sidebar ─────────────────────────────────────────────────────────────

  async function loadSidebar() {
    const [pRes, hRes] = await Promise.all([api("/api/presets"), api("/api/history")]);
    $("#preset-count").textContent = pRes.presets.length;
    $("#history-count").textContent = hRes.history.length;

    const pList = $("#preset-list");
    if (!pRes.presets.length) {
      pList.innerHTML = `<p class="side-empty">No saved recipes yet</p>`;
    } else {
      pList.innerHTML = pRes.presets
        .map(
          (p) => `
        <div class="side-item" data-load-preset="${p.id}">
          <div>
            <div class="side-item-title">${esc(p.name)}</div>
            <div class="side-item-sub">${esc(p.mode || "auto")} · ${esc(p.url)}</div>
          </div>
          <button type="button" class="side-del" data-del-preset="${p.id}" title="Delete">${SVG.x}</button>
        </div>`
        )
        .join("");
      pList._data = pRes.presets;
    }

    const hList = $("#history-list");
    if (!hRes.history.length) {
      hList.innerHTML = `<p class="side-empty">No runs yet</p>`;
    } else {
      hList.innerHTML = hRes.history
        .map(
          (h) => `
        <div class="side-item" data-load-history="${h.id}">
          <div>
            <div class="side-item-title">${esc(h.title || h.url)}</div>
            <div class="side-item-sub">${h.pages_scraped}p · ${h.records_count} items · ${h.elapsed_ms}ms</div>
          </div>
          <button type="button" class="side-del" data-del-history="${h.id}" title="Delete">${SVG.x}</button>
        </div>`
        )
        .join("");
    }
  }

  // ── Results Rendering ───────────────────────────────────────────────────

  function showResult(runId, result) {
    state.runId = runId;
    state.result = result;
    state.filterQuery = "";
    $("#table-filter").value = "";
    $("#empty-state").classList.add("hidden");
    $("#results-panel").classList.remove("hidden");

    const art = result.article || {};
    const title = art.title || result.metadata?.title || result.url;
    $("#res-title").textContent = title;
    $("#res-meta").textContent = `${result.url} · ${result.pages_scraped} page(s) · ${result.total_elapsed_ms} ms`;

    $("#dl-json").href = `/api/history/${runId}/export?format=json`;
    $("#dl-csv").href = `/api/history/${runId}/export?format=csv`;
    $("#dl-md").href = `/api/history/${runId}/export?format=md`;

    const listItems = (result.records?.length ? result.records : (result.auto_lists?.[0]?.items || []));
    $("#cnt-lists").textContent = listItems.length;
    $("#cnt-tables").textContent = (result.tables || []).length;
    $("#cnt-links").textContent = (result.links || []).length + (result.emails || []).length;
    $("#cnt-images").textContent = (result.images || []).length;

    $("#kpi-strip").innerHTML = `
      <div class="kpi-card"><span>Extracted Items</span><strong>${listItems.length}</strong></div>
      <div class="kpi-card"><span>Article Words</span><strong>${art.word_count || 0}</strong></div>
      <div class="kpi-card"><span>HTML Tables</span><strong>${(result.tables || []).length}</strong></div>
      <div class="kpi-card"><span>Links</span><strong>${(result.links || []).length}</strong></div>
      <div class="kpi-card"><span>Emails Found</span><strong>${(result.emails || []).length}</strong></div>
    `;

    if (result.mode === "article" && art.text) state.activeTab = "article";
    else if (listItems.length) state.activeTab = "lists";
    else if (art.text) state.activeTab = "article";
    else state.activeTab = "links";

    $$("#result-tabs .tab").forEach((t) => t.classList.toggle("active", t.dataset.tab === state.activeTab));
    renderTab();
  }

  function renderTable(cols, rows) {
    const q = state.filterQuery.trim().toLowerCase();
    const filtered = q
      ? rows.filter((r) => cols.some((c) => String(r[c] ?? "").toLowerCase().includes(q)))
      : rows;
    if (!filtered.length) return `<p class="muted">No matching rows.</p>`;

    return `
      <table>
        <thead><tr>${cols.map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead>
        <tbody>
          ${filtered
            .slice(0, 250)
            .map(
              (row) => `<tr>${cols
                .map((c) => {
                  const val = row[c] ?? "";
                  const isUrl = typeof val === "string" && (val.startsWith("http://") || val.startsWith("https://"));
                  return `<td>${isUrl ? `<a href="${esc(val)}" target="_blank" rel="noopener">${esc(val)}</a>` : esc(val)}</td>`;
                })
                .join("")}</tr>`
            )
            .join("")}
        </tbody>
      </table>`;
  }

  function renderTab() {
    const r = state.result;
    if (!r) return;
    const box = $("#tab-content");

    if (state.activeTab === "lists") {
      if (r.records?.length) {
        const cols = Object.keys(r.records[0]);
        box.innerHTML = renderTable(cols, r.records);
        return;
      }
      if (r.auto_lists?.length) {
        box.innerHTML = r.auto_lists
          .map((lst, idx) => {
            const cols = Object.keys(lst.items[0] || {});
            return `
              <div style="margin-bottom:18px;">
                <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;">
                  <strong>Detected List #${idx + 1} (${lst.count} items)</strong>
                  <span class="mono muted">${esc(lst.selector)}</span>
                </div>
                ${renderTable(cols, lst.items)}
              </div>`;
          })
          .join("");
        return;
      }
      box.innerHTML = `<p class="muted">No repeating lists detected on this page. Check the Clean Article or Links tabs, or use Pick Visually to target specific elements.</p>`;
      return;
    }

    if (state.activeTab === "article") {
      const a = r.article || {};
      if (!a.text) {
        box.innerHTML = `<p class="muted">No long-form article text detected on this page.</p>`;
        return;
      }
      box.innerHTML = `
        <div class="article-box">
          <div class="article-meta">
            ${a.author ? `<span>Author: <strong>${esc(a.author)}</strong></span>` : ""}
            ${a.date ? `<span>Date: <strong>${esc(a.date)}</strong></span>` : ""}
            <span>${a.word_count} words · ~${a.reading_minutes} min read</span>
          </div>
          <div class="article-body">${esc(a.markdown || a.text)}</div>
        </div>`;
      return;
    }

    if (state.activeTab === "tables") {
      if (!r.tables?.length) {
        box.innerHTML = `<p class="muted">No HTML tables found.</p>`;
        return;
      }
      box.innerHTML = r.tables
        .map(
          (t) => `
          <h4 style="margin:10px 0 6px;">Table #${t.index}</h4>
          <table>
            ${t.headers?.length ? `<thead><tr>${t.headers.map((h) => `<th>${esc(h)}</th>`).join("")}</tr></thead>` : ""}
            <tbody>${t.rows.map((row) => `<tr>${row.map((c) => `<td>${esc(c)}</td>`).join("")}</tr>`).join("")}</tbody>
          </table>`
        )
        .join("");
      return;
    }

    if (state.activeTab === "links") {
      const emailHtml = r.emails?.length
        ? `<div style="margin-bottom:14px;"><strong>Extracted Emails (${r.emails.length}):</strong> <span class="mono">${r.emails.map(esc).join(", ")}</span></div>`
        : "";
      const q = state.filterQuery.trim().toLowerCase();
      const filteredLinks = (r.links || []).filter(
        (l) => !q || (l.text || "").toLowerCase().includes(q) || l.url.toLowerCase().includes(q)
      );
      box.innerHTML =
        emailHtml +
        (filteredLinks.length
          ? `<table><thead><tr><th>Anchor Text</th><th>URL</th><th>Scope</th></tr></thead><tbody>
              ${filteredLinks
                .slice(0, 300)
                .map(
                  (l) => `<tr><td>${esc(l.text || "(no text)")}</td><td><a href="${esc(l.url)}" target="_blank" rel="noopener">${esc(l.url)}</a></td><td>${l.internal ? "Internal" : "External"}</td></tr>`
                )
                .join("")}
            </tbody></table>`
          : `<p class="muted">No links found.</p>`);
      return;
    }

    if (state.activeTab === "images") {
      if (!r.images?.length) {
        box.innerHTML = `<p class="muted">No images found.</p>`;
        return;
      }
      box.innerHTML = `<div class="img-grid">
        ${r.images
          .slice(0, 60)
          .map(
            (i) => `
          <div class="img-card">
            <img src="${esc(i.src)}" alt="${esc(i.alt)}" loading="lazy" />
            <div>${esc(i.alt || i.src.split("/").pop())}</div>
          </div>`
          )
          .join("")}
      </div>`;
      return;
    }

    box.innerHTML = `<pre>${esc(JSON.stringify(r, null, 2))}</pre>`;
  }

  // ── Run Scrape ──────────────────────────────────────────────────────────

  async function executeScrape() {
    const btn = $("#btn-run");
    $("#error-banner").classList.add("hidden");
    const cfg = readFormConfig();
    if (!cfg.url) return toast("Enter a valid http:// or https:// URL first.");
    btn.disabled = true;
    btn.querySelector("span").textContent = "Extracting…";
    try {
      const data = await api("/api/scrape", { method: "POST", body: JSON.stringify(cfg) });
      showResult(data.run_id, data.result);
      toast(`Extracted ${data.result.pages_scraped} page(s) in ${data.result.total_elapsed_ms} ms`);
      loadSidebar();
    } catch (err) {
      $("#error-text").textContent = err.message;
      $("#error-banner").classList.remove("hidden");
      toast(`Error: ${err.message}`);
    } finally {
      btn.disabled = false;
      btn.querySelector("span").textContent = "Extract";
    }
  }

  $("#btn-close-error").addEventListener("click", () => $("#error-banner").classList.add("hidden"));

  $("#scrape-form").addEventListener("submit", (e) => {
    e.preventDefault();
    executeScrape();
  });

  $$(".seg-btn").forEach((b) => b.addEventListener("click", () => setMode(b.dataset.mode)));
  $("#btn-toggle-rules").addEventListener("click", () => $("#rules-drawer").classList.toggle("hidden"));
  $("#btn-add-field").addEventListener("click", () => addFieldRow());

  // Save Recipe Popover
  $("#btn-toggle-save").addEventListener("click", () => {
    if (!$("#url").value.trim()) return toast("Enter a URL first.");
    $("#save-popover").classList.toggle("hidden");
    if (!$("#save-popover").classList.contains("hidden")) $("#preset-name").focus();
  });
  $("#btn-cancel-save").addEventListener("click", () => $("#save-popover").classList.add("hidden"));
  $("#btn-confirm-save").addEventListener("click", async () => {
    const name = $("#preset-name").value.trim();
    if (!name) return toast("Enter a recipe name.");
    try {
      await api("/api/presets", {
        method: "POST",
        body: JSON.stringify({ ...readFormConfig(), name }),
      });
      $("#preset-name").value = "";
      $("#save-popover").classList.add("hidden");
      toast(`Saved recipe "${name}"`);
      loadSidebar();
    } catch (err) {
      toast(err.message);
    }
  });

  // Sample buttons
  $$(".sample-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const rawUrl = btn.dataset.sampleUrl || "";
      $("#url").value = rawUrl.startsWith("/") ? `${window.location.origin}${rawUrl}` : rawUrl;
      setMode(btn.dataset.sampleMode || "auto");
      executeScrape();
    });
  });

  // Visual Element Picker
  $("#btn-open-picker").addEventListener("click", async () => {
    const url = $("#url").value.trim();
    if (!url) return toast("Enter a Target URL first to launch the Visual Picker.");
    $("#picker-modal").classList.remove("hidden");
    $("#picked-info").textContent = "Loading sanitized page preview…";
    $("#picked-actions").classList.add("hidden");
    try {
      const res = await fetch("/api/picker-preview", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || `HTTP ${res.status}`);
      }
      $("#picker-frame").srcdoc = await res.text();
      $("#picked-info").textContent = "Hover and click any element below to capture its selector.";
    } catch (err) {
      $("#picked-info").textContent = `Preview error: ${err.message}`;
    }
  });

  window.addEventListener("message", (event) => {
    if (!event.data || event.data.type !== "harvestlab-pick") return;
    state.lastPick = event.data;
    const containerNote = event.data.containerCount
      ? ` · Repeating card (${event.data.containerCount} items): ${event.data.containerSelector}`
      : "";
    $("#picked-info").textContent = `Selected: ${event.data.selector}${containerNote}`;
    $("#picked-actions").classList.remove("hidden");
    $("#btn-use-container").classList.toggle("hidden", !event.data.containerSelector);
  });

  $("#btn-use-container").addEventListener("click", () => {
    if (!state.lastPick?.containerSelector) return;
    $("#item-selector").value = state.lastPick.containerSelector;
    setMode("custom");
    toast(`Set repeating container: ${state.lastPick.containerSelector}`);
  });

  $("#btn-add-picked-field").addEventListener("click", () => {
    if (!state.lastPick) return;
    const name = $("#picked-field-name").value.trim() || `field_${$$(".field-rule-row").length + 1}`;
    addFieldRow(name, state.lastPick.selector);
    $("#picked-field-name").value = "";
    setMode("custom");
    toast(`Added field "${name}"`);
  });

  $("#btn-close-picker").addEventListener("click", () => $("#picker-modal").classList.add("hidden"));
  $("#picker-backdrop").addEventListener("click", () => $("#picker-modal").classList.add("hidden"));

  // Sidebar clicks
  $("#preset-list").addEventListener("click", async (e) => {
    const del = e.target.closest("[data-del-preset]");
    if (del) {
      e.stopPropagation();
      await api(`/api/presets/${del.dataset.delPreset}`, { method: "DELETE" });
      loadSidebar();
      return;
    }
    const item = e.target.closest("[data-load-preset]");
    if (!item) return;
    const preset = ($("#preset-list")._data || []).find((p) => p.id === Number(item.dataset.loadPreset));
    if (preset) {
      applyConfig(preset);
      toast(`Loaded recipe "${preset.name}"`);
    }
  });

  $("#history-list").addEventListener("click", async (e) => {
    const del = e.target.closest("[data-del-history]");
    if (del) {
      e.stopPropagation();
      await api(`/api/history/${del.dataset.delHistory}`, { method: "DELETE" });
      loadSidebar();
      return;
    }
    const item = e.target.closest("[data-load-history]");
    if (!item) return;
    const run = await api(`/api/history/${item.dataset.loadHistory}`);
    applyConfig(run.config);
    showResult(run.id, run.result);
  });

  // Tabs & Export
  $("#result-tabs").addEventListener("click", (e) => {
    const tab = e.target.closest(".tab");
    if (!tab) return;
    state.activeTab = tab.dataset.tab;
    $$("#result-tabs .tab").forEach((t) => t.classList.toggle("active", t === tab));
    renderTab();
  });

  $("#table-filter").addEventListener("input", (e) => {
    state.filterQuery = e.target.value;
    renderTab();
  });

  $("#btn-copy-excel").addEventListener("click", async () => {
    if (!state.runId) return;
    const res = await fetch(`/api/history/${state.runId}/export?format=tsv`);
    const tsv = await res.text();
    try {
      await navigator.clipboard.writeText(tsv);
      toast("Copied table (TSV) — ready to paste into Excel or Google Sheets!");
    } catch {
      toast("Clipboard permission denied.");
    }
  });

  // Theme & Capabilities
  function applyTheme(theme) {
    document.documentElement.setAttribute("data-theme", theme);
    localStorage.setItem("harvestlab_theme", theme);
    $("#btn-theme").innerHTML = theme === "dark" ? SVG.sun : SVG.moon;
  }
  applyTheme(localStorage.getItem("harvestlab_theme") || "light");
  $("#btn-theme").addEventListener("click", () => {
    const cur = document.documentElement.getAttribute("data-theme");
    applyTheme(cur === "dark" ? "light" : "dark");
  });

  api("/api/capabilities")
    .then((c) => {
      $("#cap-js").textContent = c.playwright ? "Playwright JS + Trafilatura" : "Static + Trafilatura Ready";
      if (!c.playwright) {
        $("#js-toggle-wrap").title = "Optional: install playwright for JS rendering";
      }
    })
    .catch(() => {});

  loadSidebar();
})();
