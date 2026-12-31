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
    step: "Step",
    reset: "Reset",
    speed: "Speed",
    connecting: "Connecting...",
    connected: "Connected",
    disconnected: "Disconnected",
    finalSummary: "Final Run Summary",
    kpiTtd: "Avg TTD",
    kpiWt: "Avg WT",
    kpiP95: "P95 WT",
    kpiSp: "Stops/Pax",
    kpiStops: "Total Stops",
    statWait: (n) => `Wait ${n}`,
    statRide: (n) => `Ride ${n}`,
    statDone: (done, total) => `Done ${done}/${total}`,
    doneAtFmt: (t) => `Finished @ ${t.toFixed(1)}s`,
    legendWaiting: "Waiting passenger (color = assigned car)",
    legendSolid: "Moving / Idle (▲▼ direction)",
    legendOpen: "Doors open / Boarding",
    legendTick: "Served floor",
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
    step: "צעד",
    reset: "איפוס",
    speed: "מהירות",
    connecting: "מתחבר...",
    connected: "מחובר",
    disconnected: "מנותק",
    finalSummary: "סיכום ריצה מלאה",
    kpiTtd: "זמן כולל (TTD)",
    kpiWt: "המתנה ממוצעת",
    kpiP95: "המתנה P95",
    kpiSp: "עצירות לנוסע",
    kpiStops: "סך עצירות",
    statWait: (n) => `ממתינים ${n}`,
    statRide: (n) => `בנסיעה ${n}`,
    statDone: (done, total) => `הושלמו ${done}/${total}`,
    doneAtFmt: (t) => `הסתיים ב-${t.toFixed(1)}s`,
    legendWaiting: "נוסע ממתין (צבע = מעלית מוקצית)",
    legendSolid: "בתנועה / פנוי (חץ ▲▼ לכיוון)",
    legendOpen: "דלתות פתוחות / עלייה",
    legendTick: "קומה משורתת",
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
const stepBtn = document.getElementById("stepBtn");
const resetBtn = document.getElementById("resetBtn");
const timelineSlider = document.getElementById("timelineSlider");
const clockLabel = document.getElementById("clockLabel");
const speedSelect = document.getElementById("speedSelect");
const connBadge = document.getElementById("connBadge");
const panelsGrid = document.getElementById("panelsGrid");

function t(key) {
  return I18N[currentLang][key];
}

function algoLabel(algoKey, fallback) {
  return I18N[currentLang].algorithms[algoKey] || fallback || algoKey;
}

function profileLabel(profileKey) {
  return I18N[currentLang].profiles[profileKey] || profileKey;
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

  // Re-translate active panels without touching simulation state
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
      });
      highlightKpiWinners(runSummaries);
      timelineSlider.max = Math.max(0, msg.total_frames - 1);
      timelineSlider.value = 0;
      timelineSlider.disabled = false;
      playPauseBtn.disabled = false;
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
    panelNodes[winIdx].kpis[key].classList.add("winner");
  }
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
        <div class="kpi"><span class="kpi-label" data-kl="ttd">${t("kpiTtd")}</span><span class="kpi-val" data-k="ttd">-</span></div>
        <div class="kpi"><span class="kpi-label" data-kl="wt">${t("kpiWt")}</span><span class="kpi-val" data-k="wt">-</span></div>
        <div class="kpi"><span class="kpi-label" data-kl="p95">${t("kpiP95")}</span><span class="kpi-val" data-k="p95">-</span></div>
        <div class="kpi"><span class="kpi-label" data-kl="sp">${t("kpiSp")}</span><span class="kpi-val" data-k="sp">-</span></div>
        <div class="kpi"><span class="kpi-label" data-kl="stops">${t("kpiStops")}</span><span class="kpi-val" data-k="stops">-</span></div>
      </div>
    `;
    panelsGrid.appendChild(card);
    return {
      card,
      titleEl: card.querySelector(".panel-title"),
      stats: {
        wait: card.querySelector('[data-s="wait"]'),
        ride: card.querySelector('[data-s="ride"]'),
        done: card.querySelector('[data-s="done"]'),
      },
      kpiHeaderEl: card.querySelector(".kpi-header"),
      canvas: card.querySelector("canvas"),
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
    };
  });
}

function renderFrameMessage(msg) {
  if (!buildingMeta) return;
  isPlaying = Boolean(msg.playing);
  playPauseBtn.textContent = isPlaying ? t("pause") : t("play");
  timelineSlider.value = msg.frame_index;

  // Global clock advances with the longest-running panel (never freezes when panel 0 finishes)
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
    node.stats.done.textContent = panel.done
      ? t("doneAtFmt")(Number(panel.elapsed_sim_s))
      : t("statDone")(f.completed_count, f.total_requests);

    drawBuildingCanvas(node.canvas, buildingMeta, f);
  });
}

function drawBuildingCanvas(canvas, meta, frame) {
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

  const padTop = 26;
  const padBottom = 20;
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
  const carW = Math.min(52, Math.max(28, colW * 0.62));
  const carH = Math.max(14, rowH * 0.85);

  frame.cars.forEach((car, idx) => {
    const elevMeta = meta.elevators.find((e) => e.id === car.elevator_id);
    const cx = shaftAreaX + colW * (idx + 0.5);
    const color = carColors[car.elevator_id] || "#38bdf8";

    // Shaft background (subtle between min_floor and max_floor)
    const topY = yForFloor(elevMeta ? elevMeta.max_floor : maxF);
    const botY = yForFloor(elevMeta ? elevMeta.min_floor : minF);
    ctx.fillStyle = "rgba(30, 41, 59, 0.45)";
    ctx.fillRect(cx - carW / 2 - 4, topY - carH / 2, carW + 8, botY - topY + carH);

    // Subtle served-floor ticks (clearly shows express skip zones on zoned towers)
    if (elevMeta && Array.isArray(elevMeta.floors)) {
      ctx.strokeStyle = "rgba(148, 163, 184, 0.28)";
      ctx.lineWidth = 1;
      for (const sf of elevMeta.floors) {
        const sy = yForFloor(sf);
        ctx.beginPath();
        ctx.moveTo(cx - carW / 2 - 2, sy);
        ctx.lineTo(cx + carW / 2 + 2, sy);
        ctx.stroke();
      }
    }

    // Shaft header label
    ctx.fillStyle = color;
    ctx.textAlign = "center";
    ctx.font = "bold 11px ui-monospace, monospace";
    ctx.fillText(car.elevator_id, cx, 12);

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

    const doorsOpen =
      car.status === "BOARDING" ||
      car.status === "DOOR_OPENING" ||
      car.status === "DOOR_CLOSING";

    ctx.fillStyle = doorsOpen ? "#0f172a" : color;
    ctx.strokeStyle = color;
    ctx.lineWidth = 2;
    ctx.fillRect(x0, y0, carW, carH);
    ctx.strokeRect(x0, y0, carW, carH);

    // Load bar along bottom edge of car
    const fillRatio = Math.min(1, car.persons / Math.max(1, car.max_persons));
    ctx.fillStyle = fillRatio >= 0.9 ? "#f59e0b" : "#ffffff";
    ctx.fillRect(x0 + 2, y0 + carH - 4, (carW - 4) * fillRatio, 2.5);

    // Passenger count label inside car + direction arrow (▲ / ▼) when moving
    const dirArrow = car.velocity > 0.05 ? "▲" : car.velocity < -0.05 ? "▼" : "";
    ctx.fillStyle = doorsOpen ? color : "#0b1120";
    ctx.font = "bold 10px ui-monospace, monospace";
    ctx.textAlign = "center";
    ctx.fillText(dirArrow ? `${dirArrow}${car.persons}/${car.max_persons}` : `${car.persons}/${car.max_persons}`, cx, cy - 1);
  });
}

langToggleBtn.addEventListener("click", () => {
  currentLang = currentLang === "en" ? "he" : "en";
  localStorage.setItem("dds_lang", currentLang);
  applyLanguage();
});

runBtn.addEventListener("click", () => {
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
});

playPauseBtn.addEventListener("click", () => {
  sendCmd({ cmd: isPlaying ? "pause" : "play" });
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

applyLanguage();
loadOptions().then(connectWS);
