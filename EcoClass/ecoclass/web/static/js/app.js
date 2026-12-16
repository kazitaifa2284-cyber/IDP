(() => {
  const $ = (id) => document.getElementById(id);

  let settingsLoaded = false;
  let scenariosBuilt = false;
  let isSimMode = true;

  async function postJson(url, body = {}) {
    const res = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    return res.json();
  }

  function formatSeconds(sec) {
    const s = Math.max(0, Math.ceil(sec));
    const m = Math.floor(s / 60);
    const r = s % 60;
    return `${String(m).padStart(2, "0")}:${String(r).padStart(2, "0")}`;
  }

  function formatTime(isoStr) {
    if (!isoStr) return "--:--:--";
    try {
      return new Date(isoStr).toLocaleTimeString();
    } catch {
      return isoStr;
    }
  }

  function buildScenarios(scenarios) {
    if (scenariosBuilt || !scenarios) return;
    const container = $("scenarioButtons");
    container.innerHTML = "";
    Object.entries(scenarios).forEach(([key, info]) => {
      const btn = document.createElement("button");
      btn.className = "scenario-btn";
      btn.textContent = info.label;
      btn.title = info.description;
      btn.addEventListener("click", async () => {
        const res = await postJson("/api/sim/scenario", { scenario: key });
        if (res.sim_inputs) syncSimInputs(res.sim_inputs);
      });
      container.appendChild(btn);
    });
    scenariosBuilt = true;
  }

  function syncSimInputs(inputs) {
    if (!inputs) return;
    $("simPir").checked = Boolean(inputs.pir_raw);
    $("simDaylight").checked = Boolean(inputs.is_daylight);
    $("simTemp").value = inputs.temperature_c;
    $("simTempVal").textContent = `${Number(inputs.temperature_c).toFixed(1)}°C`;
    $("simAqi").value = inputs.air_quality_ppm;
    $("simAqiVal").textContent = `${Math.round(inputs.air_quality_ppm)} ppm`;
  }

  function renderStatus(data) {
    const snap = data.snapshot;
    const s = snap.sensors;
    const a = snap.actuators;
    const cfg = snap.settings;
    const e = snap.energy;

    isSimMode = Boolean(data.is_simulator);
    const modeBadge = $("modeBadge");
    if (isSimMode) {
      modeBadge.textContent = "LAPTOP SIMULATOR";
      modeBadge.className = "badge badge-sim";
      $("simulatorSection").classList.remove("hidden");
      buildScenarios(data.scenarios);
      if (!settingsLoaded && data.sim_inputs) syncSimInputs(data.sim_inputs);
    } else {
      modeBadge.textContent = "RASPBERRY PI 4 LIVE";
      modeBadge.className = "badge badge-pi";
      $("simulatorSection").classList.add("hidden");
    }

    // Mode toggle & manual panel
    $("btnAutoMode").classList.toggle("active", cfg.auto_mode);
    $("btnManualMode").classList.toggle("active", !cfg.auto_mode);
    $("manualPanel").classList.toggle("hidden", cfg.auto_mode);

    // Emergency banner
    if (snap.emergency_active) {
      $("emergencyBanner").classList.remove("hidden");
      $("emergencySinceText").textContent = `Since ${formatTime(snap.emergency_since)}`;
    } else {
      $("emergencyBanner").classList.add("hidden");
    }

    // Decision bar
    $("statusReason").textContent = snap.status_reason;
    $("lastUpdated").textContent = formatTime(snap.timestamp);

    // Occupancy + 3-reading debounce
    const occEl = $("occupancyState");
    occEl.textContent = snap.occupied ? "OCCUPIED" : "VACANT";
    occEl.style.color = snap.occupied ? "#10b981" : "#94a3b8";

    const req = cfg.pir_debounce_readings || 3;
    const cnt = snap.pir_debounce_count || 0;
    const dotsHtml = Array.from({ length: req }, (_, i) =>
      `<span class="dot ${i < cnt ? "filled" : ""}"></span>`
    ).join("");
    $("debounceDots").innerHTML = dotsHtml;
    $("debounceText").textContent = `${cnt}/${req}`;

    if (snap.occupied && !s.pir_raw && snap.shutdown_remaining_sec > 0) {
      $("shutdownTimer").textContent = `${formatSeconds(snap.shutdown_remaining_sec)} remaining`;
    } else if (snap.occupied) {
      $("shutdownTimer").textContent = `Active (${formatSeconds(cfg.auto_shutdown_timeout_sec)} timeout)`;
    } else {
      $("shutdownTimer").textContent = "Idle (All loads OFF)";
    }

    // LDR Daylight
    const ldrEl = $("daylightState");
    ldrEl.textContent = s.is_daylight ? "DAYLIGHT" : "LOW LIGHT";
    ldrEl.style.color = s.is_daylight ? "#f59e0b" : "#38bdf8";
    $("daylightSub").textContent = s.is_daylight
      ? "Natural daylight sufficient — Lights kept OFF"
      : "Ambient light low — Lights enabled when occupied";

    // DHT Temperature & Humidity
    $("tempValue").textContent = `${Number(s.temperature_c).toFixed(1)}°C`;
    $("humValue").textContent = `${Number(s.humidity_pct).toFixed(0)}% RH`;
    $("dhtHealth").textContent = `${s.dht_ok ? "Sensor OK" : "Cached fallback"} • Cal Offset: ${Number(cfg.temp_calibration_offset_c).toFixed(1)}°C`;

    // MQ-135 Air Quality
    $("aqiPpm").textContent = `${Math.round(s.air_quality_ppm)} ppm`;
    const badge = $("aqiBadge");
    badge.textContent = s.air_quality_status;
    badge.className = `status-pill pill-${s.air_quality_status.toLowerCase()}`;
    $("mqVoltageInfo").textContent = `ADC: ${Number(s.mq135_adc_voltage).toFixed(2)}V → MQ-135: ${Number(s.mq135_sensor_voltage).toFixed(2)}V (10k/20k)`;

    // Actuators
    $("actLight").classList.toggle("active-on", a.light_on);
    $("actLightText").textContent = a.light_on ? "ON" : "OFF";

    $("actFan").classList.toggle("active-on", a.fan_pwm_pct > 0);
    $("actFanText").textContent = `${a.fan_pwm_pct}% PWM`;
    $("fanPwmFill").style.width = `${a.fan_pwm_pct}%`;
    const fanSpin = $("fanSpinner");
    fanSpin.className = "actuator-icon fan-icon";
    if (a.fan_pwm_pct >= 90) fanSpin.classList.add("spin-high");
    else if (a.fan_pwm_pct >= 60) fanSpin.classList.add("spin-med");
    else if (a.fan_pwm_pct > 0) fanSpin.classList.add("spin-low");

    $("actExhaust").classList.toggle("active-on", a.exhaust_on);
    $("actExhaustText").textContent = a.exhaust_on ? "ON" : "OFF";
    const exhSpin = $("exhaustSpinner");
    exhSpin.className = a.exhaust_on ? "actuator-icon fan-icon spin-med" : "actuator-icon fan-icon";

    $("actEmergency").classList.toggle("active-alert", snap.emergency_active);
    $("actEmergencyText").textContent = snap.emergency_active
      ? (a.buzzer_on ? "ALARMING!" : "LED ACTIVE")
      : "IDLE";

    // Energy
    $("currentWatts").textContent = `${Math.round(e.current_watts)} W`;
    $("savingsPct").textContent = `${Number(e.savings_pct).toFixed(0)}%`;
    $("savedWatts").textContent = `${Math.round(e.saved_watts)} W saved`;
    $("savedWh").textContent = `${Number(e.total_saved_wh).toFixed(3)} Wh`;
    $("savedBdt").textContent = `≈ ৳${Number(e.estimated_saved_bdt).toFixed(4)}`;

    // Populate settings inputs once on initial load
    if (!settingsLoaded) {
      $("setTimeout").value = cfg.auto_shutdown_timeout_sec;
      $("setDebounce").value = cfg.pir_debounce_readings;
      $("setTempLow").value = cfg.temp_fan_low_c;
      $("setTempMed").value = cfg.temp_fan_med_c;
      $("setTempHigh").value = cfg.temp_fan_high_c;
      $("setExhaustTemp").value = cfg.exhaust_temp_threshold_c;
      $("setExhaustAqi").value = cfg.exhaust_aqi_ppm_threshold;
      $("setCalOffset").value = cfg.temp_calibration_offset_c;
      $("manualLight").checked = cfg.manual_light_on;
      $("manualExhaust").checked = cfg.manual_exhaust_on;
      $("manualFan").value = cfg.manual_fan_pwm_pct;
      $("manualFanVal").textContent = `${cfg.manual_fan_pwm_pct}%`;
      settingsLoaded = true;
    }
  }

  function renderEvents(events) {
    const box = $("eventLog");
    if (!events || events.length === 0) {
      box.innerHTML = `<div class="event-item">No events recorded yet.</div>`;
      return;
    }
    box.innerHTML = events
      .slice(0, 25)
      .map(
        (ev) => `
        <div class="event-item level-${ev.level}">
          <div class="event-meta">${formatTime(ev.timestamp)} • [${ev.level}] ${ev.event_type}</div>
          <div>${ev.message}</div>
        </div>`
      )
      .join("");
  }

  function drawChart(rows) {
    const canvas = $("telemetryChart");
    const ctx = canvas.getContext("2d");
    const w = canvas.width;
    const h = canvas.height;
    ctx.clearRect(0, 0, w, h);

    // Subtle gridlines (0..100 scale)
    ctx.strokeStyle = "#1e2d4d";
    ctx.lineWidth = 1;
    for (let i = 0; i <= 4; i++) {
      const y = 12 + ((h - 24) * i) / 4;
      ctx.beginPath();
      ctx.moveTo(0, y);
      ctx.lineTo(w, y);
      ctx.stroke();
    }

    if (!rows || rows.length < 2) {
      ctx.fillStyle = "#8ea1c2";
      ctx.font = "12px Segoe UI";
      ctx.fillText("Collecting live telemetry samples...", 16, h / 2);
      return;
    }

    const plotSeries = (values, color, maxVal) => {
      ctx.strokeStyle = color;
      ctx.lineWidth = 2;
      ctx.beginPath();
      values.forEach((v, idx) => {
        const x = (idx / (values.length - 1)) * (w - 16) + 8;
        const norm = Math.max(0, Math.min(1, v / maxVal));
        const y = h - 12 - norm * (h - 24);
        if (idx === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      });
      ctx.stroke();
    };

    plotSeries(rows.map((r) => r.temperature_c), "#f59e0b", 50);
    plotSeries(rows.map((r) => r.fan_pwm_pct), "#38bdf8", 100);
    plotSeries(rows.map((r) => r.air_quality_ppm / 20), "#c084fc", 100);
    plotSeries(
      rows.map((r) => (r.saved_watts / 275) * 100),
      "#10b981",
      100
    );
  }

  async function refresh() {
    try {
      const [statusRes, histRes] = await Promise.all([
        fetch("/api/status").then((r) => r.json()),
        fetch("/api/history?limit=45").then((r) => r.json()),
      ]);
      renderStatus(statusRes);
      renderEvents(histRes.events);
      drawChart(histRes.telemetry);
    } catch (err) {
      console.error("Dashboard poll error:", err);
    }
  }

  // Event bindings
  $("btnAutoMode").addEventListener("click", () => postJson("/api/settings", { auto_mode: true }).then(refresh));
  $("btnManualMode").addEventListener("click", () => postJson("/api/settings", { auto_mode: false }).then(refresh));
  $("btnEmergencyTrigger").addEventListener("click", () => postJson("/api/emergency/trigger").then(refresh));
  $("btnResetEmergencyBanner").addEventListener("click", () => postJson("/api/emergency/reset").then(refresh));
  $("btnResetEnergy").addEventListener("click", () => postJson("/api/energy/reset").then(refresh));

  $("btnInjectGlitch").addEventListener("click", () => postJson("/api/sim/glitch", { ticks: 1 }));

  // Simulator controls
  $("simPir").addEventListener("change", (e) => postJson("/api/sim/inputs", { pir_raw: e.target.checked }));
  $("simDaylight").addEventListener("change", (e) => postJson("/api/sim/inputs", { is_daylight: e.target.checked }));
  $("simTemp").addEventListener("input", (e) => {
    $("simTempVal").textContent = `${Number(e.target.value).toFixed(1)}°C`;
    postJson("/api/sim/inputs", { temperature_c: Number(e.target.value) });
  });
  $("simAqi").addEventListener("input", (e) => {
    $("simAqiVal").textContent = `${Math.round(e.target.value)} ppm`;
    postJson("/api/sim/inputs", { air_quality_ppm: Number(e.target.value) });
  });

  // Manual controls
  $("manualLight").addEventListener("change", (e) => postJson("/api/settings", { manual_light_on: e.target.checked }).then(refresh));
  $("manualExhaust").addEventListener("change", (e) => postJson("/api/settings", { manual_exhaust_on: e.target.checked }).then(refresh));
  $("manualFan").addEventListener("input", (e) => {
    $("manualFanVal").textContent = `${e.target.value}%`;
    postJson("/api/settings", { manual_fan_pwm_pct: Number(e.target.value) });
  });

  // Quick timeout chips
  document.querySelectorAll(".chip-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      $("setTimeout").value = btn.dataset.timeout;
    });
  });

  // Save Settings
  $("btnSaveSettings").addEventListener("click", async () => {
    await postJson("/api/settings", {
      auto_shutdown_timeout_sec: Number($("setTimeout").value),
      pir_debounce_readings: Number($("setDebounce").value),
      temp_fan_low_c: Number($("setTempLow").value),
      temp_fan_med_c: Number($("setTempMed").value),
      temp_fan_high_c: Number($("setTempHigh").value),
      exhaust_temp_threshold_c: Number($("setExhaustTemp").value),
      exhaust_aqi_ppm_threshold: Number($("setExhaustAqi").value),
      temp_calibration_offset_c: Number($("setCalOffset").value),
    });
    await refresh();
  });

  refresh();
  setInterval(refresh, 1000);
})();
