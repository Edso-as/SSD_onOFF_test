const statusPanel = document.getElementById("statusPanel");
const logBody = document.getElementById("logBody");
const testForm = document.getElementById("testForm");
const stopBtn = document.getElementById("stopBtn");
const refreshBtn = document.getElementById("refreshBtn");
const exportBtn = document.getElementById("exportBtn");
const phaseProgressFill = document.getElementById("phaseProgressFill");
const countdownText = document.getElementById("countdownText");
const overallText = document.getElementById("overallText");

function statCell(key, value) {
  return `
    <div class="stat">
      <div class="stat-key">${key}</div>
      <div class="stat-value">${value ?? "-"}</div>
    </div>
  `;
}

function formatTs(value) {
  if (!value) return "-";
  const d = new Date(value);
  return d.toLocaleString();
}

async function fetchJson(url, options = {}) {
  const resp = await fetch(url, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });

  if (!resp.ok) {
    const msg = await resp.text();
    throw new Error(msg || `HTTP ${resp.status}`);
  }
  return resp.json();
}

function collectFormData() {
  return {
    mode: document.getElementById("mode").value,
    cycle_count: Number(document.getElementById("cycle_count").value),
    on_duration_s: Number(document.getElementById("on_duration_s").value),
    off_duration_s: Number(document.getElementById("off_duration_s").value),
    tapo_ip: document.getElementById("tapo_ip").value.trim(),
    credentials_file: document.getElementById("credentials_file").value.trim() || "config/tapo_credentials.txt",
    verify_state: document.getElementById("verify_state").checked,
    command_retries: Number(document.getElementById("command_retries").value),
    command_timeout_s: Number(document.getElementById("command_timeout_s").value),
    local_shutdown_cmd: document.getElementById("local_shutdown_cmd").value.trim() || null,
    local_auto_startup: document.getElementById("local_auto_startup").checked,
    local_auto_resume: document.getElementById("local_auto_resume").checked,
  };
}

async function refreshStatus() {
  const data = await fetchJson("/api/status");
  const s = data.state;
  const cycleCount = Math.max(0, Number(s.cycle_count || 0));
  const currentCycle = Math.max(0, Number(s.current_cycle || 0));
  const phasePct = Math.max(0, Math.min(100, Number(s.phase_progress_pct || 0)));
  const overallPct = cycleCount > 0 ? Math.max(0, Math.min(100, (((Math.max(currentCycle, 1) - 1) + phasePct / 100) / cycleCount) * 100)) : 0;

  phaseProgressFill.style.width = `${phasePct.toFixed(1)}%`;
  countdownText.textContent = s.countdown_total_s > 0 ? `倒數：${s.countdown_remaining_s}s / ${s.countdown_total_s}s` : "倒數：-";
  overallText.textContent = `整體進度：${overallPct.toFixed(1)}%`;

  statusPanel.innerHTML = [
    statCell("Running", s.running),
    statCell("Run ID", s.run_id),
    statCell("Mode", s.mode),
    statCell("Phase", s.phase),
    statCell("Cycle", `${s.current_cycle} / ${s.cycle_count}`),
    statCell("Off Count", s.off_count),
    statCell("Started At", formatTs(s.started_at)),
    statCell("Ended At", formatTs(s.ended_at)),
    statCell("Last Error", s.last_error || "none"),
  ].join("");
}

async function refreshLogs() {
  const data = await fetchJson("/api/logs?limit=500");
  const rows = data.logs || [];

  logBody.innerHTML = rows
    .map(
      (log) => `
      <tr>
        <td>${formatTs(log.ts)}</td>
        <td>${log.cycle}</td>
        <td>${log.phase}</td>
        <td>${log.event}</td>
        <td>${log.off_count}</td>
        <td>${log.result}</td>
        <td>${log.detail ?? ""}</td>
      </tr>
    `
    )
    .join("");
}

async function refreshAll() {
  try {
    await Promise.all([refreshStatus(), refreshLogs()]);
  } catch (err) {
    console.error(err);
  }
}

testForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  try {
    const payload = collectFormData();
    await fetchJson("/api/start", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    await refreshAll();
  } catch (err) {
    alert(`Start failed: ${err.message}`);
  }
});

stopBtn.addEventListener("click", async () => {
  try {
    await fetchJson("/api/stop", { method: "POST" });
    await refreshAll();
  } catch (err) {
    alert(`Stop failed: ${err.message}`);
  }
});

exportBtn.addEventListener("click", () => {
  window.open("/api/report/latest", "_blank");
});

refreshBtn.addEventListener("click", refreshAll);

setInterval(refreshAll, 2000);
refreshAll();
