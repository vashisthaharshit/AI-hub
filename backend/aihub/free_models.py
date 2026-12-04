"""Free models: send AI-Hub's small jobs to free LLM APIs, with the user's OWN keys.

Small jobs are the cheap calls AI-Hub makes for itself: the handoff summary
when you switch agents, the Brain's triage check and planner, and app guides.
They don't need Claude or Codex, so AI-Hub tries free models first:

    free model 1 -> free model 2 -> ... -> your summary model / own agent (fallback)

A free model is skipped (and the next one tried) when:
- it's resting after a rate limit or an error (we remember the provider's limits
  from its response headers: requests/tokens left, when they reset),
- the text is too long for it (its context window, or the tokens left this minute),
- it answers in the wrong shape (each job can pass a `validate` check).

All providers speak the OpenAI "chat completions" format, so one HTTP function
serves them all; only the base URL and the key differ. "My own server" is any
OpenAI-compatible server the user runs (Ollama, LM Studio, a cloud VM...).

Keys live in the OS keychain under the provider id ("groq", "openrouter"...),
the same names the summary model uses, so a key saved there works here too.
Nobody's key is shared: each user's AI-Hub only uses that user's keys.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass

from aihub.db import Database, now_iso
from aihub.models import (
    FreeChoice, FreeLimit, FreeModel, FreeProviderInfo, FreeSettings, FreeTest, FreeView, RunResult,
)
from aihub.secrets_store import SecretStore
from aihub.usage import summary_result

HTTP_TIMEOUT_S = 60
CATALOG_KEY = "free_catalog"
SETTINGS_KEY = "free_models"
TEST_PROMPT = ("Answer with one short sentence.", "Say hello to AI-Hub and name the model you are.")


@dataclass(frozen=True)
class Provider:
    id: str
    label: str
    base_url: str
    signup_url: str
    note: str
    needs_key: bool = True


PROVIDERS: dict[str, Provider] = {p.id: p for p in [
    Provider("groq", "Groq", "https://api.groq.com/openai/v1", "https://console.groq.com/keys",
             "Very fast. Free limits are per model, per minute and per day."),
    Provider("openrouter", "OpenRouter", "https://openrouter.ai/api/v1", "https://openrouter.ai/settings/keys",
             "Many models; only the free ones (\":free\", price 0) are listed. Low daily limit on accounts without credit."),
    Provider("cerebras", "Cerebras", "https://api.cerebras.ai/v1", "https://cloud.cerebras.ai",
             "Very fast. Free tier with daily token limits."),
    Provider("gemini", "Google AI Studio", "https://generativelanguage.googleapis.com/v1beta/openai",
             "https://aistudio.google.com/apikey",
             "Gemini and Gemma models. On the free tier (outside the EU/UK) Google may use prompts to improve its products."),
    Provider("nvidia", "NVIDIA NIM", "https://integrate.api.nvidia.com/v1", "https://build.nvidia.com",
             "Many open models. Needs phone verification; free credits and limits."),
    Provider("mistral", "Mistral", "https://api.mistral.ai/v1", "https://console.mistral.ai/api-keys",
             "Free \"Experiment\" plan; Mistral may use those prompts for training."),
    Provider("custom", "My own server", "", "https://ollama.com",
             "Any OpenAI-compatible server: Ollama (http://localhost:11434/v1), LM Studio (http://localhost:1234/v1) "
             "or your own cloud VM. No limits, and on your machine nothing leaves it. Key optional.",
             needs_key=False),
]}

# Model ids that aren't chat models (speech, images, embeddings, safety filters...).
NOT_CHAT = re.compile(
    r"whisper|tts|embed|guard|rerank|moderation|playai|orpheus|transcri|speech|audio|image|imagen|flux|diffusion"
    r"|\bclip\b|bge-|parakeet|safety|\bocr\b|aqa|veo-|lyria|retriever|reward|nv-embed|kosmos|deplot|paligemma",
    re.I,
)

# The family chips in the picker. First match wins, so the specific ones come first.
FAMILIES = [
    (r"hermes", "Hermes"), (r"deepseek", "DeepSeek"), (r"qwen|qwq", "Qwen"), (r"gemma", "Gemma"),
    (r"gemini", "Gemini"), (r"gpt-oss", "GPT-OSS"), (r"llama", "Llama"),
    (r"mistral|mixtral|codestral|devstral|magistral|ministral|pixtral", "Mistral"), (r"\bphi", "Phi"),
    (r"nemotron|nvidia", "Nemotron"), (r"kimi|moonshot", "Kimi"), (r"glm|zhipu|z-ai", "GLM"),
    (r"granite", "Granite"), (r"command|cohere", "Cohere"), (r"minimax", "MiniMax"), (r"smol", "SmolLM"),
]


class ProviderError(RuntimeError):
    def __init__(self, message: str, status: int | None = None, retry_after: float | None = None):
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after


class FreeModelsError(RuntimeError):
    def __init__(self, message: str, tried: list[str] | None = None):
        super().__init__(message)
        self.tried = tried or []


# ---------- reading the providers' answers ----------

def family_of(text: str) -> str:
    for pattern, name in FAMILIES:
        if re.search(pattern, text, re.I):
            return name
    return "Other"


def is_chat_model(model_id: str) -> bool:
    return not NOT_CHAT.search(model_id)


def _price_is_zero(pricing) -> bool:
    if not isinstance(pricing, dict):
        return False
    try:
        return float(pricing.get("prompt", 1)) == 0 and float(pricing.get("completion", 1)) == 0
    except (TypeError, ValueError):
        return False


def to_free_model(provider: str, raw: dict) -> FreeModel | None:
    """One entry of GET /models -> a FreeModel, or None if it isn't a free chat model."""
    model_id = str(raw.get("id") or "").strip()
    if not model_id or not is_chat_model(model_id) or raw.get("active") is False:
        return None
    if provider == "openrouter" and not (model_id.endswith(":free") or _price_is_zero(raw.get("pricing"))):
        return None  # OpenRouter also sells paid models; only free ones belong here
    name = str(raw.get("name") or "").strip() or model_id.split("/")[-1]
    name = re.sub(r"\s*\(free\)\s*$", "", name, flags=re.I)
    name = re.sub(r":free$", "", name)
    context = raw.get("context_length") or raw.get("context_window") or raw.get("max_context_length")
    tools = None
    if isinstance(raw.get("supported_parameters"), list):
        tools = "tools" in raw["supported_parameters"]
    elif isinstance(raw.get("capabilities"), dict) and "function_calling" in raw["capabilities"]:
        tools = bool(raw["capabilities"]["function_calling"])
    return FreeModel(provider=provider, id=model_id, name=name, family=family_of(f"{model_id} {name}"),
                     context=int(context) if isinstance(context, (int, float)) and context > 0 else None, tools=tools)


def parse_duration(value) -> float | None:
    """Seconds from "7.66s", "2m59.56s", "120ms", "1h2m" or a plain number."""
    if value is None:
        return None
    text = str(value).strip()
    try:
        return float(text)
    except ValueError:
        pass
    parts = re.findall(r"(\d+(?:\.\d+)?)(ms|h|m|s)", text)
    if not parts:
        return None
    scale = {"ms": 0.001, "h": 3600, "m": 60, "s": 1}
    return sum(float(n) * scale[unit] for n, unit in parts)


def seconds_until(value, now: float | None = None) -> float | None:
    """A reset header -> seconds from now. Accepts durations and unix times (s or ms)."""
    now = time.time() if now is None else now
    try:
        number = float(str(value).strip())
    except (TypeError, ValueError):
        return parse_duration(value)
    if number > 1e11:      # unix time in milliseconds (OpenRouter)
        return max(0.0, number / 1000 - now)
    if number > 1e9:       # unix time in seconds
        return max(0.0, number - now)
    return number


def _int(value) -> int | None:
    try:
        return int(float(str(value).strip()))
    except (TypeError, ValueError):
        return None


def estimate_tokens(*texts: str) -> int:
    """A cautious guess (about 3 characters per token), so we don't overflow a small model."""
    return sum(len(t) for t in texts) // 3 + 1


def _http(method: str, url: str, key: str | None, body: dict | None) -> tuple[dict, dict[str, str]]:
    """One HTTP call with the standard library (runs in a thread): (json, lowercase headers)."""
    headers = {"Content-Type": "application/json", "User-Agent": "AI-Hub/0.3", "X-Title": "AI-Hub"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT_S) as response:
            return json.loads(response.read() or b"{}"), {k.lower(): v for k, v in response.headers.items()}
    except urllib.error.HTTPError as exc:
        found = {k.lower(): v for k, v in (exc.headers or {}).items()}
        detail = exc.read().decode("utf-8", errors="replace")[:300]
        try:
            parsed = json.loads(detail)
            err = parsed.get("error") if isinstance(parsed, dict) else None
            detail = (err.get("message") if isinstance(err, dict) else err) or parsed.get("message") or detail
        except (ValueError, AttributeError):
            pass
        retry = seconds_until(found.get("retry-after")) if found.get("retry-after") else None
        if exc.code in (401, 403):
            raise ProviderError(f"the key was rejected ({exc.code})", exc.code) from None
        if exc.code == 429:
            reset = found.get("x-ratelimit-reset-requests") or found.get("x-ratelimit-reset")
            raise ProviderError("rate limit reached", 429, retry or (seconds_until(reset) if reset else None)) from None
        if exc.code == 404:
            raise ProviderError("model not found (it may have been removed)", 404) from None
        raise ProviderError(f"HTTP {exc.code}: {detail}", exc.code) from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ProviderError(f"couldn't reach the server ({getattr(exc, 'reason', exc)})") from None


# ---------- the free models ----------

class FreeModels:
    def __init__(self, db: Database, secrets: SecretStore):
        self.db = db
        self.secrets = secrets
        self.limits: dict[str, FreeLimit] = {}   # "provider/model" -> what the provider told us (in memory)

    # ----- settings -----

    def settings(self) -> FreeSettings:
        return FreeSettings(**(self.db.get_setting(SETTINGS_KEY, {}) or {}))

    def save_settings(self, settings: FreeSettings) -> FreeSettings:
        for choice in settings.ladder:
            if choice.provider not in PROVIDERS:
                raise FreeModelsError(f"Unknown provider '{choice.provider}'.")
        if settings.custom_base_url:
            url = settings.custom_base_url.strip().rstrip("/")
            if not re.match(r"^https?://", url):
                raise FreeModelsError("The server address must start with http:// or https://")
            settings.custom_base_url = url
        self.db.set_setting(SETTINGS_KEY, settings.model_dump())
        return settings

    def base_url(self, provider: str, settings: FreeSettings | None = None) -> str:
        if provider == "custom":
            return ((settings or self.settings()).custom_base_url or "").rstrip("/")
        return os.environ.get(f"AIHUB_{provider.upper()}_BASE_URL", PROVIDERS[provider].base_url).rstrip("/")

    def has_access(self, provider: str, settings: FreeSettings | None = None) -> bool:
        if provider not in PROVIDERS:
            return False
        if provider == "custom":
            return bool(self.base_url("custom", settings))
        return self.secrets.has(provider)

    def usable(self, job: str) -> bool:
        """Should this job try free models first?"""
        s = self.settings()
        return s.enabled and s.jobs.get(job, True) and any(self.has_access(c.provider, s) for c in s.ladder)

    def describe(self, choice: FreeChoice) -> str:
        label = PROVIDERS[choice.provider].label if choice.provider in PROVIDERS else choice.provider
        return f"{label} · {choice.model} (free)"

    # ----- the model catalog (for the picker) -----

    def _catalog(self) -> dict:
        return self.db.get_setting(CATALOG_KEY, {}) or {}

    async def refresh(self, provider: str) -> FreeProviderInfo:
        """Ask the provider which models this key can use, keep the free chat ones."""
        if provider not in PROVIDERS:
            raise FreeModelsError(f"Unknown provider '{provider}'.")
        s = self.settings()
        if not self.has_access(provider, s):
            raise FreeModelsError("Add the server address first." if provider == "custom"
                                  else f"Save your {PROVIDERS[provider].label} key first.")
        catalog = self._catalog()
        try:
            data, _ = await asyncio.to_thread(_http, "GET", f"{self.base_url(provider, s)}/models",
                                              self.secrets.get(provider), None)
            raw = data.get("data") if isinstance(data, dict) else None
            if raw is None and isinstance(data, dict) and isinstance(data.get("models"), list):
                raw = data["models"]   # a few servers answer {"models": [...]}
            models = [m for m in (to_free_model(provider, r) for r in raw or [] if isinstance(r, dict)) if m]
            models.sort(key=lambda m: (m.family, m.name.lower()))
            catalog[provider] = {"fetched_at": now_iso(), "models": [m.model_dump() for m in models], "error": None}
        except ProviderError as exc:
            old = catalog.get(provider) or {}
            catalog[provider] = {**old, "error": f"Couldn't load models: {exc}"}
        self.db.set_setting(CATALOG_KEY, catalog)
        return self._info(provider, catalog)

    def _info(self, provider: str, catalog: dict | None = None) -> FreeProviderInfo:
        p = PROVIDERS[provider]
        entry = (catalog if catalog is not None else self._catalog()).get(provider) or {}
        return FreeProviderInfo(
            id=p.id, label=p.label, signup_url=p.signup_url, note=p.note, needs_key=p.needs_key,
            key_saved=self.secrets.has(provider),
            models=[FreeModel(**m) for m in entry.get("models") or []],
            fetched_at=entry.get("fetched_at"), error=entry.get("error"),
        )

    def view(self, keyring_available: bool) -> FreeView:
        catalog = self._catalog()
        return FreeView(settings=self.settings(), providers=[self._info(pid, catalog) for pid in PROVIDERS],
                        limits=dict(self.limits), keyring_available=keyring_available)

    def _context_of(self, choice: FreeChoice) -> int | None:
        for m in (self._catalog().get(choice.provider) or {}).get("models") or []:
            if m.get("id") == choice.model:
                return m.get("context")
        return None

    # ----- limits -----

    def _limit(self, choice: FreeChoice) -> FreeLimit:
        return self.limits.setdefault(f"{choice.provider}/{choice.model}", FreeLimit())

    def _read_headers(self, choice: FreeChoice, headers: dict[str, str]) -> None:
        limit, now = self._limit(choice), time.time()
        limit.last_error, limit.last_ok_at, limit.cooldown_until = None, now, None
        requests_left = _int(headers.get("x-ratelimit-remaining-requests", headers.get("x-ratelimit-remaining")))
        tokens_left = _int(headers.get("x-ratelimit-remaining-tokens"))
        if requests_left is not None:
            limit.remaining_requests = requests_left
            if requests_left <= 0:
                reset = headers.get("x-ratelimit-reset-requests") or headers.get("x-ratelimit-reset")
                limit.cooldown_until = now + (seconds_until(reset, now) or 60)
        if tokens_left is not None:
            limit.remaining_tokens = tokens_left
            reset = seconds_until(headers.get("x-ratelimit-reset-tokens"), now)
            limit.tokens_reset_at = now + reset if reset is not None else None

    def _record_error(self, choice: FreeChoice, exc: ProviderError) -> None:
        limit, now = self._limit(choice), time.time()
        limit.last_error = str(exc)
        if exc.status == 429:
            limit.cooldown_until = now + (exc.retry_after or 60)
        elif exc.status in (401, 403, 404):
            limit.cooldown_until = now + 600     # a bad key or a removed model won't fix itself soon
        else:
            limit.cooldown_until = now + 30      # a timeout or a server hiccup: rest briefly

    def skip_reason(self, choice: FreeChoice, need_tokens: int, settings: FreeSettings | None = None) -> str | None:
        s = settings or self.settings()
        if choice.provider not in PROVIDERS:
            return "unknown provider"
        if not self.has_access(choice.provider, s):
            return "no server address set" if choice.provider == "custom" else "no key saved"
        limit, now = self.limits.get(f"{choice.provider}/{choice.model}"), time.time()
        if limit and limit.cooldown_until and limit.cooldown_until > now:
            why = "rate limit" if (limit.last_error or "").startswith("rate limit") or not limit.last_error else limit.last_error
            return f"{why}; free again in {int(limit.cooldown_until - now) + 1}s"
        context = self._context_of(choice)
        if context and need_tokens > context:
            return f"too much text for its {context:,}-token window"
        if (limit and limit.remaining_tokens is not None and limit.remaining_tokens < need_tokens
                and limit.tokens_reset_at and limit.tokens_reset_at > now):
            return f"only {limit.remaining_tokens:,} tokens left this minute"
        return None

    # ----- asking -----

    async def call(self, choice: FreeChoice, instructions: str, text: str, max_tokens: int = 800,
                   settings: FreeSettings | None = None) -> str:
        """One chat completion on one free model."""
        s = settings or self.settings()
        body = {
            "model": choice.model,
            "messages": [{"role": "system", "content": instructions}, {"role": "user", "content": text}],
            "temperature": 0.2,
            "max_tokens": max_tokens,
        }
        try:
            data, headers = await asyncio.to_thread(
                _http, "POST", f"{self.base_url(choice.provider, s)}/chat/completions",
                self.secrets.get(choice.provider), body)
        except ProviderError as exc:
            self._record_error(choice, exc)
            raise
        self._read_headers(choice, headers)
        usage = data.get("usage") or {}
        if report := summary_result.get():
            report(RunResult(success=bool(data.get("choices")), input_tokens=usage.get("prompt_tokens"),
                             output_tokens=usage.get("completion_tokens"), cost_usd=usage.get("cost") or 0.0))
        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError):
            raise ProviderError(f"unexpected reply: {str(data)[:150]}") from None
        if not content or not str(content).strip():
            raise ProviderError("empty answer")
        return str(content).strip()

    async def ask(self, job: str, instructions: str, text: str, max_tokens: int = 800,
                  validate: Callable[[str], object] | None = None) -> tuple[str, str]:
        """Try the free models in order: (answer, "Groq · model (free)") or FreeModelsError."""
        s = self.settings()
        if not s.enabled or not s.jobs.get(job, True):
            raise FreeModelsError("Free models are off for this job.")
        need = estimate_tokens(instructions, text) + max_tokens
        tried: list[str] = []
        for choice in s.ladder:
            label = self.describe(choice)
            reason = self.skip_reason(choice, need, s)
            if reason:
                tried.append(f"{label}: {reason}")
                continue
            try:
                answer = await self.call(choice, instructions, text, max_tokens, s)
            except ProviderError as exc:
                tried.append(f"{label}: {exc}")
                continue
            if validate is not None and not _passes(validate, answer):
                tried.append(f"{label}: the answer wasn't in the expected format")
                continue
            return answer, label
        raise FreeModelsError("No free model could do it. " + " | ".join(tried) if tried
                              else "No free models are in the list.", tried)

    async def test(self, choice: FreeChoice | None) -> FreeTest:
        """Try one model (or the whole list in order) on a tiny prompt."""
        start = time.monotonic()
        try:
            if choice is not None:
                used = self.describe(choice)
                reason = self.skip_reason(choice, 200)
                if reason:
                    return FreeTest(ok=False, used=used, error=reason)
                answer = await self.call(choice, *TEST_PROMPT, max_tokens=60)
                tried: list[str] = []
            else:
                s = self.settings()
                if not s.ladder:
                    return FreeTest(ok=False, error="Add at least one free model to the list first.")
                tried = []
                answer, used = None, None
                for c in s.ladder:
                    reason = self.skip_reason(c, 200, s)
                    if reason:
                        tried.append(f"{self.describe(c)}: {reason}")
                        continue
                    try:
                        answer, used = await self.call(c, *TEST_PROMPT, max_tokens=60, settings=s), self.describe(c)
                        break
                    except ProviderError as exc:
                        tried.append(f"{self.describe(c)}: {exc}")
                if answer is None:
                    return FreeTest(ok=False, error="No free model answered.", tried=tried)
        except ProviderError as exc:
            return FreeTest(ok=False, used=self.describe(choice) if choice else None, error=str(exc))
        return FreeTest(ok=True, answer=answer, used=used, tried=tried,
                        duration_ms=int((time.monotonic() - start) * 1000))


def _passes(validate: Callable[[str], object], answer: str) -> bool:
    try:
        result = validate(answer)
    except Exception:  # noqa: BLE001 - a parse error just means "try the next model"
        return False
    return result is not None and result is not False
