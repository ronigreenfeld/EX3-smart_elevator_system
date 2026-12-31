/* Pure-observer HTML5 Canvas renderer for Smart Elevator DDS.
 * Zero simulation or dispatch logic: renders FrameSnapshots streamed over WebSocket.
 */

const CAR_PALETTE = [
  "#38bdf8",
  "#34d399",
  "#fbbf24",
  "#f472b6",
  "#a78bfa",
  "#fb7185",
  "#2dd4bf",
  "#f97316",
];

const PRESETS = {
  office_up: {
    config_name: "office_20f_4e.json",
    profile: "up_peak",
    duration_s: 300,
    rate_per_min: 24,
    algoA: "mct_dds",
    algoB: "scan",
  },
  express_mixed: {
    config_name: "express_tower_20f_4e.json",
    profile: "mixed",
    duration_s: 300,
    rate_per_min: 24,
    algoA: "mct_dds",
    algoB: "etd",
  },
  basement_burst: {
    config_name: "residential_basement_10f_2e.json",
    profile: "burst",
    duration_s: 300,
    rate_per_min: 20,
    algoA: "mct_dds",
    algoB: "fcfs",
  },
};

const I18N = {
  en: {
    brandTitle: "Smart Elevator DDS",
    building: "Building",
    profile: "Profile",
    duration: "Duration (s)",
    rate: "Calls / min",
    algoA: "Algorithm A",
    algoB: "Compare B",
    noneSingle: "None (Single View)",
    run: "Run",
    play: "Play",
    pause: "Pause",
    stepBack: "◀ Step",
    step: "Step ▶",
    reset: "Reset",
    speed: "Speed",
    connecting: "Connecting...",
    connected: "Connected",
    disconnected: "Disconnected",
    presetsLabel: "Presets:",
    presetOffice: "Office Up-Peak",
    presetExpress: "Express Tower",
    presetBasement: "Basement Rush",
    finalSummary: "Final Run Summary",
    kpiTtd: "Avg TTD",
    kpiWt: "Avg WT",
    kpiP95: "P95 WT",
    kpiSp: "Stops/Pax",
    kpiStops: "Total Stops",
    statWait: (n) => `Wait ${n}`,
    statRide: (n) => `Ride ${n}`,
    statDone: (done, total) => `Done ${done}/${total}`,
    doneAtFmt: (t) => `✓ Finished @ ${t.toFixed(1)}s`,
    legendWaiting: "Waiting (color = car)",
    legendSolid: "Moving / Idle",
    legendOpen: "Doors open",
    legendTick: "Served floor",
    ttStatus: "Status",
    ttLoad: "Load",
    ttPax: "Passengers",
    ttQueue: "Queue",
    ttEmpty: "Empty",
    errorPrefix: "Simulation error: ",
    langToggleLabel: "עברית",
    profiles: {
      up_peak: "Up-Peak (Morning)",
      down_peak: "Down-Peak (Evening)",
      inter_floor: "Inter-Floor",
      mixed: "Mixed",
      burst: "Burst Wave",
    },
    algorithms: {
      mct_dds: "MCT-DDS (Smart)",
      mct_dds_uniform: "MCT-DDS (Uniform)",
      etd: "ETD (Selfish)",
      scan: "SCAN (LOOK)",
      fcfs: "FCFS (FIFO)",
    },
  },
  he: {
    brandTitle: "מערכת מעלית חכמה (DDS)",
    building: "בניין",
    profile: "פרופיל תנועה",
    duration: "משך (שניות)",
    rate: "קריאות / דקה",
    algoA: "אלגוריתם א'",
    algoB: "השוואה (ב')",
    noneSingle: "ללא (תצוגה בודדת)",
    run: "הרץ",
    play: "הפעל",
    pause: "השהה",
    stepBack: "צעד אחורה ◀",
    step: "▶ צעד קדימה",
    reset: "איפוס",
    speed: "מהירות",
    connecting: "מתחבר...",
    connected: "מחובר",
    disconnected: "מנותק",
    presetsLabel: "תרחישים:",
    presetOffice: "שיא בוקר — משרדים",
    presetExpress: "מגדל אקספרס",
    presetBasement: "עומס מרתפים",
    finalSummary: "סיכום ריצה מלאה",
    kpiTtd: "זמן כולל (TTD)",
    kpiWt: "המתנה ממוצעת",
    kpiP95: "המתנה P95",
    kpiSp: "עצירות לנוסע",
    kpiStops: "סך עצירות",
    statWait: (n) => `ממתינים ${n}`,
    statRide: (n) => `בנסיעה ${n}`,
    statDone: (done, total) => `הושלמו ${done}/${total}`,
    doneAtFmt: (t) => `✓ הסתיים ב-${t.toFixed(1)}s`,
    legendWaiting: "ממתין (צבע = מעלית)",
    legendSolid: "בתנועה / פנוי",
    legendOpen: "דלתות פתוחות",
    legendTick: "קומה משורתת",
    ttStatus: "מצב",
    ttLoad: "עומס",
    ttPax: "נוסעים",
    ttQueue: "תור עצירות",
    ttEmpty: "ריק",
    errorPrefix: "שגיאת סימולציה: ",
    langToggleLabel: "EN",
    profiles: {
      up_peak: "שיא בוקר (Up-Peak)",
      down_peak: "שיא ערב (Down-Peak)",
      inter_floor: "בין-קומתי (Inter-Floor)",
      mixed: "מעורב (Mixed)",
      burst: "גל עומס (Burst)",
    },
    algorithms: {
      mct_dds: "MCT-DDS (חכם)",
      mct_dds_uniform: "MCT-DDS (אחיד)",
      etd: "ETD (אנוכי)",
      scan: "SCAN (LOOK)",
      fcfs: "FCFS (FIFO)",
    },
  },
};

let currentLang = localStorage.getItem("dds_lang") === "he" ? "he" : "en";
let ws = null;
let wsState = "connecting";
let apiOptions = null;
let buildingMeta = null;
let runSummaries = [];
let lastFrameMsg = null;
let currentFrameIdx = 0;
let totalFrames = 0;
let carColors = {};
let isPlaying = false;
let panelNodes = [];

const cfgSelect = document.getElementById("cfgSelect");
const profileSelect = document.getElementById("profileSelect");
const durationInput = document.getElementById("durationInput");
const rateInput = document.getElementById("rateInput");
const algoASelect = document.getElementById("algoASelect");
const algoBSelect = document.getElementById("algoBSelect");
const runBtn = document.getElementById("runBtn");
const langToggleBtn = document.getElementById("langToggleBtn");
const playPauseBtn = document.getElementById("playPauseBtn");
const stepBackBtn = document.getElementById("stepBackBtn");
const stepBtn = document.getElementById("stepBtn");
const resetBtn = document.getElementById("resetBtn");
const timelineSlider = document.getElementById("timelineSlider");
const clockLabel = document.getElementById("clockLabel");
const speedSelect = document.getElementById("speedSelect");
const connBadge = document.getElementById("connBadge");
const panelsGrid = document.getElementById("panelsGrid");
const carTooltip = document.getElementById("carTooltip");

function t(key) {
  return I18N[currentLang][key];
}

function algoLabel(algoKey, fallback) {
  return I18N[currentLang].algorithms[algoKey] || fallback || algoKey;
}

function profileLabel(profileKey) {
  return I18N[currentLang].profiles[profileKey] || profileKey;
}

function formatFloorRanges(sortedFloors) {
  if (!sortedFloors || !sortedFloors.length) return "";
  const parts = [];
  let start = sortedFloors[0];
  let prev = sortedFloors[0];
  for (let i = 1; i < sortedFloors.length; i++) {
    const f = sortedFloors[i];
    if (f === prev + 1) {
      prev = f;
    } else {
      parts.push(start === prev ? `${start}` : `${start}–${prev}`);
      start = f;
      prev = f;
    }
  }
  parts.push(start === prev ? `${start}` : `${start}–${prev}`);
  return parts.join(", ");
}

function updateConnBadge() {
  connBadge.textContent = t(wsState);
  connBadge.classList.toggle("ok", wsState === "connected");
}

function populateDropdownLabels() {
  if (!apiOptions) return;

  const prevProfile = profileSelect.value || "up_peak";
  profileSelect.innerHTML = apiOptions.profiles
    .map((p) => `<option value="${p}">${profileLabel(p)}</option>`)
    .join("");
  profileSelect.value = prevProfile;

  const prevAlgoA = algoASelect.value || "mct_dds";
  const prevAlgoB = algoBSelect.dataset.initialized ? algoBSelect.value : "scan";
  const algoEntries = Object.entries(apiOptions.algorithms);

  algoASelect.innerHTML = algoEntries
    .map(([k, v]) => `<option value="${k}">${algoLabel(k, v)}</option>`)
    .join("");
  algoASelect.value = prevAlgoA;

  algoBSelect.innerHTML =
    `<option value="">${t("noneSingle")}</option>` +
    algoEntries
      .map(([k, v]) => `<option value="${k}">${algoLabel(k, v)}</option>`)
      .join("");
  algoBSelect.value = prevAlgoB;
  algoBSelect.dataset.initialized = "1";
}

function applyLanguage() {
  document.documentElement.lang = currentLang;
  document.documentElement.dir = currentLang === "he" ? "rtl" : "ltr";

  document.querySelectorAll("[data-i18n]").forEach((el) => {
    const key = el.getAttribute("data-i18n");
    if (key && typeof I18N[currentLang][key] === "string") {
      el.textContent = I18N[currentLang][key];
    }
  });

  langToggleBtn.textContent = t("langToggleLabel");
  playPauseBtn.textContent = isPlaying ? t("pause") : t("play");
  updateConnBadge();
  populateDropdownLabels();

  panelNodes.forEach((node, idx) => {
    const summary = runSummaries[idx];
    if (summary) {
      node.titleEl.textContent = algoLabel(summary.algorithm, summary.label);
    }
    node.kpiHeaderEl.textContent = t("finalSummary");
    node.kpiLabels.ttd.textContent = t("kpiTtd");
    node.kpiLabels.wt.textContent = t("kpiWt");
    node.kpiLabels.p95.textContent = t("kpiP95");
    node.kpiLabels.sp.textContent = t("kpiSp");
    node.kpiLabels.stops.textContent = t("kpiStops");
  });

  if (lastFrameMsg) {
    renderFrameMessage(lastFrameMsg);
  }
}

function sendCmd(payload) {
  if (ws && ws.readyState === WebSocket.OPEN) {
    ws.send(JSON.stringify(payload));
  }
}

function startCurrentSimulation() {
  const algos = [algoASelect.value];
  if (algoBSelect.value && algoBSelect.value !== algoASelect.value) {
    algos.push(algoBSelect.value);
  }
  sendCmd({
    cmd: "start",
    config_name: cfgSelect.value,
    profile: profileSelect.value,
    duration_s: Number(durationInput.value) || 300,
    rate_per_min: Number(rateInput.value) || 24,
    algorithms: algos,
    sample_dt_s: 0.25,
    autoplay: true,
  });
  sendCmd({ cmd: "speed", value: Number(speedSelect.value) || 5 });
}

async function loadOptions() {
  const res = await fetch("/api/configs");
  apiOptions = await res.json();

  cfgSelect.innerHTML = apiOptions.configs
    .map((c) => `<option value="${c}">${c}</option>`)
    .join("");

  populateDropdownLabels();
}

function connectWS() {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  ws = new WebSocket(`${proto}://${location.host}/ws/simulate`);

  ws.onopen = () => {
    wsState = "connected";
    updateConnBadge();
  };

  ws.onclose = () => {
    wsState = "disconnected";
    updateConnBadge();
    setTimeout(connectWS, 1500);
  };

  ws.onmessage = (evt) => {
    const msg = JSON.parse(evt.data);
    if (msg.type === "init") {
      buildingMeta = msg.building;
      runSummaries = msg.summaries || [];
      totalFrames = msg.total_frames || 0;
      currentFrameIdx = 0;
      carColors = {};
      buildingMeta.elevators.forEach((e, idx) => {
        carColors[e.id] = CAR_PALETTE[idx % CAR_PALETTE.length];
      });
      ensurePanels(runSummaries);
      runSummaries.forEach((summary, idx) => {
        const node = panelNodes[idx];
        const m = summary.metrics;
        node.kpis.ttd.textContent = `${m.avg_ttd_s.toFixed(1)}s`;
        node.kpis.wt.textContent = `${m.avg_wait_s.toFixed(1)}s`;
        node.kpis.p95.textContent = `${m.p95_wait_s.toFixed(1)}s`;
        node.kpis.sp.textContent = m.stops_per_passenger.toFixed(2);
        node.kpis.stops.textContent = String(summary.total_stops);
        Object.values(node.kpis).forEach((el) => el.classList.remove("winner"));
        Object.values(node.kpiDeltas).forEach((el) => {
          el.textContent = "";
        });
      });
      highlightKpiWinners(runSummaries);
      timelineSlider.max = Math.max(0, totalFrames - 1);
      timelineSlider.value = 0;
      timelineSlider.disabled = false;
      playPauseBtn.disabled = false;
      stepBackBtn.disabled = false;
      stepBtn.disabled = false;
      resetBtn.disabled = false;
    } else if (msg.type === "frame") {
      lastFrameMsg = msg;
      renderFrameMessage(msg);
    } else if (msg.type === "error") {
      alert(`${t("errorPrefix")}${msg.message}`);
    }
  };
}

function highlightKpiWinners(summaries) {
  if (summaries.length !== 2 || panelNodes.length !== 2) return;
  const pairs = [
    ["ttd", summaries[0].metrics.avg_ttd_s, summaries[1].metrics.avg_ttd_s],
    ["wt", summaries[0].metrics.avg_wait_s, summaries[1].metrics.avg_wait_s],
    ["p95", summaries[0].metrics.p95_wait_s, summaries[1].metrics.p95_wait_s],
    ["sp", summaries[0].metrics.stops_per_passenger, summaries[1].metrics.stops_per_passenger],
    ["stops", summaries[0].total_stops, summaries[1].total_stops],
  ];
  for (const [key, v0, v1] of pairs) {
    if (Math.abs(v0 - v1) < 0.005) continue;
    const winIdx = v0 < v1 ? 0 : 1;
    const winVal = winIdx === 0 ? v0 : v1;
    const loseVal = winIdx === 0 ? v1 : v0;
    panelNodes[winIdx].kpis[key].classList.add("winner");
    if (loseVal > 0) {
      const pct = Math.round(((loseVal - winVal) / loseVal) * 100);
      if (pct >= 1) {
        panelNodes[winIdx].kpiDeltas[key].textContent = `-${pct}%`;
      }
    }
  }
}

function attachCanvasTooltip(node) {
  node.canvas.addEventListener("mousemove", (evt) => {
    const rect = node.canvas.getBoundingClientRect();
    const mx = evt.clientX - rect.left;
    const my = evt.clientY - rect.top;
    const hit = (node.carHitboxes || []).find(
      (b) => mx >= b.x - 4 && mx <= b.x + b.w + 4 && my >= b.y - 4 && my <= b.y + b.h + 4
    );
    if (!hit) {
      carTooltip.hidden = true;
      return;
    }
    const c = hit.car;
    const color = carColors[c.elevator_id] || "#38bdf8";
    const queueStr = c.queue.length ? c.queue.join(" → ") : t("ttEmpty");
    carTooltip.innerHTML = `
      <div class="tt-head">
        <span style="color:${color}">${c.elevator_id}</span>
        <span class="mono">${hit.rangeLabel}</span>
      </div>
      <div class="tt-row"><span>${t("ttStatus")}</span><strong>${c.status}</strong></div>
      <div class="tt-row"><span>${t("ttPax")}</span><strong>${c.persons} / ${c.max_persons}</strong></div>
      <div class="tt-row"><span>${t("ttLoad")}</span><strong>${c.load_kg.toFixed(0)} / ${c.max_weight_kg} kg</strong></div>
      <div class="tt-row"><span>${t("ttQueue")}</span><strong class="ltr-inline">${queueStr}</strong></div>
    `;
    const pad = 14;
    const left = Math.min(window.innerWidth - 210, evt.clientX + pad);
    const top = Math.min(window.innerHeight - 130, evt.clientY + pad);
    carTooltip.style.left = `${Math.max(8, left)}px`;
    carTooltip.style.top = `${Math.max(8, top)}px`;
    carTooltip.hidden = false;
  });

  node.canvas.addEventListener("mouseleave", () => {
    carTooltip.hidden = true;
  });
}

function ensurePanels(panels) {
  if (panelNodes.length === panels.length) {
    panels.forEach((p, idx) => {
      panelNodes[idx].titleEl.textContent = algoLabel(p.algorithm, p.label);
    });
    return;
  }

  panelsGrid.innerHTML = "";
  panelNodes = panels.map((p) => {
    const card = document.createElement("div");
    card.className = "sim-panel";
    card.innerHTML = `
      <div class="panel-header">
        <span class="panel-title">${algoLabel(p.algorithm, p.label)}</span>
        <div class="panel-live-stats">
          <span class="stat-pill wait" data-s="wait">-</span>
          <span class="stat-pill ride" data-s="ride">-</span>
          <span class="stat-pill done" data-s="done">-</span>
        </div>
      </div>
      <div class="canvas-wrap">
        <canvas></canvas>
      </div>
      <div class="kpi-header">${t("finalSummary")}</div>
      <div class="kpi-strip">
        <div class="kpi"><span class="kpi-label" data-kl="ttd">${t("kpiTtd")}</span><span class="kpi-val-row"><span class="kpi-val" data-k="ttd">-</span><span class="kpi-delta" data-d="ttd"></span></span></div>
        <div class="kpi"><span class="kpi-label" data-kl="wt">${t("kpiWt")}</span><span class="kpi-val-row"><span class="kpi-val" data-k="wt">-</span><span class="kpi-delta" data-d="wt"></span></span></div>
        <div class="kpi"><span class="kpi-label" data-kl="p95">${t("kpiP95")}</span><span class="kpi-val-row"><span class="kpi-val" data-k="p95">-</span><span class="kpi-delta" data-d="p95"></span></span></div>
        <div class="kpi"><span class="kpi-label" data-kl="sp">${t("kpiSp")}</span><span class="kpi-val-row"><span class="kpi-val" data-k="sp">-</span><span class="kpi-delta" data-d="sp"></span></span></div>
        <div class="kpi"><span class="kpi-label" data-kl="stops">${t("kpiStops")}</span><span class="kpi-val-row"><span class="kpi-val" data-k="stops">-</span><span class="kpi-delta" data-d="stops"></span></span></div>
      </div>
    `;
    panelsGrid.appendChild(card);
    const node = {
      card,
      titleEl: card.querySelector(".panel-title"),
      stats: {
        wait: card.querySelector('[data-s="wait"]'),
        ride: card.querySelector('[data-s="ride"]'),
        done: card.querySelector('[data-s="done"]'),
      },
      kpiHeaderEl: card.querySelector(".kpi-header"),
      canvas: card.querySelector("canvas"),
      carHitboxes: [],
      kpiLabels: {
        ttd: card.querySelector('[data-kl="ttd"]'),
        wt: card.querySelector('[data-kl="wt"]'),
        p95: card.querySelector('[data-kl="p95"]'),
        sp: card.querySelector('[data-kl="sp"]'),
        stops: card.querySelector('[data-kl="stops"]'),
      },
      kpis: {
        ttd: card.querySelector('[data-k="ttd"]'),
        wt: card.querySelector('[data-k="wt"]'),
        p95: card.querySelector('[data-k="p95"]'),
        sp: card.querySelector('[data-k="sp"]'),
        stops: card.querySelector('[data-k="stops"]'),
      },
      kpiDeltas: {
        ttd: card.querySelector('[data-d="ttd"]'),
        wt: card.querySelector('[data-d="wt"]'),
        p95: card.querySelector('[data-d="p95"]'),
        sp: card.querySelector('[data-d="sp"]'),
        stops: card.querySelector('[data-d="stops"]'),
      },
    };
    attachCanvasTooltip(node);
    return node;
  });
}

function renderFrameMessage(msg) {
  if (!buildingMeta) return;
  isPlaying = Boolean(msg.playing);
  currentFrameIdx = Number(msg.frame_index || 0);
  totalFrames = Number(msg.total_frames || totalFrames);
  playPauseBtn.textContent = isPlaying ? t("pause") : t("play");
  timelineSlider.value = currentFrameIdx;

  clockLabel.textContent = `t = ${Number(msg.sim_time_s || 0).toFixed(1)}s`;

  ensurePanels(msg.panels);

  msg.panels.forEach((panel, idx) => {
    const node = panelNodes[idx];
    const f = panel.frame;
    const waitingNow = Object.values(f.waiting_by_floor || {}).reduce(
      (acc, arr) => acc + arr.length,
      0
    );
    const ridingNow = (f.cars || []).reduce((acc, c) => acc + c.persons, 0);

    node.stats.wait.textContent = t("statWait")(waitingNow);
    node.stats.ride.textContent = t("statRide")(ridingNow);
    if (panel.done) {
      node.stats.done.textContent = t("doneAtFmt")(Number(panel.elapsed_sim_s));
      node.stats.done.classList.add("finished");
    } else {
      node.stats.done.textContent = t("statDone")(f.completed_count, f.total_requests);
      node.stats.done.classList.remove("finished");
    }

    drawBuildingCanvas(node, buildingMeta, f);
  });
}

function drawBuildingCanvas(node, meta, frame) {
  const canvas = node.canvas;
  const dpr = window.devicePixelRatio || 1;
  const rect = canvas.getBoundingClientRect();
  const w = Math.max(320, rect.width);
  const h = Math.max(420, rect.height);
  if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
    canvas.width = Math.round(w * dpr);
    canvas.height = Math.round(h * dpr);
  }
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, h);

  const floors = meta.floors;
  const minF = floors[0];
  const maxF = floors[floors.length - 1];
  const span = Math.max(1, maxF - minF);

  const padTop = 38;
  const padBottom = 22;
  const floorLabelW = 42;
  const waitZoneW = 92;
  const shaftAreaX = floorLabelW + waitZoneW;
  const shaftAreaW = w - shaftAreaX - 16;
  const usableH = h - padTop - padBottom;

  const yForFloor = (fl) => padTop + usableH * (1 - (fl - minF) / span);
  const rowH = Math.min(24, Math.max(12, usableH / Math.max(1, floors.length)));

  // Floor lines and labels
  ctx.font = "11px ui-monospace, monospace";
  ctx.textBaseline = "middle";
  for (const fl of floors) {
    const y = yForFloor(fl);
    const isLobby = fl === meta.lobby_floor;
    ctx.strokeStyle = isLobby ? "rgba(56, 189, 248, 0.35)" : "rgba(148, 163, 184, 0.12)";
    ctx.lineWidth = isLobby ? 1.5 : 1;
    ctx.beginPath();
    ctx.moveTo(floorLabelW, y);
    ctx.lineTo(w - 12, y);
    ctx.stroke();

    ctx.fillStyle = isLobby ? "#38bdf8" : "#64748b";
    ctx.textAlign = "right";
    ctx.fillText(isLobby ? `L${fl}` : `${fl}`, floorLabelW - 8, y);

    // Waiting passengers assigned at this floor (colored by elevator_id)
    const waiting = frame.waiting_by_floor[String(fl)] || [];
    const maxDots = 10;
    const shown = waiting.slice(0, maxDots);
    shown.forEach((eid, idx) => {
      ctx.fillStyle = carColors[eid] || "#e2e8f0";
      ctx.beginPath();
      ctx.arc(floorLabelW + 10 + idx * 7.5, y, 3, 0, Math.PI * 2);
      ctx.fill();
    });
    if (waiting.length > maxDots) {
      ctx.fillStyle = "#94a3b8";
      ctx.textAlign = "left";
      ctx.fillText(`+${waiting.length - maxDots}`, floorLabelW + 10 + maxDots * 7.5, y);
    }
  }

  // Elevator shafts & cars
  const numCars = frame.cars.length;
  const colW = shaftAreaW / Math.max(1, numCars);
  const carW = Math.min(54, Math.max(30, colW * 0.64));
  const carH = Math.max(15, rowH * 0.88);
  node.carHitboxes = [];

  frame.cars.forEach((car, idx) => {
    const elevMeta = meta.elevators.find((e) => e.id === car.elevator_id);
    const servedFloors = elevMeta ? elevMeta.floors : floors;
    const rangeLabel = formatFloorRanges(servedFloors);
    const cx = shaftAreaX + colW * (idx + 0.5);
    const color = carColors[car.elevator_id] || "#38bdf8";

    // Shaft background (between min_floor and max_floor)
    const topY = yForFloor(elevMeta ? elevMeta.max_floor : maxF);
    const botY = yForFloor(elevMeta ? elevMeta.min_floor : minF);
    ctx.fillStyle = "rgba(30, 41, 59, 0.45)";
    ctx.fillRect(cx - carW / 2 - 4, topY - carH / 2, carW + 8, botY - topY + carH);

    // Highlight express skip zones (gaps of >= 3 floors between consecutive served floors)
    for (let i = 1; i < servedFloors.length; i++) {
      const fLow = servedFloors[i - 1];
      const fHigh = servedFloors[i];
      if (fHigh - fLow >= 4) {
        const yLow = yForFloor(fLow) - carH * 0.4;
        const yHigh = yForFloor(fHigh) + carH * 0.4;
        ctx.save();
        ctx.strokeStyle = "rgba(148, 163, 184, 0.25)";
        ctx.setLineDash([4, 4]);
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(cx, yHigh);
        ctx.lineTo(cx, yLow);
        ctx.stroke();
        ctx.setLineDash([]);
        ctx.translate(cx, (yHigh + yLow) / 2);
        ctx.rotate(-Math.PI / 2);
        ctx.fillStyle = "rgba(148, 163, 184, 0.28)";
        ctx.font = "bold 9px ui-monospace, monospace";
        ctx.textAlign = "center";
        ctx.fillText("EXPRESS", 0, 0);
        ctx.restore();
      }
    }

    // Subtle served-floor ticks
    ctx.strokeStyle = "rgba(148, 163, 184, 0.3)";
    ctx.lineWidth = 1;
    for (const sf of servedFloors) {
      const sy = yForFloor(sf);
      ctx.beginPath();
      ctx.moveTo(cx - carW / 2 - 2, sy);
      ctx.lineTo(cx + carW / 2 + 2, sy);
      ctx.stroke();
    }

    // Shaft header label + floor range subtitle
    ctx.fillStyle = color;
    ctx.textAlign = "center";
    ctx.font = "bold 11px ui-monospace, monospace";
    ctx.fillText(car.elevator_id, cx, 11);
    ctx.fillStyle = "#94a3b8";
    ctx.font = "9px ui-monospace, monospace";
    ctx.fillText(rangeLabel, cx, 23);

    // Planned stop markers inside shaft
    ctx.fillStyle = "rgba(226, 232, 240, 0.35)";
    for (const stopF of car.queue) {
      const sy = yForFloor(stopF);
      ctx.beginPath();
      ctx.arc(cx, sy, 2.5, 0, Math.PI * 2);
      ctx.fill();
    }

    // Car body at exact continuous position
    const cy = yForFloor(car.position);
    const x0 = cx - carW / 2;
    const y0 = cy - carH / 2;
    node.carHitboxes.push({ x: x0, y: y0, w: carW, h: carH, car, rangeLabel });

    // Door-wing animation for DOOR_OPENING / BOARDING / DOOR_CLOSING
    const isBoarding = car.status === "BOARDING";
    const isDoorMoving = car.status === "DOOR_OPENING" || car.status === "DOOR_CLOSING";
    if (isBoarding || isDoorMoving) {
      // Dark interior cabin
      ctx.fillStyle = "#0b1120";
      ctx.fillRect(x0, y0, carW, carH);
      // Two sliding door wings on left & right sides
      const wingW = isBoarding ? carW * 0.16 : carW * 0.32;
      ctx.fillStyle = color;
      ctx.fillRect(x0, y0, wingW, carH);
      ctx.fillRect(x0 + carW - wingW, y0, wingW, carH);
      ctx.strokeStyle = color;
      ctx.lineWidth = 1.8;
      ctx.strokeRect(x0, y0, carW, carH);
    } else {
      ctx.fillStyle = color;
      ctx.strokeStyle = color;
      ctx.lineWidth = 1.8;
      ctx.fillRect(x0, y0, carW, carH);
      ctx.strokeRect(x0, y0, carW, carH);
    }

    // Load bar along bottom edge of car
    const fillRatio = Math.min(1, car.persons / Math.max(1, car.max_persons));
    ctx.fillStyle = fillRatio >= 0.9 ? "#f59e0b" : "#ffffff";
    ctx.fillRect(x0 + 2, y0 + carH - 3.5, (carW - 4) * fillRatio, 2.5);

    // Passenger count label inside car
    ctx.fillStyle = isBoarding || isDoorMoving ? "#e2e8f0" : "#0b1120";
    ctx.font = "bold 10px ui-monospace, monospace";
    ctx.textAlign = "center";
    ctx.fillText(`${car.persons}/${car.max_persons}`, cx, cy - 1);

    // Bold direction arrow above (up) or below (down) the car when moving
    if (car.velocity > 0.05) {
      ctx.fillStyle = color;
      ctx.font = "bold 11px sans-serif";
      ctx.fillText("▲", cx, y0 - 7);
    } else if (car.velocity < -0.05) {
      ctx.fillStyle = color;
      ctx.font = "bold 11px sans-serif";
      ctx.fillText("▼", cx, y0 + carH + 8);
    }
  });
}

langToggleBtn.addEventListener("click", () => {
  currentLang = currentLang === "en" ? "he" : "en";
  localStorage.setItem("dds_lang", currentLang);
  applyLanguage();
});

runBtn.addEventListener("click", startCurrentSimulation);

document.querySelectorAll(".btn-preset").forEach((btn) => {
  btn.addEventListener("click", () => {
    const preset = PRESETS[btn.getAttribute("data-preset")];
    if (!preset) return;
    cfgSelect.value = preset.config_name;
    profileSelect.value = preset.profile;
    durationInput.value = preset.duration_s;
    rateInput.value = preset.rate_per_min;
    algoASelect.value = preset.algoA;
    algoBSelect.value = preset.algoB;
    startCurrentSimulation();
  });
});

playPauseBtn.addEventListener("click", () => {
  sendCmd({ cmd: isPlaying ? "pause" : "play" });
});

stepBackBtn.addEventListener("click", () => {
  if (totalFrames <= 0) return;
  sendCmd({ cmd: "pause" });
  sendCmd({ cmd: "seek", frame_index: Math.max(0, currentFrameIdx - 1) });
});

stepBtn.addEventListener("click", () => {
  sendCmd({ cmd: "step" });
});

resetBtn.addEventListener("click", () => {
  sendCmd({ cmd: "reset" });
});

speedSelect.addEventListener("change", () => {
  sendCmd({ cmd: "speed", value: Number(speedSelect.value) || 5 });
});

timelineSlider.addEventListener("input", () => {
  sendCmd({ cmd: "seek", frame_index: Number(timelineSlider.value) });
});

// Keyboard shortcuts: Space (play/pause), ArrowLeft (step back), ArrowRight (step), R (reset)
document.addEventListener("keydown", (evt) => {
  const tag = evt.target && evt.target.tagName;
  if (tag === "INPUT" || tag === "SELECT" || tag === "TEXTAREA" || totalFrames <= 0) {
    return;
  }
  if (evt.code === "Space") {
    evt.preventDefault();
    sendCmd({ cmd: isPlaying ? "pause" : "play" });
  } else if (evt.code === "ArrowRight") {
    evt.preventDefault();
    sendCmd({ cmd: "step" });
  } else if (evt.code === "ArrowLeft") {
    evt.preventDefault();
    sendCmd({ cmd: "pause" });
    sendCmd({ cmd: "seek", frame_index: Math.max(0, currentFrameIdx - 1) });
  } else if (evt.key === "r" || evt.key === "R") {
    evt.preventDefault();
    sendCmd({ cmd: "reset" });
  }
});

applyLanguage();
loadOptions().then(connectWS);
