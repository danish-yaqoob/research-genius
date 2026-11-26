"""Provider routing, strict JSON extraction, and request transport."""
import json
import math
import os
import re
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .store import Problem

ROLES = {
    "lead": "Lead Research Agent",
    "hypothesis": "Hypothesis Generation",
    "reasoning": "Mathematical Reasoning",
    "proof": "Proof Development",
    "verification": "Proof Verification",
    "critique": "Critical Review",
    "counterexample": "Counterexample Discovery",
    "simulation": "Simulation & Experimentation",
    "coding": "Coding",
    "literature": "Literature Review",
    "synthesis": "Research Synthesis",
}

PROVIDERS = {
    "openai": ("https://api.openai.com/v1", "OPENAI_API_KEY"),
    "anthropic": ("https://api.anthropic.com/v1", "ANTHROPIC_API_KEY"),
    "deepseek": ("https://api.deepseek.com", "DEEPSEEK_API_KEY"),
    "qwen": ("", "DASHSCOPE_API_KEY"),
    "compatible": ("", "COMPATIBLE_API_KEY"),
    "local": ("http://127.0.0.1:11434/v1", "LOCAL_API_KEY"),
}


class ProviderError(Exception):
    def __init__(self, message, retryable=False):
        super().__init__(message)
        self.retryable = retryable


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def retrieve(url, headers=None, payload=None, timeout=12):
    request = Request(url, data=json.dumps(payload, allow_nan=False).encode() if payload is not None else None,
                      headers={"User-Agent": "ResearchGenius/1.0", **(headers or {})})
    with build_opener(NoRedirect()).open(request, timeout=timeout) as response:
        raw = response.read(2_000_001)
    if len(raw) > 2_000_000:
        raise ProviderError("Response exceeded the transport limit.")
    return raw


def structured(value):
    if not isinstance(value, str):
        raise ProviderError("Provider did not return text.")
    value = re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", value.strip(), flags=re.I)
    try:
        data = json.loads(value)
        if not isinstance(data, dict):
            raise ValueError
        json.dumps(data, allow_nan=False)
        return data
    except (ValueError, TypeError, RecursionError) as error:
        raise ProviderError("Provider returned an invalid JSON object.") from error


class Registry:
    def __init__(self, path):
        config = json.loads(Path(path).read_text(encoding="utf-8")) if path and Path(path).exists() else {}
        self.models = config.get("models", {})
        self.defaults = self.validate_routes(config.get("routes", {}))
        for name, entry in self.models.items():
            if not isinstance(entry, dict) or entry.get("provider") not in PROVIDERS or not entry.get("model"):
                raise ValueError(f"Invalid model configuration for {name}.")
            for field in ("input_per_million", "output_per_million"):
                value = entry.get(field)
                if value is not None and (type(value) not in (int, float) or value < 0 or not math.isfinite(value)):
                    raise ValueError(f"Invalid price for {name}.")

    def validate_routes(self, routes):
        if not isinstance(routes, dict):
            raise Problem("Expected role-to-model arrays.")
        for role, names in routes.items():
            if (role not in ROLES or not isinstance(names, list) or len(names) > (1 if role == "lead" else 3)
                    or not all(isinstance(name, str) and name in self.models for name in names)
                    or len(set(names)) != len(names)):
                raise Problem(f"Invalid model route for {role}.")
        return routes

    def select(self, project, role):
        return project["routes"].get(role) or self.defaults.get(role) or project["routes"].get("lead") or self.defaults.get("lead", [])

    @staticmethod
    def endpoint(entry):
        provider = entry["provider"]
        default, key_variable = PROVIDERS[provider]
        base = (os.environ.get(entry.get("base_env", "")) or entry.get("base_url") or default).rstrip("/")
        key = os.environ.get(entry.get("key_env", key_variable), "").strip()
        parsed = urlparse(base)
        if (not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment
                or (parsed.scheme != "https" and not (provider == "local" and parsed.scheme == "http"))):
            raise ProviderError(f"Configure a valid base URL for {provider}.")
        if provider not in {"local", "compatible"} and not key:
            raise ProviderError(f"Missing API credentials for {provider}.")
        return base, key

    def public(self):
        entries = {}
        for name, entry in self.models.items():
            public_fields = ("provider", "model", "context", "tools", "capabilities", "strengths", "preferences",
                             "input_per_million", "output_per_million")
            entries[name] = {field: entry.get(field) for field in public_fields}
            try:
                self.endpoint(entry)
                entries[name]["configured"] = True
            except ProviderError:
                entries[name]["configured"] = False
        return {"models": entries, "roles": ROLES, "routes": self.defaults}

    def complete(self, name, system, prompt, max_tokens, timeout):
        entry = self.models[name]
        base, key = self.endpoint(entry)
        headers = {"Content-Type": "application/json"}
        messages = [{"role": "user", "content": prompt}]
        payload = {"model": entry["model"], "messages": messages}
        anthropic = entry["provider"] == "anthropic"
        if anthropic:
            headers.update({"x-api-key": key, "anthropic-version": "2023-06-01"})
            path = "/messages"
            payload.update({"system": system, "max_tokens": max_tokens})
        else:
            if key:
                headers["Authorization"] = "Bearer " + key
            path = "/chat/completions"
            messages.insert(0, {"role": "system", "content": system})
            limit_field = entry.get("max_tokens_field", "max_completion_tokens" if entry["provider"] == "openai" else "max_tokens")
            payload[limit_field] = max_tokens
            if entry.get("json_mode"):
                payload["response_format"] = {"type": "json_object"}
        try:
            result = json.loads(retrieve(base + path, headers, payload, timeout))
        except HTTPError as error:
            raise ProviderError(f"Provider HTTP {error.code}.", error.code in {429, 502, 503, 504}) from None
        except (URLError, TimeoutError, OSError):
            raise ProviderError("Provider could not be reached or timed out.") from None
        except (ValueError, RecursionError):
            raise ProviderError("Provider returned invalid transport JSON.") from None
        try:
            usage = result.get("usage") or {}
            if anthropic:
                text = "\n".join(part["text"] for part in result["content"] if part.get("type") == "text")
                tokens = (usage.get("input_tokens"), usage.get("output_tokens"))
            else:
                text = result["choices"][0]["message"]["content"]
                tokens = (usage.get("prompt_tokens"), usage.get("completion_tokens"))
            return text, tuple(count if type(count) is int and count >= 0 else None for count in tokens)
        except (AttributeError, TypeError, KeyError, IndexError):
            raise ProviderError("Unexpected provider response schema.") from None


def estimated_cost(entry, tokens_in, tokens_out):
    prices = (entry.get("input_per_million"), entry.get("output_per_million"))
    if any(value is None for value in (*prices, tokens_in, tokens_out)):
        return None
    return (prices[0] * tokens_in + prices[1] * tokens_out) / 1_000_000

