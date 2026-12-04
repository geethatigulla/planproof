"""Model adapters. API keys are read from environment variables only.

providers
  gemini   Google Gemini REST API            env GEMINI_API_KEY
  openai   any OpenAI-compatible endpoint    env OPENAI_API_KEY  (or --key-env), --base-url
           e.g. OpenRouter: --base-url https://openrouter.ai/api/v1 --key-env OPENROUTER_API_KEY
  prior    no model: answers the most common gold answer of the task's family
           (a 'knows the dataset, never looks' baseline)
"""
from __future__ import annotations

import base64
import os
import threading
import time
from collections import Counter

import requests

BLIND_NOTE = "(No image is attached. Give your best guess in the requested format.)"


class RateLimiter:
    def __init__(self, rpm: float):
        self.interval = 60.0 / rpm if rpm > 0 else 0.0
        self.lock = threading.Lock()
        self.next = 0.0

    def wait(self):
        if not self.interval:
            return
        with self.lock:
            now = time.monotonic()
            t = max(now, self.next)
            self.next = t + self.interval
        time.sleep(max(0.0, t - time.monotonic()))


def _b64(path: str) -> str:
    with open(path, "rb") as fh:
        return base64.b64encode(fh.read()).decode()


def _post(url, headers, body, timeout=120, retries=6):
    delay = 5.0
    for i in range(retries):
        try:
            r = requests.post(url, headers=headers, json=body, timeout=timeout)
        except requests.RequestException as e:
            err = f"network: {e}"
        else:
            if r.status_code == 200:
                return r.json()
            err = f"HTTP {r.status_code}: {r.text[:300]}"
            if r.status_code not in (429, 500, 502, 503, 504):
                raise RuntimeError(err)
        time.sleep(delay)
        delay = min(delay * 2, 90)
    raise RuntimeError(err)


class Gemini:
    def __init__(self, model: str, key_env: str = "GEMINI_API_KEY", thinking: str | None = None, **_):
        self.model = model
        self.key = os.environ.get(key_env)
        if not self.key:
            raise SystemExit(f"Set {key_env} in your environment first.")
        self.thinking = thinking

    def ask(self, prompt: str, image_path: str | None) -> str:
        parts = []
        if image_path:
            parts.append({"inline_data": {"mime_type": "image/png", "data": _b64(image_path)}})
        parts.append({"text": prompt})
        gen = {"temperature": 0, "maxOutputTokens": 2048}
        if self.thinking is not None:
            gen["thinkingConfig"] = ({"thinkingBudget": int(self.thinking)} if self.thinking.isdigit()
                                     else {"thinkingLevel": self.thinking})
        body = {"contents": [{"role": "user", "parts": parts}], "generationConfig": gen}
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
        data = _post(url, {"x-goog-api-key": self.key, "Content-Type": "application/json"}, body)
        cands = data.get("candidates") or []
        if not cands:
            return ""
        return "".join(p.get("text", "") for p in cands[0].get("content", {}).get("parts", [])
                       if not p.get("thought"))

    @staticmethod
    def list_models(key_env: str = "GEMINI_API_KEY") -> list[str]:
        key = os.environ.get(key_env)
        if not key:
            raise SystemExit(f"Set {key_env} in your environment first.")
        r = requests.get("https://generativelanguage.googleapis.com/v1beta/models",
                         headers={"x-goog-api-key": key}, params={"pageSize": 200}, timeout=30)
        r.raise_for_status()
        return [m["name"].split("/", 1)[1] for m in r.json().get("models", [])
                if "generateContent" in m.get("supportedGenerationMethods", [])]


class OpenAICompat:
    def __init__(self, model: str, base_url: str = "https://api.openai.com/v1",
                 key_env: str = "OPENAI_API_KEY", **_):
        self.model = model
        self.base = base_url.rstrip("/")
        self.key = os.environ.get(key_env)
        if not self.key:
            raise SystemExit(f"Set {key_env} in your environment first.")

    def ask(self, prompt: str, image_path: str | None) -> str:
        content = [{"type": "text", "text": prompt}]
        if image_path:
            content.append({"type": "image_url",
                            "image_url": {"url": f"data:image/png;base64,{_b64(image_path)}"}})
        body = {"model": self.model, "temperature": 0, "max_tokens": 1024,
                "messages": [{"role": "user", "content": content}]}
        data = _post(f"{self.base}/chat/completions",
                     {"Authorization": f"Bearer {self.key}", "Content-Type": "application/json"}, body)
        return (data["choices"][0]["message"].get("content") or "").strip()


class Prior:
    """Most common gold answer per family -- needs the task list, never the image."""

    def __init__(self, tasks: list[dict], **_):
        by_fam: dict[str, Counter] = {}
        for t in tasks:
            a = t["answer"]
            key = ", ".join(a) if isinstance(a, list) else str(a)
            by_fam.setdefault(t["family"], Counter())[key] += 1
        self.best = {f: c.most_common(1)[0][0] for f, c in by_fam.items()}
        self.model = "majority"

    def ask_task(self, task: dict) -> str:
        return self.best[task["family"]]
