"""Flask application serving the EcoClass Dashboard and REST API."""

from dataclasses import asdict
from flask import Flask, Response, jsonify, render_template, request
from flask_cors import CORS

from ecoclass.config import HARDWARE, PINS
from ecoclass.core.controller import EcoClassController
from ecoclass.hardware.mock_hal import MockHardware, PRESET_SCENARIOS


def create_app(controller: EcoClassController) -> Flask:
    """Create and configure the Flask web app bound to an EcoClassController."""
    app = Flask(
        __name__,
        template_folder="templates",
        static_folder="static",
    )
    CORS(app)

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/api/status", methods=["GET"])
    def api_status():
        snap = controller.get_snapshot().to_dict()
        is_sim = isinstance(controller.hardware, MockHardware)
        payload = {
            "snapshot": snap,
            "is_simulator": is_sim,
            "sim_inputs": controller.hardware.get_sim_inputs() if is_sim else None,
            "scenarios": PRESET_SCENARIOS if is_sim else {},
            "pinout": asdict(PINS),
            "hardware_config": asdict(HARDWARE),
        }
        return jsonify(payload)

    @app.route("/api/history", methods=["GET"])
    def api_history():
        limit = request.args.get("limit", default=60, type=int)
        telemetry = controller.storage.get_recent_telemetry(limit=limit) if controller.storage else []
        events = controller.storage.get_recent_events(limit=40) if controller.storage else []
        return jsonify({"telemetry": telemetry, "events": events})

    @app.route("/api/settings", methods=["POST"])
    def api_settings():
        data = request.get_json(silent=True) or {}
        updated = controller.update_settings(data)
        # Run an immediate step so UI reflects changes right away
        snap = controller.step()
        return jsonify({"ok": True, "settings": updated.to_dict(), "snapshot": snap.to_dict()})

    @app.route("/api/sim/inputs", methods=["POST"])
    def api_sim_inputs():
        if not isinstance(controller.hardware, MockHardware):
            return jsonify({"ok": False, "error": "Simulator inputs are only available in 'sim' mode."}), 400
        data = request.get_json(silent=True) or {}
        controller.hardware.set_inputs(
            pir_raw=data.get("pir_raw"),
            is_daylight=data.get("is_daylight"),
            temperature_c=data.get("temperature_c"),
            humidity_pct=data.get("humidity_pct"),
            air_quality_ppm=data.get("air_quality_ppm"),
            emergency_button_pressed=data.get("emergency_button_pressed"),
        )
        return jsonify({"ok": True, "sim_inputs": controller.hardware.get_sim_inputs()})

    @app.route("/api/sim/glitch", methods=["POST"])
    def api_sim_glitch():
        if not isinstance(controller.hardware, MockHardware):
            return jsonify({"ok": False, "error": "Glitch injection is only available in 'sim' mode."}), 400
        data = request.get_json(silent=True) or {}
        ticks = int(data.get("ticks", 1))
        controller.hardware.inject_pir_glitch(ticks=ticks)
        return jsonify({"ok": True, "message": f"Injected {ticks}-tick PIR glitch to test 3-reading debounce."})

    @app.route("/api/sim/scenario", methods=["POST"])
    def api_sim_scenario():
        if not isinstance(controller.hardware, MockHardware):
            return jsonify({"ok": False, "error": "Scenarios are only available in 'sim' mode."}), 400
        data = request.get_json(silent=True) or {}
        key = data.get("scenario", "")
        if not controller.hardware.apply_scenario(key):
            return jsonify({"ok": False, "error": f"Unknown scenario '{key}'."}), 404
        return jsonify({"ok": True, "scenario": key, "sim_inputs": controller.hardware.get_sim_inputs()})

    @app.route("/api/emergency/trigger", methods=["POST"])
    def api_emergency_trigger():
        controller.trigger_emergency("Activated from EcoClass Web Dashboard.")
        snap = controller.step()
        return jsonify({"ok": True, "snapshot": snap.to_dict()})

    @app.route("/api/emergency/reset", methods=["POST"])
    def api_emergency_reset():
        controller.reset_emergency()
        snap = controller.step()
        return jsonify({"ok": True, "snapshot": snap.to_dict()})

    @app.route("/api/energy/reset", methods=["POST"])
    def api_energy_reset():
        controller.energy.reset()
        return jsonify({"ok": True})

    @app.route("/api/export/csv", methods=["GET"])
    def api_export_csv():
        if controller.storage is None:
            return Response("timestamp,error\n,Storage disabled\n", mimetype="text/csv")
        csv_data = controller.storage.export_telemetry_csv(limit=5000)
        return Response(
            csv_data,
            mimetype="text/csv",
            headers={"Content-Disposition": "attachment; filename=ecoclass_telemetry.csv"},
        )

    return app
