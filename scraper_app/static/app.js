(() => {
  const $ = (s) => document.querySelector(s);
  const $$ = (s) => Array.from(document.querySelectorAll(s));

  const state = {
    runId: null,
    result: null,
    activeTab: "records",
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
    if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
    return data;
  }

  // ── Field Rule Rows ─────────────────────────────────────────────────────

  function addFieldRow(name = "", selector = "") {
    const row = document.createElement("div");
    row.className = "field-rule-row";
    row.innerHTML = `
      <input type="text" class="f-name" placeholder="Field name (e.g. title)" value="${esc(name)}" />
      <input type="text" class="f-sel" placeholder="CSS rule (e.g. h3 a@title or .price)" value="${esc(selector)}" />
      <button type="button" class="btn btn-ghost btn-sm f-del">✕</button>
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
      item_selector: $("#item-selector").value.trim(),
      next_page_selector: $("#next-selector").value.trim(),
      max_pages: Number($("#max-pages").value) || 1,
      delay_seconds: Number($("#delay").value) || 0,
      respect_robots: $("#respect-robots").checked,
      fields: readFields(),
    };
  }

  function applyConfigToForm(cfg) {
    $("#url").value = cfg.url || "";
    $("#item-selector").value = cfg.item_selector || "";
    $("#next-selector").value = cfg.next_page_selector || "";
    $("#max-pages").value = cfg.max_pages || 1;
    $("#delay").value = cfg.delay_seconds ?? 0.5;
    $("#respect-robots").checked = cfg.respect_robots !== false;
    $("#fields-container").innerHTML = "";
    Object.entries(cfg.fields || {}).forEach(([k, v]) => addFieldRow(k, v));
  }

  // ── Sidebar Loading ─────────────────────────────────────────────────────

  async function loadSidebar() {
    const [pRes, hRes] = await Promise.all([api("/api/presets"), api("/api/history")]);

    const pList = $("#preset-list");
    if (!pRes.presets.length) {
      pList.innerHTML = `<p class="muted">No saved presets</p>`;
    } else {
      pList.innerHTML = pRes.presets
        .map(
          (p) => `
        <div class="side-item" data-load-preset="${p.id}">
          <div>
            <div class="side-item-title">${esc(p.name)}</div>
            <div class="side-item-sub">${esc(p.url)}</div>
          </div>
          <button class="side-del" data-del-preset="${p.id}" title="Delete">✕</button>
        </div>`
        )
        .join("");
      pList._data = pRes.presets;
    }

    const hList = $("#history-list");
    if (!hRes.history.length) {
      hList.innerHTML = `<p class="muted">No scrapes yet</p>`;
    } else {
      hList.innerHTML = hRes.history
        .map(
          (h) => `
        <div class="side-item" data-load-history="${h.id}">
          <div>
            <div class="side-item-title">${esc(h.title || h.url)}</div>
            <div class="side-item-sub">${h.pages_scraped}p · ${h.records_count} rec · ${h.links_count} links</div>
          </div>
          <button class="side-del" data-del-history="${h.id}" title="Delete">✕</button>
        </div>`
        )
        .join("");
    }
  }

  // ── Results Rendering ───────────────────────────────────────────────────

  function showResult(runId, result) {
    state.runId = runId;
    state.result = result;
    $("#results-card").classList.remove("hidden");

    const title = result.metadata?.title || result.url;
    $("#res-title").textContent = title;
    $("#res-meta").textContent = `${result.url} · ${result.pages_scraped} page(s) · ${result.total_elapsed_ms} ms`;

    $("#dl-json").href = `/api/history/${runId}/export?format=json`;
    $("#dl-csv").href = `/api/history/${runId}/export?format=csv`;
    $("#dl-md").href = `/api/history/${runId}/export?format=md`;

    $("#cnt-records").textContent = (result.records || []).length;
    $("#cnt-tables").textContent = (result.tables || []).length;
    $("#cnt-links").textContent = (result.links || []).length;
    $("#cnt-images").textContent = (result.images || []).length;

    state.activeTab = (result.records || []).length ? "records" : "links";
    $$(".tab").forEach((t) => t.classList.toggle("active", t.dataset.tab === state.activeTab));
    renderTab();
  }

  function renderTab() {
    const r = state.result;
    if (!r) return;
    const box = $("#tab-content");

    if (state.activeTab === "records") {
      if (!r.records?.length) {
        box.innerHTML = `<p class="muted">No custom CSS fields configured for this run — view auto-extracted Links, Tables, Images, or Text tabs.</p>`;
        return;
      }
      const cols = Object.keys(r.records[0]);
      box.innerHTML = `
        <table>
          <thead><tr>${cols.map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead>
          <tbody>
            ${r.records
              .map((row) => `<tr>${cols.map((c) => `<td>${esc(row[c])}</td>`).join("")}</tr>`)
              .join("")}
          </tbody>
        </table>`;
      return;
    }

    if (state.activeTab === "tables") {
      if (!r.tables?.length) {
        box.innerHTML = `<p class="muted">No HTML tables found on the scraped page(s).</p>`;
        return;
      }
      box.innerHTML = r.tables
        .map(
          (t) => `
        <h4 style="margin: 10px 0 6px;">Table #${t.index}</h4>
        <table>
          ${t.headers?.length ? `<thead><tr>${t.headers.map((h) => `<th>${esc(h)}</th>`).join("")}</tr></thead>` : ""}
          <tbody>${t.rows.map((row) => `<tr>${row.map((c) => `<td>${esc(c)}</td>`).join("")}</tr>`).join("")}</tbody>
        </table>`
        )
        .join("");
      return;
    }

    if (state.activeTab === "links") {
      if (!r.links?.length) {
        box.innerHTML = `<p class="muted">No links found.</p>`;
        return;
      }
      box.innerHTML = `
        <table>
          <thead><tr><th>Text</th><th>URL</th><th>Type</th></tr></thead>
          <tbody>
            ${r.links
              .slice(0, 300)
              .map(
                (l) => `
              <tr>
                <td>${esc(l.text || "(no text)")}</td>
                <td><a href="${esc(l.url)}" target="_blank" rel="noopener">${esc(l.url)}</a></td>
                <td>${l.internal ? "Internal" : "External"}</td>
              </tr>`
              )
              .join("")}
          </tbody>
        </table>`;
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

    if (state.activeTab === "text") {
      box.innerHTML = `
        <p><strong>Description:</strong> ${esc(r.metadata?.description || "—")}</p>
        <p style="margin: 6px 0 12px;"><strong>Canonical:</strong> ${esc(r.metadata?.canonical || "—")}</p>
        <pre>${esc(r.text_preview || "No text preview available.")}</pre>`;
      return;
    }

    box.innerHTML = `<pre>${esc(JSON.stringify(r, null, 2))}</pre>`;
  }

  // ── Events ──────────────────────────────────────────────────────────────

  $("#btn-add-field").addEventListener("click", () => addFieldRow());

  $("#btn-reset").addEventListener("click", () => {
    $("#scrape-form").reset();
    $("#fields-container").innerHTML = "";
  });

  $("#scrape-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = $("#btn-run");
    btn.disabled = true;
    btn.textContent = "Scraping...";
    try {
      const cfg = readFormConfig();
      const data = await api("/api/scrape", { method: "POST", body: JSON.stringify(cfg) });
      showResult(data.run_id, data.result);
      toast(`Scraped ${data.result.pages_scraped} page(s) in ${data.result.total_elapsed_ms} ms`);
      loadSidebar();
    } catch (err) {
      toast(`Error: ${err.message}`);
    } finally {
      btn.disabled = false;
      btn.textContent = "▶ Run Scrape";
    }
  });

  $("#btn-save-preset").addEventListener("click", async () => {
    const cfg = readFormConfig();
    if (!cfg.url) {
      toast("Enter a Target URL first.");
      return;
    }
    const name = prompt("Preset name:");
    if (!name?.trim()) return;
    try {
      await api("/api/presets", { method: "POST", body: JSON.stringify({ ...cfg, name: name.trim() }) });
      toast("Preset saved");
      loadSidebar();
    } catch (err) {
      toast(err.message);
    }
  });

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
      applyConfigToForm(preset);
      toast(`Loaded preset "${preset.name}"`);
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
    applyConfigToForm(run.config);
    showResult(run.id, run.result);
  });

  $("#result-tabs").addEventListener("click", (e) => {
    const tab = e.target.closest(".tab");
    if (!tab) return;
    state.activeTab = tab.dataset.tab;
    $$(".tab").forEach((t) => t.classList.toggle("active", t === tab));
    renderTab();
  });

  const savedTheme = localStorage.getItem("scrapecraft_theme") || "dark";
  document.documentElement.setAttribute("data-theme", savedTheme);
  $("#btn-theme").textContent = savedTheme === "dark" ? "☀️ Light Mode" : "🌙 Dark Mode";
  $("#btn-theme").addEventListener("click", () => {
    const next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    localStorage.setItem("scrapecraft_theme", next);
    $("#btn-theme").textContent = next === "dark" ? "☀️ Light Mode" : "🌙 Dark Mode";
  });

  loadSidebar();
})();
