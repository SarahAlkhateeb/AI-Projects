"""Two cached LLM calls for style eval v2, standard library only (the venv's google-genai import is broken).

claude(): writes the control texts (unstyled explainer, few-shot baseline). Same provider as the writer under test.
gemini(): the cross-provider DIAGNOSTIC judge. Never a gate.
Every reply is stored in eval/v2/cache/<sha>.json, so a rerun makes no calls. Every real call appends one line
to eval/v2/cache/usage.jsonl with token counts and cost.

API shapes checked against the official references on 2026-12-27:
  Anthropic Messages API: POST https://api.anthropic.com/v1/messages (Sonnet 5.x rejects `temperature`, so none is sent).
  Gemini generateContent: POST https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent
    body {contents, systemInstruction, generationConfig{seed, maxOutputTokens, responseMimeType, thinkingConfig{thinkingLevel}}}
    reply candidates[0].content.parts[].text and usageMetadata{promptTokenCount, candidatesTokenCount, thoughtsTokenCount}.
    Gemini 3.6 Flash and newer silently ignore `temperature`; `seed` is sent but determinism is not documented,
    so the disk cache is what makes reruns repeatable.
"""
import hashlib
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from text import V2, root

CACHE = Path(os.getenv("LM_V2_CACHE", V2 / "cache"))
WRITER_MODEL = os.getenv("LM_WRITER_MODEL", "claude-sonnet-5-5")
# gemini-3.6-flash is the better judge but the project key is on the free tier, which allows it 20 requests a day
# (HTTP 429 GenerateRequestsPerDayPerProjectPerModel-FreeTier, seen 2026-12-27). Flash-Lite has usable quota.
JUDGE_MODEL = os.getenv("LM_V2_JUDGE_MODEL", "gemini-3.5-flash-lite")
JUDGE_THINKING = os.getenv("LM_V2_JUDGE_THINKING", "LOW")
# USD per 1M tokens (input, output). Gemini output price includes thinking tokens. Checked 2026-12-27;
# gemini-3.6-flash doubles to 1.50 / 7.50 on 2027-01-01.
PRICES = {"claude-sonnet-5-5": (2.0, 10.0), "claude-sonnet-5-6": (2.0, 10.0), "claude-sonnet-5": (2.0, 10.0),
          "claude-haiku-5-5": (0.10, 0.50), "claude-opus-5-6": (4.0, 20.0),
          "gemini-3.6-flash": (0.75, 3.75), "gemini-3.8-flash": (0.75, 3.75), "gemini-3.5-flash-lite": (0.30, 2.50),
          "gemini-3.1-flash-lite": (0.25, 1.50), "gemini-3.1-pro-preview": (2.0, 12.0)}
MAX_SPEND = float(os.getenv("LM_V2_MAX_USD", "8"))
GEMINI_RPM = float(os.getenv("LM_V2_GEMINI_RPM", "12"))  # free tier: 15 requests a minute on Flash-Lite
calls = {"cached": 0, "api": 0}
_lock = threading.Lock()
_pace = {"lock": threading.Lock(), "next": 0.0}


def _wait_turn():
    """Space Gemini requests so the per-minute quota is not hit."""
    with _pace["lock"]:
        now = time.time()
        wait = max(0.0, _pace["next"] - now)
        _pace["next"] = max(now, _pace["next"]) + 60.0 / GEMINI_RPM
    time.sleep(wait)


class LLMError(RuntimeError):
    pass


def _env(name):
    if os.getenv(name):
        return os.environ[name]
    env = root() / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            k, _, v = line.partition("=")
            if k.strip() == name and v.strip():
                return v.strip().strip("'\"")
    raise LLMError(f"{name} is not set (environment or {env})")


def spend():
    """Total recorded spend in USD and token counts per model, from the usage ledger."""
    out, f = {}, CACHE / "usage.jsonl"
    if f.exists():
        for line in f.read_text().splitlines():
            r = json.loads(line)
            m = out.setdefault(r["model"], {"calls": 0, "in": 0, "out": 0, "usd": 0.0})
            m["calls"] += 1
            m["in"] += r["in"]
            m["out"] += r["out"]
            m["usd"] = round(m["usd"] + r["usd"], 5)
    return {"total_usd": round(sum(m["usd"] for m in out.values()), 4), "by_model": out}


def _post(url, headers, payload, pace=None):
    body = json.dumps(payload).encode()
    for attempt in range(6):
        if pace:
            pace()
        req = urllib.request.Request(url, data=body, headers={**headers, "content-type": "application/json"})
        delay = 3 * 2 ** attempt
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            msg = e.read().decode(errors="replace")[:1500]
            if e.code not in (408, 429, 500, 502, 503, 504, 529) or attempt == 5 or "PerDay" in msg:
                raise LLMError(f"HTTP {e.code}: {msg[:400]}") from None
            hint = re.search(r"retry in ([0-9.]+)s", msg)
            delay = min(70.0, float(hint.group(1)) + 2) if hint else delay
        except (urllib.error.URLError, TimeoutError) as e:
            if attempt == 5:
                raise LLMError(repr(e)) from None
        time.sleep(delay)


def _cached(kind, model, payload, call):
    key = hashlib.sha256(json.dumps([kind, model, payload], sort_keys=True).encode()).hexdigest()[:24]
    f = CACHE / f"{key}.json"
    if f.exists():
        with _lock:
            calls["cached"] += 1
        return json.loads(f.read_text())["text"]
    if os.getenv("LM_V2_OFFLINE"):
        raise LLMError("LM_V2_OFFLINE is set and this prompt is not cached")
    if spend()["total_usd"] >= MAX_SPEND:
        raise LLMError(f"spend cap ${MAX_SPEND} reached (LM_V2_MAX_USD)")
    text, n_in, n_out = call()
    if not text.strip():
        raise LLMError(f"empty reply from {model}")
    p_in, p_out = PRICES.get(model, (0.0, 0.0))
    with _lock:
        calls["api"] += 1
        CACHE.mkdir(parents=True, exist_ok=True)
        with open(CACHE / "usage.jsonl", "a") as u:
            u.write(json.dumps({"t": time.strftime("%Y-%m-%d %H:%M:%S"), "model": model, "in": n_in, "out": n_out,
                                "usd": round((n_in * p_in + n_out * p_out) / 1e6, 6), "priced": model in PRICES}) + "\n")
    f.write_text(json.dumps({"model": model, "payload": payload, "text": text}))
    return text


def claude(system, user, model=None, max_tokens=8000, sample=0):
    """`sample` > 0 asks for another independent reply to the same prompt (it only changes the cache key)."""
    model = model or WRITER_MODEL
    payload = {"model": model, "max_tokens": max_tokens, "system": system,
               "messages": [{"role": "user", "content": user}]}

    def call():
        d = _post("https://api.anthropic.com/v1/messages",
                  {"x-api-key": _env("ANTHROPIC_API_KEY"), "anthropic-version": "2023-06-01"}, payload)
        text = "".join(b["text"] for b in d["content"] if b["type"] == "text")
        return text, d["usage"]["input_tokens"], d["usage"]["output_tokens"]
    return _cached("claude" if not sample else f"claude#{sample}", model, payload, call)


def gemini(system, user, model=None, seed=0, thinking=None, max_tokens=4000):
    """JSON-mode reply from Gemini as a dict."""
    model = model or JUDGE_MODEL
    payload = {"contents": [{"role": "user", "parts": [{"text": user}]}],
               "systemInstruction": {"parts": [{"text": system}]},
               "generationConfig": {"seed": seed, "maxOutputTokens": max_tokens,
                                    "responseMimeType": "application/json",
                                    "thinkingConfig": {"thinkingLevel": thinking or JUDGE_THINKING}}}

    def call():
        d = _post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                  {"x-goog-api-key": _env("GOOGLE_API_KEY")}, payload, pace=_wait_turn)
        cand = (d.get("candidates") or [{}])[0]
        text = "".join(p.get("text", "") for p in cand.get("content", {}).get("parts", []) if not p.get("thought"))
        if not text.strip():
            raise LLMError(f"no text from {model}: finishReason={cand.get('finishReason')} "
                           f"promptFeedback={d.get('promptFeedback')}")
        u = d.get("usageMetadata", {})
        return text, u.get("promptTokenCount", 0), u.get("candidatesTokenCount", 0) + u.get("thoughtsTokenCount", 0)
    text = _cached("gemini", model, payload, call)
    start, end = text.find("{"), text.rfind("}")
    return json.loads(text[start:end + 1])
