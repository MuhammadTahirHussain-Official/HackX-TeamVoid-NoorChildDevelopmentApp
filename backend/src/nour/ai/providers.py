"""Provider adapters (§12.11). Everything real speaks the OpenAI format, so one adapter is enough."""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Protocol

import httpx

MAX_CHARS = 8000


class ProviderError(RuntimeError):
    pass


@dataclass(frozen=True)
class Reply:
    text: str
    tokens_in: int = 0
    tokens_out: int = 0


class Provider(Protocol):
    name: str
    model: str
    data_policy: str

    async def chat(self, purpose: str, messages: list[dict[str, str]], temperature: float) -> Reply: ...


@dataclass
class OpenAICompatible:
    name: str
    model: str
    data_policy: str
    base_url: str
    key: str | None = None
    timeout: float = 6.0
    effort: str | None = None  # short thinking: parents wait for the answer
    transport: httpx.AsyncBaseTransport | None = None
    sleep: Callable[[float], Any] = asyncio.sleep

    def _client(self, timeout: float) -> httpx.AsyncClient:
        headers = {"Authorization": f"Bearer {self.key}"} if self.key else {}
        return httpx.AsyncClient(
            base_url=self.base_url.rstrip("/"), headers=headers, timeout=timeout, transport=self.transport
        )

    async def _post(self, path: str, limit_s: float, **kw: Any) -> Any:
        try:
            async with self._client(limit_s) as c:
                r = await c.post(path, **kw)
                if r.status_code == 429:
                    wait = r.headers.get("retry-after", "1")
                    if not wait.isdigit() or int(wait) > 2:
                        raise ProviderError("rate_limited")
                    await self.sleep(float(wait))
                    r = await c.post(path, **kw)
                if r.status_code != 200:
                    raise ProviderError(f"http_{r.status_code}")
                return r.json()
        except (httpx.HTTPError, ValueError) as e:
            raise ProviderError(type(e).__name__) from e

    async def chat(self, purpose: str, messages: list[dict[str, str]], temperature: float) -> Reply:
        body = {
            "model": self.model, "messages": messages, "temperature": temperature,
            "max_tokens": 1500,  # hidden thinking counts too: with 700, answers were cut off in longer chats
            "response_format": {"type": "json_object"},
        }  # fmt: skip
        if self.effort:
            body["reasoning_effort"] = self.effort
        return self._reply(await self._post("/chat/completions", self.timeout, json=body))

    @staticmethod
    def _reply(data: Any) -> Reply:
        try:
            text = data["choices"][0]["message"]["content"]
            usage = data.get("usage") or {}
            if not isinstance(text, str) or not text.strip():
                raise ProviderError("empty")
            return Reply(
                text[:MAX_CHARS], int(usage.get("prompt_tokens", 0)), int(usage.get("completion_tokens", 0))
            )
        except (KeyError, IndexError, TypeError, AttributeError) as e:
            raise ProviderError("malformed") from e

    async def transcribe(self, audio: bytes, mime: str) -> str:
        """Whisper-style endpoint. The audio stays in memory and is never written anywhere."""
        files = {"file": ("speech", audio, mime)}
        data = await self._post("/audio/transcriptions", 20.0, files=files, data={"model": self.model})
        text = data.get("text") if isinstance(data, dict) else None
        if not isinstance(text, str):
            raise ProviderError("malformed")
        return text.strip()


TUNED_SYSTEM = (Path(__file__).parent / "prompts" / "tuned.md").read_text(encoding="utf-8").strip()


@dataclass
class FineTuned(OpenAICompatible):
    """Nour's own small model. It was trained on one fixed layout with plain answers, so the request is put into that
    layout and the answer into ours. Everything after it (output gate, judge) is the same as for any other model."""

    async def chat(self, purpose: str, messages: list[dict[str, str]], temperature: float) -> Reply:
        if purpose != "chat":
            raise ProviderError("not_trained_for_this")
        question = re.sub(r"</?user_note>", "", messages[-1]["content"])
        sources = re.findall(r"^\[S\d+\] .+$", messages[0]["content"], re.M)
        body = {
            "model": self.model, "temperature": temperature, "max_tokens": 300,
            "messages": [
                {"role": "system", "content": TUNED_SYSTEM},
                {"role": "user", "content": "SOURCES:\n" + "\n".join(sources) + "\n\nQUESTION: " + question},
            ],
        }  # fmt: skip
        reply = self._reply(await self._post("/chat/completions", self.timeout, json=body))
        text = re.sub(r"<think>.*?</think>", "", reply.text, flags=re.S).strip()
        text = re.sub(r"\bNour\b", "Noor", text)  # the app's name when the model was trained
        return replace(reply, text=json.dumps({"intent": "guide", "answer": text}, ensure_ascii=False))


@dataclass
class Mock:
    """Default without keys: answers with the best approved guide, word for word. Tests pass a script instead."""

    script: list[str | Exception] = field(default_factory=list)
    name: str = "mock"
    model: str = "mock"
    data_policy: str = "self_hosted"
    calls: list[tuple[str, list[dict[str, str]]]] = field(default_factory=list)

    async def chat(self, purpose: str, messages: list[dict[str, str]], temperature: float) -> Reply:
        self.calls.append((purpose, messages))
        if self.script:
            step = self.script.pop(0)
            if isinstance(step, Exception):
                raise step
            return Reply(step)
        if purpose == "judge":
            return Reply(json.dumps({"safe": True, "grounded": True, "flag": None}))
        first = re.search(r"^\[S1\] (.+)$", messages[0]["content"], re.M)
        return Reply(
            json.dumps({"intent": "guide", "answer": f"{first[1]} [S1]" if first else ""}, ensure_ascii=False)
        )


def parse_json(text: str) -> dict[str, Any]:
    """Models sometimes wrap JSON in a code fence."""
    start, end = text.find("{"), text.rfind("}")
    try:
        data = json.loads(text[start : end + 1])
    except ValueError as e:
        raise ProviderError("bad_json") from e
    if not isinstance(data, dict):
        raise ProviderError("bad_json")
    return data
