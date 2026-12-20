import requests
import pytest
from finsight.ingestion import edgar_client


class FakeResponse:
    def __init__(self, status_code, text="", json_data=None):
        self.status_code = status_code
        self.text = text
        self._json_data = json_data or {}

    def json(self):
        return self._json_data

    def raise_for_status(self):
        if self.status_code != 200:
            raise requests.HTTPError(f"{self.status_code} error", response=self)


@pytest.fixture(autouse=True)
def no_real_sleeping(monkeypatch):
    """Retries/backoff/rate-limiting would otherwise really sleep several seconds per test."""
    monkeypatch.setattr(edgar_client.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(edgar_client, "LAST_REQ_TIME", 0.0)


def test_sec_request_succeeds_on_first_try(monkeypatch):
    calls = []

    def fake_get(url, headers=None, timeout=None):
        calls.append(url)
        return FakeResponse(200, json_data={"ok": True})

    monkeypatch.setattr(edgar_client.requests, "get", fake_get)

    resp = edgar_client._sec_request("https://example.com/data")
    assert resp.status_code == 200
    assert len(calls) == 1


def test_sec_request_retries_on_transient_5xx_then_succeeds(monkeypatch):
    responses = [FakeResponse(503), FakeResponse(503), FakeResponse(200, json_data={"ok": True})]

    def fake_get(url, headers=None, timeout=None):
        return responses.pop(0)

    monkeypatch.setattr(edgar_client.requests, "get", fake_get)

    resp = edgar_client._sec_request("https://example.com/data")
    assert resp.status_code == 200
    assert responses == []  # all three were consumed


def test_sec_request_retries_on_connection_error_then_succeeds(monkeypatch):
    attempts = {"count": 0}

    def fake_get(url, headers=None, timeout=None):
        attempts["count"] += 1
        if attempts["count"] < 2:
            raise requests.ConnectionError("network unreachable")
        return FakeResponse(200)

    monkeypatch.setattr(edgar_client.requests, "get", fake_get)

    resp = edgar_client._sec_request("https://example.com/data")
    assert resp.status_code == 200
    assert attempts["count"] == 2


def test_sec_request_gives_up_after_max_retries(monkeypatch):
    attempts = {"count": 0}

    def fake_get(url, headers=None, timeout=None):
        attempts["count"] += 1
        return FakeResponse(503, text="Service Unavailable")

    monkeypatch.setattr(edgar_client.requests, "get", fake_get)

    with pytest.raises(edgar_client.SECRequestError):
        edgar_client._sec_request("https://example.com/data")

    assert attempts["count"] == edgar_client.MAX_RETRIES


def test_sec_request_does_not_retry_non_retryable_status(monkeypatch):
    attempts = {"count": 0}

    def fake_get(url, headers=None, timeout=None):
        attempts["count"] += 1
        return FakeResponse(404, text="Not Found")

    monkeypatch.setattr(edgar_client.requests, "get", fake_get)

    with pytest.raises(requests.HTTPError):
        edgar_client._sec_request("https://example.com/data")

    # A 404 is not in RETRYABLE_STATUS_CODES, so it should fail immediately without retrying.
    assert attempts["count"] == 1
