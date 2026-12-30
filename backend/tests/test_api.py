import base64

import pytest
from fastapi.testclient import TestClient

from app import main
from tests.conftest import needs_nasm

client = TestClient(main.app)
SOURCE = 'int a = 10; int b = 20; printf("%d", a + b);'


def test_health():
    response = client.get("/api/health")
    assert response.json() == {"status": "ok", "service": "pegasus-compiler"}


@needs_nasm
def test_compile():
    body = client.post("/api/compile", json={"source": SOURCE, "filename": "main.c"}).json()
    assert set(body) == {"success", "assembly", "diagnostics", "stage", "binary_base64", "duration_ms"}
    assert (body["success"], body["stage"], body["diagnostics"]) == (True, "assembled", [])
    assert base64.b64decode(body["binary_base64"])


@needs_nasm
def test_run():
    body = client.post("/api/run", json={"source": SOURCE, "filename": "main.c", "stdin": ""}).json()
    assert set(body) == {"success", "output", "assembly", "diagnostics", "exit_code", "stage", "duration_ms", "trace"}
    assert body["trace"] is None
    assert (body["success"], body["output"], body["exit_code"], body["stage"]) == (True, "30", 0, "executed")


def test_compiler_errors_are_http_200():
    response = client.post("/api/run", json={"source": 'printf("%d", x);'})
    assert response.status_code == 200
    assert response.json()["diagnostics"] == [{
        "severity": "error", "message": "Undeclared variable 'x'", "line": 1, "column": 14,
        "code": "SEM001", "source": "semantic",
    }]


@pytest.mark.parametrize("path", ["/api/compile", "/api/run"])
@pytest.mark.parametrize("options", [
    {"json": {}}, {"json": {"source": ""}}, {"json": {"source": "  \n"}}, {"json": {"source": 5}},
    {"json": {"source": "a" * 20_001}}, {"content": "not json", "headers": {"Content-Type": "application/json"}},
])
def test_invalid_requests_are_http_400(path, options):
    response = client.post(path, **options)
    assert response.status_code == 400
    assert response.json()["detail"].startswith("Invalid request")


def test_internal_errors_hide_details(monkeypatch):
    def fail(*_):
        raise RuntimeError("secret detail")

    monkeypatch.setattr(main, "compile_source", fail)
    response = client.post("/api/compile", json={"source": "int a;"}, headers={"Origin": "http://localhost:5173"})
    assert response.status_code == 500
    assert response.json() == {"detail": "Internal backend error"}
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"


@pytest.mark.parametrize("origin, allowed", [("http://localhost:5173", True), ("http://evil.example", False)])
def test_cors(origin, allowed):
    response = client.get("/api/health", headers={"Origin": origin})
    assert ("access-control-allow-origin" in response.headers) == allowed
