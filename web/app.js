/* CR-EWIS v2.0 — Zero-Build Frontend Controller (Kaashverse Architecture) */
(function () {
  "use strict";

  var API = (window.CREWIS_CONFIG && window.CREWIS_CONFIG.apiBase) || "http://127.0.0.1:8001";
  var TOKEN_KEY = "crewis_session_token_v2";
  var currentUser = null;
  var currentAlerts = [];

  function esc(str) {
    return String(str == null ? "" : str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function formatINR(num) {
    var val = Number(num || 0);
    if (Math.abs(val) >= 1e7) return "₹" + (val / 1e7).toFixed(2) + " Cr";
    if (Math.abs(val) >= 1e5) return "₹" + (val / 1e5).toFixed(2) + " L";
    return "₹" + val.toLocaleString("en-IN", { maximumFractionDigits: 0 });
  }

  function getToken() {
    try { return sessionStorage.getItem(TOKEN_KEY) || ""; } catch (e) { return ""; }
  }

  function setToken(tok) {
    try {
      if (tok) sessionStorage.setItem(TOKEN_KEY, tok);
      else sessionStorage.removeItem(TOKEN_KEY);
    } catch (e) {}
  }

  async function apiFetch(path, opts) {
    var options = Object.assign({ headers: {} }, opts || {});
    var tok = getToken();
    if (tok) options.headers.Authorization = "Bearer " + tok;
    var res = await fetch(API + path, options);
    var data = null;
    try { data = await res.json(); } catch (e) { data = {}; }
    if (!res.ok) {
      throw new Error((data && (data.detail || data.message)) || ("HTTP " + res.status));
    }
    return data;
  }

  var dotsBtn = document.getElementById("dots-menu-btn");
  var dotsPanel = document.getElementById("dots-menu-panel");

  function closeDotsMenu() {
    if (!dotsBtn || !dotsPanel) return;
    dotsPanel.hidden = true;
    dotsBtn.setAttribute("aria-expanded", "false");
  }

  function toggleDotsMenu() {
    if (!dotsBtn || !dotsPanel) return;
    var nextOpen = dotsPanel.hidden;
    dotsPanel.hidden = !nextOpen;
    dotsBtn.setAttribute("aria-expanded", nextOpen ? "true" : "false");
  }

  if (dotsBtn && dotsPanel) {
    dotsBtn.addEventListener("click", function (ev) {
      ev.stopPropagation();
      toggleDotsMenu();
    });
    document.addEventListener("click", function (ev) {
      if (!dotsPanel.hidden && !dotsPanel.contains(ev.target) && ev.target !== dotsBtn) {
        closeDotsMenu();
      }
    });
    document.addEventListener("keydown", function (ev) {
      if (ev.key === "Escape") closeDotsMenu();
    });
  }

  function setNav(target) {
    closeDotsMenu();
    document.querySelectorAll(".view-panel").forEach(function (el) {
      el.classList.toggle("active", el.id === "view-" + target);
    });
    document.querySelectorAll(".menu-item").forEach(function (btn) {
      btn.classList.toggle("active", btn.getAttribute("data-nav") === target);
    });
    if (target === "portfolio") loadPortfolio();
    if (target === "ews") loadEws();
    if (target === "pricing") loadOverview();
    if (target === "workspace") refreshWorkspaceView();
    if (target === "superadmin") loadOwnerChallenge();
  }

  document.querySelectorAll("[data-nav]").forEach(function (el) {
    el.addEventListener("click", function (ev) {
      var target = el.getAttribute("data-nav");
      if (target) {
        ev.preventDefault();
        setNav(target);
        window.scrollTo({ top: 0, behavior: "smooth" });
      }
    });
  });

  async function checkApiHealth() {
    var pill = document.getElementById("api-status-pill");
    try {
      var h = await apiFetch("/health");
      pill.textContent = "API: Live (" + h.db_latency_ms + " ms)";
      pill.className = "status-pill live";
    } catch (e) {
      pill.textContent = "API: Offline (" + API + ")";
      pill.className = "status-pill err";
    }
  }

  async function loadOverview() {
    try {
      var ov = await apiFetch("/api/v1/public/overview");
      var govBox = document.getElementById("model-gov-box");
      var mg = ov.model_governance || {};
      var m = mg.metrics || {};
      govBox.innerHTML =
        "<p style='margin:0;'><strong>Model:</strong> <code>" + esc(mg.model_version || "PD_BASELINE_LR_v1.0_SYNTH") +
        "</code> &bull; <strong>As of:</strong> " + esc(mg.score_date || "N/A") +
        " &bull; <strong>Eligible Scored:</strong> " + esc(mg.eligible_scored_accounts || 0) +
        " &bull; <strong>ROC-AUC:</strong> " + esc(m.roc_auc != null ? m.roc_auc : "N/A") +
        " &bull; <strong>KS:</strong> " + esc(m.ks_statistic != null ? m.ks_statistic : "N/A") +
        " &bull; <strong>Brier:</strong> " + esc(m.brier_score != null ? m.brier_score : "N/A") +
        "</p><p class='muted' style='margin:0.4rem 0 0;font-size:0.8rem;'>" + esc(ov.disclaimer) + "</p>";

      var pGrid = document.getElementById("pricing-grid");
      pGrid.innerHTML = (ov.plans || []).map(function (p) {
        var featured = p.code === "LITE" ? " featured" : "";
        var feats = (p.features || []).map(function (f) { return "<li>" + esc(f) + "</li>"; }).join("");
        return (
          "<article class='glass-card plan-card" + featured + "'>" +
          "<div><span class='badge'>" + esc(p.badge) + "</span>" +
          "<h3 style='margin-top:0.5rem;'>" + esc(p.name) + "</h3>" +
          "<div class='plan-price'>₹" + Number(p.total_inr).toLocaleString("en-IN") + "</div>" +
          "<p class='muted' style='font-size:0.8rem;margin:0 0 0.7rem;'>" + esc(p.billing_cycle) + " &bull; " + esc(p.included_seats) + " seat(s) &bull; " + esc(p.max_loans_hint) + "</p>" +
          "<ul class='plan-list'>" + feats + "</ul></div>" +
          "<button class='btn " + (featured ? "btn-primary" : "") + "' type='button' data-pick-plan='" + esc(p.code) + "'>Select " + esc(p.name) + "</button>" +
          "</article>"
        );
      }).join("");
      document.querySelectorAll("[data-pick-plan]").forEach(function (btn) {
        btn.addEventListener("click", function () {
          document.getElementById("su-plan").value = btn.getAttribute("data-pick-plan");
          setNav("workspace");
        });
      });
    } catch (err) {
      document.getElementById("model-gov-box").innerHTML = "<span class='notice err'>Could not reach API: " + esc(err.message) + "</span>";
    }
  }

  function renderBars(containerId, rows, labelKey, valueKey, barClassFn) {
    var box = document.getElementById(containerId);
    var total = rows.reduce(function (s, r) { return s + Number(r[valueKey] || 0); }, 0) || 1;
    box.innerHTML = rows.map(function (r) {
      var val = Number(r[valueKey] || 0);
      var pct = Math.max(0, Math.min(100, (100 * val / total)));
      var cls = barClassFn ? barClassFn(r[labelKey]) : "";
      return (
        "<div class='bar-row'>" +
        "<div class='bar-meta'><span>" + esc(r[labelKey]) + "</span><span class='mono'>" + esc(r.accounts) + " loans &bull; " + esc(formatINR(val)) + " (" + pct.toFixed(1) + "%)</span></div>" +
        "<div class='bar-track'><div class='bar-fill " + cls + "' style='width:" + pct.toFixed(1) + "%'></div></div>" +
        "</div>"
      );
    }).join("");
  }

  async function loadPortfolio() {
    var shock = Number(document.getElementById("stress-slider").value || 0);
    document.getElementById("stress-label").textContent = (shock > 0 ? "+" : "") + shock + "%";
    try {
      var d = await apiFetch("/api/v1/public/portfolio/summary?stress_pct=" + encodeURIComponent(shock));
      var k = d.kpis;
      var kpis = [
        ["Outstanding Principal", formatINR(k.outstanding_principal), k.total_loans + " active loans (" + d.as_of_date + ")"],
        ["Overdue Amount", formatINR(k.overdue_amount), "PAR 1+: " + k.par_1_pct + "%"],
        ["PAR 30 / PAR 90", k.par_30_pct + "% / " + k.par_90_pct + "%", "RBI SMA-1+ & NPA 90+"],
        ["Expected Loss (45% LGD)", formatINR(k.expected_loss_45lgd), "Avg PD: " + k.avg_pd_pct + "% (" + k.eligible_pd_accounts + " eligible)"],
      ];
      document.getElementById("kpi-grid").innerHTML = kpis.map(function (item) {
        return "<div class='kpi-card'><div class='kpi-label'>" + esc(item[0]) + "</div><div class='kpi-value'>" + esc(item[1]) + "</div><div class='kpi-sub'>" + esc(item[2]) + "</div></div>";
      }).join("");

      renderBars("dpd-buckets-box", d.dpd_buckets, "bucket", "outstanding_principal", function (lbl) {
        if (lbl.indexOf("90+") >= 0) return "err";
        if (lbl.indexOf("61-89") >= 0 || lbl.indexOf("31-60") >= 0) return "warn";
        return "";
      });
      renderBars("risk-bands-box", d.risk_bands, "risk_band", "outstanding_principal", function (lbl) {
        if (lbl === "Critical Risk") return "err";
        if (lbl === "High Risk") return "warn";
        return "";
      });

      document.querySelector("#product-table tbody").innerHTML = (d.by_product || []).map(function (r) {
        return "<tr><td><code>" + esc(r.product_code) + "</code></td><td>" + esc(r.accounts) + "</td><td>" + esc(formatINR(r.outstanding_principal)) + "</td><td>" + esc(r.par_30_pct) + "%</td></tr>";
      }).join("");
      document.querySelector("#region-table tbody").innerHTML = (d.by_region || []).map(function (r) {
        return "<tr><td>" + esc(r.region) + "</td><td>" + esc(r.accounts) + "</td><td>" + esc(formatINR(r.outstanding_principal)) + "</td><td>" + esc(r.par_30_pct) + "%</td></tr>";
      }).join("");
    } catch (err) {
      document.getElementById("kpi-grid").innerHTML = "<div class='notice err'>Portfolio load failed: " + esc(err.message) + "</div>";
    }
  }

  document.getElementById("stress-slider").addEventListener("input", function () {
    document.getElementById("stress-label").textContent = (this.value > 0 ? "+" : "") + this.value + "%";
  });
  document.getElementById("stress-slider").addEventListener("change", loadPortfolio);

  function renderEwsTable() {
    var sev = document.getElementById("ews-severity-filter").value;
    var rows = currentAlerts.filter(function (a) { return sev === "ALL" || a.severity === sev; });
    var tbody = document.querySelector("#ews-table tbody");
    if (!rows.length) {
      tbody.innerHTML = "<tr><td colspan='9' class='muted'>No alerts match filter.</td></tr>";
      return;
    }
    tbody.innerHTML = rows.map(function (a) {
      var actionHtml = currentUser
        ? "<select data-disp-id='" + esc(a.alert_id) + "' style='min-width:130px;padding:0.3rem;'>" +
          ["OPEN", "UNDER_REVIEW", "ESCALATED", "RESOLVED", "FALSE_POSITIVE"].map(function (st) {
            return "<option value='" + st + "'" + (a.disposition_status === st ? " selected" : "") + ">" + st + "</option>";
          }).join("") + "</select>"
        : "<span class='muted' style='font-size:0.75rem;'>Login to triage</span>";
      return (
        "<tr>" +
        "<td><code>" + esc(a.loan_id) + "</code></td>" +
        "<td><code>" + esc(a.rule_id) + "</code></td>" +
        "<td><span class='badge " + esc(a.severity) + "'>" + esc(a.severity) + "</span></td>" +
        "<td>" + esc(a.dpd) + "</td>" +
        "<td>" + esc(formatINR(a.outstanding_principal)) + "</td>" +
        "<td>" + esc(a.risk_band) + "</td>" +
        "<td><span class='badge " + esc(a.disposition_status) + "'>" + esc(a.disposition_status) + "</span></td>" +
        "<td style='max-width:260px;'>" + esc(a.summary) + "</td>" +
        "<td>" + actionHtml + "</td>" +
        "</tr>"
      );
    }).join("");

    tbody.querySelectorAll("[data-disp-id]").forEach(function (sel) {
      sel.addEventListener("change", async function () {
        var alertId = sel.getAttribute("data-disp-id");
        var fb = document.getElementById("ews-feedback");
        try {
          await apiFetch("/api/v1/workspace/ews/dispositions", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ alert_id: alertId, new_status: sel.value, notes: "Updated via CR-EWIS web console" }),
          });
          fb.innerHTML = "<div class='notice ok'>Saved disposition <code>" + esc(sel.value) + "</code> for <code>" + esc(alertId) + "</code> in database.</div>";
          loadEws();
        } catch (err) {
          fb.innerHTML = "<div class='notice err'>" + esc(err.message) + "</div>";
        }
      });
    });
  }

  async function loadEws() {
    try {
      var endpoint = currentUser ? "/api/v1/workspace/ews/alerts" : "/api/v1/public/ews/alerts";
      var data = await apiFetch(endpoint);
      currentAlerts = data.alerts || [];
      renderEwsTable();
    } catch (err) {
      document.querySelector("#ews-table tbody").innerHTML = "<tr><td colspan='9' class='muted'>Error: " + esc(err.message) + "</td></tr>";
    }
  }
  document.getElementById("ews-severity-filter").addEventListener("change", renderEwsTable);

  document.getElementById("csv-form").addEventListener("submit", async function (ev) {
    ev.preventDefault();
    var fileInput = document.getElementById("csv-file-input");
    var out = document.getElementById("csv-result");
    if (!fileInput.files || !fileInput.files[0]) return;
    var fd = new FormData();
    fd.append("file", fileInput.files[0]);
    try {
      out.innerHTML = "<div class='notice'>Scoring CSV in volatile RAM...</div>";
      var d = await apiFetch("/api/v1/public/portfolio/analyze-csv", { method: "POST", body: fd });
      var k = d.summary.kpis;
      out.innerHTML =
        "<div class='notice ok'><strong>Validated &amp; scored in RAM (zero disk write):</strong> " +
        esc(k.total_loans) + " loans &bull; POS: " + esc(formatINR(k.outstanding_principal)) +
        " &bull; PAR 30: " + esc(k.par_30_pct) + "% &bull; PAR 90: " + esc(k.par_90_pct) +
        "% &bull; EWS Alerts: " + esc(k.ews_alert_count) + "</div>";
    } catch (err) {
      out.innerHTML = "<div class='notice err'>" + esc(err.message) + "</div>";
    }
  });

  async function refreshWorkspaceView() {
    var forms = document.getElementById("auth-forms-view");
    var cons = document.getElementById("console-view");
    var navBtn = document.getElementById("nav-workspace-btn");
    if (!getToken()) {
      currentUser = null;
      forms.style.display = "grid";
      cons.style.display = "none";
      navBtn.textContent = "Login / Sign Up";
      return;
    }
    try {
      var me = await apiFetch("/api/v1/auth/me");
      currentUser = me.user;
      forms.style.display = "none";
      cons.style.display = "block";
      navBtn.textContent = "Console (" + currentUser.role + ")";
      document.getElementById("ws-org-id").textContent = currentUser.org_id + " • " + currentUser.workspace_status;
      document.getElementById("ws-title").textContent = currentUser.desk_title || currentUser.org_name;
      document.getElementById("ws-meta").textContent = currentUser.name + " (" + currentUser.email + ") • Plan: " + currentUser.plan_name + " • Role: " + currentUser.role;

      var body = document.getElementById("console-body");
      if (currentUser.is_owner) {
        var ov = await apiFetch("/api/v1/owner/overview");
        body.innerHTML =
          "<div class='glass-card'><h3>Registered Workspaces (" + ov.tenants.length + ")</h3>" +
          "<p class='muted'>Verified Revenue: <strong>₹" + Number(ov.verified_revenue_inr).toLocaleString("en-IN") + "</strong></p>" +
          "<div class='table-wrap'><table><thead><tr><th>Org</th><th>Plan</th><th>Status</th><th>Seats</th></tr></thead><tbody>" +
          ov.tenants.map(function (t) { return "<tr><td>" + esc(t.org_name) + "</td><td>" + esc(t.plan_code) + "</td><td>" + esc(t.status) + "</td><td>" + esc(t.seats) + "</td></tr>"; }).join("") +
          "</tbody></table></div></div>" +
          "<div class='glass-card'><h3>Payment Approval Queue</h3><div class='table-wrap'><table><thead><tr><th>Req</th><th>Type</th><th>Amount</th><th>Status</th><th>Action</th></tr></thead><tbody>" +
          ov.payments.map(function (p) {
            var btn = p.status === "PENDING" ? "<button class='btn btn-primary' type='button' data-approve='" + esc(p.request_id) + "'>Approve</button>" : "Done";
            return "<tr><td><code>" + esc(p.request_id) + "</code></td><td>" + esc(p.request_type) + "</td><td>₹" + esc(p.amount_inr) + "</td><td>" + esc(p.status) + "</td><td>" + btn + "</td></tr>";
          }).join("") +
          "</tbody></table></div></div>";
        body.querySelectorAll("[data-approve]").forEach(function (b) {
          b.addEventListener("click", async function () {
            await apiFetch("/api/v1/owner/payments/" + encodeURIComponent(b.getAttribute("data-approve")) + "/approve", { method: "POST" });
            refreshWorkspaceView();
          });
        });
      } else if (currentUser.role === "Workspace Admin") {
        var adm = await apiFetch("/api/v1/admin/workspace");
        var w = adm.workspace;
        body.innerHTML =
          "<div class='glass-card'><h3>Workspace Summary</h3>" +
          "<p>Status: <strong>" + esc(w.status) + "</strong><br/>Plan: <strong>" + esc(w.plan_name) + "</strong><br/>Seats: <strong>" + esc(w.used_seats) + " / " + esc(w.purchased_seats) + "</strong><br/>Total Billed: <strong>₹" + Number(w.total_billed_inr).toLocaleString("en-IN") + "</strong></p></div>" +
          "<div class='glass-card'><h3>Team Members</h3><div class='table-wrap'><table><thead><tr><th>Name</th><th>Email</th><th>Role</th><th>Status</th></tr></thead><tbody>" +
          w.users.map(function (u) { return "<tr><td>" + esc(u.name) + "</td><td>" + esc(u.email) + "</td><td>" + esc(u.role) + "</td><td>" + esc(u.status) + "</td></tr>"; }).join("") +
          "</tbody></table></div></div>";
      } else {
        body.innerHTML = "<div class='glass-card'><h3>Analyst Workspace</h3><p class='muted'>Open the EWS Alerts tab to triage alerts and persist dispositions to Neon PostgreSQL.</p></div>";
      }
    } catch (err) {
      setToken("");
      currentUser = null;
      forms.style.display = "grid";
      cons.style.display = "none";
      navBtn.textContent = "Login / Sign Up";
    }
  }

  document.getElementById("login-form").addEventListener("submit", async function (ev) {
    ev.preventDefault();
    var msg = document.getElementById("login-msg");
    try {
      var data = await apiFetch("/api/v1/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          identifier: document.getElementById("login-ident").value,
          password: document.getElementById("login-pwd").value,
          confirm_adult_21: document.getElementById("login-adult").checked,
        }),
      });
      setToken(data.access_token);
      msg.innerHTML = "<div class='notice ok'>Signed in!</div>";
      refreshWorkspaceView();
    } catch (err) {
      msg.innerHTML = "<div class='notice err'>" + esc(err.message) + "</div>";
    }
  });

  document.getElementById("signup-form").addEventListener("submit", async function (ev) {
    ev.preventDefault();
    var msg = document.getElementById("signup-msg");
    try {
      var data = await apiFetch("/api/v1/auth/signup", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          org_name: document.getElementById("su-org").value,
          admin_name: document.getElementById("su-name").value,
          admin_email: document.getElementById("su-email").value,
          phone: document.getElementById("su-phone").value,
          admin_password: document.getElementById("su-pwd").value,
          plan_code: document.getElementById("su-plan").value,
          confirm_adult_21: document.getElementById("su-adult").checked,
        }),
      });
      setToken(data.access_token);
      msg.innerHTML = "<div class='notice ok'>Workspace created (<code>" + esc(data.user.org_id) + "</code>)!</div>";
      refreshWorkspaceView();
    } catch (err) {
      msg.innerHTML = "<div class='notice err'>" + esc(err.message) + "</div>";
    }
  });

  document.getElementById("logout-btn").addEventListener("click", function () {
    setToken("");
    currentUser = null;
    refreshWorkspaceView();
  });

  document.getElementById("erasure-form").addEventListener("submit", async function (ev) {
    ev.preventDefault();
    var msg = document.getElementById("erasure-msg");
    try {
      var d = await apiFetch("/api/v1/public/privacy/erasure", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          subject_token: document.getElementById("er-token").value,
          reason: document.getElementById("er-reason").value,
        }),
      });
      msg.innerHTML = "<div class='notice ok'>Ticket <code>" + esc(d.ticket_id) + "</code> logged (SLA: " + esc(d.sla) + ").</div>";
    } catch (err) {
      msg.innerHTML = "<div class='notice err'>" + esc(err.message) + "</div>";
    }
  });

  // BYODB dynamic form & submit
  function syncByodbFields() {
    var eng = document.getElementById("byodb-engine").value;
    var sqlFields = document.getElementById("byodb-sql-fields");
    var mongoExtra = document.getElementById("byodb-mongo-extra");
    var tableWrap = document.getElementById("byodb-table-wrap");
    var sqlWrap = document.getElementById("byodb-sql-wrap");
    var fileWrap = document.getElementById("byodb-file-wrap");
    var qMode = document.getElementById("byodb-qmode").value;
    var portInput = document.getElementById("byodb-port");

    var ports = { postgresql: "5432", oracle: "1521", mssql: "1433", mongodb: "27017" };
    portInput.placeholder = ports[eng] || "";

    if (eng === "csv_excel") {
      sqlFields.style.display = "none";
      mongoExtra.style.display = "none";
      tableWrap.style.display = "none";
      sqlWrap.style.display = "none";
      fileWrap.style.display = "block";
      document.getElementById("byodb-file-label").textContent = "Upload .csv or .xlsx file (max 5 MB)";
      document.getElementById("byodb-file").accept = ".csv,.xlsx";
    } else if (eng === "sqlite") {
      sqlFields.style.display = "none";
      mongoExtra.style.display = "none";
      fileWrap.style.display = "block";
      tableWrap.style.display = qMode === "table" ? "block" : "none";
      sqlWrap.style.display = qMode === "sql" ? "block" : "none";
      document.getElementById("byodb-file-label").textContent = "Upload SQLite (.db / .sqlite / .sqlite3, max 5 MB)";
      document.getElementById("byodb-file").accept = ".db,.sqlite,.sqlite3";
      document.getElementById("byodb-table-label").textContent = "SQLite Table / View Name";
    } else if (eng === "mongodb") {
      sqlFields.style.display = "grid";
      mongoExtra.style.display = "grid";
      fileWrap.style.display = "none";
      tableWrap.style.display = "block";
      sqlWrap.style.display = "none";
      document.getElementById("byodb-table-label").textContent = "MongoDB Collection Name";
    } else {
      sqlFields.style.display = "grid";
      mongoExtra.style.display = "none";
      fileWrap.style.display = "none";
      tableWrap.style.display = qMode === "table" ? "block" : "none";
      sqlWrap.style.display = qMode === "sql" ? "block" : "none";
      document.getElementById("byodb-table-label").textContent = "Schema.Table / View Name";
    }
  }

  document.getElementById("byodb-engine").addEventListener("change", syncByodbFields);
  document.getElementById("byodb-qmode").addEventListener("change", syncByodbFields);
  syncByodbFields();

  document.getElementById("byodb-form").addEventListener("submit", async function (ev) {
    ev.preventDefault();
    var eng = document.getElementById("byodb-engine").value;
    var out = document.getElementById("byodb-result");
    try {
      out.innerHTML = "<div class='notice'>Connecting &amp; scoring in volatile RAM...</div>";
      var data;
      if (eng === "csv_excel") {
        var f1 = document.getElementById("byodb-file").files[0];
        if (!f1) throw new Error("Select a .csv or .xlsx file first.");
        var fd1 = new FormData();
        fd1.append("file", f1);
        data = await apiFetch("/api/v1/public/portfolio/analyze-csv", { method: "POST", body: fd1 });
      } else if (eng === "sqlite") {
        var f2 = document.getElementById("byodb-file").files[0];
        if (!f2) throw new Error("Select a .db / .sqlite file first.");
        var fd2 = new FormData();
        fd2.append("file", f2);
        fd2.append("query_mode", document.getElementById("byodb-qmode").value);
        fd2.append("table_name", document.getElementById("byodb-table").value);
        fd2.append("custom_sql", document.getElementById("byodb-sql").value);
        data = await apiFetch("/api/v1/workspace/byodb/sqlite", { method: "POST", body: fd2 });
      } else {
        data = await apiFetch("/api/v1/workspace/byodb/connect", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            engine: eng,
            host: document.getElementById("byodb-host").value,
            port: document.getElementById("byodb-port").value,
            database: document.getElementById("byodb-db").value,
            username: document.getElementById("byodb-user").value,
            password: document.getElementById("byodb-pwd").value,
            query_mode: document.getElementById("byodb-qmode").value,
            table_name: document.getElementById("byodb-table").value,
            custom_sql: document.getElementById("byodb-sql").value,
            mongo_uri: document.getElementById("byodb-mongo-uri").value,
            mongo_filter_json: document.getElementById("byodb-mongo-filter").value,
          }),
        });
      }
      var k = data.summary.kpis;
      var topRows = (data.alerts || []).slice(0, 10).map(function (a) {
        return "<tr><td><code>" + esc(a.loan_id) + "</code></td><td><code>" + esc(a.rule_id) + "</code></td><td><span class='badge " + esc(a.severity) + "'>" + esc(a.severity) + "</span></td><td>" + esc(a.dpd) + "</td><td>" + esc(formatINR(a.outstanding_principal)) + "</td><td>" + esc(a.risk_band) + "</td></tr>";
      }).join("");
      out.innerHTML =
        "<div class='notice ok'><strong>Connected (" + esc(data.summary.source) + ") &mdash; zero credentials saved:</strong> " +
        esc(k.total_loans) + " loans &bull; POS: " + esc(formatINR(k.outstanding_principal)) +
        " &bull; PAR 30: " + esc(k.par_30_pct) + "% &bull; PAR 90: " + esc(k.par_90_pct) +
        "% &bull; EWS Alerts: " + esc(k.ews_alert_count) + "</div>" +
        (topRows ? "<div class='table-wrap' style='margin-top:0.8rem;'><table><thead><tr><th>Loan</th><th>Rule</th><th>Severity</th><th>DPD</th><th>POS</th><th>PD Band</th></tr></thead><tbody>" + topRows + "</tbody></table></div>" : "");
      document.getElementById("byodb-pwd").value = "";
    } catch (err) {
      out.innerHTML = "<div class='notice err'>" + esc(err.message) + "</div>";
    }
  });

  // Super Admin Captcha Login (Kaashverse c2 style)
  var saChallengeToken = "";

  async function loadOwnerChallenge() {
    var sub = document.getElementById("sa-mode-subtitle");
    var qEl = document.getElementById("sa-captcha-question");
    var msg = document.getElementById("sa-login-msg");
    if (!sub || !qEl) return;
    msg.innerHTML = "";
    try {
      var modeInfo = await apiFetch("/api/v1/owner/auth/mode");
      if (!modeInfo.enabled) {
        sub.textContent = "Super Admin login is currently disabled on the server.";
        qEl.textContent = "----";
        saChallengeToken = "";
        return;
      }
      sub.textContent = modeInfo.mode === "dynamic-captcha"
        ? "Dynamic challenge mode active. Enter your owner credentials to unlock."
        : "Signed captcha gate active. Enter your Platform Owner credentials to unlock.";
      var ch = await apiFetch("/api/v1/owner/auth/challenge");
      saChallengeToken = ch.challenge_token || "";
      qEl.textContent = ch.question || "----";
      document.getElementById("sa-captcha-answer").value = "";
    } catch (err) {
      sub.textContent = "Unable to load security challenge.";
      qEl.textContent = "----";
      msg.innerHTML = "<div class='notice err'>" + esc(err.message) + "</div>";
    }
  }

  document.getElementById("sa-captcha-refresh").addEventListener("click", loadOwnerChallenge);

  document.getElementById("sa-login-form").addEventListener("submit", async function (ev) {
    ev.preventDefault();
    var msg = document.getElementById("sa-login-msg");
    try {
      if (!saChallengeToken) await loadOwnerChallenge();
      var data = await apiFetch("/api/v1/owner/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          username: document.getElementById("sa-username").value,
          password: document.getElementById("sa-password").value,
          captcha_answer: document.getElementById("sa-captcha-answer").value,
          challenge_token: saChallengeToken,
        }),
      });
      setToken(data.access_token);
      saChallengeToken = "";
      document.getElementById("sa-password").value = "";
      document.getElementById("sa-captcha-answer").value = "";
      msg.innerHTML = "<div class='notice ok'>Unlocked! Opening Command Center...</div>";
      setNav("workspace");
    } catch (err) {
      msg.innerHTML = "<div class='notice err'>" + esc(err.message) + "</div>";
      saChallengeToken = "";
      loadOwnerChallenge();
    }
  });

  // Boot + support direct hash links (e.g. /#superadmin, /#portfolio)
  checkApiHealth();
  loadOverview();
  if (getToken()) refreshWorkspaceView();
  var initialHash = (window.location.hash || "").replace(/^#/, "").trim().toLowerCase();
  if (initialHash && document.getElementById("view-" + initialHash)) {
    setNav(initialHash);
  }
})();
