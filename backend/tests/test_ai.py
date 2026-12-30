"""AI endpoints with a stand-in for the Groq client; no network is used."""

import json
from types import SimpleNamespace

import groq
import httpx
import pytest
from fastapi.testclient import TestClient

from app import ai, main

client = TestClient(main.app)
SOURCE = "int a = 1;\na = x;"
REQUESTS = {
    "explain-error": {"source": SOURCE, "assembly": "", "diagnostic": {
        "message": "Undeclared variable 'x'", "line": 2, "column": 5, "code": "SEM001"}},
    "explain-assembly": {"source": SOURCE, "assembly": "org 100h\n    mov ax, 10"},
    "chat": {"prompt": "What is AX?", "source": SOURCE, "assembly": "", "diagnostics": []},
    "suggest": {"source_before_cursor": "int a = 1;\n", "source_after_cursor": "", "line": 2, "column": 1},
}


class FakeGroq:
    def __init__(self, reply="", finish_reason="stop", error=None):
        self.reply = reply if isinstance(reply, str) else json.dumps(reply)
        self.finish_reason, self.error, self.sent = finish_reason, error, None
        self.chat = SimpleNamespace(completions=self)

    def create(self, **options):
        self.sent = options
        if self.error:
            raise self.error
        message = SimpleNamespace(content=self.reply)
        return SimpleNamespace(choices=[SimpleNamespace(finish_reason=self.finish_reason, message=message)])

    @property
    def prompt(self):
        return self.sent["messages"][-1]["content"]


@pytest.fixture
def model(monkeypatch):
    def install(**options):
        fake = FakeGroq(**options)
        monkeypatch.setattr(ai, "get_client", lambda: fake)
        return fake
    return install


def status_error(kind, status, headers=None):
    request = httpx.Request("POST", "https://example.invalid")
    return kind("secret", response=httpx.Response(status, request=request, headers=headers), body=None)


@pytest.mark.parametrize("path", REQUESTS)
def test_missing_key(monkeypatch, path):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    response = client.post(f"/api/ai/{path}", json=REQUESTS[path])
    assert response.status_code == 503
    assert "GROQ_API_KEY" in response.json()["detail"]


def test_explain_error(model):
    fake = model(reply={"answer": "Line 2 uses x.", "suggested_fix": "int x = 0;"})
    body = client.post("/api/ai/explain-error", json=REQUESTS["explain-error"]).json()
    assert body == {"answer": "Line 2 uses x.", "suggested_fix": "int x = 0;", "diagnostic_code": "SEM001"}
    assert "2: a = x;" in fake.prompt and "line 2, column 5 [SEM001]" in fake.prompt
    assert "arrays" in fake.sent["messages"][0]["content"]
    schema = fake.sent["response_format"]["json_schema"]
    assert schema["strict"] and schema["schema"]["additionalProperties"] is False
    assert set(schema["schema"]["required"]) == {"answer", "suggested_fix"}


def test_explain_assembly_uses_the_real_listing(model):
    fake = model(reply={"answer": "ok", "lines": [
        {"line_number": 2, "explanation": "Loads 10 into AX."}, {"line_number": 99, "explanation": "made up"}]})
    body = client.post("/api/ai/explain-assembly", json=REQUESTS["explain-assembly"]).json()
    assert body["lines"] == [{"line_number": 2, "assembly": "mov ax, 10", "explanation": "Loads 10 into AX."}]
    assert "mov ax, 10" in fake.prompt


def test_chat_with_history(model):
    fake = model(reply="A register.")
    request = REQUESTS["chat"] | {"history": [
        {"role": "assistant", "text": "orphan"}, {"role": "user", "text": "Hi"}, {"role": "assistant", "text": "Hello"}]}
    assert client.post("/api/ai/chat", json=request).json() == {"answer": "A register."}
    assert [m["role"] for m in fake.sent["messages"]] == ["system", "user", "assistant", "user"]


def test_suggest(model):
    model(reply={"insert_text": 'printf("%d", a);'})
    body = client.post("/api/ai/suggest", json=REQUESTS["suggest"]).json()
    assert body == dict.fromkeys(("suggestion", "display_text", "insert_text"), 'printf("%d", a);')


@pytest.mark.parametrize("path, options", [
    ("chat", {"reply": "partial", "finish_reason": "length"}),
    ("chat", {"reply": ""}),
    ("suggest", {"reply": "not json: secret"}),
    ("suggest", {"reply": {"wrong": "secret"}}),
    ("chat", {"error": status_error(groq.AuthenticationError, 401)}),
    ("chat", {"error": status_error(groq.NotFoundError, 404)}),
    ("chat", {"error": status_error(groq.APIStatusError, 413)}),
    ("explain-error", {"error": status_error(groq.BadRequestError, 400)}),
    ("chat", {"error": groq.APIConnectionError(request=httpx.Request("POST", "https://example.invalid"))}),
])
def test_failures_are_clean_503s(model, path, options):
    model(**options)
    response = client.post(f"/api/ai/{path}", json=REQUESTS[path])
    assert response.status_code == 503
    assert "secret" not in response.text


@pytest.mark.parametrize("change", [{"prompt": ""}, {"prompt": "a" * 4_001}, {"source": "a" * 20_001}])
def test_size_limits(change):
    assert client.post("/api/ai/chat", json=REQUESTS["chat"] | change).status_code == 400


def test_rate_limit_says_how_long_to_wait(model):
    model(error=status_error(groq.RateLimitError, 429, {"retry-after": "7"}))
    response = client.post("/api/ai/chat", json=REQUESTS["chat"])
    assert response.status_code == 503 and "7 seconds" in response.json()["detail"]


def test_assembly_files_are_labelled_and_sent_once(model):
    fake = model(reply="ok")
    code = "org 100h\nmov ax, 10"
    request = REQUESTS["chat"] | {"source": code, "assembly": code, "language": "asm"}
    assert client.post("/api/ai/chat", json=request).status_code == 200
    assert 'language="8086 assembly"' in fake.prompt and fake.prompt.count("mov ax, 10") == 1


def test_long_history_is_shortened(model):
    fake = model(reply="ok")
    turns = [{"role": role, "text": "x" * 2_500} for role in ("user", "assistant") * 3]
    client.post("/api/ai/chat", json=REQUESTS["chat"] | {"history": turns})
    assert [m["role"] for m in fake.sent["messages"]] == ["system", "user", "assistant", "user"]
