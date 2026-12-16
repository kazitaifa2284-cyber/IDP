(() => {
  const $ = (id) => document.getElementById(id);
  const STORAGE_KEY = "ecoclass_live_state_v1";

  // Hardware & Energy Constants (mirrors ecoclass/config.py)
  const HW = {
    R1: 10000,
    R2: 20000,
    V_SUPPLY: 5.0,
    RL_KOHM: 10.0,
    R0_KOHM: 76.63,
    LIGHT_W: 80.0,
    FAN_MAX_W: 150.0,
    EXHAUST_W: 45.0,
    BASELINE_W: 275.0,
    TARIFF_BDT: 8.5,
    HAZARD_PPM: 1500.0,
  };

  const SCENARIOS = {
    empty_room: {
      label: "Empty Classroom (Idle)",
      description: "No students detected; daylight off; comfortable 25°C; clean air.",
      pir_raw: false, is_daylight: false, temperature_c: 25.0, humidity_pct: 55.0, air_quality_ppm: 430.0, emergency: false,
    },
    sunny_morning: {
      label: "Sunny Morning Lecture",
      description: "Students present, bright daylight keeps lights OFF, mild 25.5°C -> Low fan (40%).",
      pir_raw: true, is_daylight: true, temperature_c: 25.5, humidity_pct: 52.0, air_quality_ppm: 520.0, emergency: false,
    },
    cloudy_afternoon: {
      label: "Cloudy Afternoon Class",
      description: "Students present, low daylight turns lights ON, warm 28.5°C -> Medium fan (70%).",
      pir_raw: true, is_daylight: false, temperature_c: 28.5, humidity_pct: 64.0, air_quality_ppm: 760.0, emergency: false,
    },
    hot_crowded_stuffy: {
      label: "Hot & Stuffy Classroom",
      description: "High heat (32.5°C) + high CO2-eq (1280 ppm) -> Lights ON, Fan 100%, Exhaust ON.",
      pir_raw: true, is_daylight: false, temperature_c: 32.5, humidity_pct: 74.0, air_quality_ppm: 1280.0, emergency: false,
    },
    poor_air_mild_temp: {
      label: "Cool Room, Poor Air Quality",
      description: "Mild 23.5°C (Main fan OFF), but MQ-135 detects 1350 ppm -> Exhaust ON for ventilation.",
      pir_raw: true, is_daylight: true, temperature_c: 23.5, humidity_pct: 58.0, air_quality_ppm: 1350.0, emergency: false,
    },
    teacher_emergency: {
      label: "Teacher Emergency Alert",
      description: "Emergency button pressed -> Buzzer + Red LED alarm latched immediately.",
      pir_raw: true, is_daylight: false, temperature_c: 27.5, humidity_pct: 60.0, air_quality_ppm: 600.0, emergency: true,
    },
  };

  // Default state
  let state = {
    inputs: {
      pir_raw: false,
      is_daylight: true,
      temperature_c: 26.0,
      humidity_pct: 56.0,
      air_quality_ppm: 480.0,
      glitch_ticks: 0,
    },
    settings: {
      auto_mode: true,
      pir_debounce_readings: 3,
      auto_shutdown_timeout_sec: 15,
      temp_fan_low_c: 24.0,
      temp_fan_med_c: 27.0,
      temp_fan_high_c: 30.0,
      exhaust_temp_threshold_c: 30.0,
      exhaust_aqi_ppm_threshold: 1000.0,
      temp_calibration_offset_c: 0.0,
      manual_light_on: false,
      manual_fan_pwm_pct: 0,
      manual_exhaust_on: false,
    },
    runtime: {
      occupied: false,
      pir_debounce_count: 0,
      vacant_seconds: 0,
      shutdown_remaining_sec: 0,
      emergency_active: false,
      emergency_since: null,
      emergency_pulse_tick: 0,
      prev_light_on: false,
      prev_fan_pwm: 0,
      prev_exhaust_on: false,
      tick_count: 0,
    },
    energy: {
      total_consumed_wh: 0,
      total_saved_wh: 0,
      runtime_seconds: 0,
    },
    telemetry: [],
    events: [],
  };

  function loadPersisted() {
    try {
      const raw = localStorage.getItem(STORAGE_KEY);
      if (!raw) return;
      const saved = JSON.parse(raw);
      if (saved.settings) Object.assign(state.settings, saved.settings);
      if (saved.energy) Object.assign(state.energy, saved.energy);
      if (Array.isArray(saved.telemetry)) state.telemetry = saved.telemetry.slice(-60);
      if (Array.isArray(saved.events)) state.events = saved.events.slice(0, 60);
    } catch {
      // Ignore storage errors
    }
  }

  function savePersisted() {
    try {
      localStorage.setItem(
        STORAGE_KEY,
        JSON.stringify({
          settings: state.settings,
          energy: state.energy,
          telemetry: state.telemetry.slice(-60),
          events: state.events.slice(0, 60),
        })
      );
    } catch {
      // Ignore storage quota errors
    }
  }

  function logEvent(eventType, message, level = "INFO") {
    state.events.unshift({
      timestamp: new Date().toISOString(),
      level,
      event_type: eventType,
      message,
    });
    if (state.events.length > 60) state.events.pop();
  }

  // MQ-135 + 10k/20k Divider + ADS1115 Math (mirrors air_quality.py)
  function ppmToSensorVoltage(targetPpm) {
    const ppm = Math.max(350, Math.min(5000, targetPpm));
    const ratio = Math.pow(ppm / 116.6020682, -1.0 / 2.769034857);
    const rs = ratio * HW.R0_KOHM;
    const vOut = (HW.V_SUPPLY * HW.RL_KOHM) / (rs + HW.RL_KOHM);
    return Math.max(0.05, Math.min(HW.V_SUPPLY - 0.05, vOut));
  }

  function sensorVoltageToAdcVoltage(sensorV) {
    return Math.max(0, sensorV) * (HW.R2 / (HW.R1 + HW.R2));
  }

  function adcVoltageToSensorVoltage(adcV) {
    return Math.min(HW.V_SUPPLY, Math.max(0, adcV) * ((HW.R1 + HW.R2) / HW.R2));
  }

  function classifyAirQuality(ppm) {
    if (ppm < 700) return "Good";
    if (ppm < 1000) return "Moderate";
    if (ppm < 1500) return "Poor";
    return "Hazardous";
  }

  function voltageToPpmAndStatus(sensorV) {
    const vOut = Math.max(0.05, Math.min(sensorV, HW.V_SUPPLY - 0.05));
    const rs = (HW.RL_KOHM * (HW.V_SUPPLY - vOut)) / vOut;
    const ratio = Math.max(0.01, rs / HW.R0_KOHM);
    const rawPpm = 116.6020682 * Math.pow(ratio, -2.769034857);
    const ppm = Math.max(350, Math.min(5000, Math.round(rawPpm * 10) / 10));
    return { ppm, status: classifyAirQuality(ppm) };
  }

  function computeFanPwm(tempC, occupied) {
    if (!occupied) return 0;
    if (tempC >= state.settings.temp_fan_high_c) return 100;
    if (tempC >= state.settings.temp_fan_med_c) return 70;
    if (tempC >= state.settings.temp_fan_low_c) return 40;
    return 0;
  }

  function step() {
    const rt = state.runtime;
    const cfg = state.settings;
    const inp = state.inputs;
    rt.tick_count += 1;

    // 1. Read simulated sensors (with PIR glitch injection)
    let pirVal = inp.pir_raw;
    if (inp.glitch_ticks > 0) {
      pirVal = true;
      inp.glitch_ticks -= 1;
    }

    const expectedV = ppmToSensorVoltage(inp.air_quality_ppm);
    const adcV = sensorVoltageToAdcVoltage(expectedV);
    const sensorV = adcVoltageToSensorVoltage(adcV);
    const { ppm, status: aqiStatus } = voltageToPpmAndStatus(sensorV);
    const tempC = Math.round((inp.temperature_c + cfg.temp_calibration_offset_c) * 100) / 100;

    // 2. PIR 3-reading debounce
    const reqReads = Math.max(1, cfg.pir_debounce_readings);
    if (pirVal) {
      rt.pir_debounce_count = Math.min(reqReads, rt.pir_debounce_count + 1);
      if (rt.pir_debounce_count >= reqReads) {
        if (!rt.occupied) {
          rt.occupied = true;
          logEvent("OCCUPANCY_CONFIRMED", `Human presence confirmed after ${reqReads} consecutive PIR readings.`);
        }
        rt.vacant_seconds = 0;
        rt.shutdown_remaining_sec = cfg.auto_shutdown_timeout_sec;
      }
    } else {
      if (rt.pir_debounce_count > 0 && rt.pir_debounce_count < reqReads) {
        logEvent(
          "PIR_GLITCH_FILTERED",
          `Ignored brief PIR pulse (${rt.pir_debounce_count}/${reqReads} readings) — debounce protected.`,
          "WARNING"
        );
      }
      rt.pir_debounce_count = 0;
    }

    // 3. Auto-shutdown countdown when vacant
    if (rt.occupied && !pirVal) {
      rt.vacant_seconds += 1;
      const rem = cfg.auto_shutdown_timeout_sec - rt.vacant_seconds;
      if (rem <= 0) {
        rt.occupied = false;
        rt.vacant_seconds = cfg.auto_shutdown_timeout_sec;
        rt.shutdown_remaining_sec = 0;
        logEvent(
          "AUTO_SHUTDOWN_TRIGGERED",
          `Classroom vacant for ${cfg.auto_shutdown_timeout_sec}s — all loads automatically shut down.`
        );
      } else {
        rt.shutdown_remaining_sec = rem;
      }
    } else if (!rt.occupied) {
      rt.shutdown_remaining_sec = 0;
    }

    // 4. Actuator decision logic
    let lightOn = false;
    let fanPwm = 0;
    let exhaustOn = false;
    const reasons = [];

    if (cfg.auto_mode) {
      if (rt.occupied && !inp.is_daylight) {
        lightOn = true;
        reasons.push("Lights ON (occupied, low daylight)");
      } else if (rt.occupied && inp.is_daylight) {
        lightOn = false;
        reasons.push("Lights OFF (sufficient daylight saved energy)");
      } else {
        lightOn = false;
        reasons.push("Room vacant — Lights OFF");
      }

      fanPwm = computeFanPwm(tempC, rt.occupied);
      if (rt.occupied) reasons.push(`Fan ${fanPwm}% (${tempC.toFixed(1)}°C)`);

      const hotOccupied = rt.occupied && tempC >= cfg.exhaust_temp_threshold_c;
      const poorAirOccupied = rt.occupied && ppm >= cfg.exhaust_aqi_ppm_threshold;
      const hazardPurge = ppm >= HW.HAZARD_PPM;
      exhaustOn = hotOccupied || poorAirOccupied || hazardPurge;

      if (hazardPurge && !rt.occupied) reasons.push(`Exhaust PURGE ON (Hazardous air ${Math.round(ppm)} ppm)`);
      else if (poorAirOccupied) reasons.push(`Exhaust ON (MQ-135 ${Math.round(ppm)} ppm)`);
      else if (hotOccupied) reasons.push(`Exhaust ON (Temp ${tempC.toFixed(1)}°C)`);
    } else {
      lightOn = Boolean(cfg.manual_light_on);
      fanPwm = Number(cfg.manual_fan_pwm_pct);
      exhaustOn = Boolean(cfg.manual_exhaust_on);
      reasons.push(`Manual Override (Light=${lightOn ? "ON" : "OFF"}, Fan=${fanPwm}%, Exhaust=${exhaustOn ? "ON" : "OFF"})`);
    }

    // 5. Emergency Buzzer & Red LED
    let buzzerOn = false;
    let emergencyLedOn = false;
    if (rt.emergency_active) {
      emergencyLedOn = true;
      buzzerOn = rt.emergency_pulse_tick % 2 === 0;
      rt.emergency_pulse_tick += 1;
      reasons.unshift("EMERGENCY ALERT ACTIVE");
    }

    // Edge event logs
    if (lightOn !== rt.prev_light_on) {
      const extra = !lightOn && rt.occupied && inp.is_daylight ? " (daylight detected)" : "";
      logEvent("LIGHT_STATE_CHANGE", `Classroom Light turned ${lightOn ? "ON" : "OFF"}${extra}.`);
      rt.prev_light_on = lightOn;
    }
    if (fanPwm !== rt.prev_fan_pwm) {
      logEvent("FAN_SPEED_CHANGE", `Main DC Fan PWM adjusted from ${rt.prev_fan_pwm}% to ${fanPwm}% (Temp=${tempC.toFixed(1)}°C).`);
      rt.prev_fan_pwm = fanPwm;
    }
    if (exhaustOn !== rt.prev_exhaust_on) {
      logEvent("EXHAUST_STATE_CHANGE", `Exhaust Fan turned ${exhaustOn ? "ON" : "OFF"} (Temp=${tempC.toFixed(1)}°C, Air=${Math.round(ppm)} ppm [${aqiStatus}]).`);
      rt.prev_exhaust_on = exhaustOn;
    }

    // 6. Energy Accounting
    let currentWatts = 0;
    if (lightOn) currentWatts += HW.LIGHT_W;
    if (fanPwm > 0) currentWatts += HW.FAN_MAX_W * (fanPwm / 100);
    if (exhaustOn) currentWatts += HW.EXHAUST_W;
    const savedWatts = Math.max(0, HW.BASELINE_W - currentWatts);
    const savingsPct = (savedWatts / HW.BASELINE_W) * 100;

    state.energy.total_consumed_wh += currentWatts / 3600;
    state.energy.total_saved_wh += savedWatts / 3600;
    state.energy.runtime_seconds += 1;
    const savedBdt = (state.energy.total_saved_wh / 1000) * HW.TARIFF_BDT;

    const nowIso = new Date().toISOString();
    if (rt.tick_count % 2 === 0 || state.telemetry.length < 2) {
      state.telemetry.push({
        timestamp: nowIso,
        occupied: rt.occupied ? 1 : 0,
        is_daylight: inp.is_daylight ? 1 : 0,
        temperature_c: tempC,
        humidity_pct: inp.humidity_pct,
        mq135_adc_voltage: Number(adcV.toFixed(4)),
        mq135_sensor_voltage: Number(sensorV.toFixed(4)),
        air_quality_ppm: ppm,
        air_quality_status: aqiStatus,
        light_on: lightOn ? 1 : 0,
        fan_pwm_pct: fanPwm,
        exhaust_on: exhaustOn ? 1 : 0,
        emergency_active: rt.emergency_active ? 1 : 0,
        current_watts: Number(currentWatts.toFixed(2)),
        saved_watts: Number(savedWatts.toFixed(2)),
        total_saved_wh: Number(state.energy.total_saved_wh.toFixed(4)),
      });
      if (state.telemetry.length > 60) state.telemetry.shift();
      savePersisted();
    }

    render({
      timestamp: nowIso,
      pir_raw: pirVal,
      is_daylight: inp.is_daylight,
      temperature_c: tempC,
      humidity_pct: inp.humidity_pct,
      adcV,
      sensorV,
      ppm,
      aqiStatus,
      lightOn,
      fanPwm,
      exhaustOn,
      buzzerOn,
      emergencyLedOn,
      currentWatts,
      savedWatts,
      savingsPct,
      savedBdt,
      reason: reasons.join(" | "),
    });
  }

  function formatSeconds(sec) {
    const s = Math.max(0, Math.ceil(sec));
    return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
  }

  function formatTime(isoStr) {
    if (!isoStr) return "--:--:--";
    try { return new Date(isoStr).toLocaleTimeString(); } catch { return isoStr; }
  }

  function render(d) {
    const rt = state.runtime;
    const cfg = state.settings;

    $("btnAutoMode").classList.toggle("active", cfg.auto_mode);
    $("btnManualMode").classList.toggle("active", !cfg.auto_mode);
    $("manualPanel").classList.toggle("hidden", cfg.auto_mode);

    if (rt.emergency_active) {
      $("emergencyBanner").classList.remove("hidden");
      $("emergencySinceText").textContent = `Since ${formatTime(rt.emergency_since)}`;
    } else {
      $("emergencyBanner").classList.add("hidden");
    }

    $("statusReason").textContent = d.reason;
    $("lastUpdated").textContent = formatTime(d.timestamp);

    const occEl = $("occupancyState");
    occEl.textContent = rt.occupied ? "OCCUPIED" : "VACANT";
    occEl.style.color = rt.occupied ? "#10b981" : "#94a3b8";

    const req = cfg.pir_debounce_readings;
    $("debounceDots").innerHTML = Array.from({ length: req }, (_, i) =>
      `<span class="dot ${i < rt.pir_debounce_count ? "filled" : ""}"></span>`
    ).join("");
    $("debounceText").textContent = `${rt.pir_debounce_count}/${req}`;

    if (rt.occupied && !d.pir_raw && rt.shutdown_remaining_sec > 0) {
      $("shutdownTimer").textContent = `${formatSeconds(rt.shutdown_remaining_sec)} remaining`;
    } else if (rt.occupied) {
      $("shutdownTimer").textContent = `Active (${formatSeconds(cfg.auto_shutdown_timeout_sec)} timeout)`;
    } else {
      $("shutdownTimer").textContent = "Idle (All loads OFF)";
    }

    const ldrEl = $("daylightState");
    ldrEl.textContent = d.is_daylight ? "DAYLIGHT" : "LOW LIGHT";
    ldrEl.style.color = d.is_daylight ? "#f59e0b" : "#38bdf8";
    $("daylightSub").textContent = d.is_daylight
      ? "Natural daylight sufficient — Lights kept OFF"
      : "Ambient light low — Lights enabled when occupied";

    $("tempValue").textContent = `${d.temperature_c.toFixed(1)}°C`;
    $("humValue").textContent = `${Math.round(d.humidity_pct)}% RH`;
    $("dhtHealth").textContent = `Sensor OK • Cal Offset: ${Number(cfg.temp_calibration_offset_c).toFixed(1)}°C`;

    $("aqiPpm").textContent = `${Math.round(d.ppm)} ppm`;
    const badge = $("aqiBadge");
    badge.textContent = d.aqiStatus;
    badge.className = `status-pill pill-${d.aqiStatus.toLowerCase()}`;
    $("mqVoltageInfo").textContent = `ADC: ${d.adcV.toFixed(2)}V → MQ-135: ${d.sensorV.toFixed(2)}V (10k/20k)`;

    $("actLight").classList.toggle("active-on", d.lightOn);
    $("actLightText").textContent = d.lightOn ? "ON" : "OFF";

    $("actFan").classList.toggle("active-on", d.fanPwm > 0);
    $("actFanText").textContent = `${d.fanPwm}% PWM`;
    $("fanPwmFill").style.width = `${d.fanPwm}%`;
    const fanSpin = $("fanSpinner");
    fanSpin.className = "actuator-icon fan-icon";
    if (d.fanPwm >= 90) fanSpin.classList.add("spin-high");
    else if (d.fanPwm >= 60) fanSpin.classList.add("spin-med");
    else if (d.fanPwm > 0) fanSpin.classList.add("spin-low");

    $("actExhaust").classList.toggle("active-on", d.exhaustOn);
    $("actExhaustText").textContent = d.exhaustOn ? "ON" : "OFF";
    $("exhaustSpinner").className = d.exhaustOn ? "actuator-icon fan-icon spin-med" : "actuator-icon fan-icon";

    $("actEmergency").classList.toggle("active-alert", rt.emergency_active);
    $("actEmergencyText").textContent = rt.emergency_active ? (d.buzzerOn ? "ALARMING!" : "LED ACTIVE") : "IDLE";

    $("currentWatts").textContent = `${Math.round(d.currentWatts)} W`;
    $("savingsPct").textContent = `${Math.round(d.savingsPct)}%`;
    $("savedWatts").textContent = `${Math.round(d.savedWatts)} W saved`;
    $("savedWh").textContent = `${state.energy.total_saved_wh.toFixed(3)} Wh`;
    $("savedBdt").textContent = `≈ ৳${d.savedBdt.toFixed(4)}`;

    // Events
    const box = $("eventLog");
    box.innerHTML = state.events.slice(0, 25).map((ev) => `
      <div class="event-item level-${ev.level}">
        <div class="event-meta">${formatTime(ev.timestamp)} • [${ev.level}] ${ev.event_type}</div>
        <div>${ev.message}</div>
      </div>`).join("") || `<div class="event-item">No events recorded yet.</div>`;

    drawChart(state.telemetry);
  }

  function drawChart(rows) {
    const canvas = $("telemetryChart");
    const ctx = canvas.getContext("2d");
    const w = canvas.width;
    const h = canvas.height;
    ctx.clearRect(0, 0, w, h);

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

    const plot = (vals, color, maxV) => {
      ctx.strokeStyle = color;
      ctx.lineWidth = 2;
      ctx.beginPath();
      vals.forEach((v, idx) => {
        const x = (idx / (vals.length - 1)) * (w - 16) + 8;
        const norm = Math.max(0, Math.min(1, v / maxV));
        const y = h - 12 - norm * (h - 24);
        if (idx === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      });
      ctx.stroke();
    };

    plot(rows.map((r) => r.temperature_c), "#f59e0b", 50);
    plot(rows.map((r) => r.fan_pwm_pct), "#38bdf8", 100);
    plot(rows.map((r) => r.air_quality_ppm / 20), "#c084fc", 100);
    plot(rows.map((r) => (r.saved_watts / HW.BASELINE_W) * 100), "#10b981", 100);
  }

  function exportCsv() {
    const headers = [
      "timestamp", "occupied", "is_daylight", "temperature_c", "humidity_pct",
      "mq135_adc_voltage", "mq135_sensor_voltage", "air_quality_ppm", "air_quality_status",
      "light_on", "fan_pwm_pct", "exhaust_on", "emergency_active",
      "current_watts", "saved_watts", "total_saved_wh",
    ];
    const lines = [headers.join(",")];
    state.telemetry.forEach((row) => {
      lines.push(headers.map((k) => row[k]).join(","));
    });
    const blob = new Blob([lines.join("\n")], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "ecoclass_telemetry.csv";
    a.click();
    URL.revokeObjectURL(url);
  }

  function syncSettingsUi() {
    const c = state.settings;
    $("setTimeout").value = c.auto_shutdown_timeout_sec;
    $("setDebounce").value = c.pir_debounce_readings;
    $("setTempLow").value = c.temp_fan_low_c;
    $("setTempMed").value = c.temp_fan_med_c;
    $("setTempHigh").value = c.temp_fan_high_c;
    $("setExhaustTemp").value = c.exhaust_temp_threshold_c;
    $("setExhaustAqi").value = c.exhaust_aqi_ppm_threshold;
    $("setCalOffset").value = c.temp_calibration_offset_c;
    $("manualLight").checked = c.manual_light_on;
    $("manualExhaust").checked = c.manual_exhaust_on;
    $("manualFan").value = c.manual_fan_pwm_pct;
    $("manualFanVal").textContent = `${c.manual_fan_pwm_pct}%`;
  }

  function syncSimUi() {
    const inp = state.inputs;
    $("simPir").checked = inp.pir_raw;
    $("simDaylight").checked = inp.is_daylight;
    $("simTemp").value = inp.temperature_c;
    $("simTempVal").textContent = `${inp.temperature_c.toFixed(1)}°C`;
    $("simAqi").value = inp.air_quality_ppm;
    $("simAqiVal").textContent = `${Math.round(inp.air_quality_ppm)} ppm`;
  }

  function triggerEmergency(msg) {
    if (!state.runtime.emergency_active) {
      state.runtime.emergency_active = true;
      state.runtime.emergency_since = new Date().toISOString();
      state.runtime.emergency_pulse_tick = 0;
      logEvent("EMERGENCY_TRIGGERED", `EMERGENCY ALERT ACTIVATED — ${msg}`, "CRITICAL");
      savePersisted();
    }
  }

  function init() {
    loadPersisted();
    syncSettingsUi();
    syncSimUi();

    if (state.events.length === 0) {
      logEvent("SYSTEM_START", `EcoClass Live Dashboard started (Debounce=${state.settings.pir_debounce_readings}, Timeout=${state.settings.auto_shutdown_timeout_sec}s).`);
    }

    // Build scenario buttons
    const bar = $("scenarioButtons");
    Object.entries(SCENARIOS).forEach(([key, info]) => {
      const btn = document.createElement("button");
      btn.className = "scenario-btn";
      btn.textContent = info.label;
      btn.title = info.description;
      btn.addEventListener("click", () => {
        state.inputs.pir_raw = info.pir_raw;
        state.inputs.is_daylight = info.is_daylight;
        state.inputs.temperature_c = info.temperature_c;
        state.inputs.humidity_pct = info.humidity_pct;
        state.inputs.air_quality_ppm = info.air_quality_ppm;
        state.inputs.glitch_ticks = 0;
        syncSimUi();
        if (info.emergency) triggerEmergency("Teacher Emergency Scenario triggered.");
      });
      bar.appendChild(btn);
    });

    // Event bindings
    $("btnAutoMode").addEventListener("click", () => {
      state.settings.auto_mode = true;
      logEvent("MODE_CHANGE", "Control mode switched to AUTOMATIC.");
      savePersisted();
    });
    $("btnManualMode").addEventListener("click", () => {
      state.settings.auto_mode = false;
      logEvent("MODE_CHANGE", "Control mode switched to MANUAL OVERRIDE.");
      savePersisted();
    });
    $("btnEmergencyTrigger").addEventListener("click", () => triggerEmergency("Activated from EcoClass Dashboard."));
    $("btnResetEmergencyBanner").addEventListener("click", () => {
      state.runtime.emergency_active = false;
      state.runtime.emergency_since = null;
      logEvent("EMERGENCY_RESET", "Emergency alert acknowledged and cleared.", "WARNING");
      savePersisted();
    });
    $("btnExportCsv").addEventListener("click", exportCsv);
    $("btnResetEnergy").addEventListener("click", () => {
      state.energy = { total_consumed_wh: 0, total_saved_wh: 0, runtime_seconds: 0 };
      savePersisted();
    });
    $("btnClearLogs").addEventListener("click", () => {
      state.events = [];
      state.telemetry = [];
      logEvent("LOGS_CLEARED", "Telemetry & event history cleared.");
      savePersisted();
    });
    $("btnInjectGlitch").addEventListener("click", () => {
      state.inputs.glitch_ticks = 1;
    });

    $("simPir").addEventListener("change", (e) => { state.inputs.pir_raw = e.target.checked; });
    $("simDaylight").addEventListener("change", (e) => { state.inputs.is_daylight = e.target.checked; });
    $("simTemp").addEventListener("input", (e) => {
      state.inputs.temperature_c = Number(e.target.value);
      $("simTempVal").textContent = `${state.inputs.temperature_c.toFixed(1)}°C`;
    });
    $("simAqi").addEventListener("input", (e) => {
      state.inputs.air_quality_ppm = Number(e.target.value);
      $("simAqiVal").textContent = `${Math.round(state.inputs.air_quality_ppm)} ppm`;
    });

    $("manualLight").addEventListener("change", (e) => { state.settings.manual_light_on = e.target.checked; savePersisted(); });
    $("manualExhaust").addEventListener("change", (e) => { state.settings.manual_exhaust_on = e.target.checked; savePersisted(); });
    $("manualFan").addEventListener("input", (e) => {
      state.settings.manual_fan_pwm_pct = Number(e.target.value);
      $("manualFanVal").textContent = `${e.target.value}%`;
      savePersisted();
    });

    document.querySelectorAll(".chip-btn").forEach((btn) => {
      btn.addEventListener("click", () => { $("setTimeout").value = btn.dataset.timeout; });
    });

    $("btnSaveSettings").addEventListener("click", () => {
      state.settings.auto_shutdown_timeout_sec = Math.max(5, Math.min(3600, Number($("setTimeout").value) || 600));
      state.settings.pir_debounce_readings = Math.max(1, Math.min(10, Number($("setDebounce").value) || 3));
      state.settings.temp_fan_low_c = Number($("setTempLow").value);
      state.settings.temp_fan_med_c = Number($("setTempMed").value);
      state.settings.temp_fan_high_c = Number($("setTempHigh").value);
      state.settings.exhaust_temp_threshold_c = Number($("setExhaustTemp").value);
      state.settings.exhaust_aqi_ppm_threshold = Number($("setExhaustAqi").value);
      state.settings.temp_calibration_offset_c = Number($("setCalOffset").value);
      logEvent("SETTINGS_UPDATED", `Settings updated (Timeout=${state.settings.auto_shutdown_timeout_sec}s, Debounce=${state.settings.pir_debounce_readings}).`);
      savePersisted();
    });

    step();
    setInterval(step, 1000);
  }

  init();
})();
