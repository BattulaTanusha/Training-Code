from fastapi.testclient import TestClient
from playground.stream_demo import app


def test_stream_sends_tokens_and_done_event():
    with TestClient(app) as client:
        response = client.post("/stream")
    assert response.status_code == 200
    assert "event: status" in response.text
    assert "event: token" in response.text
    assert "event: done" in response.text


def test_stream_fail_mode_sends_error_after_twenty_words():
    with TestClient(app) as client:
        response = client.post("/stream?fail=true")
    assert response.status_code == 200
    assert response.text.count("event: token") == 20
    assert "event: error" in response.text
    assert "simulated_failure" in response.text
    assert "event: done" not in response.text
