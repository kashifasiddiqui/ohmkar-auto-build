const state = {
  workbookId: null,
  filename: null,
  columns: [],
  detected: {},
  selectedTempCols: new Set(),
  selectedHumCols: new Set(),
  sensorConfigs: {},
  defaultTempPreset: null,
  defaultHumPreset: null,
  smoothnessPresets: {},
  doorEvents: [
    { open_date: "01/01/2026", open_time: "09:10", close_date: "01/01/2026", close_time: "09:12" },
    { open_date: "01/01/2026", open_time: "09:35", close_date: "01/01/2026", close_time: "09:40" },
  ],
};

function showToast(msg) {
  const container = document.getElementById("toastContainer");
  const el = document.createElement("div");
  el.className = "toast";
  el.textContent = msg;
  container.appendChild(el);
  setTimeout(() => {
    el.style.opacity = "0";
    el.style.transform = "translateY(8px)";
    el.style.transition = "all 0.2s ease";
    setTimeout(() => el.remove(), 220);
  }, 3000);
}

const FUNNY_LOADING_JOKES = [
  "Calibrating tiny digital thermometers...",
  "Negotiating with humidity molecules...",
  "Bouncing values off walls (no flatlines allowed!)...",
  "Checking strict bounds with a magnifying glass...",
  "Teaching sensors to take turns on Min & Max...",
  "Polishing Excel cells to vv.v perfection...",
];

const COMPANION_QUIPS = [
  "Strictly inside bounds, boss!",
  "Zero flatlines on my watch!",
  "Temp & Humidity looking crisp today.",
  "Did someone say 85% overshoot?",
  "SQLite memory: I never forget your settings!",
  "Tip: Click me whenever you need a 3D flip!",
];

let _jokeTimer = null;

function companionSay(text) {
  const bubble = document.getElementById("companionBubble");
  if (bubble) bubble.textContent = text;
}

function setLoading(active, text = "Processing...") {
  const overlay = document.getElementById("loadingOverlay");
  const jokeEl = document.getElementById("loadingJoke");
  document.getElementById("loadingText").textContent = text;
  overlay.classList.toggle("active", active);

  if (_jokeTimer) {
    clearInterval(_jokeTimer);
    _jokeTimer = null;
  }
  if (active && jokeEl) {
    let idx = Math.floor(Math.random() * FUNNY_LOADING_JOKES.length);
    jokeEl.textContent = FUNNY_LOADING_JOKES[idx];
    _jokeTimer = setInterval(() => {
      idx = (idx + 1) % FUNNY_LOADING_JOKES.length;
      jokeEl.textContent = FUNNY_LOADING_JOKES[idx];
    }, 950);
  }
}

function initCompanion() {
  const stage = document.getElementById("companionStage");
  const bot = document.getElementById("bot3d");
  const dock = document.getElementById("companionDock");
  const toggle = document.getElementById("companionToggle");
  if (!stage || !bot) return;

  stage.addEventListener("click", () => {
    bot.classList.remove("bot-dance");
    void bot.offsetWidth;
    bot.classList.add("bot-dance");
    companionSay(COMPANION_QUIPS[Math.floor(Math.random() * COMPANION_QUIPS.length)]);
  });

  if (toggle && dock) {
    toggle.addEventListener("click", () => {
      const minimized = dock.classList.toggle("minimized");
      toggle.textContent = minimized ? "+" : "−";
    });
  }

  document.addEventListener("mousemove", (e) => {
    if (dock && dock.classList.contains("minimized")) return;
    const dx = Math.max(-1, Math.min(1, (e.clientX / window.innerWidth - 0.5) * 2));
    const dy = Math.max(-1, Math.min(1, (e.clientY / window.innerHeight - 0.5) * 2));
    document.querySelectorAll(".bot-pupil").forEach((p) => {
      p.style.transform = `translate(${(dx * 2.2).toFixed(1)}px, ${(dy * 2.2).toFixed(1)}px)`;
    });
  });
}

function renderTable(containerEl, columns, rows) {
  if (!columns || columns.length === 0) {
    containerEl.innerHTML = "<p style='padding:0.75rem;color:var(--text-subtle);'>No data rows.</p>";
    return;
  }
  const thead = `<thead><tr>${columns.map((c) => `<th>${escapeHtml(c)}</th>`).join("")}</tr></thead>`;
  const tbody = `<tbody>${rows
    .map(
      (r) =>
        `<tr>${columns.map((c) => `<td>${escapeHtml(r[c] ?? "")}</td>`).join("")}</tr>`
    )
    .join("")}</tbody>`;
  containerEl.innerHTML = `<table>${thead}${tbody}</table>`;
}

function escapeHtml(val) {
  return String(val)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

// Tabs
document.querySelectorAll(".tab-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
    document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
    btn.classList.add("active");
    document.getElementById(`tab-${btn.dataset.tab}`).classList.add("active");
  });
});

// Hydrate initial SQLite state
async function initApp() {
  try {
    const res = await fetch("/api/state");
    const data = await res.json();
    state.defaultTempPreset = data.default_temp_preset;
    state.defaultHumPreset = data.default_hum_preset;
    state.smoothnessPresets = data.smoothness_presets || {};

    applyDefaultInputs("temperature", state.defaultTempPreset);
    applyDefaultInputs("humidity", state.defaultHumPreset);
    populateProfiles(data.profiles || []);

    if (data.last_session_settings) {
      const savedSensors = data.last_session_settings.sensor_configs || {};
      state.sensorConfigs = savedSensors;
      const gen = data.last_session_settings.generation_settings || {};
      applyGenerationInputs(gen);
    }

    if (data.door_study_settings) {
      hydrateDoorStudy(data.door_study_settings);
    }
    renderDoorEventsTable();
  } catch (err) {
    console.error(err);
  }
}

function applyDefaultInputs(type, preset) {
  if (!preset) return;
  if (type === "temperature") {
    document.getElementById("defTempTarget").value = preset.target;
    document.getElementById("defTempVar").value = preset.variation;
    document.getElementById("defTempDec").value = preset.decimals;
    document.getElementById("defTempSmooth").value = preset.smoothness || "natural";
    document.getElementById("defTempMc").value = preset.max_change ?? 0.4;
    document.getElementById("defTempSeason").value = preset.season || "none";
  } else {
    document.getElementById("defHumTarget").value = preset.target;
    document.getElementById("defHumVar").value = preset.variation;
    document.getElementById("defHumDec").value = preset.decimals;
    document.getElementById("defHumSmooth").value = preset.smoothness || "natural";
    document.getElementById("defHumMc").value = preset.max_change ?? 1.2;
    document.getElementById("defHumCorr").value = preset.correlation_mode || "independent";
  }
}

function applyGenerationInputs(gen) {
  if (!gen) return;
  if (gen.operation_mode) document.getElementById("genOpMode").value = gen.operation_mode;
  if (gen.row_count) document.getElementById("genRowCount").value = gen.row_count;
  if (gen.seed !== undefined) document.getElementById("genSeed").value = gen.seed === null ? "" : gen.seed;
  if (gen.timestamp_mode) document.getElementById("genTsMode").value = gen.timestamp_mode;
  if (gen.interval_value) document.getElementById("genIntervalVal").value = gen.interval_value;
  if (gen.interval_unit) document.getElementById("genIntervalUnit").value = gen.interval_unit;
  if (gen.start_timestamp) {
    const [d, t] = gen.start_timestamp.split(" ");
    if (d) document.getElementById("genStartDate").value = d;
    if (t) document.getElementById("genStartTime").value = t.slice(0, 5);
  }
  if (gen.ensure_distinct_column_stats !== undefined) {
    document.getElementById("genDistinctStats").checked = !!gen.ensure_distinct_column_stats;
  }
  if (gen.use_avg_diff !== undefined) {
    document.getElementById("genUseAvgDiff").checked = !!gen.use_avg_diff;
    document.getElementById("avgDiffInputs").style.display = gen.use_avg_diff ? "grid" : "none";
  }
  if (gen.temp_avg_diff !== undefined) document.getElementById("genTempAvgDiff").value = gen.temp_avg_diff;
  if (gen.hum_avg_diff !== undefined) document.getElementById("genHumAvgDiff").value = gen.hum_avg_diff;
}

function populateProfiles(profiles) {
  const sel = document.getElementById("profileSelect");
  if (!profiles.length) {
    sel.innerHTML = "<option value=''>No saved profiles yet</option>";
    return;
  }
  sel.innerHTML = profiles.map((p) => `<option value="${escapeHtml(p)}">${escapeHtml(p)}</option>`).join("");
}

// Workbook Upload / Sample
const dropzone = document.getElementById("workbookDropzone");
const fileInput = document.getElementById("workbookFileInput");

document.getElementById("browseWorkbookBtn").addEventListener("click", () => fileInput.click());
fileInput.addEventListener("change", () => {
  if (fileInput.files[0]) inspectWorkbook({ file: fileInput.files[0] });
});

dropzone.addEventListener("dragover", (e) => {
  e.preventDefault();
  dropzone.classList.add("dragover");
});
dropzone.addEventListener("dragleave", () => dropzone.classList.remove("dragover"));
dropzone.addEventListener("drop", (e) => {
  e.preventDefault();
  dropzone.classList.remove("dragover");
  if (e.dataTransfer.files[0]) inspectWorkbook({ file: e.dataTransfer.files[0] });
});

document.getElementById("loadSampleBtn").addEventListener("click", () => inspectWorkbook({ useSample: true }));

document.getElementById("sheetSelect").addEventListener("change", () => {
  inspectWorkbook({
    workbookId: state.workbookId,
    sheetName: document.getElementById("sheetSelect").value,
  });
});

document.getElementById("headerRowInput").addEventListener("change", () => {
  inspectWorkbook({
    workbookId: state.workbookId,
    sheetName: document.getElementById("sheetSelect").value,
    headerRow: Number(document.getElementById("headerRowInput").value),
  });
});

document.getElementById("toggleOrigPreviewBtn").addEventListener("click", () => {
  const el = document.getElementById("origPreviewWrap");
  el.style.display = el.style.display === "none" ? "block" : "none";
});

async function inspectWorkbook({ file = null, useSample = false, workbookId = null, sheetName = null, headerRow = null }) {
  setLoading(true, "Inspecting Excel workbook...");
  try {
    const fd = new FormData();
    if (file) fd.append("file", file);
    if (useSample) fd.append("use_sample", "true");
    if (workbookId) fd.append("workbook_id", workbookId);
    if (sheetName) fd.append("sheet_name", sheetName);
    if (headerRow) fd.append("header_row", String(headerRow));

    const res = await fetch("/api/workbook/inspect", { method: "POST", body: fd });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Inspection failed");

    state.workbookId = data.workbook_id;
    state.filename = data.filename;
    state.columns = data.columns;
    state.detected = data.detected;

    document.getElementById("workbookMetaArea").style.display = "block";
    document.getElementById("step2Card").style.display = "block";
    document.getElementById("step3Card").style.display = "block";
    document.getElementById("step4Card").style.display = "block";

    const sheetSel = document.getElementById("sheetSelect");
    sheetSel.innerHTML = data.sheetnames.map((s) => `<option value="${escapeHtml(s)}">${escapeHtml(s)}</option>`).join("");
    sheetSel.value = data.selected_sheet;

    document.getElementById("headerRowInput").value = data.header_row;
    document.getElementById("metaFilename").textContent = data.filename;
    document.getElementById("metaColCount").textContent = data.columns.length;
    document.getElementById("metaRowCount").textContent = data.data_row_count;
    document.getElementById("metaSheetCount").textContent = data.sheetnames.length;

    renderTable(document.getElementById("origPreviewWrap"), data.preview_columns, data.preview_rows);

    // Populate temporal selectors
    const useSeparate = !!(data.detected.date_column || data.detected.time_column || !data.detected.timestamp_column);
    document.querySelector(`input[name="temporalLayout"][value="${useSeparate ? "separate" : "single"}"]`).checked = true;
    toggleTemporalLayout();

    const dateSel = document.getElementById("dateColumnSelect");
    const timeSel = document.getElementById("timeColumnSelect");
    const tsSel = document.getElementById("timestampColumnSelect");
    const optHtml = [`<option value="">&lt;None&gt;</option>`, ...data.columns.map((c) => `<option value="${escapeHtml(c)}">${escapeHtml(c)}</option>`)].join("");
    dateSel.innerHTML = optHtml;
    timeSel.innerHTML = optHtml;
    tsSel.innerHTML = optHtml;

    if (data.detected.date_column) dateSel.value = data.detected.date_column;
    if (data.detected.time_column) timeSel.value = data.detected.time_column;
    if (data.detected.timestamp_column) tsSel.value = data.detected.timestamp_column;

    state.selectedTempCols = new Set(data.detected.temperature_columns || []);
    state.selectedHumCols = new Set(data.detected.humidity_columns || []);

    renderSensorChips();
    renderSensorCards();
    showToast(`Loaded ${data.filename}`);
  } catch (err) {
    showToast(`Error: ${err.message}`);
  } finally {
    setLoading(false);
  }
}

function toggleTemporalLayout() {
  const mode = document.querySelector('input[name="temporalLayout"]:checked').value;
  document.getElementById("separateDateTimeRow").style.display = mode === "separate" ? "grid" : "none";
  document.getElementById("singleTimestampRow").style.display = mode === "single" ? "block" : "none";
}

document.querySelectorAll('input[name="temporalLayout"]').forEach((r) => {
  r.addEventListener("change", () => {
    toggleTemporalLayout();
    renderSensorChips();
  });
});

function getExcludedTemporalCols() {
  const mode = document.querySelector('input[name="temporalLayout"]:checked').value;
  const ex = new Set();
  if (mode === "separate") {
    const d = document.getElementById("dateColumnSelect").value;
    const t = document.getElementById("timeColumnSelect").value;
    if (d) ex.add(d);
    if (t) ex.add(t);
  } else {
    const ts = document.getElementById("timestampColumnSelect").value;
    if (ts) ex.add(ts);
  }
  return ex;
}

["dateColumnSelect", "timeColumnSelect", "timestampColumnSelect"].forEach((id) => {
  document.getElementById(id).addEventListener("change", () => {
    renderSensorChips();
    renderSensorCards();
  });
});

function renderSensorChips() {
  const excluded = getExcludedTemporalCols();
  const tempWrap = document.getElementById("tempColumnChips");
  const humWrap = document.getElementById("humColumnChips");
  tempWrap.innerHTML = "";
  humWrap.innerHTML = "";

  state.columns.forEach((col) => {
    if (excluded.has(col)) return;
    const tChip = document.createElement("span");
    tChip.className = `tag-chip ${state.selectedTempCols.has(col) ? "selected-temp" : ""}`;
    tChip.textContent = col;
    tChip.onclick = () => {
      if (state.selectedTempCols.has(col)) state.selectedTempCols.delete(col);
      else {
        state.selectedTempCols.add(col);
        state.selectedHumCols.delete(col);
      }
      renderSensorChips();
      renderSensorCards();
    };
    tempWrap.appendChild(tChip);

    const hChip = document.createElement("span");
    hChip.className = `tag-chip ${state.selectedHumCols.has(col) ? "selected-hum" : ""}`;
    hChip.textContent = col;
    hChip.onclick = () => {
      if (state.selectedHumCols.has(col)) state.selectedHumCols.delete(col);
      else {
        state.selectedHumCols.add(col);
        state.selectedTempCols.delete(col);
      }
      renderSensorChips();
      renderSensorCards();
    };
    humWrap.appendChild(hChip);
  });
}

function getOrBuildSensorConfig(col, type) {
  const existing = state.sensorConfigs[col];
  if (existing && existing.sensor_type === type) return existing;
  const base = type === "temperature" ? state.defaultTempPreset : state.defaultHumPreset;
  const clone = JSON.parse(JSON.stringify(base));
  clone.column_name = col;
  clone.sensor_type = type;
  if (type === "humidity") {
    clone.paired_temp_column = (state.detected.suggested_pairs && state.detected.suggested_pairs[col]) || null;
  }
  state.sensorConfigs[col] = clone;
  return clone;
}

function renderSensorCards() {
  const container = document.getElementById("sensorCardsContainer");
  container.innerHTML = "";

  const sensors = [
    ...[...state.selectedTempCols].map((c) => ({ col: c, type: "temperature" })),
    ...[...state.selectedHumCols].map((c) => ({ col: c, type: "humidity" })),
  ];

  sensors.forEach(({ col, type }) => {
    const cfg = getOrBuildSensorConfig(col, type);
    const unit = type === "temperature" ? "°C" : "%";
    const card = document.createElement("div");
    card.className = "sensor-card";

    const tempOptions = [...state.selectedTempCols]
      .map((t) => `<option value="${escapeHtml(t)}" ${cfg.paired_temp_column === t ? "selected" : ""}>${escapeHtml(t)}</option>`)
      .join("");

    card.innerHTML = `
      <div class="sensor-card-header">
        <span>${escapeHtml(col)} (${type === "temperature" ? "Temperature" : "Humidity"})</span>
        <span class="mono" style="color:var(--text-muted); font-size:0.82rem;">
          [${(cfg.target - cfg.variation).toFixed(cfg.decimals)}, ${(cfg.target + cfg.variation).toFixed(cfg.decimals)}] ${unit}
        </span>
      </div>
      <div class="sensor-card-body">
        <div class="grid-5" style="margin-bottom:0.75rem;">
          <div class="field"><label>Target (${unit})</label><input type="number" step="0.5" data-col="${col}" data-field="target" value="${cfg.target}" /></div>
          <div class="field"><label>Variation (±)</label><input type="number" step="0.5" min="0.01" data-col="${col}" data-field="variation" value="${cfg.variation}" /></div>
          <div class="field"><label>Decimals</label><input type="number" min="0" max="6" data-col="${col}" data-field="decimals" value="${cfg.decimals}" /></div>
          <div class="field"><label>Max Step Δ</label><input type="number" step="0.1" min="0.01" data-col="${col}" data-field="max_change" value="${cfg.max_change ?? ""}" placeholder="Optional" /></div>
          <div class="field"><label>Initial Value</label><input type="number" step="0.1" data-col="${col}" data-field="initial_value" value="${cfg.initial_value ?? ""}" placeholder="Auto" /></div>
        </div>
        <div class="grid-4">
          <div class="field">
            <label>Fluctuation Mode</label>
            <select data-col="${col}" data-field="smoothness">
              <option value="smooth" ${cfg.smoothness === "smooth" ? "selected" : ""}>Smooth</option>
              <option value="natural" ${cfg.smoothness === "natural" ? "selected" : ""}>Natural</option>
              <option value="dynamic" ${cfg.smoothness === "dynamic" ? "selected" : ""}>Dynamic</option>
            </select>
          </div>
          <div class="field">
            <label>Season Profile</label>
            <select data-col="${col}" data-field="season">
              ${["none", "spring", "summer", "monsoon", "winter"]
                .map((s) => `<option value="${s}" ${cfg.season === s ? "selected" : ""}>${s}</option>`)
                .join("")}
            </select>
          </div>
          ${
            type === "humidity"
              ? `<div class="field">
                  <label>Relationship</label>
                  <select data-col="${col}" data-field="correlation_mode">
                    <option value="independent" ${cfg.correlation_mode === "independent" ? "selected" : ""}>Independent</option>
                    <option value="mild" ${cfg.correlation_mode === "mild" ? "selected" : ""}>Mild Inverse</option>
                    <option value="strong" ${cfg.correlation_mode === "strong" ? "selected" : ""}>Strong Inverse</option>
                  </select>
                </div>
                <div class="field">
                  <label>Paired Temp</label>
                  <select data-col="${col}" data-field="paired_temp_column">${tempOptions || "<option value=''>None</option>"}</select>
                </div>`
              : `<div class="field" style="justify-content:end;">
                  <label class="checkbox-row">
                    <input type="checkbox" data-col="${col}" data-field="use_daily_pattern" ${cfg.use_daily_pattern ? "checked" : ""} /> Daily Diurnal Cycle
                  </label>
                </div><div></div>`
          }
        </div>
      </div>
    `;

    card.querySelector(".sensor-card-header").addEventListener("click", () => {
      const body = card.querySelector(".sensor-card-body");
      body.style.display = body.style.display === "none" ? "block" : "none";
    });

    card.querySelectorAll("input, select").forEach((inp) => {
      inp.addEventListener("change", () => {
        const c = inp.dataset.col;
        const f = inp.dataset.field;
        if (inp.type === "checkbox") state.sensorConfigs[c][f] = inp.checked;
        else if (inp.type === "number") {
          state.sensorConfigs[c][f] = inp.value === "" ? null : Number(inp.value);
        } else {
          state.sensorConfigs[c][f] = inp.value || null;
        }
        const updated = state.sensorConfigs[c];
        card.querySelector(".sensor-card-header .mono").textContent = `[${(updated.target - updated.variation).toFixed(updated.decimals)}, ${(updated.target + updated.variation).toFixed(updated.decimals)}] ${unit}`;
        autoSaveSession();
      });
    });

    container.appendChild(card);
  });
}

// Apply-to-All Temp & Humidity
document.getElementById("applyAllTempBtn").addEventListener("click", async () => {
  const preset = {
    column_name: "__default_temperature__",
    sensor_type: "temperature",
    target: Number(document.getElementById("defTempTarget").value),
    variation: Number(document.getElementById("defTempVar").value),
    decimals: Number(document.getElementById("defTempDec").value),
    smoothness: document.getElementById("defTempSmooth").value,
    max_change: Number(document.getElementById("defTempMc").value),
    season: document.getElementById("defTempSeason").value,
  };
  await fetch("/api/state/defaults", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ preset }),
  });
  state.defaultTempPreset = preset;

  state.selectedTempCols.forEach((col) => {
    state.sensorConfigs[col] = { ...preset, column_name: col, sensor_type: "temperature" };
  });
  renderSensorCards();
  await autoSaveSession();
  showToast(`Saved Default Temperature & applied to ${state.selectedTempCols.size} sensor(s).`);
});

document.getElementById("applyAllHumBtn").addEventListener("click", async () => {
  const preset = {
    column_name: "__default_humidity__",
    sensor_type: "humidity",
    target: Number(document.getElementById("defHumTarget").value),
    variation: Number(document.getElementById("defHumVar").value),
    decimals: Number(document.getElementById("defHumDec").value),
    smoothness: document.getElementById("defHumSmooth").value,
    max_change: Number(document.getElementById("defHumMc").value),
    correlation_mode: document.getElementById("defHumCorr").value,
  };
  await fetch("/api/state/defaults", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ preset }),
  });
  state.defaultHumPreset = preset;

  state.selectedHumCols.forEach((col) => {
    const prev = state.sensorConfigs[col]?.paired_temp_column || state.detected.suggested_pairs?.[col] || null;
    state.sensorConfigs[col] = {
      ...preset,
      column_name: col,
      sensor_type: "humidity",
      paired_temp_column: preset.correlation_mode === "independent" ? null : prev,
    };
  });
  renderSensorCards();
  await autoSaveSession();
  showToast(`Saved Default Humidity & applied to ${state.selectedHumCols.size} sensor(s).`);
});

document.getElementById("genUseAvgDiff").addEventListener("change", (e) => {
  document.getElementById("avgDiffInputs").style.display = e.target.checked ? "grid" : "none";
});

function collectGenerationSettings() {
  const seedRaw = document.getElementById("genSeed").value;
  return {
    operation_mode: document.getElementById("genOpMode").value,
    row_count: Number(document.getElementById("genRowCount").value),
    seed: seedRaw === "" ? null : Number(seedRaw),
    timestamp_mode: document.getElementById("genTsMode").value,
    start_timestamp: `${document.getElementById("genStartDate").value} ${document.getElementById("genStartTime").value}:00`,
    interval_value: Number(document.getElementById("genIntervalVal").value),
    interval_unit: document.getElementById("genIntervalUnit").value,
    ensure_distinct_column_stats: document.getElementById("genDistinctStats").checked,
    use_avg_diff: document.getElementById("genUseAvgDiff").checked,
    temp_avg_diff: Number(document.getElementById("genTempAvgDiff").value),
    hum_avg_diff: Number(document.getElementById("genHumAvgDiff").value),
  };
}

async function autoSaveSession() {
  try {
    await fetch("/api/state/session", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        sensor_configs: state.sensorConfigs,
        generation_settings: collectGenerationSettings(),
      }),
    });
  } catch (err) {
    console.error(err);
  }
}

// Profiles
document.getElementById("saveProfileBtn").addEventListener("click", async () => {
  const name = document.getElementById("newProfileName").value.trim();
  if (!name) return showToast("Enter a profile name.");
  const active = getActiveSensorConfigs();
  const gen = collectGenerationSettings();
  const profile = {
    name,
    ...gen,
    date_format: "dd/mm/yyyy",
    time_format: "hh:mm",
    sensors: active,
  };
  const res = await fetch("/api/profiles", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ profile }),
  });
  const data = await res.json();
  populateProfiles(data.profiles || []);
  showToast(`Saved profile '${name}' to SQLite.`);
});

document.getElementById("applyProfileBtn").addEventListener("click", async () => {
  const name = document.getElementById("profileSelect").value;
  if (!name) return;
  const res = await fetch(`/api/profiles/${encodeURIComponent(name)}`);
  if (!res.ok) return;
  const prof = await res.json();
  (prof.sensors || []).forEach((s) => {
    state.sensorConfigs[s.column_name] = s;
  });
  applyGenerationInputs(prof);
  renderSensorCards();
  await autoSaveSession();
  showToast(`Applied profile '${name}'.`);
});

document.getElementById("deleteProfileBtn").addEventListener("click", async () => {
  const name = document.getElementById("profileSelect").value;
  if (!name) return;
  const res = await fetch(`/api/profiles/${encodeURIComponent(name)}`, { method: "DELETE" });
  const data = await res.json();
  populateProfiles(data.profiles || []);
  showToast(`Deleted profile '${name}'.`);
});

document.getElementById("resetSessionBtn").addEventListener("click", async () => {
  await fetch("/api/state/reset", { method: "POST" });
  state.sensorConfigs = {};
  renderSensorCards();
  showToast("Cleared saved session defaults.");
});

function getActiveSensorConfigs() {
  return [
    ...[...state.selectedTempCols].map((c) => getOrBuildSensorConfig(c, "temperature")),
    ...[...state.selectedHumCols].map((c) => getOrBuildSensorConfig(c, "humidity")),
  ];
}

// Generate Workbook
document.getElementById("runGenerateBtn").addEventListener("click", async () => {
  if (!state.workbookId) return showToast("Upload a workbook or load sample first.");
  const active = getActiveSensorConfigs();
  if (!active.length) return showToast("Select at least one Temperature or Humidity column.");

  const layout = document.querySelector('input[name="temporalLayout"]:checked').value;
  const useAvgDiff = document.getElementById("genUseAvgDiff").checked;
  const seedRaw = document.getElementById("genSeed").value;

  const payload = {
    workbook_id: state.workbookId,
    sheet_name: document.getElementById("sheetSelect").value,
    header_row: Number(document.getElementById("headerRowInput").value),
    operation_mode: document.getElementById("genOpMode").value,
    row_count: Number(document.getElementById("genRowCount").value),
    seed: seedRaw === "" ? null : Number(seedRaw),
    date_column: layout === "separate" ? document.getElementById("dateColumnSelect").value || null : null,
    time_column: layout === "separate" ? document.getElementById("timeColumnSelect").value || null : null,
    timestamp_column: layout === "single" ? document.getElementById("timestampColumnSelect").value || null : null,
    timestamp_mode: document.getElementById("genTsMode").value,
    start_date: document.getElementById("genStartDate").value,
    start_time: document.getElementById("genStartTime").value,
    interval_value: Number(document.getElementById("genIntervalVal").value),
    interval_unit: document.getElementById("genIntervalUnit").value,
    ensure_distinct_column_stats: document.getElementById("genDistinctStats").checked,
    temp_avg_diff: useAvgDiff ? Number(document.getElementById("genTempAvgDiff").value) : null,
    hum_avg_diff: useAvgDiff ? Number(document.getElementById("genHumAvgDiff").value) : null,
    sensor_configs: active,
  };

  setLoading(true, "Generating & validating strict-range readings...");
  try {
    const res = await fetch("/api/workbook/generate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Generation failed");

    const step5 = document.getElementById("step5Card");
    step5.style.display = "block";
    document.getElementById("downloadWorkbookBtn").href = `/api/export/workbook/${data.export_id}`;
    document.getElementById("downloadReportBtn").href = `/api/export/report/${data.export_id}`;

    const banner = document.getElementById("validationBanner");
    banner.className = `banner ${data.all_passed ? "banner-success" : "banner-warning"}`;
    banner.textContent = data.all_passed
      ? "Strict Range Validation: PASSED — Original workbook structure preserved & verified after reopening."
      : "Validation detected warnings — review details below.";

    // Overall summary table
    const ovCols = [
      "Sensor Group",
      "Overall Min",
      "Overall Max",
      "Overall Avg",
      "Max − Min Diff",
      "Min Sensor Avg",
      "Max Sensor Avg",
      "Avg Diff (Max − Min)",
    ];
    const ovRows = (data.overall_summary || []).map((s) => ({
      "Sensor Group": s.group,
      "Overall Min": `${s.overall_min} ${s.unit}`,
      "Overall Max": `${s.overall_max} ${s.unit}`,
      "Overall Avg": `${s.overall_avg} ${s.unit}`,
      "Max − Min Diff": `${s.max_min_diff} ${s.unit}`,
      "Min Sensor Avg": `${s.min_sensor_avg} ${s.unit}`,
      "Max Sensor Avg": `${s.max_sensor_avg} ${s.unit}`,
      "Avg Diff (Max − Min)": `${s.avg_diff} ${s.unit}`,
    }));
    renderTable(document.getElementById("overallSummaryWrap"), ovCols, ovRows);

    // Per-sensor validation table
    const valCols = ["Sensor", "Status", "Rows", "Permitted Min", "Observed Min", "Observed Mean", "Observed Max", "Permitted Max", "Max Step Δ"];
    const valRows = Object.entries(data.validation_reports || {}).map(([name, r]) => ({
      Sensor: name,
      Status: r.passed ? "PASS" : "FAIL",
      Rows: r.count,
      "Permitted Min": r.lower_bound,
      "Observed Min": r.observed_min,
      "Observed Mean": r.observed_mean,
      "Observed Max": r.observed_max,
      "Permitted Max": r.upper_bound,
      "Max Step Δ": r.max_step_change,
    }));
    renderTable(document.getElementById("validationTableWrap"), valCols, valRows);

    // Charts
    const chartsDiv = document.getElementById("chartsContainer");
    chartsDiv.innerHTML = "";
    (data.charts || []).forEach((ch) => {
      const tsBox = document.createElement("div");
      tsBox.className = "chart-box";
      chartsDiv.appendChild(tsBox);
      Plotly.newPlot(tsBox, ch.timeseries.data, ch.timeseries.layout, { responsive: true });

      const subRow = document.createElement("div");
      subRow.className = ch.scatter ? "grid-2" : "";
      const histBox = document.createElement("div");
      histBox.className = "chart-box";
      subRow.appendChild(histBox);
      chartsDiv.appendChild(subRow);
      Plotly.newPlot(histBox, ch.histogram.data, ch.histogram.layout, { responsive: true });

      if (ch.scatter) {
        const scBox = document.createElement("div");
        scBox.className = "chart-box";
        subRow.appendChild(scBox);
        Plotly.newPlot(scBox, ch.scatter.data, ch.scatter.layout, { responsive: true });
      }
    });

    renderTable(document.getElementById("exportedPreviewWrap"), data.preview_columns, data.preview_rows);
    step5.scrollIntoView({ behavior: "smooth", block: "start" });
    showToast("Generated & validated successfully!");
  } catch (err) {
    showToast(`Error: ${err.message}`);
  } finally {
    setLoading(false);
  }
});

// ---------------- DOOR OPEN / CLOSE STUDY ----------------
const DOOR_PRESETS = {
  freezer: {
    temp_sv: -20, temp_var: 1, room_temp: 25, temp_rate: 0.22, temp_rec_min: 6, temp_rec_max: 10,
    hum_sv: 70, hum_var: 3, room_hum: 50, hum_beh: "spike_high", hum_peak_min: 82, hum_peak_max: 87, hum_rec_min: 5, hum_rec_max: 8,
  },
  hot: {
    temp_sv: 40, temp_var: 1, room_temp: 25, temp_rate: 0.25, temp_rec_min: 2, temp_rec_max: 4,
    hum_sv: 75, hum_var: 3, room_hum: 50, hum_beh: "drop_then_spike", hum_peak_min: 82, hum_peak_max: 87, hum_rec_min: 2, hum_rec_max: 4,
  },
  cold: {
    temp_sv: 5, temp_var: 1, room_temp: 25, temp_rate: 0.20, temp_rec_min: 3, temp_rec_max: 6,
    hum_sv: 70, hum_var: 3, room_hum: 50, hum_beh: "spike_high", hum_peak_min: 82, hum_peak_max: 87, hum_rec_min: 3, hum_rec_max: 6,
  },
};

document.getElementById("applyDoorPresetBtn").addEventListener("click", () => {
  const p = DOOR_PRESETS[document.getElementById("doorPresetSelect").value];
  document.getElementById("doorTempSv").value = p.temp_sv;
  document.getElementById("doorTempVar").value = p.temp_var;
  document.getElementById("doorRoomTemp").value = p.room_temp;
  document.getElementById("doorTempRate").value = p.temp_rate;
  document.getElementById("doorTempRecMin").value = p.temp_rec_min;
  document.getElementById("doorTempRecMax").value = p.temp_rec_max;
  document.getElementById("doorHumSv").value = p.hum_sv;
  document.getElementById("doorHumVar").value = p.hum_var;
  document.getElementById("doorRoomHum").value = p.room_hum;
  document.getElementById("doorHumBeh").value = p.hum_beh;
  document.getElementById("doorHumPeakMin").value = p.hum_peak_min;
  document.getElementById("doorHumPeakMax").value = p.hum_peak_max;
  document.getElementById("doorHumRecMin").value = p.hum_rec_min;
  document.getElementById("doorHumRecMax").value = p.hum_rec_max;
  showToast("Applied chamber preset.");
});

function hydrateDoorStudy(d) {
  const map = {
    start_date: "doorStartDate", start_time: "doorStartTime", row_count: "doorRowCount",
    interval_value: "doorIntervalVal", interval_unit: "doorIntervalUnit",
    num_temp_sensors: "doorNumTemp", num_hum_sensors: "doorNumHum", decimals: "doorDecimals",
    seed: "doorSeed", temp_sv: "doorTempSv", temp_variation: "doorTempVar",
    room_temp: "doorRoomTemp", temp_excursion_intensity: "doorTempRate",
    temp_recovery_min: "doorTempRecMin", temp_recovery_max: "doorTempRecMax",
    hum_sv: "doorHumSv", hum_variation: "doorHumVar", room_hum: "doorRoomHum",
    hum_behavior: "doorHumBeh", hum_peak_min: "doorHumPeakMin", hum_peak_max: "doorHumPeakMax",
    hum_recovery_min: "doorHumRecMin", hum_recovery_max: "doorHumRecMax",
  };
  Object.entries(map).forEach(([k, id]) => {
    if (d[k] !== undefined && d[k] !== null) document.getElementById(id).value = d[k];
  });
  if (d.include_door_status !== undefined) document.getElementById("doorIncludeStatus").checked = !!d.include_door_status;
  if (Array.isArray(d.events) && d.events.length) state.doorEvents = d.events;
}

function renderDoorEventsTable() {
  const tbody = document.getElementById("doorEventsBody");
  tbody.innerHTML = "";
  state.doorEvents.forEach((ev, idx) => {
    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td><input type="text" value="${escapeHtml(ev.open_date)}" data-idx="${idx}" data-k="open_date" /></td>
      <td><input type="text" value="${escapeHtml(ev.open_time)}" data-idx="${idx}" data-k="open_time" /></td>
      <td><input type="text" value="${escapeHtml(ev.close_date)}" data-idx="${idx}" data-k="close_date" /></td>
      <td><input type="text" value="${escapeHtml(ev.close_time)}" data-idx="${idx}" data-k="close_time" /></td>
      <td><button class="btn btn-danger" type="button" data-del="${idx}">Remove</button></td>
    `;
    tr.querySelectorAll("input").forEach((inp) => {
      inp.addEventListener("change", () => {
        state.doorEvents[Number(inp.dataset.idx)][inp.dataset.k] = inp.value;
      });
    });
    tr.querySelector("button").addEventListener("click", () => {
      state.doorEvents.splice(idx, 1);
      renderDoorEventsTable();
    });
    tbody.appendChild(tr);
  });
}

document.getElementById("addDoorEventBtn").addEventListener("click", () => {
  const last = state.doorEvents[state.doorEvents.length - 1] || {
    open_date: "01/01/2026", open_time: "09:10", close_date: "01/01/2026", close_time: "09:12",
  };
  state.doorEvents.push({ ...last });
  renderDoorEventsTable();
});

document.getElementById("runDoorStudyBtn").addEventListener("click", async () => {
  const payload = {
    start_date: document.getElementById("doorStartDate").value,
    start_time: document.getElementById("doorStartTime").value,
    row_count: Number(document.getElementById("doorRowCount").value),
    interval_value: Number(document.getElementById("doorIntervalVal").value),
    interval_unit: document.getElementById("doorIntervalUnit").value,
    num_temp_sensors: Number(document.getElementById("doorNumTemp").value),
    num_hum_sensors: Number(document.getElementById("doorNumHum").value),
    decimals: Number(document.getElementById("doorDecimals").value),
    seed: Number(document.getElementById("doorSeed").value),
    include_door_status: document.getElementById("doorIncludeStatus").checked,
    temp_sv: Number(document.getElementById("doorTempSv").value),
    temp_variation: Number(document.getElementById("doorTempVar").value),
    room_temp: Number(document.getElementById("doorRoomTemp").value),
    temp_excursion_intensity: Number(document.getElementById("doorTempRate").value),
    temp_recovery_min: Number(document.getElementById("doorTempRecMin").value),
    temp_recovery_max: Number(document.getElementById("doorTempRecMax").value),
    hum_sv: Number(document.getElementById("doorHumSv").value),
    hum_variation: Number(document.getElementById("doorHumVar").value),
    room_hum: Number(document.getElementById("doorRoomHum").value),
    hum_behavior: document.getElementById("doorHumBeh").value,
    hum_peak_min: Number(document.getElementById("doorHumPeakMin").value),
    hum_peak_max: Number(document.getElementById("doorHumPeakMax").value),
    hum_recovery_min: Number(document.getElementById("doorHumRecMin").value),
    hum_recovery_max: Number(document.getElementById("doorHumRecMax").value),
    events: state.doorEvents,
  };

  setLoading(true, "Simulating Door Open/Close Study...");
  try {
    const res = await fetch("/api/door-study/generate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Door study failed");

    const card = document.getElementById("doorResultCard");
    card.style.display = "block";
    document.getElementById("downloadDoorBtn").href = `/api/door-study/export/${data.export_id}`;
    Plotly.newPlot("doorTempChart", data.temp_chart.data, data.temp_chart.layout, { responsive: true });
    const humEl = document.getElementById("doorHumChart");
    if (data.hum_chart) {
      humEl.style.display = "block";
      Plotly.newPlot(humEl, data.hum_chart.data, data.hum_chart.layout, { responsive: true });
    } else {
      humEl.style.display = "none";
    }
    renderTable(document.getElementById("doorPreviewWrap"), data.preview_columns, data.preview_rows);
    card.scrollIntoView({ behavior: "smooth", block: "start" });
    showToast("Door Open/Close Study generated!");
  } catch (err) {
    showToast(`Error: ${err.message}`);
  } finally {
    setLoading(false);
  }
});

// ---------------- BATCH PROCESSOR ----------------
document.getElementById("runBatchBtn").addEventListener("click", async () => {
  const files = document.getElementById("batchFilesInput").files;
  if (!files.length) return showToast("Select one or more Excel workbooks.");
  const active = getActiveSensorConfigs();
  if (!active.length) return showToast("Configure sensors in Single Workbook Studio first.");

  const fd = new FormData();
  for (const f of files) fd.append("files", f);
  fd.append("operation_mode", document.getElementById("batchOpMode").value);
  fd.append("row_count", document.getElementById("batchRowCount").value);
  fd.append("seed", document.getElementById("batchSeed").value);
  fd.append("ensure_distinct_column_stats", String(document.getElementById("genDistinctStats").checked));
  fd.append("sensor_configs_json", JSON.stringify(active));

  setLoading(true, "Processing batch workbooks...");
  try {
    const res = await fetch("/api/batch/generate", { method: "POST", body: fd });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Batch failed");
    document.getElementById("batchResultsArea").style.display = "block";
    renderTable(document.getElementById("batchTableWrap"), ["file", "sheet", "status", "rows"], data.summary);
    document.getElementById("downloadBatchBtn").href = `/api/export/workbook/${data.export_id}`;
    showToast("Batch processing complete!");
  } catch (err) {
    showToast(`Error: ${err.message}`);
  } finally {
    setLoading(false);
  }
});

initCompanion();
initApp();
