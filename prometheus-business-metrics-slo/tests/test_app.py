import pytest
from app import BUCKETS, create_app


@pytest.fixture
def service():
    app = create_app(simulation_enabled=True)
    app.config.update(TESTING=True)
    return app


def sample(app, metric, status, **labels):
    return app.extensions["metrics_registry"].get_sample_value(metric, {"status": status, **labels})


def test_health_and_metrics(service):
    client = service.test_client()
    assert client.get("/health").json == {"status": "healthy"}
    result = client.get("/metrics")
    assert result.status_code == 200 and "orders_processed_total" in result.get_data(as_text=True)
    assert sample(service, "orders_processed_total", "success") == 0
    assert sample(service, "orders_processed_total", "failure") == 0


def test_success_and_histogram(service):
    response = service.test_client().post("/orders", json={"order_id":"ORDER-1001", "amount":49.99})
    assert response.status_code == 200 and response.json["status"] == "processed"
    assert sample(service, "orders_processed_total", "success") == 1
    assert sample(service, "order_processing_duration_seconds_count", "success") == 1
    assert 0.5 in BUCKETS
    assert sample(service, "order_processing_duration_seconds_bucket", "success", le="0.5") == 1


@pytest.mark.parametrize("body", [None, {}, {"order_id":"x","amount":-1}, {"order_id":"x","amount":True}, {"order_id":"","amount":5}, {"order_id":"x","amount":"5"}])
def test_invalid_requests_excluded(service, body):
    response=service.test_client().post("/orders", json=body)
    assert response.status_code == 400
    assert sample(service, "orders_processed_total", "success") == 0
    assert sample(service, "orders_processed_total", "failure") == 0


def test_failure_and_histogram(service):
    response=service.test_client().post("/orders", json={"order_id":"x","amount":1,"simulate":"failure"})
    assert response.status_code == 500
    assert sample(service, "orders_processed_total", "failure") == 1
    assert sample(service, "order_processing_duration_seconds_count", "failure") == 1


def test_slow_simulation_without_sleep(service, monkeypatch):
    times=iter([100.0,100.7])
    monkeypatch.setattr("app.time.monotonic", lambda: next(times))
    monkeypatch.setattr("app.time.sleep", lambda seconds: None)
    response=service.test_client().post("/orders",json={"order_id":"x","amount":1,"simulate":"slow"})
    assert response.status_code == 200
    assert sample(service,"order_processing_duration_seconds_bucket","success",le="0.5") == 0
    assert sample(service,"order_processing_duration_seconds_bucket","success",le="1.0") == 1


def test_simulation_disabled_by_default(monkeypatch):
    monkeypatch.delenv("ENABLE_SIMULATION",raising=False)
    app=create_app()
    response=app.test_client().post("/orders",json={"order_id":"x","amount":1,"simulate":"failure"})
    assert response.status_code == 400
    assert sample(app,"orders_processed_total","failure") == 0
