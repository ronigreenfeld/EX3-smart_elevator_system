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

let ws = null;
let buildingMeta = null;
let runSummaries = [];
let carColors = {};
let isPlaying = false;
let panelNodes = [];

const cfgSelect = document.getElementById("cfgSelect");
const profileSelect = document.getElementById("profileSelect");
const durationInput = document.getElementById("durationInput");
const algoASelect = document.getElementById("algoASelect");
const algoBSelect = document.getElementById("algoBSelect");
const runBtn = document.getElementById("runBtn");
const playPauseBtn = document.getElementById("playPauseBtn");
const stepBtn = document.getElementById("stepBtn");
const resetBtn = document.getElementById("resetBtn");
const timelineSlider = document.getElementById("timelineSlider");
const clockLabel = document.getElementById("clockLabel");
const speedSelect = document.getElementById("speedSelect");
const connBadge = document.getElementById("connBadge");
const panelsGrid = document.getElementById("panelsGrid");

function sendCmd(payload) {
  if (ws && ws.readyState === WebSocket.OPEN) {
    ws.send(JSON.stringify(payload));
  }
}

async function loadOptions() {
  const res = await fetch("/api/configs");
  const data = await res.json();

  cfgSelect.innerHTML = data.configs
    .map((c) => `<option value="${c}">${c}</option>`)
    .join("");

  profileSelect.innerHTML = data.profiles
    .map((p) => `<option value="${p}">${p}</option>`)
    .join("");
  profileSelect.value = "up_peak";

  const algoEntries = Object.entries(data.algorithms);
  algoASelect.innerHTML = algoEntries
    .map(([k, v]) => `<option value="${k}">${v}</option>`)
    .join("");
  algoASelect.value = "mct_dds";

  algoBSelect.innerHTML =
    `<option value="">None (Single View)</option>` +
    algoEntries.map(([k, v]) => `<option value="${k}">${v}</option>`).join("");
  algoBSelect.value = "scan";
}

function connectWS() {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  ws = new WebSocket(`${proto}://${location.host}/ws/simulate`);

  ws.onopen = () => {
    connBadge.textContent = "Connected";
    connBadge.classList.add("ok");
  };

  ws.onclose = () => {
    connBadge.textContent = "Disconnected";
    connBadge.classList.remove("ok");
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
      });
      timelineSlider.max = Math.max(0, msg.total_frames - 1);
      timelineSlider.value = 0;
      timelineSlider.disabled = false;
      playPauseBtn.disabled = false;
      stepBtn.disabled = false;
      resetBtn.disabled = false;
    } else if (msg.type === "frame") {
      renderFrameMessage(msg);
    } else if (msg.type === "error") {
      alert(`Simulation error: ${msg.message}`);
    }
  };
}

function ensurePanels(panels) {
  if (panelNodes.length === panels.length) {
    panels.forEach((p, idx) => {
      panelNodes[idx].titleEl.textContent = `${p.label}`;
    });
    return;
  }

  panelsGrid.innerHTML = "";
  panelNodes = panels.map((p) => {
    const card = document.createElement("div");
    card.className = "sim-panel";
    card.innerHTML = `
      <div class="panel-header">
        <span class="panel-title">${p.label}</span>
        <span class="panel-status mono">0 / 0 done</span>
      </div>
      <div class="canvas-wrap">
        <canvas></canvas>
      </div>
      <div class="kpi-header">Final Run Summary</div>
      <div class="kpi-strip">
        <div class="kpi"><span class="kpi-label">Avg TTD</span><span class="kpi-val" data-k="ttd">-</span></div>
        <div class="kpi"><span class="kpi-label">Avg WT</span><span class="kpi-val" data-k="wt">-</span></div>
        <div class="kpi"><span class="kpi-label">P95 WT</span><span class="kpi-val" data-k="p95">-</span></div>
        <div class="kpi"><span class="kpi-label">Stops/Pax</span><span class="kpi-val" data-k="sp">-</span></div>
        <div class="kpi"><span class="kpi-label">Total Stops</span><span class="kpi-val" data-k="stops">-</span></div>
      </div>
    `;
    panelsGrid.appendChild(card);
    return {
      card,
      titleEl: card.querySelector(".panel-title"),
      statusEl: card.querySelector(".panel-status"),
      canvas: card.querySelector("canvas"),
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
  playPauseBtn.textContent = isPlaying ? "Pause" : "Play";
  timelineSlider.value = msg.frame_index;

  // Global clock advances with the longest-running panel (never freezes when panel 0 finishes)
  clockLabel.textContent = `t = ${Number(msg.sim_time_s || 0).toFixed(1)}s`;

  ensurePanels(msg.panels);

  msg.panels.forEach((panel, idx) => {
    const node = panelNodes[idx];
    const f = panel.frame;
    node.statusEl.textContent = panel.done
      ? `Done @ ${Number(panel.elapsed_sim_s).toFixed(1)}s (${f.completed_count}/${f.total_requests})`
      : `${f.completed_count} / ${f.total_requests} completed`;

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

    // Passenger count label inside car
    ctx.fillStyle = doorsOpen ? color : "#0b1120";
    ctx.font = "bold 10px ui-monospace, monospace";
    ctx.textAlign = "center";
    ctx.fillText(`${car.persons}/${car.max_persons}`, cx, cy - 1);
  });
}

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
    rate_per_min: 24,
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

loadOptions().then(connectWS);
