(function () {
  "use strict";

  var NS = "http://www.w3.org/2000/svg";
  var state = {
    payload: null,
    root: "JKM",
    season: "2027-SUM",
    telemetryResolution: "raw",
    telemetryLatency: "all",
    anomalyFilter: null,
    selectedObs: null,
    mapDestinations: [],
    dragId: null,
    tooltipCache: {},
    drawerOpen: false,
    refreshBusy: false,
    domainLoaded: false
  };

  function qs(selector, root) {
    return (root || document).querySelector(selector);
  }

  function qsa(selector, root) {
    return Array.prototype.slice.call((root || document).querySelectorAll(selector));
  }

  function esc(value) {
    return String(value === null || value === undefined ? "" : value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function isNum(value) {
    return typeof value === "number" && isFinite(value);
  }

  function fmt(value, digits) {
    if (!isNum(value)) return "PIT_MISSING";
    return value.toFixed(digits === undefined ? 2 : digits);
  }

  function money(value, digits) {
    if (!isNum(value)) return "PIT_MISSING";
    return "$" + value.toFixed(digits === undefined ? 2 : digits);
  }

  function pct(value, digits) {
    if (!isNum(value)) return "PIT_MISSING";
    return value.toFixed(digits === undefined ? 1 : digits) + "%";
  }

  function signed(value, digits) {
    if (!isNum(value)) return "PIT_MISSING";
    if (Math.abs(value) < 0.0005) return "0.000";
    return (value > 0 ? "+" : "") + value.toFixed(digits === undefined ? 2 : digits);
  }

  function svgEl(tag, attrs) {
    var node = document.createElementNS(NS, tag);
    if (attrs) {
      Object.keys(attrs).forEach(function (key) {
        if (attrs[key] !== null && attrs[key] !== undefined) node.setAttribute(key, String(attrs[key]));
      });
    }
    return node;
  }

  function svgText(parent, x, y, value, cls, attrs) {
    var node = svgEl("text", Object.assign({ x: x, y: y, "class": cls || "" }, attrs || {}));
    node.textContent = value;
    parent.appendChild(node);
    return node;
  }

  function svgClear(node) {
    while (node.firstChild) node.removeChild(node.firstChild);
  }

  function stateOf(status) {
    if (status === "OBSERVED" || status === "MEASURED" || status === "positive") return "ok";
    if (status === "PIT_MISSING" || status === "ACCESS_CONSTRAINT" || status === "INSUFFICIENT_PIT") return "missing";
    return "partial";
  }

  function telemetryState(item) {
    if (item.status === "MEASURED") return "ok";
    return String(item.detail || "").indexOf("RUNTIME_API_CONSTRAINT") >= 0 ? "constraint" : "missing";
  }

  function moduleById(id) {
    if (!state.payload) return null;
    return state.payload.modules.filter(function (item) { return item.module_id === id; })[0] || null;
  }

  function setBadge(node, status) {
    if (!node) return;
    node.textContent = status;
    node.setAttribute("data-state", stateOf(status));
  }

  function firstContract(root, month) {
    if (!state.payload) return null;
    return state.payload.contracts.filter(function (row) {
      return row.contract_root === root && row.contract_month === month;
    })[0] || null;
  }

  function selectedContract() {
    return firstContract(state.root, state.season);
  }

  function observationMatchesFilter(row) {
    return String(row.entity_key || "") === state.root + ":" + seasonMonth(state.season);
  }

  function renderCrossFilter() {
    qsa(".module").forEach(function (section) {
      var header = qs(".module-header", section);
      if (!header) return;
      var chip = qs(".cross-filter-chip", header);
      if (!chip) {
        chip = document.createElement("span");
        chip.className = "cross-filter-chip";
        chip.setAttribute("role", "status");
        header.appendChild(chip);
      }
      chip.textContent = "FILTER " + state.root + " · " + state.season;
      chip.setAttribute("data-root", state.root);
      chip.setAttribute("data-season", state.season);
      section.setAttribute("data-filter-root", state.root);
      section.setAttribute("data-filter-season", state.season);
    });
  }

  function renderStatus() {
    var payload = state.payload;
    var strip = qs("#status-strip");
    var items = [
      ["AS OF", payload.as_of_utc],
      ["INPUTS", payload.pit_badges.observed_inputs + "/" + payload.pit_badges.total_inputs + " OBSERVED"],
      ["PIT CONSTRAINTS", String(payload.pit_badges.access_constraints)],
      ["TELEMETRY", payload.telemetry.measured + "/" + payload.telemetry.items_total + " MEASURED"],
      ["MONTHLY SPEND", money(payload.cost_governor.spend_usd, 4) + " / " + money(payload.cost_governor.hard_cap_usd, 2)]
    ];
    strip.innerHTML = items.map(function (item) {
      return "<span>" + esc(item[0]) + " <b>" + esc(item[1]) + "</b></span>";
    }).join("");
    qsa(".module").forEach(function (section) {
      var id = Number(section.getAttribute("data-module"));
      var module = moduleById(id);
      setBadge(qs("[data-status]", section), module ? module.status : "PIT_MISSING");
    });
    var asOf = qs("#as-of-value");
    if (asOf) asOf.textContent = payload.as_of_utc;
  }

  function renderSourceRegistry() {
    var inputs = state.payload.inputs || [];
    var body = qs("#source-registry-table tbody");
    var summary = qs("#source-registry-summary");
    if (!body || !summary) return;
    var observed = inputs.filter(function (item) { return Number(item.observations) > 0; }).length;
    var partial = inputs.filter(function (item) { return Number(item.observations) > 0 && Number(item.constraints) > 0; }).length;
    var blocked = inputs.length - observed;
    var constraints = inputs.reduce(function (total, item) { return total + Number(item.constraints || 0); }, 0);
    summary.innerHTML = [
      ["REQUIRED", String(inputs.length)],
      ["OBSERVED", String(observed)],
      ["PARTIAL", String(partial)],
      ["BLOCKED", String(blocked)],
      ["CONSTRAINTS", String(constraints)]
    ].map(function (item) {
      return "<span>" + esc(item[0]) + " <b>" + esc(item[1]) + "</b></span>";
    }).join("");
    body.innerHTML = inputs.map(function (item) {
      var observations = Number(item.observations || 0);
      var itemConstraints = Number(item.constraints || 0);
      var coverage = observations === 0 ? "ACCESS_CONSTRAINT" : itemConstraints > 0 ? "PARTIAL" : "OBSERVED";
      var last = item.last_observed ? String(item.last_observed).slice(0, 19).replace("T", " ") : "PIT_MISSING";
      var url = item.source_url ? "<a href=\"" + esc(item.source_url) + "\" target=\"_blank\" rel=\"noreferrer\">" + esc(item.source_url) + "</a>" : "PIT_MISSING";
      return "<tr data-input-id=\"" + esc(item.input_id) + "\" data-status=\"" + esc(coverage) + "\">" +
        "<td><b>" + esc(item.input_id) + "</b><div class=\"source-url\">" + esc(item.input_name) + "</div></td>" +
        "<td><div class=\"source-name\">" + esc(item.source_name) + "</div><div class=\"source-url\">" + url + "</div></td>" +
        "<td class=\"num\">" + esc(String(observations)) + "</td>" +
        "<td class=\"num\">" + esc(String(item.artifacts || 0)) + "</td>" +
        "<td>" + esc(last) + "</td>" +
        "<td class=\"num\">" + esc(String(itemConstraints)) + "</td>" +
        "<td><span class=\"source-status\" data-state=\"" + esc(stateOf(coverage)) + "\">" + esc(coverage) + "</span></td>" +
        "</tr>";
    }).join("");
  }

  function renderControls() {
    var payload = state.payload;
    var roots = [];
    payload.contracts.forEach(function (row) {
      if (roots.indexOf(row.contract_root) < 0) roots.push(row.contract_root);
    });
    roots.sort();
    var rootSelect = qs("#root-filter");
    var seasonSelect = qs("#season-filter");
    rootSelect.innerHTML = roots.map(function (root) {
      return "<option value=\"" + esc(root) + "\">" + esc(root) + "</option>";
    }).join("");
    seasonSelect.innerHTML = ["2027-SUM", "2028-WIN"].map(function (season) {
      return "<option value=\"" + esc(season) + "\">" + esc(season) + "</option>";
    }).join("");
    if (roots.indexOf(state.root) < 0) state.root = roots[0] || "JKM";
    rootSelect.value = state.root;
    seasonSelect.value = state.season;
  }

  function hashState() {
    var parts = [];
    parts.push("contract=" + encodeURIComponent(state.root));
    parts.push("season=" + encodeURIComponent(state.season));
    if (state.selectedObs) parts.push("obs=" + encodeURIComponent(state.selectedObs));
    if (state.drawerOpen) parts.push("drawer=1");
    return "#" + parts.join("&");
  }

  function syncHash() {
    if (!state.payload) return;
    if (window.history && window.history.replaceState) {
      window.history.replaceState(null, "", hashState());
    }
  }

  function readHash() {
    var raw = (window.location.hash || "").replace(/^#/, "");
    if (!raw) return;
    raw.split("&").forEach(function (part) {
      var bits = part.split("=");
      var key = decodeURIComponent(bits[0] || "");
      var value = decodeURIComponent(bits.slice(1).join("=") || "");
      if (key === "contract" && value) state.root = value;
      if (key === "season" && value) state.season = value;
      if (key === "obs" && value) state.selectedObs = value;
      if (key === "drawer" && value === "1") state.drawerOpen = true;
    });
  }

  function bindControls() {
    qs("#root-filter").addEventListener("change", function (event) {
      state.root = event.target.value;
      syncHash();
      renderAll();
    });
    qs("#season-filter").addEventListener("change", function (event) {
      state.season = event.target.value;
      syncHash();
      renderAll();
    });
    qs("#telemetry-resolution").addEventListener("change", function (event) {
      state.telemetryResolution = event.target.value;
      renderTelemetry();
    });
    qs("#telemetry-latency").addEventListener("change", function (event) {
      state.telemetryLatency = event.target.value;
      renderTelemetry();
    });
    qs("#refresh").addEventListener("click", refresh);
    qs("#drawer-toggle").addEventListener("click", function () { setDrawer(!state.drawerOpen); });
    qs("#drawer-close").addEventListener("click", function () { setDrawer(false); });
    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape") {
        setDrawer(false);
        hideTooltip();
      }
    });
  }

  function setDrawer(open) {
    state.drawerOpen = open;
    var drawer = qs("#provenance-drawer");
    drawer.classList.toggle("open", open);
    drawer.setAttribute("aria-hidden", open ? "false" : "true");
    qs("#drawer-toggle").setAttribute("aria-expanded", open ? "true" : "false");
    syncHash();
    if (open) renderDrawer();
  }

  function pollRefresh(jobId, button) {
    return new Promise(function (resolve, reject) {
      function tick() {
        fetch("/api/v1/refresh/" + encodeURIComponent(jobId), { headers: { "Accept": "application/json" }, cache: "no-store" })
          .then(function (response) {
            if (!response.ok) throw new Error("refresh status HTTP " + response.status);
            return response.json();
          })
          .then(function (job) {
            if (job.status === "complete") return resolve(job);
            if (job.status === "failed") return reject(new Error(job.error || "refresh failed"));
            button.textContent = "Refreshing · " + (job.step || job.status);
            window.setTimeout(tick, 2000);
          })
          .catch(reject);
      }
      tick();
    });
  }

  function refresh() {
    if (state.refreshBusy) return;
    state.refreshBusy = true;
    var button = qs("#refresh");
    button.disabled = true;
    button.textContent = "Refreshing · queued";
    fetch("/api/v1/refresh", {
      method: "POST",
      headers: { "Accept": "application/json", "Content-Type": "application/json" },
      body: JSON.stringify({ warm_tooltips: true })
    })
      .then(function (response) {
        if (!response.ok) throw new Error("refresh HTTP " + response.status);
        return response.json();
      })
      .then(function (job) {
        if (job.job_id) return pollRefresh(job.job_id, button);
        return job;
      })
      .then(function () { return fetchPayload(); })
      .then(function (payload) {
        renderAll();
        publishReady(payload);
        button.textContent = "Refreshed";
        window.setTimeout(function () { button.textContent = "Refresh"; }, 1600);
      })
      .catch(function (error) {
        button.textContent = "Refresh failed";
        window.setTimeout(function () { button.textContent = "Refresh"; }, 2400);
        window.console.error(error);
      })
      .finally(function () {
        state.refreshBusy = false;
        button.disabled = false;
      });
  }

  function fetchPayload() {
    return fetch("/api/v1/alpha-visuals/latest", { headers: { "Accept": "application/json" }, cache: "no-store" })
      .then(function (response) {
        if (!response.ok) throw new Error("payload HTTP " + response.status);
        return response.json();
      })
      .then(function (payload) {
        state.payload = payload;
        return payload;
      });
  }

  function showTooltip(html, event) {
    var node = qs("#tooltip");
    node.innerHTML = html;
    node.hidden = false;
    var x = event && event.clientX ? event.clientX + 14 : 24;
    var y = event && event.clientY ? event.clientY + 14 : 80;
    var width = Math.min(360, window.innerWidth - 24);
    if (x + width > window.innerWidth - 10) x = window.innerWidth - width - 10;
    if (y + 220 > window.innerHeight - 10) y = Math.max(10, window.innerHeight - 240);
    node.style.left = x + "px";
    node.style.top = y + "px";
  }

  function hideTooltip() {
    var node = qs("#tooltip");
    node.hidden = true;
    node.innerHTML = "";
  }

  function tooltipHtml(title, body, meta) {
    return "<h3>" + esc(title) + "</h3>" + body + (meta ? "<p class=\"tooltip-meta\">" + meta + "</p>" : "");
  }

  function renderWaterfall() {
    var module = moduleById(1);
    var svg = qs("#waterfall");
    svgClear(svg);
    var defs = svgEl("defs");
    var marker = svgEl("marker", { id: "arrowhead", viewBox: "0 0 10 10", refX: "8", refY: "5", markerWidth: "6", markerHeight: "6", orient: "auto-start-reverse" });
    marker.appendChild(svgEl("path", { d: "M 0 0 L 10 5 L 0 10 z", fill: "#7dd3fc" }));
    defs.appendChild(marker);
    svg.appendChild(defs);
    var stages = module.series.schematic;
    if (!stages || !stages.length) {
      svgText(svg, 20, 40, "PIT_MISSING: schematic inputs unavailable", "stage-label");
      return;
    }
    var top = stages.filter(function (item) { return item.tier === "top"; });
    var bottom = stages.filter(function (item) { return item.tier === "bottom"; });
    var topWidth = 250;
    var bottomWidth = 250;
    var topXs = [20, 295, 570, 845];
    var bottomXs = [845, 570, 295, 20];
    svgText(svg, 20, 30, "UPSTREAM · LIQUEFACTION · LOADING", "dag-tier-label");
    svgText(svg, 20, 198, "DELIVERY · REGASIFICATION · BURN", "dag-tier-label");
    function wavePath(base, amplitude) {
      var path = "M 0 " + base;
      for (var x = 0; x < 1160; x += 40) {
        path += " Q " + (x + 20) + " " + (base - amplitude) + " " + (x + 40) + " " + base;
      }
      return path;
    }
    svg.appendChild(svgEl("path", { d: wavePath(170, 7), "class": "wave-line" }));
    svg.appendChild(svgEl("path", { d: wavePath(184, 5), "class": "wave-line secondary" }));
    svg.appendChild(svgEl("path", { d: "M 1095 100 C 1150 100 1150 260 1095 260", "class": "s-curve" }));
    svg.appendChild(svgEl("path", { d: "M 1085 250 L 1095 260 L 1085 270", "class": "flow-arrow" }));
    svg.appendChild(svgEl("circle", { cx: 1095, cy: 260, r: 4.5, fill: "#fbbf24", "class": "wave-dot" }));
    function drawStage(stage, x, y, width, index) {
      var color = stage.status === "positive" ? "#10b981" : stage.status === "PIT_MISSING" ? "#ef4444" : "#64748b";
      var group = svgEl("g", { "class": "stage-node", tabindex: "0", role: "button", "aria-label": stage.label });
      var rect = svgEl("rect", { x: x, y: y, width: width, height: 112, "class": "stage-box", fill: "#141c24", stroke: color, "stroke-width": "2" });
      group.appendChild(rect);
      var gauge = svgEl("circle", { cx: x + width - 15, cy: y + 15, r: 5, fill: color });
      var pulse = svgEl("animate", { attributeName: "r", values: "4;7;4", dur: "2.6s", repeatCount: "indefinite" });
      gauge.appendChild(pulse);
      group.appendChild(gauge);
      var label = String(index + 1).padStart(2, "0") + " · " + stage.label;
      var labelSize = label.length > 32 ? 8.4 : label.length > 27 ? 9.2 : 10.4;
      svgText(group, x + 12, y + 25, label, "stage-label", { style: "font-size:" + labelSize + "px" });
      svgText(group, x + 12, y + 45, stage.status === "PIT_MISSING" ? "PIT_MISSING" : stage.cost === null ? "DERIVED MARGIN" : "OBSERVED COST", "stage-sub");
      [
        ["Cost", stage.cost === null ? "PIT_MISSING" : money(stage.cost, 3) + " $/MMBtu"],
        ["Loss/BOG", stage.loss_pct === null ? "PIT_MISSING" : pct(stage.loss_pct, 2)],
        ["Cumulative Netback", money(stage.netback, 3) + " $/MMBtu"]
      ].forEach(function (pill, pillIndex) {
        var pillY = y + 55 + pillIndex * 18;
        group.appendChild(svgEl("rect", { x: x + 12, y: pillY, width: width - 24, height: 15, rx: 7.5, "class": "stage-pill", "data-state": pill[1] === "PIT_MISSING" ? "missing" : "ok" }));
        svgText(group, x + 19, pillY + 10.5, pill[0] + ": " + pill[1], "stage-pill-text");
      });
      group.addEventListener("mouseenter", function (event) {
        showTooltip(tooltipHtml(stage.label, "<p>" + esc(stage.detail || "Observed PIT stage value.") + "</p><p>Cost <b>" + money(stage.cost, 3) + "</b> · Netback <b>" + money(stage.netback, 3) + "</b></p><p>Loss / BOG <b>" + (stage.loss_pct === null ? "PIT_MISSING" : pct(stage.loss_pct, 2)) + "</b></p>", "Stage " + (index + 1)), event);
      });
      group.addEventListener("mouseleave", hideTooltip);
      group.addEventListener("focus", function (event) { group.dispatchEvent(new MouseEvent("mouseenter", { clientX: 220, clientY: 140 })); });
      group.addEventListener("blur", hideTooltip);
      svg.appendChild(group);
    }
    top.forEach(function (stage, index) { drawStage(stage, topXs[index], 42, topWidth, stages.indexOf(stage)); });
    bottom.forEach(function (stage, index) { drawStage(stage, bottomXs[index], 208, bottomWidth, stages.indexOf(stage)); });
    for (var i = 0; i < top.length - 1; i += 1) {
      svg.appendChild(svgEl("path", { d: "M " + (topXs[i] + topWidth + 4) + " 94 L " + (topXs[i + 1] - 4) + " 94", "class": "flow-arrow" }));
    }
    for (var j = 0; j < bottom.length - 1; j += 1) {
      svg.appendChild(svgEl("path", { d: "M " + (bottomXs[j] - 4) + " 260 L " + (bottomXs[j + 1] + bottomWidth + 4) + " 260", "class": "flow-arrow" }));
    }
    var pills = qs("#margin-pills");
    var cargo = module.series.cargo || state.payload.cargo;
    var last = stages[stages.length - 1];
    var selected = selectedContract();
    var selectedAlpha = selected && selected.alpha_spread_mmbtu !== null ? signed(selected.alpha_spread_mmbtu, 3) + " / MMBtu" : "PIT_MISSING";
    pills.innerHTML = [
      ["USGC FOB", money(cargo.fob_usgc_unit, 4) + " / MMBtu"],
      ["Loss / BOG", pct(cargo.bog_loss_pct * 100, 2)],
      ["Cumulative Netback", money(last.netback, 4) + " / MMBtu"],
      ["DES Japan", money(cargo.des_japan_unit, 4) + " / MMBtu"],
      ["Selected " + state.root + " " + state.season, selectedAlpha]
    ].map(function (item) {
      return "<div class=\"margin-pill\" data-status=\"" + (item[1] === "PIT_MISSING" ? "PIT_MISSING" : "OBSERVED") + "\"><strong>" + esc(item[0]) + "</strong><b>" + esc(item[1]) + "</b><span>" + esc(item[0] === "Loss / BOG" ? "observed daily boil-off compounded over " + fmt(cargo.voyage_days_laden, 1) + " laden days" : "PIT observed input") + "</span></div>";
    }).join("");
    var table = qs("#chain-table");
    var selectedNote = selected ? "Cross-filter " + state.root + " " + state.season + " · market " + money(selected.market_settle_price, 4) + " · fundamental " + money(selected.fundamental_price, 4) + " · alpha " + selectedAlpha : "Cross-filter " + state.root + " " + state.season + " · PIT_MISSING";
    table.innerHTML = "<table><caption class=\"cross-filter-note\">" + esc(selectedNote) + "</caption><thead><tr><th>Stage</th><th>Cost / MMBtu</th><th>Netback</th><th>Loss / BOG</th><th>Status</th></tr></thead><tbody>" +
      stages.map(function (stage) {
        return "<tr data-stage=\"" + esc(stage.label) + "\"><td>" + esc(stage.label) + "</td><td>" + money(stage.cost, 4) + "</td><td>" + money(stage.netback, 4) + "</td><td>" + (stage.loss_pct === null ? "PIT_MISSING" : pct(stage.loss_pct, 2)) + "</td><td>" + esc(stage.status) + "</td></tr>";
      }).join("") + "</tbody></table>";
    qsa("#chain-table tr").forEach(function (row) {
      row.addEventListener("mouseenter", function (event) {
        var stage = stages.filter(function (item) { return item.label === row.getAttribute("data-stage"); })[0];
        showTooltip(tooltipHtml(stage.label, "<p>" + esc(stage.detail || "Observed PIT stage.") + "</p><p>Cost <b>" + money(stage.cost, 4) + "</b> · Netback <b>" + money(stage.netback, 4) + "</b></p>", "PIT stage detail"), event);
      });
      row.addEventListener("mouseleave", hideTooltip);
    });
  }

  window.__LNG_DSS_HELPERS__ = {
    fmt: fmt,
    money: money,
    stateOf: stateOf,
    svgEl: svgEl,
    svgText: svgText,
    svgClear: svgClear,
    showTooltip: showTooltip,
    hideTooltip: hideTooltip,
    tooltipHtml: tooltipHtml
  };
  var CONTINENTS = [
    [[-168, 65], [-140, 70], [-110, 72], [-80, 70], [-60, 58], [-65, 45], [-75, 32], [-95, 18], [-105, 20], [-115, 32], [-125, 40], [-130, 55], [-150, 60], [-168, 65]],
    [[-82, 12], [-70, 10], [-50, 0], [-35, -8], [-45, -25], [-58, -38], [-70, -52], [-75, -40], [-80, -20], [-82, 12]],
    [[-10, 36], [0, 44], [10, 55], [25, 70], [45, 68], [60, 58], [45, 45], [30, 40], [20, 35], [5, 37], [-10, 36]],
    [[-18, 35], [10, 37], [32, 31], [43, 12], [50, -12], [35, -35], [18, -35], [10, -20], [-5, 5], [-18, 35]],
    [[30, 70], [60, 75], [100, 76], [140, 72], [170, 66], [160, 55], [140, 48], [120, 40], [105, 22], [95, 10], [78, 8], [70, 22], [55, 25], [45, 35], [30, 45], [30, 70]],
    [[112, -10], [130, -12], [145, -18], [153, -28], [150, -38], [135, -44], [118, -35], [112, -22], [112, -10]],
    [[-180, -70], [180, -70], [180, -85], [-180, -85], [-180, -70]]
  ];

  function project(lon, lat) {
    return { x: (lon + 180) * 2.5, y: (90 - lat) * 2.3333 };
  }

  function unproject(x, y) {
    return { lon: x / 2.5 - 180, lat: 90 - y / 2.3333 };
  }

  function haversineNm(a, b) {
    var rad = Math.PI / 180;
    var dLat = (b.lat - a.lat) * rad;
    var dLon = (b.lon - a.lon) * rad;
    var lat1 = a.lat * rad;
    var lat2 = b.lat * rad;
    var h = Math.sin(dLat / 2) * Math.sin(dLat / 2) + Math.cos(lat1) * Math.cos(lat2) * Math.sin(dLon / 2) * Math.sin(dLon / 2);
    return 2 * 3440.065 * Math.asin(Math.min(1, Math.sqrt(h)));
  }

  function routePath(a, b) {
    var p1 = project(a.lon, a.lat);
    var p2 = project(b.lon, b.lat);
    var dx = p2.x - p1.x;
    var dy = p2.y - p1.y;
    var midX = (p1.x + p2.x) / 2;
    var midY = (p1.y + p2.y) / 2 - Math.min(70, Math.abs(dx) * 0.12 + Math.abs(dy) * 0.08);
    return "M " + p1.x.toFixed(1) + " " + p1.y.toFixed(1) + " Q " + midX.toFixed(1) + " " + midY.toFixed(1) + " " + p2.x.toFixed(1) + " " + p2.y.toFixed(1);
  }

  function mapOrigins() {
    return [
      { id: "sabine", label: "Sabine Pass", lon: -93.87, lat: 29.75, role: "origin", value: state.payload.cargo.fob_usgc_unit },
      { id: "ras_laffan", label: "Ras Laffan", lon: 51.53, lat: 25.9, role: "origin", value: null },
      { id: "gorgon", label: "Gorgon", lon: 115.45, lat: -20.78, role: "origin", value: null }
    ];
  }

  function mapDestinations() {
    if (state.mapDestinations.length) return state.mapDestinations;
    state.mapDestinations = [
      { id: "rotterdam", label: "Rotterdam (TTF)", lon: 4.14, lat: 51.95, role: "destination", root: "TFM" },
      { id: "futtsu", label: "Futtsu (JKM)", lon: 139.8, lat: 35.3, role: "destination", root: "JKM" }
    ];
    return state.mapDestinations;
  }

  function marketUsd(root) {
    var contract = firstContract(root, state.season) || firstContract(root, "2027-SUM");
    if (!contract) return null;
    var value = contract.market_settle_price;
    if (root === "TFM") {
      var fx = state.payload.contracts[0].lineage.inputs.fx_eur_usd;
      if (!fx) return null;
      return value * fx.value / 3.41214;
    }
    return value;
  }

  function routeEconomics(destination) {
    var cargo = state.payload.cargo;
    var inputs = state.payload.contracts[0].lineage.inputs;
    var origin = mapOrigins()[0];
    var baseDestination = mapDestinations().filter(function (item) { return item.id === "futtsu"; })[0];
    var baseNm = haversineNm(origin, baseDestination);
    var nm = haversineNm(origin, destination);
    var ladenDays = inputs.voyage_days_laden.value * (nm / baseNm);
    var ballastDays = inputs.voyage_days_ballast.value;
    var charter = (ladenDays + ballastDays) * inputs.charter_rate_usd_day.value;
    var bunker = (ladenDays + ballastDays) * inputs.bunker_burn_mt_day.value * inputs.bunker_vlsfo_usd_mt.value;
    var canal = destination.lon > 90 ? inputs.canal_fee_roundtrip_usd.value : 0;
    var port = inputs.port_charges_roundtrip_usd.value;
    var delivered = cargo.cargo_mmbtu * Math.pow(1 - cargo.bog_rate_per_day, ladenDays);
    var lost = cargo.cargo_mmbtu - delivered;
    var fob = cargo.fob_usgc_unit;
    var totalFreight = charter + bunker + canal + port + lost * fob;
    var freightUnit = totalFreight / delivered;
    var des = fob + freightUnit;
    var market = marketUsd(destination.root);
    return {
      nm: nm,
      ladenDays: ladenDays,
      charter: charter,
      bunker: bunker,
      canal: canal,
      port: port,
      delivered: delivered,
      lost: lost,
      totalFreight: totalFreight,
      freightUnit: freightUnit,
      des: des,
      market: market,
      alpha: market === null ? null : market - des
    };
  }

  var flowMap = null;
  var flowMapReady = false;
  var flowMapFailed = false;
  var flowMapMarkers = [];
  var flowMapFirstFit = true;

  function emptyFeatureCollection() {
    return { type: "FeatureCollection", features: [] };
  }

  function continentsFeatureCollection() {
    return {
      type: "FeatureCollection",
      features: CONTINENTS.map(function (poly) {
        return {
          type: "Feature",
          properties: {},
          geometry: { type: "Polygon", coordinates: [poly.map(function (point) { return [point[0], point[1]]; })] }
        };
      })
    };
  }

  function flowRouteFeatures() {
    var origins = mapOrigins();
    var destinations = mapDestinations();
    return [
      [origins[0], destinations[0]],
      [origins[0], destinations[1]],
      [origins[1], destinations[1]],
      [origins[2], destinations[1]]
    ].map(function (pair, index) {
      return {
        type: "Feature",
        properties: { origin: pair[0].id, destination: pair[1].id, index: index },
        geometry: { type: "LineString", coordinates: [[pair[0].lon, pair[0].lat], [pair[1].lon, pair[1].lat]] }
      };
    });
  }

  function renderMapRoutes() {
    if (!flowMapReady) return;
    var source = flowMap.getSource("routes");
    if (source) source.setData({ type: "FeatureCollection", features: flowRouteFeatures() });
  }

  function markMapConstraint(error) {
    var section = qs('.module[data-module="2"]');
    if (!section) return;
    var badge = qs("[data-status]", section);
    if (badge) {
      setBadge(badge, "RUNTIME_API_CONSTRAINT");
      badge.title = "MapLibre WebGL context unavailable: " + String(error);
    }
    var list = qs("#chokepoint-list");
    if (list) list.innerHTML = '<p class="pit-missing">RUNTIME_API_CONSTRAINT: MapLibre WebGL context unavailable; chokepoint values remain in the payload.</p>';
  }

  function initFlowMap() {
    if (flowMap || flowMapFailed || !window.maplibregl) return;
    try {
      flowMap = new maplibregl.Map({
        container: "flow-map",
        style: { version: 8, sources: {}, layers: [{ id: "bg", type: "background", paint: { "background-color": "#12151A" } }] },
        center: [10, 25],
        zoom: 1.15,
        minZoom: 1,
        maxZoom: 7,
        attributionControl: false,
        dragRotate: false,
        pitchWithRotate: false,
        renderWorldCopies: false
      });
      flowMap.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
      flowMap.on("error", function (event) {
        var message = event && event.error ? String(event.error.message || event.error) : "";
        if (!flowMapReady && /webgl|context/i.test(message)) {
          flowMapFailed = true;
          markMapConstraint(message);
        }
      });
      flowMap.on("load", function () {
        flowMap.addSource("continents", { type: "geojson", data: continentsFeatureCollection() });
        flowMap.addLayer({ id: "continents-fill", type: "fill", source: "continents", paint: { "fill-color": "#1d2b36", "fill-opacity": 0.96 } });
        flowMap.addLayer({ id: "continents-line", type: "line", source: "continents", paint: { "line-color": "#335064", "line-width": 1 } });
        flowMap.addSource("routes", { type: "geojson", data: emptyFeatureCollection() });
        flowMap.addLayer({ id: "routes-glow", type: "line", source: "routes", paint: { "line-color": "#ffffff", "line-opacity": 0.16, "line-width": 8 } });
        flowMap.addLayer({ id: "routes-line", type: "line", source: "routes", paint: { "line-color": "#ffffff", "line-width": 2 } });
        flowMapReady = true;
        renderMap();
      });
    } catch (error) {
      flowMapFailed = true;
      flowMap = null;
      markMapConstraint(error);
    }
  }

  function flowMarkerElement(className, aria, html) {
    var element = document.createElement("div");
    element.className = "flow-marker " + className;
    element.setAttribute("role", "button");
    element.setAttribute("tabindex", "0");
    element.setAttribute("aria-label", aria);
    element.innerHTML = html;
    return element;
  }

  function renderMap() {
    var module = moduleById(2);
    initFlowMap();
    if (!flowMapReady) {
      if (flowMapFailed) markMapConstraint("WebGL context creation failed");
      return;
    }
    flowMapMarkers.forEach(function (marker) { marker.remove(); });
    flowMapMarkers = [];
    renderMapRoutes();
    var origins = mapOrigins();
    var destinations = mapDestinations();
    var bounds = new maplibregl.LngLatBounds();
    flowRouteFeatures().forEach(function (feature) {
      feature.geometry.coordinates.forEach(function (coordinate) { bounds.extend(coordinate); });
    });
    origins.forEach(function (origin) {
      var element = flowMarkerElement(
        "origin",
        "Free " + origin.label,
        '<i class="flow-dot"></i><span class="flow-label">' + esc(origin.label) + '</span><span class="flow-value">' + (origin.value === null ? "origin PIT_MISSING" : "FOB " + money(origin.value, 3)) + '</span><span class="flow-pill">Click to free me</span>'
      );
      element.addEventListener("click", function () {
        var freed = element.getAttribute("data-freed") === "true";
        element.setAttribute("data-freed", freed ? "false" : "true");
        element.style.opacity = freed ? "1" : "0.55";
      });
      flowMapMarkers.push(new maplibregl.Marker({ element: element, anchor: "left" }).setLngLat([origin.lon, origin.lat]).addTo(flowMap));
    });
    destinations.forEach(function (destination) {
      var market = marketUsd(destination.root);
      var element = flowMarkerElement(
        "destination",
        "Drag " + destination.label,
        '<i class="flow-dot"></i><span class="flow-label">' + esc(destination.label) + '</span><span class="flow-value">' + (market === null ? "market PIT_MISSING" : "market " + money(market, 3)) + '</span><span class="flow-pill">Drag to move me</span>'
      );
      element.setAttribute("data-drag", destination.id);
      element.setAttribute("data-selected", destination.root === state.root ? "true" : "false");
      var marker = new maplibregl.Marker({ element: element, draggable: true, anchor: "left" }).setLngLat([destination.lon, destination.lat]).addTo(flowMap);
      marker.on("dragend", function () {
        var lngLat = marker.getLngLat();
        destination.lon = Math.max(-179, Math.min(179, lngLat.lng));
        destination.lat = Math.max(-70, Math.min(75, lngLat.lat));
        renderMapRoutes();
        updateMapInspector(destination);
      });
      flowMapMarkers.push(marker);
    });
    var chokepointCoords = { "Panama Canal": [-79.6, 9.1], "Suez Canal": [32.55, 30.0], "Strait of Hormuz": [56.4, 26.6], "Malacca Strait": [101.5, 2.5], "Bab el-Mandeb": [43.4, 12.6], "Strait of Gibraltar": [-5.6, 35.9] };
    (module.series.chokepoints || []).forEach(function (choke) {
      var pair = chokepointCoords[choke.label];
      if (!pair) return;
      bounds.extend(pair);
      var element = flowMarkerElement(
        "chokepoint",
        choke.label + " chokepoint",
        '<i class="flow-diamond"></i><span class="flow-label">' + esc(choke.label) + " " + (choke.status === "PIT_MISSING" ? "PIT_MISSING" : fmt(choke.value, 1)) + '</span>'
      );
      flowMapMarkers.push(new maplibregl.Marker({ element: element, anchor: "left" }).setLngLat(pair).addTo(flowMap));
    });
    if (flowMapFirstFit && !bounds.isEmpty()) {
      flowMap.fitBounds(bounds, { padding: 55, duration: 0, maxZoom: 2 });
      flowMapFirstFit = false;
    }
    var list = qs("#chokepoint-list");
    list.innerHTML = (module.series.chokepoints || []).map(function (choke) {
      return "<button class=\"chokepoint\" data-state=\"" + (choke.status === "PIT_MISSING" ? "missing" : "ok") + "\" data-url=\"" + esc(choke.source_url) + "\" type=\"button\"><strong>" + esc(choke.label) + "</strong><span>" + (choke.status === "PIT_MISSING" ? "PIT_MISSING" : fmt(choke.value, 1) + " " + esc(choke.unit || "")) + "</span></button>";
    }).join("");
    qsa(".chokepoint").forEach(function (button) {
      button.addEventListener("click", function () {
        var url = button.getAttribute("data-url");
        if (url) window.open(url, "_blank", "noopener");
      });
    });
    var activeDestination = destinations.filter(function (destination) { return destination.root === state.root; })[0] || destinations[0];
    updateMapInspector(activeDestination);
  }

  function updateMapInspector(destination) {
    var economics = routeEconomics(destination);
    var panel = qs("#map-inspector");
    panel.innerHTML = "<h3>" + esc(destination.label) + "</h3>" +
      "<p class=\"map-inspector-note\">Voyage days scale the observed laden leg by great-circle distance; charter, bunker, canal, port, and BOG are observed PIT inputs.</p>" +
      "<dl>" +
      "<div><dt>Great-circle distance</dt><dd>" + fmt(economics.nm, 0) + " nm</dd></div>" +
      "<div><dt>Laden days</dt><dd>" + fmt(economics.ladenDays, 2) + " d</dd></div>" +
      "<div><dt>Charter + bunker</dt><dd>" + money(economics.charter + economics.bunker, 0) + "</dd></div>" +
      "<div><dt>Canal + port</dt><dd>" + money(economics.canal + economics.port, 0) + "</dd></div>" +
      "<div><dt>BOG lost</dt><dd>" + fmt(economics.lost, 0) + " MMBtu</dd></div>" +
      "<div><dt>Freight unit</dt><dd>" + money(economics.freightUnit, 4) + " / MMBtu</dd></div>" +
      "<div><dt>DES netback</dt><dd>" + money(economics.des, 4) + " / MMBtu</dd></div>" +
      "<div><dt>Destination market</dt><dd>" + (economics.market === null ? "PIT_MISSING" : money(economics.market, 4) + " / MMBtu") + "</dd></div>" +
      "<div><dt>Alpha</dt><dd data-state=\"" + (economics.alpha === null ? "missing" : economics.alpha >= 0 ? "ok" : "negative") + "\">" + (economics.alpha === null ? "PIT_MISSING" : signed(economics.alpha, 4) + " / MMBtu") + "</dd></div>" +
      "</dl>";
  }

  function renderSwimlane() {
    var module = moduleById(3);
    var svg = qs("#swimlane");
    svgClear(svg);
    var events = module.series.events || [];
    var lanes = (module.series.lanes || []).slice();
    lanes.push({ id: "pit_observations", label: "PIT observation stream", kind: "observation", status: "OBSERVED", detail: "Every row is an actual source observation" });
    var start = Math.min.apply(null, events.map(function (item) { return Date.parse(item.available_at); }));
    var end = Math.max.apply(null, events.map(function (item) { return Date.parse(item.available_at); }));
    if (!isFinite(start) || !isFinite(end)) {
      svgText(svg, 20, 30, "PIT_MISSING: no observation timestamps", "stage-label");
      return;
    }
    var left = 210;
    var right = 1060;
    var top = 34;
    var laneHeight = 42;
    function xFor(time) { return left + ((time - start) / Math.max(1, end - start)) * (right - left); }
    for (var tick = 0; tick <= 5; tick += 1) {
      var time = start + ((end - start) * tick) / 5;
      var x = xFor(time);
      svg.appendChild(svgEl("line", { x1: x, y1: top - 14, x2: x, y2: top + lanes.length * laneHeight, stroke: "#1e3a4a", "stroke-dasharray": "2 4" }));
      svgText(svg, x, top - 20, new Date(time).toISOString().slice(0, 10), "swimlane-tick", { "text-anchor": "middle" });
    }
    var observationLaneY = top + (lanes.length - 1) * laneHeight;
    lanes.forEach(function (lane, index) {
      var y = top + index * laneHeight;
      svg.appendChild(svgEl("rect", { x: 8, y: y, width: 190, height: laneHeight - 5, fill: "#111a22", stroke: "#263645", rx: 3 }));
      var laneObserved = lane.status === "OBSERVED";
      svg.appendChild(svgEl("circle", { cx: 184, cy: y + 17, r: 9, fill: laneObserved ? "#fbbf24" : "#f87171", opacity: "0.9", "class": "swimlane-icon" }));
      svgText(svg, 184, y + 20, String(index + 1).padStart(2, "0"), "swimlane-icon-text", { "text-anchor": "middle" });
      svgText(svg, 16, y + 16, lane.label, "swimlane-lane-label");
      svgText(svg, 16, y + 29, lane.status === "OBSERVED" ? "OBSERVED" : lane.status, "swimlane-lane-status", { "data-state": stateOf(lane.status) });
      if (laneObserved && lane.id !== "pit_observations") {
        svg.appendChild(svgEl("rect", { x: left, y: y + 13, width: right - left, height: 8, fill: "#fbbf24", opacity: "0.9", rx: 4, "class": "swimlane-duration" }));
      }
      if (!laneObserved || lane.id === "pit_observations") {
        svg.appendChild(svgEl("rect", { x: left, y: y + 13, width: right - left, height: 8, fill: "none", stroke: lane.id === "pit_observations" ? "#f59e0b" : "#f87171", "stroke-dasharray": lane.id === "pit_observations" ? "3 3" : "5 4", rx: 4, "class": "swimlane-duration" }));
        svgText(svg, left + 8, y + 21, lane.id === "pit_observations" ? events.length + " PIT events loaded" : "PIT_MISSING — " + (lane.detail || "no free event feed"), lane.id === "pit_observations" ? "swimlane-event-count" : "swimlane-missing-label");
      }
    });
    events.forEach(function (event) {
      var x = xFor(Date.parse(event.available_at));
      var height = event.metric_name === "dry_gas_production_bcfd" ? 17 : 10;
      svg.appendChild(svgEl("rect", { x: x, y: observationLaneY + 9 + (17 - height), width: 1.6, height: height, fill: event.quality_flags && event.quality_flags.indexOf("CORRECTION") >= 0 ? "#f43f5e" : "#f59e0b", opacity: "0.9" }));
    });
    var feedgasEvent = events.filter(function (event) { return event.metric_name === "feedgas_multiplier"; }).sort(function (a, b) { return Date.parse(b.available_at) - Date.parse(a.available_at); })[0];
    var bogEvent = events.filter(function (event) { return event.metric_name === "bog_rate_per_day"; }).sort(function (a, b) { return Date.parse(b.available_at) - Date.parse(a.available_at); })[0];
    function causalArrow(event, targetIndex, label) {
      if (!event) return;
      var sx = xFor(Date.parse(event.available_at));
      var sy = observationLaneY + 6;
      var ty = top + targetIndex * laneHeight + 8;
      var midY = (sy + ty) / 2;
      svg.appendChild(svgEl("path", { d: "M " + sx + " " + sy + " L " + sx + " " + ty, fill: "none", stroke: "#e2e8f0", "stroke-width": "1.2", "marker-end": "url(#arrowhead)", "class": "swimlane-causal-arrow" }));
      svgText(svg, sx + 7, midY, label, "swimlane-causal-label");
    }
    causalArrow(feedgasEvent, 0, "feedgas multiplier → aggregate");
    causalArrow(bogEvent, 7, "BOG rate → carrier voyage");
    svgText(svg, 18, 416, "8px amber duration bars mark observed nominations; dashed coral lanes are explicit PIT_MISSING surfaces; solid white arrows are documented causal input relationships, not fabricated terminal events.", "swimlane-legend");
    var matchingEvents = events.filter(observationMatchesFilter).length;
    qs("#swimlane-note").textContent = (module.status_detail || "Observation timestamps are PIT evidence; terminal nomination and AIS feeds remain unavailable.") + " · cross-filter " + state.root + " " + state.season + ": " + matchingEvents + " matching PIT rows.";
  }

  function seasonMonth(season) {
    return season === "2028-WIN" ? "2028-01" : "2027-07";
  }

  function seasonForMonth(month) {
    if (month === "2027-07") return "2027-SUM";
    if (month === "2028-01") return "2028-WIN";
    return null;
  }

  function forwardMonthLabel(month) {
    var parts = String(month).split("-");
    var names = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"];
    var index = Number(parts[1]) - 1;
    return names[index] + " " + parts[0].slice(2);
  }

  function matrixCell(row, month) {
    var cells = moduleById(4).series.cells || [];
    return cells.filter(function (cell) { return cell.label === row.label && cell.month === month; })[0] || null;
  }

  function renderMatrix() {
    var module = moduleById(4);
    var rows = module.series.rows || [];
    var months = module.series.months || [];
    var observedCells = (module.series.cells || []).filter(function (cell) { return !cell.missing && cell.alpha !== null; });
    var maxCell = null;
    var minCell = null;
    observedCells.forEach(function (cell) {
      if (!maxCell || cell.alpha > maxCell.alpha) maxCell = cell;
      if (!minCell || cell.alpha < minCell.alpha) minCell = cell;
    });
    var html = "<table><thead><tr><th>Basin / Marker</th>" + months.map(function (month) { return "<th>" + esc(forwardMonthLabel(month)) + "</th>"; }).join("") + "</tr></thead><tbody>";
    rows.forEach(function (row) {
      html += "<tr><th scope=\"row\">" + esc(row.label) + (row.missing ? "<small>" + esc(row.missing) + "</small>" : "") + "</th>";
      months.forEach(function (month) {
        var cell = matrixCell(row, month);
        var stateName = "missing";
        if (cell && !cell.missing) stateName = cell.alpha > 0 ? "positive" : cell.alpha < 0 ? "negative" : "zero";
        var displacedClass = "";
        var arrow = "";
        if (maxCell && minCell && maxCell.alpha > 0 && minCell.alpha < 0 && cell) {
          if (cell === maxCell) { displacedClass = " displaced source"; arrow = "↑"; }
          if (cell === minCell) { displacedClass = " displaced target"; arrow = "↓"; }
        }
        var season = seasonForMonth(month);
        var active = state.root === (cell && cell.root ? cell.root : row.key) && season !== null && state.season === season;
        var cellTitle = row.label + " · " + forwardMonthLabel(month) + " · " + (cell && !cell.missing ? "alpha " + (cell.alpha > 0 ? "+" : "") + fmt(cell.alpha, 4) + " USD/MMBtu" : "PIT_MISSING" + (cell && cell.missing_reason ? " — " + cell.missing_reason : ""));
        html += "<td class=\"matrix-cell" + (active ? " active" : "") + displacedClass + "\" data-root=\"" + esc(cell && cell.root ? cell.root : row.key || "") + "\" data-label=\"" + esc(row.label) + "\" data-month=\"" + esc(month) + "\" data-season=\"" + esc(season || "") + "\" data-missing=\"" + (cell && cell.missing ? "true" : "false") + "\" title=\"" + esc(cellTitle) + "\">" +
          "<div class=\"state-grid\" data-missing=\"" + (cell && cell.missing ? "true" : "false") + "\"><i class=\"state-block\" data-state=\"" + stateName + "\"></i></div>" +
          (arrow ? "<span class=\"displaced-arrow\" aria-hidden=\"true\">" + arrow + "</span>" : "") +
          "<div class=\"matrix-cell-label\"><b>" + (cell && !cell.missing ? (cell.alpha > 0 ? "+" : "") + fmt(cell.alpha, 4) + " USD/MMBtu" : "PIT_MISSING") + "</b><span>" + esc(cell && cell.regime ? cell.regime : "INSUFFICIENT_PIT") + "</span></div></td>";
      });
      html += "</tr>";
    });
    html += "</tbody></table>";
    qs("#matrix-table").innerHTML = html;
    var missing = (module.series.cells || []).filter(function (cell) { return cell.missing; })[0];
    qs("#matrix-warning").innerHTML = missing ? "<span class=\"warn-leader\" aria-hidden=\"true\"></span><span class=\"warn-arrow\" aria-hidden=\"true\">↖</span><div><strong>DISPLACED SOURCE / TARGET</strong><span>Explicit PIT gap: " + esc(missing.label) + " · " + esc(missing.missing_reason) + "</span></div>" : "<div><strong>ALL CELLS OBSERVED</strong><span>All matrix cells are observed at the selected vintages.</span></div>";
    qsa("#matrix-table .matrix-cell").forEach(function (cell) {
      cell.addEventListener("click", function () {
        var root = cell.getAttribute("data-root");
        var season = cell.getAttribute("data-season");
        if (root) {
          state.root = root;
          qs("#root-filter").value = root;
        }
        if (season) {
          state.season = season;
          qs("#season-filter").value = season;
        }
        syncHash();
        renderAll();
      });
      cell.addEventListener("mouseenter", function (event) {
        var cellData = (module.series.cells || []).filter(function (item) { return item.label === cell.getAttribute("data-label") && item.month === cell.getAttribute("data-month"); })[0];
        showTooltip(tooltipHtml(cell.getAttribute("data-label"), "<p>Forward month <b>" + esc(forwardMonthLabel(cell.getAttribute("data-month"))) + "</b> · season <b>" + esc(cell.getAttribute("data-season") || "PIT_MISSING") + "</b> · cost regime <b>" + esc(cellData && cellData.cost_regime ? cellData.cost_regime : "INSUFFICIENT_PIT") + "</b></p><p>Market <b>" + (cellData && cellData.market !== null ? money(cellData.market, 3) + " " + esc(cellData.unit || "") : "PIT_MISSING") + "</b> · Fundamental <b>" + (cellData && cellData.fundamental !== null ? money(cellData.fundamental, 3) + " " + esc(cellData.unit || "") : "PIT_MISSING") + "</b></p><p>" + esc(cellData ? cellData.missing_reason : "") + "</p>", "14 × 24 state blocks"), event);
      });
      cell.addEventListener("mouseleave", hideTooltip);
    });
    var roots = [];
    state.payload.contracts.forEach(function (row) {
      if (roots.indexOf(row.contract_root) < 0) roots.push(row.contract_root);
    });
    roots.sort();
    var curve = "<table><thead><tr><th>Root</th><th>2027-SUM market</th><th>2027-SUM alpha</th><th>2028-WIN market</th><th>2028-WIN alpha</th></tr></thead><tbody>";
    roots.forEach(function (root) {
      var summer = firstContract(root, "2027-SUM");
      var winter = firstContract(root, "2028-WIN");
      curve += "<tr><td>" + esc(root) + "</td><td>" + (summer && summer.market_settle_price !== null ? fmt(summer.market_settle_price, 2) + " " + esc(summer.unit) : "PIT_MISSING") + "</td><td>" + (summer && summer.alpha_spread_mmbtu !== null ? signed(summer.alpha_spread_mmbtu, 3) : "PIT_MISSING") + "</td><td>" + (winter && winter.market_settle_price !== null ? fmt(winter.market_settle_price, 2) + " " + esc(winter.unit) : "PIT_MISSING") + "</td><td>" + (winter && winter.alpha_spread_mmbtu !== null ? signed(winter.alpha_spread_mmbtu, 3) : "PIT_MISSING") + "</td></tr>";
    });
    curve += "</tbody></table>";
    qs("#curve-chart").innerHTML = curve;
  }

  var telemetryWorker = null;
  var telemetryWorkerCanvas = null;

  function paintTelemetryCanvas(canvas, observations, items) {
    var context = canvas.getContext("2d");
    if (!context) return;
    var width = canvas.width;
    var height = canvas.height;
    context.clearRect(0, 0, width, height);
    context.fillStyle = "#10161d";
    context.fillRect(0, 0, width, height);
    var variables = (items || []).slice(0, 49);
    var times = variables.map(function (item) { return Date.parse(item.captured_at); })
      .concat(observations.map(function (row) { return Date.parse(row.available_at); }))
      .filter(function (value) { return isFinite(value); });
    if (!variables.length && !observations.length) return;
    var minTime = times.length ? Math.min.apply(null, times) : Date.now();
    var maxTime = times.length ? Math.max.apply(null, times) : Date.now();
    var span = Math.max(1, maxTime - minTime);
    var rowHeight = Math.max(2, Math.floor((height - 28) / Math.max(1, variables.length)));
    var colors = { teal: "#10b981", amber: "#d97706", gold: "#b49a5a" };
    variables.forEach(function (item, index) {
      var time = Date.parse(item.captured_at);
      var x = isFinite(time) ? Math.round(((time - minTime) / span) * (width - 4)) : width - 4;
      context.fillStyle = item.status === "MEASURED" ? colors.teal : colors.amber;
      context.fillRect(x, 4 + index * rowHeight, 2, 2);
    });
    var metricNames = Array.from(new Set(observations.map(function (row) { return String(row.metric_name || ""); }).filter(Boolean))).sort();
    var bandTop = height - 20;
    var bandHeight = 14;
    context.fillStyle = "rgba(148, 163, 184, 0.16)";
    context.fillRect(0, bandTop - 1, width, 1);
    observations.forEach(function (row) {
      var time = Date.parse(row.available_at);
      var index = metricNames.indexOf(String(row.metric_name || ""));
      if (!isFinite(time) || index < 0) return;
      var x = Math.round(((time - minTime) / span) * (width - 4));
      var name = String(row.metric_name || "").toLowerCase();
      var tone = name.indexOf("storage") >= 0 || name.indexOf("floating") >= 0 ? "gold" : name.indexOf("congestion") >= 0 || name.indexOf("curtail") >= 0 || name.indexOf("outage") >= 0 || name.indexOf("constraint") >= 0 ? "amber" : "teal";
      context.fillStyle = colors[tone];
      context.fillRect(x, bandTop + Math.floor((index / Math.max(1, metricNames.length)) * bandHeight), 2, 2);
    });
    window.__LNG_DSS_TELEMETRY__ = { worker: false, metrics: variables.length, ticks: variables.length + observations.length, width: width, height: height };
  }

  function renderTelemetryCanvas(observations, items) {
    var canvas = qs("#telemetry-canvas");
    if (!canvas) return;
    var width = canvas.width;
    var height = canvas.height;
    var rows = observations.map(function (row) {
      return { metric_name: row.metric_name, available_at: row.available_at };
    });
    var variables = (items || []).map(function (item) {
      return { item_id: item.item_id, status: item.status, captured_at: item.captured_at };
    });
    if (!window.Worker || !canvas.transferControlToOffscreen) {
      paintTelemetryCanvas(canvas, rows, variables);
      return;
    }
    if (!telemetryWorker) {
      telemetryWorker = new Worker("/static/telemetry-worker.js?v=20261213k");
      telemetryWorker.onmessage = function (event) {
        window.__LNG_DSS_TELEMETRY__ = {
          worker: true,
          metrics: event.data.metrics,
          ticks: event.data.ticks,
          width: event.data.width,
          height: event.data.height,
          rendered_at: event.data.rendered_at
        };
      };
      telemetryWorker.onerror = function (event) {
        window.__LNG_DSS_TELEMETRY__ = { worker: false, error: String(event.message || "worker error") };
      };
      telemetryWorkerCanvas = canvas.transferControlToOffscreen();
      telemetryWorker.postMessage({ canvas: telemetryWorkerCanvas, observations: rows, items: variables, width: width, height: height }, [telemetryWorkerCanvas]);
      return;
    }
    telemetryWorker.postMessage({ observations: rows, items: variables, width: width, height: height });
  }

  function renderTelemetry() {
    var payload = state.payload;
    var module = moduleById(5);
    var items = payload.telemetry.items || [];
    var asOf = Date.parse(payload.as_of_utc);
    var latency = state.telemetryLatency === "all" ? Infinity : Number(state.telemetryLatency) * 1000;
    var visible = items.filter(function (item) {
      if (latency === Infinity) return true;
      var captured = Date.parse(item.captured_at);
      return isFinite(captured) && asOf - captured <= latency;
    });
    var groups = [
      { key: "execution", label: "EXECUTION & MODEL INTERNALS", categories: ["execution", "internal"], tone: "execution" },
      { key: "hardware", label: "HARDWARE & RUNTIME", categories: ["hardware"], tone: "hardware" },
      { key: "derived", label: "DERIVED MARKET & PHYSICAL", categories: ["derived"], tone: "derived" }
    ];
    var physicalGroups = [
      { key: "ebb", label: "UPSTREAM EBB METERS", detail: "no free EBB meter feed in PIT window" },
      { key: "grid", label: "TERMINAL GRID POWER & FLARE", detail: "no free terminal grid / flare feed in PIT window" },
      { key: "ais", label: "AIS MARITIME DRAFT & FLOATING STORAGE", detail: "no free AIS draft feed in PIT window" }
    ];
    var axisTicks = [];
    for (var tick = 0; tick < 6; tick += 1) axisTicks.push(new Date(asOf - (5 - tick) * 4 * 3600000).toISOString().slice(11, 16));
    function axisHtml(flipped) {
      var values = flipped ? axisTicks.slice().reverse() : axisTicks;
      return "<div class=\"telemetry-axis\" data-axis=\"" + (flipped ? "bottom" : "top") + "\"><span>" + values.join("</span><span>") + "</span></div>";
    }
    var filteredObservations = (module.series.observations || []).filter(observationMatchesFilter);
    var physicalHtml = "<div class=\"telemetry-section-label\">PHYSICAL SENSOR SURFACES · PIT_MISSING</div>" + physicalGroups.map(function (group) {
      return "<div class=\"telemetry-group physical\" data-group=\"" + group.key + "\"><h3>" + group.label + " <span>PIT_MISSING</span></h3><div class=\"telemetry-empty\">PIT_MISSING · " + group.detail + "</div></div>";
    }).join("");
    var runtimeHtml = "<div class=\"telemetry-section-label\">RUNTIME EVIDENCE · APPEND-ONLY TRACE</div>" + groups.map(function (group) {
      var groupItems = visible.filter(function (item) { return group.categories.indexOf(item.category) >= 0; });
      return "<div class=\"telemetry-group\" data-group=\"" + group.key + "\"><h3>" + group.label + " <span>" + groupItems.length + " / " + items.filter(function (item) { return group.categories.indexOf(item.category) >= 0; }).length + "</span></h3><div class=\"telemetry-cells\">" +
        groupItems.map(function (item) {
          var bars = "";
          var count = state.telemetryResolution === "raw" ? 6 : state.telemetryResolution === "1m" ? 8 : state.telemetryResolution === "5m" ? 7 : state.telemetryResolution === "15m" ? 5 : 4;
          for (var i = 0; i < count; i += 1) bars += "<i class=\"micro-tick\" data-tone=\"" + group.tone + "\"></i>";
          var cellState = telemetryState(item);
          var cellValue = item.status === "MEASURED" ? fmt(item.value_numeric, 2) : (cellState === "constraint" ? "CONSTRAINT" : "PIT_MISSING");
          return "<button class=\"telemetry-cell\" data-state=\"" + cellState + "\" data-status=\"" + esc(item.status) + "\" data-id=\"" + esc(item.item_id) + "\" type=\"button\" aria-label=\"" + esc(item.item_id + " " + item.item_name + " " + item.status) + "\"><b>" + esc(item.item_id) + "</b><span class=\"micro-bars\">" + bars + "</span><small>" + esc(cellValue) + "</small></button>";
        }).join("") + "</div></div>";
    }).join("");
    renderTelemetryCanvas(filteredObservations, (state.payload.telemetry || {}).items || []);
    qs("#telemetry-heatmap").innerHTML = axisHtml(false) + physicalHtml + runtimeHtml + axisHtml(true);
    qsa(".telemetry-cell").forEach(function (cell) {
      cell.addEventListener("click", function () {
        var item = items.filter(function (row) { return row.item_id === cell.getAttribute("data-id"); })[0];
        qs("#telemetry-detail").textContent = item.item_id + " · " + item.item_name + " · " + item.status + " · " + (item.status === "MEASURED" ? fmt(item.value_numeric, 4) + " " + (item.unit || "") : item.detail || "PIT_MISSING") + " · captured " + item.captured_at;
      });
      cell.addEventListener("mouseenter", function (event) {
        var item = items.filter(function (row) { return row.item_id === cell.getAttribute("data-id"); })[0];
        showTooltip(tooltipHtml(item.item_id + " · " + item.item_name, "<p>Status <b>" + esc(item.status) + "</b> · category <b>" + esc(item.category) + "</b></p><p>Value <b>" + (item.status === "MEASURED" ? fmt(item.value_numeric, 4) + " " + esc(item.unit || "") : "PIT_MISSING") + "</b></p><p>" + esc(item.detail || "PIT trace field is present with no hosted tensor value.") + "</p>", "Trace " + esc(item.trace_id || "append-only")), event);
      });
      cell.addEventListener("mouseleave", hideTooltip);
    });
    qs("#event-count").textContent = (module.series.events_loaded || 0) + " Physical Events Currently Loaded";
    var constrained = items.filter(function (item) {
      return item.status !== "MEASURED" && String(item.detail || "").indexOf("RUNTIME_API_CONSTRAINT") >= 0;
    }).length;
    var missing = items.length - payload.telemetry.measured - constrained;
    qs("#telemetry-detail").textContent = "Resolution " + state.telemetryResolution + " · " + visible.length + "/" + items.length + " variables visible · " + payload.telemetry.measured + " measured · " + constrained + " RUNTIME_API_CONSTRAINT · " + missing + " PIT_MISSING · cross-filter " + state.root + " " + state.season + ": " + filteredObservations.length + " PIT rows";
  }

  function renderDag() {
    var module = moduleById(6);
    var series = module.series;
    var svg = qs("#dag");
    svgClear(svg);
    var defs = svgEl("defs");
    var marker = svgEl("marker", { id: "dag-arrow", viewBox: "0 0 10 10", refX: "9", refY: "5", markerWidth: "5", markerHeight: "5", orient: "auto-start-reverse" });
    marker.appendChild(svgEl("path", { d: "M 0 0 L 10 5 L 0 10 z", fill: "#7dd3fc" }));
    defs.appendChild(marker);
    svg.appendChild(defs);
    var inputs = series.nodes.filter(function (node) { return node.kind === "input"; });
    var contracts = series.nodes.filter(function (node) { return node.kind === "contract"; });
    var revisions = series.nodes.filter(function (node) { return node.kind === "revision"; });
    var positions = {};
    inputs.forEach(function (node, index) { positions[node.id] = { x: 28, y: 16 + index * 19.4, w: 122, h: 16 }; });
    contracts.forEach(function (node, index) { positions[node.id] = { x: 486, y: 22 + index * 42, w: 84, h: 24 }; });
    revisions.forEach(function (node, index) { positions[node.id] = { x: 856, y: 44 + index * 84, w: 154, h: 28 }; });
    svgText(svg, 28, 10, "PIT INPUTS · 22", "dag-tier-label");
    svgText(svg, 486, 10, "FORWARD CONTRACTS · 10", "dag-tier-label");
    svgText(svg, 856, 10, "REVISION VINTAGES", "dag-tier-label");
    var edgeLayer = svgEl("g");
    svg.appendChild(edgeLayer);
    (series.edges || []).forEach(function (edge) {
      var from = positions[edge.source];
      var to = positions[edge.target];
      if (!from || !to) return;
      var sx = from.x + from.w;
      var sy = from.y + from.h / 2;
      var tx = to.x;
      var ty = to.y + to.h / 2;
      var color = edge.relation === "revises" ? "#38bdf8" : from.status === "OBSERVED" ? "#10b981" : "#ef4444";
      var midX = sx + (tx - sx) * 0.5;
      var selectedEdge = edge.source === "contract:" + state.root || edge.target === "contract:" + state.root;
      var path = svgEl("path", { d: "M " + sx + " " + sy + " H " + midX + " V " + ty + " H " + tx, fill: "none", stroke: color, "stroke-width": edge.relation === "revises" ? "2" : selectedEdge ? "1.8" : "0.8", opacity: edge.relation === "revises" ? "0.95" : selectedEdge ? "0.95" : "0.18", "marker-end": "url(#dag-arrow)" });
      edgeLayer.appendChild(path);
      if (edge.relation === "revises") {
        var revision = (series.revisions || []).filter(function (item) { return "revision:" + item.obs_id === edge.target; })[0];
        if (revision) {
          var label = revision.unit_changed ? "unit revision" : revision.formula_changed ? "formula revision" : "Δ " + signed(revision.delta, 2) + " " + (revision.unit || "");
          if (!revision.unit_changed && !revision.formula_changed && String(revision.unit).toUpperCase().indexOf("BCF") >= 0) label = "Bcf Δ " + signed(revision.delta, 2);
          svgText(edgeLayer, sx + 44, sy - 5, label, "dag-bcf-label");
        }
      }
    });
    var nodeLayer = svgEl("g");
    svg.appendChild(nodeLayer);
    series.nodes.forEach(function (node) {
      var position = positions[node.id];
      if (!position) return;
      var color = node.kind === "revision" ? "#38bdf8" : node.status === "OBSERVED" ? "#10b981" : node.status === "ACCESS_CONSTRAINT" ? "#f59e0b" : "#ef4444";
      var selectedNode = node.id === "contract:" + state.root;
      var group = svgEl("g", { tabindex: "0", role: "button", "aria-label": node.label, "data-selected": selectedNode ? "true" : "false" });
      group.appendChild(svgEl("rect", { x: position.x, y: position.y, width: position.w, height: position.h, rx: 2, fill: node.kind === "contract" ? "#132a36" : "#111a22", stroke: selectedNode ? "#fbbf24" : color, "stroke-width": selectedNode ? "2.6" : "1.2", opacity: selectedNode ? "1" : "0.62" }));
      var label = node.label.length > 22 ? node.label.slice(0, 21) + "…" : node.label;
      svgText(group, position.x + 5, position.y + (node.kind === "revision" ? 18 : 11), label, node.kind === "contract" ? "dag-contract-label" : "dag-node-label");
      if (node.kind === "revision") {
        var revision = (series.revisions || []).filter(function (item) { return "revision:" + item.obs_id === node.id; })[0];
        if (revision) svgText(group, position.x + 5, position.y + 25, revision.unit_changed ? "unit corrected: " + (revision.prior_unit || "raw") + " → " + (revision.unit || "") : revision.formula_changed ? "formula corrected · prior " + fmt(revision.prior_value, 2) + " → " + fmt(revision.current_value, 2) : "prior " + fmt(revision.prior_value, 2) + " → " + fmt(revision.current_value, 2), "dag-revision-detail");
      }
      group.addEventListener("mouseenter", function (event) {
        showTooltip(tooltipHtml(node.label, "<p>Kind <b>" + esc(node.kind) + "</b> · status <b>" + esc(node.status) + "</b></p>" + (node.observations !== undefined ? "<p>Observations <b>" + node.observations + "</b> · constraints <b>" + node.constraints + "</b></p>" : ""), "PIT available_at <= as_of_utc"), event);
      });
      group.addEventListener("mouseleave", hideTooltip);
      nodeLayer.appendChild(group);
    });
    qs("#dag-legend").innerHTML = "<span data-state=\"ok\">● EXPORT TERMINALS & SUPPLY SOURCES</span><span data-state=\"missing\">● CHOKEPOINTS & EIA/EBB REVISION ANOMALIES</span><span class=\"blue\">● REGASIFICATION HUBS & STORAGE BALANCES · REVISION VINTAGES</span><span>rule: " + esc(series.pit_rule) + "</span>";
    var attribution = "<table><thead><tr><th>Contract</th><th>Feeding inputs</th><th>Alpha</th><th>Regime</th></tr></thead><tbody>";
    contracts.forEach(function (node) {
      var root = node.id.replace("contract:", "");
      var contract = firstContract(root, state.season) || firstContract(root, "2027-SUM");
      var feeds = (series.edges || []).filter(function (edge) { return edge.target === node.id; }).length;
      attribution += "<tr class=\"" + (root === state.root ? "selected-contract" : "") + "\"><td>" + esc(root) + "</td><td>" + feeds + "</td><td>" + (contract && contract.alpha_spread_mmbtu !== null ? signed(contract.alpha_spread_mmbtu, 3) : "PIT_MISSING") + "</td><td>" + esc(contract ? contract.regime : "INSUFFICIENT_PIT") + "</td></tr>";
    });
    attribution += "</tbody></table>";
    qs("#attribution-table").innerHTML = attribution;
    var timeline = series.timeline || [];
    var revisionsList = series.revisions || [];
    var html = "";
    if (revisionsList.length) {
      revisionsList.forEach(function (revision) {
        html += "<li><time>" + esc(revision.available_at) + "</time><b>" + esc(revision.input_id) + " " + esc(revision.metric_name) + "</b><span>prior " + fmt(revision.prior_value, 3) + " " + esc(revision.prior_unit || "") + " → current " + fmt(revision.current_value, 3) + " " + esc(revision.unit || "") + " (" + (revision.unit_changed ? "unit corrected" : revision.formula_changed ? "formula corrected" : "Δ " + signed(revision.delta, 3)) + ")</span></li>";
      });
    } else {
      html = "<li class=\"empty\">No correction vintage is present in the PIT window.</li>";
    }
    if (timeline.length) {
      html += "<li class=\"empty\">" + timeline.length + " available_at observations loaded; " + series.revision_count + " carry CORRECTION flags.</li>";
    }
    qs("#revision-timeline").innerHTML = html;
  }

  var ANOMALY_FILTERS = [
    { id: "HENRY_HUB", match: "hh_", label: "HENRY_HUB" },
    { id: "TTF_ARB", match: "ttf", label: "TTF_ARB" },
    { id: "BOG_REGIME", match: "bog", label: "BOG_REGIME" },
    { id: "ETHANE_REJ", match: "ethane", label: "ETHANE_REJ" },
    { id: "AIS_DRAFT", match: "ais", label: "AIS_DRAFT" }
  ];

  function anomalyRows() {
    var rows = (moduleById(7).series.observations || []).filter(observationMatchesFilter);
    if (!state.anomalyFilter) return rows;
    var filter = ANOMALY_FILTERS.filter(function (item) { return item.id === state.anomalyFilter; })[0];
    if (!filter) return rows;
    return rows.filter(function (row) { return String(row.metric_name).toLowerCase().indexOf(filter.match) >= 0; });
  }

  function bindAnomalyControls() {
    var pills = qs("#anomaly-pills");
    var html = "<button class=\"pill\" data-filter=\"\" aria-pressed=\"true\" type=\"button\">ALL</button>";
    ANOMALY_FILTERS.forEach(function (filter) { html += "<button class=\"pill\" data-filter=\"" + filter.id + "\" aria-pressed=\"false\" type=\"button\">" + filter.label + "</button>"; });
    pills.innerHTML = html;
    qsa(".pill", pills).forEach(function (pill) {
      pill.addEventListener("click", function () {
        state.anomalyFilter = pill.getAttribute("data-filter") || null;
        qsa(".pill", pills).forEach(function (item) { item.setAttribute("aria-pressed", item === pill ? "true" : "false"); });
        renderAnomaly();
      });
    });
    qsa(".tab", qs("#inspector")).forEach(function (tab) {
      tab.addEventListener("click", function () {
        var name = tab.getAttribute("data-tab");
        var details = name === "details";
        var history = name === "history";
        var domain = name === "domain";
        qsa(".tab", qs("#inspector")).forEach(function (item) {
          item.classList.toggle("active", item === tab);
          item.setAttribute("aria-selected", item === tab ? "true" : "false");
        });
        qs("#inspector-body").hidden = !details;
        qs("#inspector-history").hidden = !history;
        qs("#inspector-domain").hidden = !domain;
        if (domain && !state.domainLoaded) loadDomain("cryogenic containment integrity IOW enterprise risk VaR weather");
      });
    });
  }

  function renderAnomaly() {
    var rows = anomalyRows();
    var svg = qs("#sparkline");
    svgClear(svg);
    if (!rows.length) {
      svgText(svg, 20, 40, "PIT_MISSING: no observation matches " + (state.anomalyFilter || "the selected filter"), "stage-label");
      qs("#anomaly-scatter").innerHTML = "<div class=\"empty-state\">PIT_MISSING · no matching free-source observation</div>";
      qs("#anomaly-callout").hidden = true;
      return;
    }
    var points = rows.filter(function (row) { return isNum(row.value_numeric) && row.available_at; }).map(function (row) {
      return { row: row, time: Date.parse(row.available_at), value: row.value_numeric };
    }).filter(function (point) { return isFinite(point.time); });
    if (!points.length) {
      svgText(svg, 20, 40, "PIT_MISSING: matching observations have no numeric value", "stage-label");
      qs("#anomaly-scatter").innerHTML = "<div class=\"empty-state\">PIT_MISSING · no numeric observation</div>";
      return;
    }
    points.sort(function (a, b) { return a.time - b.time; });
    var minTime = points[0].time;
    var maxTime = points[points.length - 1].time;
    var values = points.map(function (point) { return point.value; });
    var minValue = Math.min.apply(null, values);
    var maxValue = Math.max.apply(null, values);
    var span = Math.max(1e-9, maxValue - minValue);
    function px(time) { return 16 + ((time - minTime) / Math.max(1, maxTime - minTime)) * 668; }
    function py(value) { return 132 - ((value - minValue) / span) * 106; }
    svg.appendChild(svgEl("line", { x1: 16, y1: 132, x2: 684, y2: 132, stroke: "#334155" }));
    svg.appendChild(svgEl("line", { x1: 16, y1: 20, x2: 16, y2: 132, stroke: "#334155" }));
    var d = points.map(function (point, index) { return (index === 0 ? "M " : "L ") + px(point.time).toFixed(1) + " " + py(point.value).toFixed(1); }).join(" ");
    svg.appendChild(svgEl("path", { d: d, fill: "none", stroke: "#f59e0b", "stroke-width": "2" }));
    points.forEach(function (point) {
      var circle = svgEl("circle", { cx: px(point.time), cy: py(point.value), r: 2.2, fill: "#fbbf24", "data-obs": point.row.obs_id, tabindex: "0" });
      circle.addEventListener("click", function () { selectObservation(point.row); });
      svg.appendChild(circle);
    });
    var last = points[points.length - 1];
    svgText(svg, 18, 14, (state.anomalyFilter || "ALL") + " · " + points.length + " numeric observations", "sparkline-label");
    var callout = qs("#anomaly-callout");
    callout.hidden = false;
    callout.innerHTML = "<strong>LATEST ANOMALY VINTAGE</strong><span>" + esc(last.row.metric_name) + " = " + fmt(last.value, 4) + " " + esc(last.row.unit || "") + "</span><small>" + esc(last.row.available_at) + " · " + esc(last.row.source_id) + "</small>";
    renderAnomalyScatter(points, px, py, minTime, maxTime);
    var selected = state.selectedObs ? rows.filter(function (row) { return row.obs_id === state.selectedObs; })[0] : null;
    if (selected) {
      if (!state.provenance || state.provenance.observation.obs_id !== selected.obs_id) selectObservation(selected);
    } else {
      selectObservation(points[points.length - 1].row);
    }
  }

  function renderAnomalyScatter(points, px, py, minTime, maxTime) {
    var root = qs("#anomaly-scatter");
    root.innerHTML = "";
    var svg = svgEl("svg", { viewBox: "0 0 700 250", role: "img", "aria-label": "Observation scatter with lasso selection" });
    svg.style.width = "100%";
    svg.style.height = "250px";
    svg.appendChild(svgEl("rect", { x: 0, y: 0, width: 700, height: 250, fill: "#0b1219" }));
    for (var i = 0; i <= 5; i += 1) {
      var y = 20 + i * 40;
      svg.appendChild(svgEl("line", { x1: 20, y1: y, x2: 680, y2: y, stroke: "#1e293b" }));
    }
    var seen = {};
    points.forEach(function (point) {
      var key = point.row.metric_name;
      if (!seen[key]) seen[key] = 0;
      var jitter = (seen[key] % 7) * 2.2;
      seen[key] += 1;
      var circle = svgEl("circle", { cx: px(point.time), cy: Math.min(232, py(point.value) + jitter), r: 3.1, fill: "#22d3ee", opacity: "0.8", "data-obs": point.row.obs_id, tabindex: "0" });
      circle.addEventListener("click", function () { selectObservation(point.row); });
      circle.addEventListener("mouseenter", function (event) {
        showTooltip(tooltipHtml(point.row.metric_name, "<p>Value <b>" + fmt(point.row.value_numeric, 4) + " " + esc(point.row.unit || "") + "</b></p><p>Entity <b>" + esc(point.row.entity_key) + "</b> · period <b>" + esc(point.row.delivery_period || "ALL") + "</b></p><p>" + esc(point.row.available_at) + "</p>", "Click to open provenance"), event);
      });
      circle.addEventListener("mouseleave", hideTooltip);
      svg.appendChild(circle);
    });
    var lasso = svgEl("rect", { x: 0, y: 0, width: 0, height: 0, rx: 12, fill: "#f8fafc", opacity: "0.08", stroke: "#ffffff", "stroke-width": "2", "class": "anomaly-lasso" });
    svg.appendChild(lasso);
    svgText(svg, 22, 244, "drag a box to lasso · click a point to inspect JSON provenance", "scatter-label");
    root.appendChild(svg);
    var dragging = false;
    var origin = null;
    function pointFromEvent(event) {
      var rect = svg.getBoundingClientRect();
      return { x: (event.clientX - rect.left) * (700 / rect.width), y: (event.clientY - rect.top) * (250 / rect.height) };
    }
    svg.addEventListener("pointerdown", function (event) {
      if (event.target.tagName === "circle") return;
      dragging = true;
      origin = pointFromEvent(event);
      lasso.setAttribute("x", origin.x);
      lasso.setAttribute("y", origin.y);
      lasso.setAttribute("width", 0);
      lasso.setAttribute("height", 0);
      svg.setPointerCapture(event.pointerId);
    });
    svg.addEventListener("pointermove", function (event) {
      if (!dragging || !origin) return;
      var point = pointFromEvent(event);
      lasso.setAttribute("x", Math.min(origin.x, point.x));
      lasso.setAttribute("y", Math.min(origin.y, point.y));
      lasso.setAttribute("width", Math.abs(point.x - origin.x));
      lasso.setAttribute("height", Math.abs(point.y - origin.y));
    });
    svg.addEventListener("pointerup", function (event) {
      if (!dragging || !origin) return;
      dragging = false;
      var point = pointFromEvent(event);
      var x1 = Math.min(origin.x, point.x);
      var x2 = Math.max(origin.x, point.x);
      var y1 = Math.min(origin.y, point.y);
      var y2 = Math.max(origin.y, point.y);
      var selected = points.filter(function (item) {
        var cx = px(item.time);
        var cy = py(item.value);
        return cx >= x1 && cx <= x2 && cy >= y1 && cy <= y2;
      });
      qsa("circle", svg).forEach(function (circle) {
        var obs = circle.getAttribute("data-obs");
        circle.setAttribute("r", selected.some(function (item) { return item.row.obs_id === obs; }) ? 5.2 : 3.1);
        circle.setAttribute("fill", selected.some(function (item) { return item.row.obs_id === obs; }) ? "#fbbf24" : "#22d3ee");
      });
      var callout = qs("#anomaly-callout");
      callout.hidden = false;
      callout.innerHTML = "<strong>LASSO SELECTION</strong><span>" + selected.length + " observations in " + esc(new Date(minTime).toISOString().slice(0, 10)) + " → " + esc(new Date(maxTime).toISOString().slice(0, 10)) + "</span><small>" + (selected.length ? selected.map(function (item) { return item.row.metric_name; }).slice(0, 4).join(" · ") : "empty selection") + "</small>";
      if (selected.length) selectObservation(selected[0].row);
      lasso.setAttribute("width", 0);
      lasso.setAttribute("height", 0);
    });
  }

  function highlightJson(value) {
    return esc(value)
      .replace(/(&quot;[^&]*?&quot;)(:)/g, "<span class=\"json-key\">$1</span>$2")
      .replace(/: (&quot;.*?&quot;)/g, ": <span class=\"json-string\">$1</span>")
      .replace(/: (-?\d+(?:\.\d+)?)/g, ": <span class=\"json-number\">$1</span>");
  }

  function selectObservation(row) {
    state.selectedObs = row.obs_id;
    setDrawer(true);
    syncHash();
    var callout = qs("#anomaly-callout");
    callout.hidden = false;
    callout.innerHTML = "<strong>" + esc(row.input_id) + " · " + esc(row.metric_name) + "</strong><span>" + fmt(row.value_numeric, 4) + " " + esc(row.unit || "") + " · " + esc(row.entity_key) + "</span><small>" + esc(row.available_at) + " · click PIT HISTORY for prior vintages</small>";
    fetch("/api/v1/provenance/" + encodeURIComponent(row.obs_id), { headers: { "Accept": "application/json" } })
      .then(function (response) {
        if (!response.ok) throw new Error("provenance HTTP " + response.status);
        return response.json();
      })
      .then(function (provenance) {
        state.provenance = provenance;
        qs("#inspector-body").innerHTML = highlightJson(JSON.stringify(provenance, null, 2));
        renderHistory(row);
        if (state.drawerOpen) renderDrawer();
      })
      .catch(function (error) {
        qs("#inspector-body").innerHTML = highlightJson(JSON.stringify({ status: "ACCESS_CONSTRAINT", obs_id: row.obs_id, detail: String(error) }, null, 2));
      });
  }

  function renderHistory(row) {
    var all = moduleById(7).series.observations || [];
    var history = all.filter(function (item) { return item.metric_name === row.metric_name && item.entity_key === row.entity_key; }).sort(function (a, b) { return Date.parse(b.available_at) - Date.parse(a.available_at); });
    qs("#inspector-history").innerHTML = "<h3>" + esc(row.metric_name) + " · " + esc(row.entity_key) + "</h3>" + (history.length ? "<ol>" + history.map(function (item) {
      return "<li><time>" + esc(item.available_at) + "</time><b>" + fmt(item.value_numeric, 4) + " " + esc(item.unit || "") + "</b><span>" + esc(item.obs_id) + "</span></li>";
    }).join("") + "</ol>" : "<p class=\"empty-state\">PIT_MISSING · no prior vintage for this metric/entity.</p>");
  }

  function riskDrilldownHtml() {
    var cards = [
      {
        topic: "containment",
        title: "Cryogenic containment",
        source: "knowledge/domain_knowledge.md#containment-materials-and-structural-integrity",
        visual: "<svg class=\"risk-viz\" viewBox=\"0 0 300 74\" role=\"img\" aria-label=\"Temperature envelope from minus 162 Celsius LNG to 60 Celsius chloride SCC threshold\">" +
          "<rect x=\"12\" y=\"30\" width=\"276\" height=\"13\" rx=\"6\" fill=\"#1e293b\"></rect>" +
          "<rect x=\"12\" y=\"30\" width=\"104\" height=\"13\" rx=\"6\" fill=\"#0ea5e9\" opacity=\"0.75\"></rect>" +
          "<rect x=\"236\" y=\"30\" width=\"52\" height=\"13\" rx=\"6\" fill=\"#ef4444\" opacity=\"0.6\"></rect>" +
          "<line x1=\"30\" y1=\"23\" x2=\"30\" y2=\"50\" stroke=\"#e0f2fe\"></line>" +
          "<text x=\"24\" y=\"64\" fill=\"#7dd3fc\" font-size=\"8\">-162C LNG</text>" +
          "<line x1=\"186\" y1=\"23\" x2=\"186\" y2=\"50\" stroke=\"#fbbf24\"></line>" +
          "<text x=\"166\" y=\"18\" fill=\"#fbbf24\" font-size=\"8\">20C ambient</text>" +
          "<line x1=\"236\" y1=\"23\" x2=\"236\" y2=\"50\" stroke=\"#f87171\"></line>" +
          "<text x=\"214\" y=\"64\" fill=\"#f87171\" font-size=\"8\">60C chloride SCC</text></svg>",
        body: "9% nickel steel, Invar, 304L/316L membranes, aluminium 5083; cooldown, sloshing, chloride SCC, brittle fracture, and mercury-driven LME define the operating envelope."
      },
      {
        topic: "iow",
        title: "IOW / RBI / RCM lifecycle",
        source: "knowledge/domain_knowledge.md#cryogenic-equipment-and-asset-integrity",
        visual: "<svg class=\"risk-viz\" viewBox=\"0 0 300 74\" role=\"img\" aria-label=\"Integrity lifecycle from design through inspection and repair\">" +
          "<line x1=\"18\" y1=\"31\" x2=\"282\" y2=\"31\" stroke=\"#38bdf8\" stroke-width=\"2\"></line>" +
          "<circle cx=\"18\" cy=\"31\" r=\"4\" fill=\"#38bdf8\"></circle><circle cx=\"71\" cy=\"31\" r=\"4\" fill=\"#38bdf8\"></circle><circle cx=\"124\" cy=\"31\" r=\"4\" fill=\"#38bdf8\"></circle><circle cx=\"177\" cy=\"31\" r=\"4\" fill=\"#fbbf24\"></circle><circle cx=\"230\" cy=\"31\" r=\"4\" fill=\"#38bdf8\"></circle><circle cx=\"282\" cy=\"31\" r=\"4\" fill=\"#38bdf8\"></circle>" +
          "<text x=\"6\" y=\"52\" fill=\"#cbd5e1\" font-size=\"7\">DESIGN</text><text x=\"54\" y=\"52\" fill=\"#cbd5e1\" font-size=\"7\">FAB</text><text x=\"108\" y=\"52\" fill=\"#cbd5e1\" font-size=\"7\">COMM</text><text x=\"160\" y=\"52\" fill=\"#fbbf24\" font-size=\"7\">IOW</text><text x=\"211\" y=\"52\" fill=\"#cbd5e1\" font-size=\"7\">INSPECT</text><text x=\"265\" y=\"52\" fill=\"#cbd5e1\" font-size=\"7\">REPAIR</text>" +
          "<text x=\"18\" y=\"68\" fill=\"#94a3b8\" font-size=\"7\">API 580/581 RBI · API 579 FFS · ASME PCC-2 repair · MOC</text></svg>",
        body: "IOW excursions are operational risk events even without a visible leak; every inspection names asset, damage mechanism, criterion, result, and owner."
      },
      {
        topic: "ebor",
        title: "EBOR / ETRM entity flow",
        source: "knowledge/domain_knowledge.md#enterprise-risk-architecture",
        visual: "<svg class=\"risk-viz\" viewBox=\"0 0 300 74\" role=\"img\" aria-label=\"EBOR consumes SCADA, historian, ETRM, ERP, market and treasury systems\">" +
          "<rect x=\"6\" y=\"6\" width=\"78\" height=\"20\" rx=\"3\" fill=\"#0c4a6e\"></rect><text x=\"13\" y=\"19\" fill=\"#e0f2fe\" font-size=\"7\">SCADA + HIST</text>" +
          "<rect x=\"112\" y=\"6\" width=\"76\" height=\"20\" rx=\"3\" fill=\"#7c2d12\"></rect><text x=\"137\" y=\"19\" fill=\"#ffedd5\" font-size=\"8\">EBOR</text>" +
          "<rect x=\"216\" y=\"6\" width=\"78\" height=\"20\" rx=\"3\" fill=\"#14532d\"></rect><text x=\"223\" y=\"19\" fill=\"#dcfce7\" font-size=\"7\">ETRM + ERP</text>" +
          "<line x1=\"84\" y1=\"16\" x2=\"112\" y2=\"16\" stroke=\"#38bdf8\"></line><line x1=\"188\" y1=\"16\" x2=\"216\" y2=\"16\" stroke=\"#38bdf8\"></line>" +
          "<rect x=\"6\" y=\"44\" width=\"78\" height=\"20\" rx=\"3\" fill=\"#0c4a6e\"></rect><text x=\"13\" y=\"57\" fill=\"#e0f2fe\" font-size=\"7\">CURVES + FX</text>" +
          "<rect x=\"112\" y=\"44\" width=\"76\" height=\"20\" rx=\"3\" fill=\"#7c2d12\"></rect><text x=\"120\" y=\"57\" fill=\"#ffedd5\" font-size=\"7\">LIMITS + VaR</text>" +
          "<rect x=\"216\" y=\"44\" width=\"78\" height=\"20\" rx=\"3\" fill=\"#14532d\"></rect><text x=\"223\" y=\"57\" fill=\"#dcfce7\" font-size=\"7\">AUDIT LOG</text>" +
          "<line x1=\"84\" y1=\"54\" x2=\"112\" y2=\"54\" stroke=\"#38bdf8\"></line><line x1=\"188\" y1=\"54\" x2=\"216\" y2=\"54\" stroke=\"#38bdf8\"></line></svg>",
        body: "One identity per contract, cargo, vessel, terminal, counterparty, and limit; a risk number that cannot be traced to a system of record is a model output, not a fact."
      },
      {
        topic: "var",
        title: "VaR / EaR / ES",
        source: "knowledge/domain_knowledge.md#quantitative-risk-and-weather",
        visual: "<svg class=\"risk-viz\" viewBox=\"0 0 300 74\" role=\"img\" aria-label=\"Loss distribution with VaR, expected shortfall, and earnings-at-risk markers\">" +
          "<path d=\"M12 64 C70 62 96 54 126 38 S178 12 224 9 S272 14 288 20 L288 64 Z\" fill=\"#0ea5e9\" opacity=\"0.16\"></path>" +
          "<path d=\"M12 64 C70 62 96 54 126 38 S178 12 224 9 S272 14 288 20\" fill=\"none\" stroke=\"#38bdf8\" stroke-width=\"2\"></path>" +
          "<path d=\"M224 9 S272 14 288 20 L288 64 L224 64 Z\" fill=\"#ef4444\" opacity=\"0.2\"></path>" +
          "<line x1=\"224\" y1=\"9\" x2=\"224\" y2=\"64\" stroke=\"#fbbf24\" stroke-dasharray=\"3 2\"></line><text x=\"202\" y=\"72\" fill=\"#fbbf24\" font-size=\"7\">VaR 95</text>" +
          "<line x1=\"264\" y1=\"16\" x2=\"264\" y2=\"64\" stroke=\"#f87171\" stroke-dasharray=\"3 2\"></line><text x=\"246\" y=\"72\" fill=\"#f87171\" font-size=\"7\">ES 99</text>" +
          "<text x=\"14\" y=\"14\" fill=\"#cbd5e1\" font-size=\"7\">P&amp;L distribution</text><text x=\"14\" y=\"26\" fill=\"#94a3b8\" font-size=\"7\">EaR restates the same quantile on cash flow</text></svg>",
        body: "VaR is a loss quantile of trading P&L; ES is the mean loss beyond it; EaR applies the same quantile to cash flow, not to P&L."
      },
      {
        topic: "evt-weather",
        title: "EVT tail / OU / CDD payout",
        source: "knowledge/domain_knowledge.md#quantitative-risk-and-weather",
        visual: "<svg class=\"risk-viz\" viewBox=\"0 0 300 74\" role=\"img\" aria-label=\"GEV tail curve and CDD payout hockey stick\">" +
          "<path d=\"M10 62 C48 58 70 48 92 34 S132 12 160 8\" fill=\"none\" stroke=\"#38bdf8\" stroke-width=\"2\"></path>" +
          "<text x=\"10\" y=\"72\" fill=\"#7dd3fc\" font-size=\"7\">GEV / GPD tail</text>" +
          "<path d=\"M168 64 L218 64 L286 12\" fill=\"none\" stroke=\"#fbbf24\" stroke-width=\"2\"></path>" +
          "<line x1=\"218\" y1=\"64\" x2=\"218\" y2=\"18\" stroke=\"#f87171\" stroke-dasharray=\"3 2\"></line><text x=\"188\" y=\"72\" fill=\"#f87171\" font-size=\"7\">CDD strike</text>" +
          "<text x=\"168\" y=\"10\" fill=\"#fbbf24\" font-size=\"7\">payout</text><text x=\"168\" y=\"22\" fill=\"#94a3b8\" font-size=\"7\">max(0, sumCDD-K)</text></svg>",
        body: "GPD fits threshold exceedances, GEV fits block maxima, OU is mean-reverting with an exact discrete step, and CDD payout is max(0, cumulative CDD minus strike) times tick."
      }
    ];
    return "<section id=\"domain-risk-drilldown\" class=\"risk-drilldown\" aria-label=\"Section 7 trader risk drilldown\">" +
      "<div class=\"risk-drilldown-head\"><h3>TRADER RISK DRILLDOWN</h3><small>Section 7 · formulas are diagnostic, not market observations</small></div>" +
      "<div class=\"risk-grid\">" + cards.map(function (card) {
        return "<article class=\"risk-card\" data-risk-topic=\"" + card.topic + "\"><div class=\"risk-card-head\"><h4>" + esc(card.title) + "</h4><span>" + esc(card.topic.toUpperCase()) + "</span></div>" +
          card.visual + "<p>" + esc(card.body) + "</p><small>" + esc(card.source) + "</small></article>";
      }).join("") + "</div></section>";
  }

  function domainShell(term, body) {
    return riskDrilldownHtml() + "<form class=\"domain-form\"><input name=\"q\" value=\"" + esc(term) + "\" aria-label=\"Search domain knowledge\" placeholder=\"Search containment, IOW, VaR, shipping...\"><button type=\"submit\">SEARCH</button></form>" + body;
  }

  function bindDomainForm(box) {
    box.querySelector("form").addEventListener("submit", function (event) {
      event.preventDefault();
      loadDomain(box.querySelector("input").value);
    });
  }

  function loadDomain(query) {
    var box = qs("#inspector-domain");
    var term = String(query || "").trim();
    state.domainLoaded = true;
    box.innerHTML = domainShell(term, "<p class=\"empty-state\">Retrieving vector-indexed domain evidence...</p>");
    bindDomainForm(box);
    fetch("/api/v1/knowledge/domain?top_k=6&q=" + encodeURIComponent(term), { headers: { "Accept": "application/json" } })
      .then(function (response) {
        if (!response.ok) throw new Error("domain HTTP " + response.status);
        return response.json();
      })
      .then(function (payload) {
        var hits = payload.hits || [];
        box.innerHTML = domainShell(term,
          "<p class=\"domain-hit\"><small>" + esc(payload.embedding_model) + " · " + esc(payload.documents) + " docs · " + esc(payload.chunks) + " vector chunks · " + esc(hits.length) + " hits</small></p>" +
          (hits.length ? hits.map(function (hit) {
            return "<article class=\"domain-hit\"><h4>" + esc(hit.title) + "</h4><p>" + esc(hit.text) + "</p><small>" + esc(hit.source_doc) + " · score " + fmt(hit.score, 3) + "</small></article>";
          }).join("") : "<p class=\"domain-empty\">PIT_MISSING · no domain evidence matched this query.</p>"));
        bindDomainForm(box);
      })
      .catch(function (error) {
        box.innerHTML = domainShell(term, "<p class=\"domain-empty\">ACCESS_CONSTRAINT · " + esc(String(error)) + "</p>");
        bindDomainForm(box);
      });
  }

  function renderRisk() {
    var module = moduleById(8);
    var series = module.series;
    var risk = series.risk;
    var rows = (series.rows || []).filter(function (row) { return row.contract_root === state.root && row.contract_month === state.season; });
    var observedRows = rows.filter(function (row) { return row.alpha_spread_mmbtu !== null; });
    renderAlphaTrajectory(observedRows, risk);
    renderLedger(rows);
    renderTailRidge(risk);
    renderChord();
    renderLattice();
    renderForce(series.graph || state.payload.knowledge_graph, risk);
    renderBarometer(risk);
  }

  function renderBarometer(risk) {
    var box = qs("#hallucination-barometer");
    var barometer = risk.barometer || {};
    var directional = barometer.directional || {};
    var labels = {
      uncertainty_trend: "Uncertainty trend",
      prediction_instability: "Prediction instability",
      unsupported_inference: "Unsupported inference",
      representation_drift: "Representation drift",
      evidence_divergence: "Evidence divergence"
    };
    var states = {
      NONE_DETECTED: "good",
      ALIGNED: "good",
      DETECTED: "bad",
      DIVERGENT: "bad",
      UNAVAILABLE: "warn",
      RUNTIME_API_CONSTRAINT: "warn"
    };
    var keys = Object.keys(labels);
    var items = keys.map(function (key) {
      var value = String(directional[key] || "UNAVAILABLE");
      return "<div class=\"barometer-item\" data-indicator=\"" + key + "\" data-value=\"" + esc(value) + "\" data-state=\"" + (states[value] || "warn") + "\">" +
        "<span>" + esc(labels[key]) + "</span><b>" + esc(value.replace(/_/g, " ")) + "</b></div>";
    }).join("");
    var measured = Number(barometer.measured || 0);
    var total = Number(barometer.items_total || 0);
    var unavailable = Number(barometer.unavailable || 0);
    var raw = (barometer.raw_measurements || []).length;
    var derived = (barometer.derived_indicators || []).length;
    box.innerHTML = "<div class=\"barometer-counts\"><span>MEASURED <b>" + measured + "/" + total + "</b></span><span>UNAVAILABLE <b>" + unavailable + "</b></span><span>RAW <b>" + raw + "</b></span><span>DERIVED <b>" + derived + "</b></span></div>" +
      "<div class=\"barometer-grid\">" + items + "</div>" +
      "<p class=\"barometer-note\">" + esc(barometer.provenance_rule || "raw runtime measurements are never treated as proof of factual correctness") + ". Raw runtime measurements, calculated statistics, and heuristic scores stay in separate lanes; a missing tensor field is reported as a constraint, never filled with a synthetic value.</p>";
  }

  function renderAlphaTrajectory(rows, risk) {
    var svg = qs("#alpha-trajectory");
    svgClear(svg);
    if (!rows.length) {
      svgText(svg, 18, 30, "PIT_MISSING: no alpha valuation", "stage-label");
      return;
    }
    var cumulative = [];
    var total = 0;
    rows.forEach(function (row) { total += row.alpha_spread_mmbtu; cumulative.push(total); });
    var min = Math.min.apply(null, cumulative.concat([0]));
    var max = Math.max.apply(null, cumulative.concat([0]));
    var span = Math.max(0.0001, max - min);
    function x(i) { return 22 + (i / Math.max(1, cumulative.length - 1)) * 520; }
    function y(value) { return 190 - ((value - min) / span) * 150; }
    for (var i = 0; i <= 4; i += 1) {
      var gy = 40 + i * 37.5;
      svg.appendChild(svgEl("line", { x1: 22, y1: gy, x2: 542, y2: gy, stroke: "#1e293b" }));
    }
    var d = cumulative.map(function (value, index) { return (index === 0 ? "M " : "L ") + x(index).toFixed(1) + " " + y(value).toFixed(1); }).join(" ");
    svg.appendChild(svgEl("path", { d: d + " L " + x(cumulative.length - 1) + " 190 L 22 190 Z", fill: "#10b981", opacity: "0.12" }));
    svg.appendChild(svgEl("path", { d: d, fill: "none", stroke: "#10b981", "stroke-width": "2.2" }));
    cumulative.forEach(function (value, index) {
      var circle = svgEl("circle", { cx: x(index), cy: y(value), r: 2.8, fill: value >= 0 ? "#34d399" : "#f87171" });
      circle.addEventListener("mouseenter", function (event) {
        showTooltip(tooltipHtml(rows[index].contract_root + " " + rows[index].contract_month, "<p>Cumulative alpha <b>" + signed(value, 3) + "</b></p><p>Leg alpha <b>" + signed(rows[index].alpha_spread_mmbtu, 3) + "</b> · regime <b>" + esc(rows[index].regime) + "</b></p>", "PIT valuation"), event);
      });
      circle.addEventListener("mouseleave", hideTooltip);
      svg.appendChild(circle);
    });
    var endpoint = cumulative[cumulative.length - 1];
    svgText(svg, 22, 18, "CUMULATIVE " + signed(endpoint, 3) + " $/MMBtu · " + rows.length + " observed legs", "sparkline-label");
    svgText(svg, 22, 222, "chronological contract order · endpoint " + (endpoint >= 0 ? "positive" : "negative"), "scatter-label");
  }

  function renderLedger(rows) {
    var ledger = qs("#alpha-ledger");
    var observed = rows.filter(function (row) { return row.alpha_spread_mmbtu !== null; });
    if (!observed.length) {
      ledger.innerHTML = "<li class=\"empty-state\">PIT_MISSING · no valuation leg</li>";
      return;
    }
    ledger.innerHTML = observed.map(function (row) {
      var alpha = row.alpha_spread_mmbtu;
      return "<li data-state=\"" + (alpha >= 0 ? "ok" : "negative") + "\"><b>" + esc(row.contract_root) + " · " + esc(row.contract_month) + "</b><span>" + signed(alpha, 3) + " $/MMBtu</span><small>" + (alpha >= 0 ? "TRIGGER: hold long alpha" : "EXIT: negative netback") + " · " + esc(row.regime) + "</small></li>";
    }).join("");
  }

  function renderTailRidge(risk) {
    var svg = qs("#tail-ridge");
    svgClear(svg);
    var values = risk.values || [];
    if (!values.length) {
      svgText(svg, 20, 30, "PIT_MISSING: no alpha distribution", "stage-label");
      qs("#risk-kpis").innerHTML = "";
      return;
    }
    var min = Math.min.apply(null, values);
    var max = Math.max.apply(null, values);
    var span = Math.max(1e-9, max - min);
    var bandwidth = span / 8;
    var samples = 120;
    var density = [];
    for (var i = 0; i < samples; i += 1) {
      var value = min - bandwidth + ((span + 2 * bandwidth) * i) / (samples - 1);
      var sum = 0;
      values.forEach(function (sample) { sum += Math.exp(-0.5 * Math.pow((value - sample) / bandwidth, 2)); });
      density.push({ x: value, y: sum });
    }
    var peak = Math.max.apply(null, density.map(function (point) { return point.y; }));
    function x(value) { return 30 + ((value - min + bandwidth) / (span + 2 * bandwidth)) * 830; }
    function y(value) { return 190 - (value / peak) * 140; }
    var d = density.map(function (point, index) { return (index === 0 ? "M " : "L ") + x(point.x).toFixed(1) + " " + y(point.y).toFixed(1); }).join(" ");
    svg.appendChild(svgEl("path", { d: d + " L " + x(density[density.length - 1].x) + " 190 L " + x(density[0].x) + " 190 Z", fill: "#f43f5e", opacity: "0.18" }));
    svg.appendChild(svgEl("path", { d: d, fill: "none", stroke: "#fb7185", "stroke-width": "2" }));
    svg.appendChild(svgEl("line", { x1: 30, y1: 190, x2: 860, y2: 190, stroke: "#334155" }));
    values.forEach(function (value) {
      svg.appendChild(svgEl("line", { x1: x(value), y1: 186, x2: x(value), y2: 196, stroke: "#fbbf24", "stroke-width": "1.5" }));
    });
    var strike = risk.tail_threshold;
    var strikeX = x(strike);
    var tailPoints = density.filter(function (point) { return point.x >= strike; });
    if (tailPoints.length > 1) {
      var tailPath = tailPoints.map(function (point, index) { return (index === 0 ? "M " : "L ") + x(point.x).toFixed(1) + " " + y(point.y).toFixed(1); }).join(" ");
      svg.appendChild(svgEl("path", { d: tailPath + " L " + x(tailPoints[tailPoints.length - 1].x) + " 190 L " + x(tailPoints[0].x) + " 190 Z", fill: "#fbbf24", opacity: "0.35", "class": "tail-mass-region" }));
    }
    svg.appendChild(svgEl("line", { x1: strikeX, y1: 40, x2: strikeX, y2: 190, stroke: "#fbbf24", "stroke-width": "1.2", "stroke-dasharray": "4 3", "class": "strike-line" }));
    var strikeAnchor = strikeX > 700 ? "end" : "start";
    var strikeLabelX = strikeX > 700 ? strikeX - 6 : strikeX + 6;
    svgText(svg, strikeLabelX, 34, "P(>STRIKE) " + pct(risk.tail_mass * 100, 2), "tail-strike-label", { "text-anchor": strikeAnchor });
    svgText(svg, strikeLabelX, 46, "IMPLIED " + fmt(1 / risk.tail_mass, 2) + "× · STRIKE " + signed(strike, 3), "tail-strike-label", { "text-anchor": strikeAnchor });
    svgText(svg, 30, 18, "GAUSSIAN KDE · " + values.length + " observed alpha legs · bandwidth " + fmt(bandwidth, 3), "sparkline-label");
    var cargo = state.payload.cargo || {};
    qs("#risk-kpis").innerHTML = [
      ["SESSIONS", String(risk.sessions)],
      ["TAIL MASS", pct(risk.tail_mass * 100, 2)],
      ["IMPLIED MULT", fmt(1 / risk.tail_mass, 2) + "×"],
      ["AVG ENTRY", money(cargo.fob_usgc_unit, 3)],
      ["BEST HIT", signed(max, 3)],
      ["P(up)", pct(risk.p_up * 100, 2)],
      ["P(down)", pct(risk.p_down * 100, 2)],
      ["VaR 95", signed(risk.var_95_usd_mmbtu, 4)],
      ["Expected shortfall", signed(risk.expected_shortfall_usd_mmbtu, 4)]
    ].map(function (item) { return "<div><span>" + item[0] + "</span><b>" + item[1] + "</b></div>"; }).join("");
  }

  function renderChord() {
    var svg = qs("#chord");
    svgClear(svg);
    var specs = [
      { label: "SABINE", root: "GPF", angle: -150 * Math.PI / 180, color: "#22d3ee" },
      { label: "QATAR", root: null, angle: 180 * Math.PI / 180, color: "#f59e0b" },
      { label: "NIGERIA", root: null, angle: 150 * Math.PI / 180, color: "#fb7185" },
      { label: "TTF", root: "TFM", angle: 30 * Math.PI / 180, color: "#10b981" },
      { label: "JKM", root: "JKM", angle: 0, color: "#fbbf24" },
      { label: "GORGON", root: null, angle: -30 * Math.PI / 180, color: "#a78bfa" }
    ];
    var center = { x: 210, y: 145 };
    var radius = 84;
    specs.forEach(function (spec) {
      var contract = spec.root ? (firstContract(spec.root, state.season) || firstContract(spec.root, "2027-SUM")) : null;
      spec.value = contract && contract.alpha_spread_mmbtu !== null ? contract.alpha_spread_mmbtu : null;
      spec.x = center.x + Math.cos(spec.angle) * radius;
      spec.y = center.y + Math.sin(spec.angle) * radius;
    });
    var byLabel = {};
    specs.forEach(function (spec) { byLabel[spec.label] = spec; });
    var links = [
      { from: "SABINE", to: "TTF" },
      { from: "SABINE", to: "JKM" },
      { from: "TTF", to: "JKM" },
      { from: "QATAR", to: "JKM" },
      { from: "NIGERIA", to: "TTF" },
      { from: "GORGON", to: "JKM" }
    ];
    links.forEach(function (link) {
      var from = byLabel[link.from];
      var to = byLabel[link.to];
      var missing = from.value === null || to.value === null;
      var width = missing ? 1.2 : 2 + Math.min(16, Math.abs(to.value) * 1.1);
      var midX = (from.x + to.x) / 2;
      var midY = (from.y + to.y) / 2;
      var pullX = center.x + (midX - center.x) * 0.2;
      var pullY = center.y + (midY - center.y) * 0.2;
      var ribbon = svgEl("path", { d: "M " + from.x + " " + from.y + " Q " + pullX + " " + pullY + " " + to.x + " " + to.y, fill: "none", stroke: missing ? "#f87171" : from.color, "stroke-width": width, opacity: missing ? "0.55" : "0.5", "stroke-linecap": "round", "stroke-dasharray": missing ? "5 4" : null, "class": "chord-ribbon", "data-missing": missing ? "true" : "false" });
      ribbon.addEventListener("mouseenter", function (event) {
        showTooltip(tooltipHtml(from.label + " → " + to.label, missing ? "<p>PIT_MISSING · no free netback feed for " + esc(from.value === null ? from.label : to.label) + "</p>" : "<p>Observed JKM/TTF alpha spread <b>" + signed(to.value, 4) + " USD/MMBtu</b></p><p>Ribbon width encodes the destination alpha magnitude.</p>", "Handoff ribbon"), event);
      });
      ribbon.addEventListener("mouseleave", hideTooltip);
      svg.appendChild(ribbon);
    });
    specs.forEach(function (spec) {
      svg.appendChild(svgEl("circle", { cx: spec.x, cy: spec.y, r: spec.value === null ? 6 : 8, fill: spec.value === null ? "#0b1219" : spec.color, stroke: spec.color, "stroke-width": "2" }));
      var labelX = center.x + Math.cos(spec.angle) * (radius + 24);
      var labelY = center.y + Math.sin(spec.angle) * (radius + 24);
      svgText(svg, labelX, labelY, spec.label, "chord-label", { "text-anchor": "middle" });
      svgText(svg, labelX, labelY + 11, spec.value === null ? "PIT_MISSING" : signed(spec.value, 3) + " $", spec.value === null ? "chord-pit" : "chord-value", { "text-anchor": "middle" });
    });
    svgText(svg, 210, 292, "ribbon width = |observed destination alpha| · dashed = PIT_MISSING", "scatter-label", { "text-anchor": "middle" });
  }

  function renderLattice() {
    var svg = qs("#lattice");
    svgClear(svg);
    var angle = 115 * Math.PI / 180;
    var cos = Math.cos(angle);
    var sin = Math.sin(angle);
    var vertices = [];
    for (var mask = 0; mask < 32; mask += 1) {
      var dims = [];
      for (var bit = 0; bit < 5; bit += 1) dims.push((mask & (1 << bit)) ? 1 : -1);
      var rx = dims[0] * cos - dims[1] * sin;
      var ry = dims[0] * sin + dims[1] * cos;
      var px = 210 + rx * 82 + dims[2] * 34 + dims[4] * 13;
      var py = 145 + ry * 62 + dims[3] * 28 + dims[4] * 9;
      vertices.push({ x: px, y: py, mask: mask, dims: dims });
    }
    var edges = 0;
    vertices.forEach(function (a) {
      vertices.forEach(function (b) {
        if (a.mask >= b.mask) return;
        var diff = a.mask ^ b.mask;
        if ((diff & (diff - 1)) === 0) {
          edges += 1;
          svg.appendChild(svgEl("line", { x1: a.x, y1: a.y, x2: b.x, y2: b.y, stroke: "#334155", "stroke-width": "0.7", opacity: "0.65" }));
        }
      });
    });
    vertices.forEach(function (vertex) {
      svg.appendChild(svgEl("circle", { cx: vertex.x, cy: vertex.y, r: 2.8, fill: vertex.dims[4] > 0 ? "#fbbf24" : "#22d3ee" }));
    });
    svgText(svg, 12, 18, "32 VERTICES · " + edges + " EDGES", "sparkline-label");
    svgText(svg, 12, 290, "115° rotation · 5 binary strategy dimensions", "scatter-label");
  }

  function renderForce(graph, risk) {
    var svg = qs("#force-graph");
    svgClear(svg);
    var allNodes = graph.nodes || [];
    var nodes = allNodes.map(function (node, index) {
      var angle = (index / Math.max(1, allNodes.length)) * Math.PI * 2;
      return { id: node.id, kind: node.kind, x: 230 + Math.cos(angle) * 105, y: 158 + Math.sin(angle) * 92, vx: 0, vy: 0 };
    });
    var byId = {};
    nodes.forEach(function (node) { byId[node.id] = node; });
    var edges = (graph.edges || []).map(function (edge) {
      return { source: edge.source_node || edge.source, target: edge.target_node || edge.target, weight: edge.weight };
    }).filter(function (edge) { return byId[edge.source] && byId[edge.target]; });
    for (var iteration = 0; iteration < 90; iteration += 1) {
      nodes.forEach(function (node) {
        nodes.forEach(function (other) {
          if (node === other) return;
          var dx = node.x - other.x;
          var dy = node.y - other.y;
          var distance = Math.max(8, Math.sqrt(dx * dx + dy * dy));
          var force = 90 / (distance * distance);
          node.vx += (dx / distance) * force;
          node.vy += (dy / distance) * force;
        });
      });
      edges.forEach(function (edge) {
        var a = byId[edge.source];
        var b = byId[edge.target];
        var dx = b.x - a.x;
        var dy = b.y - a.y;
        var distance = Math.max(8, Math.sqrt(dx * dx + dy * dy));
        var force = (distance - 42) * 0.006;
        a.vx += (dx / distance) * force;
        a.vy += (dy / distance) * force;
        b.vx -= (dx / distance) * force;
        b.vy -= (dy / distance) * force;
      });
      nodes.forEach(function (node) {
        node.vx += (230 - node.x) * 0.0007;
        node.vy += (158 - node.y) * 0.0007;
        node.x = Math.max(20, Math.min(440, node.x + node.vx));
        node.y = Math.max(36, Math.min(276, node.y + node.vy));
        node.vx *= 0.72;
        node.vy *= 0.72;
      });
    }
    edges.forEach(function (edge) {
      var a = byId[edge.source];
      var b = byId[edge.target];
      svg.appendChild(svgEl("line", { x1: a.x, y1: a.y, x2: b.x, y2: b.y, stroke: "#334155", "stroke-width": "0.7", opacity: "0.55", "marker-end": "url(#force-arrow)" }));
    });
    nodes.forEach(function (node) {
      var color = node.kind === "contract" ? "#10b981" : node.kind === "metric" ? "#0ea5e9" : "#f59e0b";
      svg.appendChild(svgEl("circle", { cx: node.x, cy: node.y, r: node.kind === "contract" ? 4.2 : 2.6, fill: color }));
      if (node.kind === "contract") svgText(svg, node.x + 5, node.y - 4, node.id.replace("contract:", ""), "force-label");
    });
    var defs = svgEl("defs");
    var marker = svgEl("marker", { id: "force-arrow", viewBox: "0 0 10 10", refX: "9", refY: "5", markerWidth: "4", markerHeight: "4", orient: "auto" });
    marker.appendChild(svgEl("path", { d: "M 0 0 L 10 5 L 0 10 z", fill: "#475569" }));
    defs.appendChild(marker);
    svg.insertBefore(defs, svg.firstChild);
    svgText(svg, 10, 15, "BEAR CLUSTER", "force-cluster");
    svgText(svg, 178, 15, "APPROVED / FLOW", "force-cluster");
    svgText(svg, 352, 15, "CATALYST RING", "force-cluster");
    svgText(svg, 10, 292, "actual knowledge graph · " + nodes.length + " nodes · " + edges.length + " edges · edge weight " + fmt(edges.length ? edges.reduce(function (sum, edge) { return sum + (Number(edge.weight) || 0); }, 0) / edges.length : 0, 2), "sparkline-label");
    var barometer = risk.barometer || {};
    var confidence = barometer.items_total ? (barometer.measured / barometer.items_total) * 100 : 0;
    qs("#force-probs").innerHTML = "<span>P(up) <b>" + pct((risk.p_up || 0) * 100, 2) + "</b></span><span>P(down) <b>" + pct((risk.p_down || 0) * 100, 2) + "</b></span><span>EDGE <b>" + signed((risk.p_up - risk.p_down) * 100, 1) + " pp</b></span><span>CONFIDENCE <b>" + pct(confidence, 1) + "</b></span>";
  }

  function renderDrawer() {
    var body = qs("#drawer-body");
    var citations = state.payload.citations || [];
    var provenance = state.provenance;
    var html = "";
    if (provenance && provenance.artifact) {
      html += "<section class=\"drawer-provenance\"><h3>Selected observation</h3>" +
        "<dl><div><dt>OBS</dt><dd>" + esc(provenance.observation.obs_id) + "</dd></div>" +
        "<div><dt>INPUT</dt><dd>" + esc(provenance.observation.input_id) + " · " + esc(provenance.observation.metric_name) + "</dd></div>" +
        "<div><dt>VALUE</dt><dd>" + fmt(provenance.observation.value_numeric, 6) + " " + esc(provenance.observation.unit || "") + "</dd></div>" +
        "<div><dt>PUBLISHED</dt><dd>" + esc(provenance.observation.published_at) + "</dd></div>" +
        "<div><dt>AVAILABLE</dt><dd>" + esc(provenance.observation.available_at) + "</dd></div>" +
        "<div><dt>RETRIEVED</dt><dd>" + esc(provenance.observation.retrieved_at) + "</dd></div>" +
        "<div><dt>SHA-256</dt><dd class=\"sha\">" + esc(provenance.artifact.sha256) + "</dd></div>" +
        "<div><dt>BYTES</dt><dd>" + fmt(provenance.artifact.byte_size, 0) + "</dd></div>" +
        "<div><dt>ARTIFACT</dt><dd>" + esc(provenance.artifact.local_path) + "</dd></div>" +
        "<div><dt>SOURCE</dt><dd><a href=\"" + esc(provenance.artifact.source_url) + "\" target=\"_blank\" rel=\"noopener\">" + esc(provenance.vector_source_doc) + "</a></dd></div></dl>" +
        "<a class=\"deep-link\" href=\"#contract=" + encodeURIComponent(state.root) + "&season=" + encodeURIComponent(state.season) + "&obs=" + encodeURIComponent(provenance.observation.obs_id) + "&drawer=1\">Deep link to this PIT vintage</a></section>";
    }
    html += "<section><h3>Vector citations</h3>";
    if (!citations.length) {
      html += "<p class=\"empty-state\">PIT_MISSING · no retrieved citation chunk</p>";
    } else {
      html += citations.map(function (citation) {
        return "<article class=\"citation-card\"><h4>" + esc(citation.title) + "</h4><p class=\"citation-meta\">" + esc(citation.section) + " · score " + fmt(citation.score, 4) + "</p><p>" + esc(citation.excerpt) + "</p><code>" + esc(citation.chunk_id) + "</code></article>";
      }).join("");
    }
    html += "</section>";
    body.innerHTML = html;
  }

  function fetchTooltip(metric) {
    var cache = state.tooltipCache[metric];
    if (cache && cache.promise) return cache.promise;
    var entry = { promise: null, data: null, error: null };
    entry.promise = fetch("/api/v1/tooltip/" + encodeURIComponent(metric), { headers: { "Accept": "application/json" } })
      .then(function (response) {
        return response.json().then(function (body) {
          if (!response.ok) throw new Error(body.detail || ("tooltip HTTP " + response.status));
          return body;
        });
      })
      .then(function (body) { entry.data = body; return body; })
      .catch(function (error) { entry.error = String(error); throw error; });
    state.tooltipCache[metric] = entry;
    return entry.promise;
  }

  function groundingTable(data) {
    var grounding = data.grounding || {};
    var claims = Array.isArray(grounding.numeric_claims) ? grounding.numeric_claims.length : null;
    var supported = Array.isArray(grounding.supported_numeric_claims) ? grounding.supported_numeric_claims.length : null;
    var unsupported = typeof grounding.unsupported_numeric_count === "number" ? grounding.unsupported_numeric_count : null;
    var coverage = typeof grounding.citation_coverage === "number" ? pct(grounding.citation_coverage, 1) : "UNAVAILABLE";
    var numericCoverage = typeof grounding.numeric_coverage === "number" ? pct(grounding.numeric_coverage, 1) : "UNAVAILABLE";
    var citationCount = typeof grounding.citation_count === "number" ? grounding.citation_count : (Array.isArray(data.citations) ? data.citations.length : null);
    function cell(value) { return value === null ? "UNAVAILABLE" : esc(String(value)); }
    return "<table class=\"tooltip-table\"><caption>GROUNDING AUDIT</caption><thead><tr><th>Check</th><th>Observed</th></tr></thead><tbody>" +
      "<tr><td>Citation coverage</td><td>" + esc(coverage) + "</td></tr>" +
      "<tr><td>Numeric coverage</td><td>" + esc(numericCoverage) + "</td></tr>" +
      "<tr><td>Citations</td><td>" + cell(citationCount) + "</td></tr>" +
      "<tr><td>Numeric claims</td><td>" + cell(claims) + "</td></tr>" +
      "<tr><td>Supported claims</td><td>" + cell(supported) + "</td></tr>" +
      "<tr><td>Unsupported claims</td><td>" + cell(unsupported) + "</td></tr>" +
      "</tbody></table>";
  }

  function archetypeHtml(data) {
    return "<div class=\"archetype-tooltip\" data-archetype=\"" + esc(data.archetype) + "\" data-loaded=\"true\">" +
      "<header><b>" + esc(data.archetype) + "</b><span>" + esc(data.archetype_name) + "</span></header>" +
      (data.lines || []).map(function (line) { return "<p>" + esc(line) + "</p>"; }).join("") +
      "<dl><div><dt>CAUSAL DRIVER</dt><dd>" + esc(data.causal_driver) + "</dd></div><div><dt>QUANTIFIED IMPACT</dt><dd>" + esc(data.quantified_impact) + "</dd></div>" +
      "<div><dt>PIT AS-OF</dt><dd>" + esc(data.as_of_utc || data.timestamp_bucket || "UNAVAILABLE") + "</dd></div><div><dt>EVIDENCE CHUNKS</dt><dd>" + esc(String((data.citations || []).length)) + "</dd></div></dl>" +
      groundingTable(data) +
      "<p class=\"tooltip-badges\"><span data-state=\"" + (data.pit_badge === "PIT_MISSING" ? "missing" : "ok") + "\">" + esc(data.pit_badge) + "</span><span>" + esc(data.regime_status) + "</span><span>" + esc(data.generated_by) + "</span><span>" + money(data.cost_usd, 6) + "</span></p>" +
      "<ol class=\"tooltip-citations\">" + (data.citations || []).map(function (citation) { return "<li><b>" + esc(citation.section) + "</b> " + esc(citation.excerpt.slice(0, 150)) + "</li>"; }).join("") + "</ol></div>";
  }

  function showArchetypeTooltip(metric, anchor, event) {
    var html = "<div class=\"archetype-tooltip\" data-loaded=\"false\"><header><b>RESOLVING</b><span>" + esc(metric) + "</span></header><p>Querying Cloudflare Workers AI with grounded PIT context.</p></div>";
    showTooltip(html, event || { clientX: anchor.getBoundingClientRect().right - 340, clientY: anchor.getBoundingClientRect().bottom + 8 });
    fetchTooltip(metric).then(function (data) {
      qs("#tooltip").innerHTML = archetypeHtml(data);
      anchor.setAttribute("data-loaded", "true");
    }).catch(function (error) {
      qs("#tooltip").innerHTML = "<div class=\"archetype-tooltip\" data-loaded=\"error\"><header><b>ACCESS_CONSTRAINT</b><span>" + esc(metric) + "</span></header><p>" + esc(String(error)) + "</p><p>The UI renders the explicit constraint; no value is fabricated.</p></div>";
    });
  }

  function bindTooltips() {
    qsa(".tooltip-target").forEach(function (anchor) {
      var metric = anchor.getAttribute("data-metric");
      anchor.addEventListener("mouseenter", function (event) { showArchetypeTooltip(metric, anchor, event); });
      anchor.addEventListener("focus", function () { showArchetypeTooltip(metric, anchor); });
      anchor.addEventListener("click", function (event) { showArchetypeTooltip(metric, anchor, event); });
    });
  }

  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape") hideTooltip();
  });
  document.addEventListener("click", function (event) {
    if (!event.target.closest("#tooltip") && !event.target.closest(".tooltip-target")) hideTooltip();
  });

  function prefetchArchetypes() {
    var metrics = ["terminal_utilization", "LNG", "WAH", "JKM", "revision_vintage"];
    var index = 0;
    function next() {
      if (index >= metrics.length) return;
      var metric = metrics[index];
      index += 1;
      fetchTooltip(metric).catch(function () { return null; }).then(function () { window.setTimeout(next, 700); });
    }
    window.setTimeout(next, 900);
  }

  function renderAll() {
    renderStatus();
    renderSourceRegistry();
    renderControls();
    renderCrossFilter();
    renderWaterfall();
    renderMap();
    renderSwimlane();
    renderMatrix();
    renderTelemetry();
    renderDag();
    renderAnomaly();
    renderRisk();
    if (state.drawerOpen) renderDrawer();
  }

  function publishReady(payload) {
    window.__LNG_DSS_READY__ = {
      modules: payload.modules.length,
      telemetry: payload.telemetry.items_total,
      observations: payload.observations.length,
      inputs: payload.inputs.length,
      archetypes: payload.archetypes.length,
      asOf: payload.as_of_utc
    };
    window.__LNG_DSS_STATE__ = state;
    window.__LNG_DSS_MAP_TEST__ = {
      moveDestination: function (id, lon, lat) {
        var destination = mapDestinations().filter(function (item) { return item.id === id; })[0];
        if (!destination) return null;
        destination.lon = Math.max(-179, Math.min(179, lon));
        destination.lat = Math.max(-70, Math.min(75, lat));
        renderMapRoutes();
        updateMapInspector(destination);
        return routeEconomics(destination);
      },
      routeCount: function () { return flowRouteFeatures().length; },
      markerCount: function () { return flowMapMarkers.length; }
    };
  }

  function boot() {
    readHash();
    bindControls();
    bindAnomalyControls();
    bindTooltips();
    fetchPayload().then(function (payload) {
      renderAll();
      if (state.drawerOpen) setDrawer(true);
      publishReady(payload);
      prefetchArchetypes();
    }).catch(function (error) {
      qs("#status-strip").innerHTML = "<span>ACCESS_CONSTRAINT <b>" + esc(String(error)) + "</b></span>";
      qsa(".module").forEach(function (section) { setBadge(qs("[data-status]", section), "ACCESS_CONSTRAINT"); });
      window.__LNG_DSS_READY__ = { modules: 0, telemetry: 0, observations: 0, inputs: 0, archetypes: 0, asOf: null, error: String(error) };
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }

})();
