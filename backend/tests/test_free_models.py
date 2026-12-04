"""Free models: provider catalog, the try-in-order list, limits, and the fallback."""

import asyncio
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from aihub import free_models as fm
from aihub.agents.registry import AgentRegistry
from aihub.db import Database
from aihub.models import FreeChoice, FreeSettings, SummarySettings
from aihub.secrets_store import MemoryStore
from aihub.summarizer import Summarizer, SummaryError, free_usable

from test_handoff import SummaryAgent


# ---------- reading model lists ----------

def test_openrouter_keeps_only_free_chat_models():
    free = fm.to_free_model("openrouter", {
        "id": "meta-llama/llama-3.3-70b-instruct:free", "name": "Meta: Llama 3.3 70B Instruct (free)",
        "context_length": 65536, "supported_parameters": ["tools", "temperature"],
    })
    assert free.name == "Meta: Llama 3.3 70B Instruct" and free.family == "Llama"
    assert free.context == 65536 and free.tools is True
    zero_price = fm.to_free_model("openrouter", {"id": "x/model", "pricing": {"prompt": "0", "completion": "0"}})
    assert zero_price is not None
    assert fm.to_free_model("openrouter", {"id": "openai/gpt-5", "pricing": {"prompt": "0.000001", "completion": "1"}}) is None


@pytest.mark.parametrize("model_id", ["whisper-large-v3", "playai-tts", "nvidia/nv-embed-v1", "meta-llama/llama-guard-4-12b"])
def test_non_chat_models_are_dropped(model_id):
    assert fm.to_free_model("groq", {"id": model_id}) is None


@pytest.mark.parametrize("model_id, family", [
    ("deepseek-r1-distill-llama-70b", "DeepSeek"), ("nousresearch/hermes-3-llama-3.1-405b", "Hermes"),
    ("qwen/qwen3-32b", "Qwen"), ("openai/gpt-oss-120b", "GPT-OSS"), ("gemma2-9b-it", "Gemma"), ("odd-model", "Other"),
])
def test_families(model_id, family):
    assert fm.to_free_model("groq", {"id": model_id, "context_window": 8192}).family == family


def test_inactive_groq_model_is_dropped():
    assert fm.to_free_model("groq", {"id": "llama-old", "active": False}) is None


def test_durations_and_resets():
    assert fm.parse_duration("7.66s") == pytest.approx(7.66)
    assert fm.parse_duration("2m59.56s") == pytest.approx(179.56)
    assert fm.parse_duration("120ms") == pytest.approx(0.12)
    assert fm.parse_duration("soon") is None
    now = 1_700_000_000.0
    assert fm.seconds_until(str(int((now + 30) * 1000)), now) == pytest.approx(30)   # OpenRouter: unix ms
    assert fm.seconds_until("12", now) == 12


# ---------- a fake provider ----------

class Fake(BaseHTTPRequestHandler):
    requests: list = []

    def _reply(self, status, body, headers=None):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        Fake.requests.append((self.path, self.headers.get("Authorization"), body["model"]))
        model = body["model"]
        if model == "busy":
            return self._reply(429, {"error": {"message": "Rate limit reached"}}, {"retry-after": "30"})
        if model == "broken":
            return self._reply(500, {"error": "boom"})
        text = "not json at all" if model == "chatty" else '{"size": "small", "reason": "One file."}'
        self._reply(200, {"choices": [{"message": {"content": text}}], "usage": {"prompt_tokens": 5, "completion_tokens": 3}},
                    {"x-ratelimit-remaining-requests": "999", "x-ratelimit-remaining-tokens": "5000",
                     "x-ratelimit-reset-tokens": "7.5s"})

    def do_GET(self):  # noqa: N802
        self._reply(200, {"data": [
            {"id": "meta-llama/llama-3.3-70b-instruct:free", "context_length": 65536, "supported_parameters": ["tools"]},
            {"id": "openai/gpt-5", "pricing": {"prompt": "0.01", "completion": "0.01"}},
            {"id": "tiny:free", "context_length": 100},
        ]})

    def log_message(self, *args):
        pass


@pytest.fixture
def server(monkeypatch):
    srv = HTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_port}/v1"
    for name in ("GROQ", "OPENROUTER"):
        monkeypatch.setenv(f"AIHUB_{name}_BASE_URL", url)
    Fake.requests = []
    yield url
    srv.shutdown()


def make(tmp_path, *adapters):
    db = Database(tmp_path / "t.db")
    summarizer = Summarizer(db, AgentRegistry(list(adapters)), MemoryStore())
    summarizer.secrets.set("groq", "groq-key-123")
    summarizer.secrets.set("openrouter", "or-key-1234")
    return summarizer


def use(summarizer, *models, **kw):
    ladder = [FreeChoice(provider=p, model=m) for p, m in models]
    summarizer.free.save_settings(FreeSettings(enabled=True, ladder=ladder, **kw))


def is_json(answer):
    return json.loads(answer)


# ---------- the list, tried in order ----------

def test_rate_limited_model_is_skipped_and_rests(server, tmp_path):
    s = make(tmp_path)
    use(s, ("groq", "busy"), ("groq", "good"))
    answer, used = asyncio.run(s.free.ask("triage", "Classify.", "fix a typo"))
    assert used == "Groq · good (free)" and '"small"' in answer
    limit = s.free.limits["groq/busy"]
    assert limit.cooldown_until > time.time() + 20 and limit.last_error == "rate limit reached"
    assert s.free.limits["groq/good"].remaining_requests == 999

    Fake.requests = []
    asyncio.run(s.free.ask("triage", "Classify.", "again"))
    assert [r[2] for r in Fake.requests] == ["good"]     # the resting model isn't even called


def test_badly_shaped_answer_moves_to_the_next_model(server, tmp_path):
    s = make(tmp_path)
    use(s, ("groq", "chatty"), ("openrouter", "good"))
    answer, used = asyncio.run(s.free.ask("planning", "Plan.", "x", validate=is_json))
    assert used == "OpenRouter · good (free)"
    assert Fake.requests[1][1] == "Bearer or-key-1234"


def test_model_without_a_key_is_skipped(server, tmp_path):
    s = make(tmp_path)
    s.secrets.delete("groq")
    use(s, ("groq", "good"))
    assert not free_usable(s, "triage")
    with pytest.raises(fm.FreeModelsError, match="no key saved"):
        asyncio.run(s.free.ask("triage", "a", "b"))


def test_text_too_long_for_the_model_is_skipped(server, tmp_path):
    s = make(tmp_path)
    asyncio.run(s.free.refresh("openrouter"))
    use(s, ("openrouter", "tiny:free"), ("groq", "good"))
    _, used = asyncio.run(s.free.ask("handoff", "Summarize.", "word " * 200))
    assert used == "Groq · good (free)"
    assert [r[2] for r in Fake.requests] == ["good"]


def test_jobs_can_be_switched_off(server, tmp_path):
    s = make(tmp_path)
    use(s, ("groq", "good"), jobs={"handoff": True, "triage": False, "planning": True, "guide": True})
    assert free_usable(s, "handoff") and not free_usable(s, "triage")


# ---------- the fallback ----------

def test_falls_back_to_the_users_own_model(server, tmp_path):
    agent = SummaryAgent(reply="FROM MY AGENT")
    s = make(tmp_path, agent)
    use(s, ("groq", "busy"), ("groq", "broken"))
    fallback = SummarySettings(provider="agent", agent_id="summary-agent")
    answer, used = asyncio.run(s.ask("handoff", "Summarize.", "history", fallback))
    assert answer == "FROM MY AGENT" and used.startswith("Summary agent")


def test_no_fallback_when_switched_off(server, tmp_path):
    s = make(tmp_path, SummaryAgent())
    use(s, ("groq", "busy"), fallback=False)
    with pytest.raises(SummaryError, match="No free model could do it"):
        asyncio.run(s.ask("handoff", "Summarize.", "history", SummarySettings(provider="agent", agent_id="summary-agent")))


def test_free_models_off_uses_the_fallback_directly(server, tmp_path):
    agent = SummaryAgent(reply="AGENT")
    s = make(tmp_path, agent)
    answer, _ = asyncio.run(s.ask("handoff", "Summarize.", "history", SummarySettings(provider="agent", agent_id="summary-agent")))
    assert answer == "AGENT" and Fake.requests == []


# ---------- catalog, own server, test button ----------

def test_refresh_keeps_free_models_only(server, tmp_path):
    s = make(tmp_path)
    info = asyncio.run(s.free.refresh("openrouter"))
    assert [m.id for m in info.models] == ["meta-llama/llama-3.3-70b-instruct:free", "tiny:free"]
    assert info.models[0].tools is True and info.fetched_at and info.error is None
    view = s.free.view(True)
    assert next(p for p in view.providers if p.id == "openrouter").key_saved


def test_own_server_needs_no_key(server, tmp_path):
    s = make(tmp_path)
    use(s, ("custom", "qwen2.5-coder:7b"), custom_base_url=server + "/")
    assert s.free.settings().custom_base_url == server            # trailing slash removed
    _, used = asyncio.run(s.free.ask("guide", "a", "b"))
    assert used == "My own server · qwen2.5-coder:7b (free)" and Fake.requests[-1][1] is None


def test_bad_server_address_is_refused(tmp_path):
    s = make(tmp_path)
    with pytest.raises(fm.FreeModelsError, match="http"):
        s.free.save_settings(FreeSettings(custom_base_url="localhost:11434"))


def test_test_button_tries_the_list(server, tmp_path):
    s = make(tmp_path)
    use(s, ("groq", "busy"), ("groq", "good"))
    result = asyncio.run(s.free.test(None))
    assert result.ok and result.used == "Groq · good (free)" and "rate limit" in result.tried[0]
    one = asyncio.run(s.free.test(FreeChoice(provider="groq", model="broken")))
    assert not one.ok and "HTTP 500" in one.error


def test_keys_never_land_in_the_database(server, tmp_path):
    s = make(tmp_path)
    use(s, ("groq", "good"))
    asyncio.run(s.free.refresh("openrouter"))
    dump = json.dumps([s.db.get_setting(fm.SETTINGS_KEY), s.db.get_setting(fm.CATALOG_KEY)])
    assert "groq-key-123" not in dump and "or-key-1234" not in dump
