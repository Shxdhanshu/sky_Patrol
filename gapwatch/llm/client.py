"""HTTP client for OpenAI-compatible LLM providers (Gemini, Groq) with zero-dependency .env loading,
retry/failover, daily caps, sanitized error bodies, and per-provider telemetry."""
import json
import os
import re
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
PROVIDERS = {   # USD per 1M tokens (input, output)
    "gemini": dict(
        url="https://generativelanguage.googleapis.com/v1beta/openai",
        key="GEMINI_API_KEY",
        model="gemini-3.5-flash-lite",
        price=(0.30, 2.50),
        sees_pictures=True,
    ),
    "groq": dict(
        url="https://api.groq.com/openai/v1",
        key="GROQ_API_KEY",
        model="openai/gpt-oss-120b",
        price=(0.33, 0.71),
        sees_pictures=False,
    ),
}
# Free limits are counted per model, so a spare model keeps the AI on when the first one is busy. Same key, tried after both main models.
for _name, _model, _of in (("groq-spare", "openai/gpt-oss-20b", "groq"), ("gemini-spare", "gemini-3.1-flash-lite", "gemini"), ("groq-spare2", "qwen/qwen3.8-27b", "groq")):
    PROVIDERS[_name] = dict(PROVIDERS[_of], model=_model)
TRY_AGAIN = {429, 500, 502, 503, 504}


def load_dotenv(path=None):
    """Load KEY=VALUE pairs from .env without overriding existing environment variables."""
    target = Path(path) if path else ROOT / ".env"
    if not target.is_file():
        return False
    for raw in target.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.strip().strip('"').strip("'")
        if k and k not in os.environ:
            os.environ[k] = v
    return True


def _extract_error(response, secret=""):
    """Short, sanitized error message from a failed HTTP response."""
    msg = ""
    try:
        body = response.json()
        if isinstance(body, list) and body:
            body = body[0]
        if isinstance(body, dict):
            err = body.get("error")
            if isinstance(err, dict):
                msg = str(err.get("message") or "")
            elif err:
                msg = str(err)
            elif body.get("message"):
                msg = str(body["message"])
    except (ValueError, TypeError):
        msg = (response.text or "")[:120]
    msg = re.sub(r"\borg[_-]\w+", "[hidden]", " ".join(msg.split()))[:140]      # this text is shown on a public page
    if secret and len(secret) > 6:
        msg = msg.replace(secret, "[REDACTED]")
    return f"HTTP {response.status_code}" + (f": {msg}" if msg else "")


def _rest(response):
    """Seconds to leave a busy model alone: what it asks for, or a minute."""
    try:
        return min(max(float(response.headers.get("retry-after", "")), 2), 3600)
    except ValueError:
        return 60


def _allow_null(tools):
    """Groq's models fill optional fields with null, and Groq then refuses its own model's call. Say that null is fine."""
    out = json.loads(json.dumps(tools))
    for t in out:
        p = t["function"]["parameters"]
        for name, field in p["properties"].items():
            if name not in p["required"]:
                field["type"] = [field["type"], "null"]
                if "enum" in field:
                    field["enum"].append(None)
    return out


class LLMUnavailable(Exception):
    """No configured model could answer. Caller must degrade gracefully to offline mode."""


class Client:
    def __init__(self, env=None, transport=None, pause=0.6):
        if env is None:
            load_dotenv()
        self.env = os.environ if env is None else env
        self.http = httpx.Client(timeout=float(self.env.get("LLM_TIMEOUT_S") or 15), transport=transport)
        self.pause = pause
        self.daily_cap = int(self.env.get("LLM_DAILY_CAP") or 400)
        self.resting = {}       # provider -> epoch seconds until retry allowed
        self.day, self.today = None, 0
        self.log = []           # ring buffer of recent calls

    def _key(self, name):
        """A key pasted with spaces, quotes or a line break is the most common setup mistake, so clean it."""
        return (self.env.get(PROVIDERS[name]["key"]) or "").strip().strip("\"'").strip()

    def ready(self, picture=False):
        order = [p.strip() for p in (self.env.get("LLM_ORDER") or "gemini,groq").split(",") if p.strip()]
        order += [p for p in PROVIDERS if "-" in p and p.split("-")[0] in order]
        return [
            p for p in order
            if p in PROVIDERS and self._key(p)
            and (PROVIDERS[p]["sees_pictures"] or not picture)
        ]

    def model_for(self, name):
        return (self.env.get(f"{name.upper()}_MODEL") or "").strip() or PROVIDERS[name]["model"]

    def status(self):
        names = self.ready()
        ok_calls = [c for c in self.log if not c["error"]]
        by_provider = {}
        for name in names:
            rows = [c for c in self.log if c["provider"] == name]
            ok = [c for c in rows if not c["error"]]
            by_provider[name] = dict(
                model=self.model_for(name),
                calls=len(rows),
                errors=len(rows) - len(ok),
                avg_ms=round(sum(c["ms"] for c in ok) / len(ok)) if ok else None,
                tokens=sum(c["tokens"] for c in ok),
                dollars=round(sum(c["dollars"] for c in ok), 6),
                resting=self.resting.get(name, 0) > time.time(),
            )
        return dict(
            on=bool(names),
            providers=names,
            models={n: self.model_for(n) for n in names},
            calls_today=self.today,
            daily_cap=self.daily_cap,
            avg_ms=round(sum(c["ms"] for c in ok_calls) / len(ok_calls)) if ok_calls else None,
            total_tokens=sum(c["tokens"] for c in ok_calls),
            total_dollars=round(sum(c["dollars"] for c in ok_calls), 6),
            by_provider=by_provider,
            recent=self.log[-12:],
        )

    def ask(self, messages, job, tools=None, as_json=False, picture=False, only=None, deadline=None):
        """Try each provider in order, twice each (spare models once). Returns the assistant message dict.

        only = use just this provider. deadline = time.time() after which no new request may start."""
        providers = [p for p in self.ready(picture) if only in (None, p)]
        if not providers:
            raise LLMUnavailable("no API key is set")
        today = time.strftime("%Y-%m-%d")
        if self.day != today:
            self.day, self.today = today, 0
        if self.today >= self.daily_cap:
            raise LLMUnavailable("today's call limit is used up")
        backup = only is not None and len(self.ready(picture)) > 1       # do not wait on a busy provider if another can take over
        problem = "all providers are resting after errors"
        for name in providers:
            if self.resting.get(name, 0) > time.time():
                continue
            p = PROVIDERS[name]
            api_key = self._key(name)
            body = dict(model=self.model_for(name), messages=messages, temperature=0)
            if tools:
                body["tools"] = _allow_null(tools) if name.startswith("groq") else tools
            if as_json:
                body["response_format"] = {"type": "json_object"}
            rest = 60
            for attempt in range(1 if "-" in name else 2):
                began = time.time()
                left = deadline - began if deadline is not None else 60
                if left < 2:
                    raise LLMUnavailable("out of time")
                self.today += 1
                try:
                    r = self.http.post(
                        p["url"] + "/chat/completions",
                        json=body,
                        headers={"Authorization": f"Bearer {api_key}"},
                        timeout=min(left, float(self.env.get("LLM_TIMEOUT_S") or 10)),
                    )
                    if r.status_code == 200:
                        data = r.json()
                        message = data["choices"][0]["message"]
                        use = data.get("usage") or {}
                        tokens = (use.get("prompt_tokens", 0), use.get("completion_tokens", 0))
                        self._note(name, job, began, tokens, p["price"])
                        return message
                    problem, rest = f"{name} {_extract_error(r, api_key)}", _rest(r)
                    # Groq answers 400 when the model writes a broken tool call; asking again usually works
                    bad_call = r.status_code == 400 and "tool" in problem.lower()
                    again = r.status_code in TRY_AGAIN or bad_call
                    if r.status_code == 400 and not bad_call:      # our request was bad (a broken photo, say); the provider is fine
                        self._note(name, job, began, (0, 0), p["price"], problem)
                        raise LLMUnavailable(problem)
                except (httpx.HTTPError, json.JSONDecodeError, KeyError, IndexError, TypeError) as e:
                    problem, again, bad_call = f"{name}: {type(e).__name__}", True, False
                self._note(name, job, began, (0, 0), p["price"], problem)
                if not again or (backup and not bad_call):
                    break
                time.sleep(self.pause * (attempt + 1))
            self.resting[name] = time.time() + (rest if "429" in problem or "401" in problem or "403" in problem else 15)
        raise LLMUnavailable(problem)

    def check(self):
        """Send one tiny real request to every provider with a key. A key that is present can still be wrong."""
        out = {}
        for name in PROVIDERS:
            if not self._key(name):
                out[name] = dict(ok=False, problem=f"{PROVIDERS[name]['key']} is not set on this server")
                continue
            self.resting.pop(name, None)
            began = time.time()
            try:
                self.ask([{"role": "user", "content": "Reply with the single word OK."}], "key check", only=name, deadline=began + 12)
                out[name] = dict(ok=True, model=self.model_for(name), ms=round(1000 * (time.time() - began)))
            except LLMUnavailable as e:
                out[name] = dict(ok=False, model=self.model_for(name), problem=str(e))
        return out

    def _note(self, provider, job, began, tokens, price, error=None):
        entry = dict(
            provider=provider,
            job=job,
            ms=round(1000 * (time.time() - began)),
            tokens=sum(tokens),
            dollars=round((tokens[0] * price[0] + tokens[1] * price[1]) / 1e6, 6),
            error=error,
        )
        self.log = (self.log + [entry])[-50:]
