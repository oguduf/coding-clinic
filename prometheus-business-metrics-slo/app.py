"""Synthetic order service with isolated Prometheus business metrics."""
import math
import os
import time

from flask import Flask, Response, jsonify, request
from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Counter, Histogram, generate_latest

BUCKETS = (0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0)


def create_app(simulation_enabled=None):
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 16 * 1024
    enabled = os.environ.get("ENABLE_SIMULATION", "false").lower() == "true" if simulation_enabled is None else simulation_enabled
    registry = CollectorRegistry()
    counter = Counter("orders_processed_total", "Completed valid order attempts", ["status"], registry=registry)
    latency = Histogram("order_processing_duration_seconds", "Duration of completed valid order attempts", ["status"], buckets=BUCKETS, registry=registry)
    for label in ("success", "failure"):
        counter.labels(status=label)
        latency.labels(status=label)
    app.extensions["metrics_registry"] = registry

    @app.get("/health")
    def health():
        return jsonify(status="healthy")

    @app.get("/metrics")
    def metrics():
        return Response(generate_latest(registry), content_type=CONTENT_TYPE_LATEST)

    @app.post("/orders")
    def orders():
        order = request.get_json(silent=True)
        if not isinstance(order, dict):
            return jsonify(error="JSON object required"), 400
        order_id, amount = order.get("order_id"), order.get("amount")
        if not isinstance(order_id, str) or not order_id.strip() or len(order_id) > 100:
            return jsonify(error="valid order_id required"), 400
        try:
            valid_amount = not isinstance(amount, bool) and isinstance(amount, (int, float)) and math.isfinite(amount) and amount > 0
        except OverflowError:
            valid_amount = False
        if not valid_amount:
            return jsonify(error="positive finite amount required"), 400
        mode = order.get("simulate", "normal")
        if mode not in ("normal", "failure", "slow") or (mode != "normal" and not enabled):
            return jsonify(error="invalid or disabled simulation"), 400
        start = time.monotonic()
        status = "success"
        try:
            if mode == "slow":
                time.sleep(0.7)
            if mode == "failure":
                raise RuntimeError("Synthetic processing failure")
            return jsonify(order_id=order_id, status="processed")
        except Exception:
            status = "failure"
            app.logger.exception("Synthetic order processing failure")
            return jsonify(error="order processing failed"), 500
        finally:
            latency.labels(status=status).observe(max(0.0, time.monotonic() - start))
            counter.labels(status=status).inc()

    return app


app = create_app()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=8000)
