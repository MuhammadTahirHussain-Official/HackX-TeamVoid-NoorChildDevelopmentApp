"""The only way to a model (D-09): routes, data-class gate, name check, cool-down and a metadata log."""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from nour.ai.providers import FineTuned, Mock, OpenAICompatible, Provider, ProviderError, parse_json
from nour.config import Settings
from nour.content.library import read_yaml
from nour.core.placeholders import Scrubber

DataClass = Literal["public_content", "fictional", "pilot_real"]
COOL_DOWN_S = 120.0
MAX_FAILURES = 3
LOCAL_ONLY = frozenset(
    {"month_insight"}
)  # read by a model on our own computer or by nobody, whatever routes.yaml says


class AllProvidersDown(RuntimeError):
    pass


@dataclass(frozen=True)
class Run:
    """What is logged about a call: never the content."""

    purpose: str
    provider: str
    model: str
    status: str
    data_class: str
    latency_ms: int = 0
    tokens_in: int = 0
    tokens_out: int = 0


class AIGateway:
    def __init__(
        self, providers: dict[str, Provider], routes: dict[str, list[str]], *, pilot: bool = False,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:  # fmt: skip
        self.providers = {n: p for n, p in providers.items() if not (pilot and p.data_policy == "may_train")}
        self.routes = routes
        self.clock = clock
        self._failures: dict[str, int] = {}
        self._until: dict[str, float] = {}

    def route(self, purpose: str) -> list[Provider]:
        return [self.providers[n] for n in self.routes.get(purpose, []) if n in self.providers]

    def has_other(self, purpose: str, author: str) -> bool:
        """Another real model could answer instead of this one right now."""
        return any(
            p.name not in (author, "mock") and self._until.get(p.name, 0) <= self.clock()
            for p in self.route(purpose)
        )

    def is_local(self, name: str) -> bool:
        return name in self.providers and self.providers[name].data_policy == "self_hosted"

    def _allowed(
        self, p: Provider, purpose: str, data_class: DataClass, log: list[Run], local: bool = False
    ) -> bool:
        away = (local or purpose in LOCAL_ONLY) and p.data_policy != "self_hosted"
        if away or (data_class == "pilot_real" and p.data_policy == "may_train"):
            log.append(Run(purpose, p.name, p.model, "blocked_by_gate", data_class))
            return False
        return self._until.get(p.name, 0) <= self.clock()

    def _result(self, p: Provider, ok: bool) -> None:
        n = 0 if ok else self._failures.get(p.name, 0) + 1
        self._failures[p.name] = n % MAX_FAILURES
        if n >= MAX_FAILURES:
            self._until[p.name] = self.clock() + COOL_DOWN_S

    async def chat_json(
        self, purpose: str, system: str, messages: Sequence[dict[str, str]], *, data_class: DataClass, scrubber: Scrubber,
        log: list[Run], temperature: float = 0.3, avoid: str | None = None,
        private: str = "", local_only: bool = False,
    ) -> dict[str, Any]:  # fmt: skip
        """`system` holds approved content and prepared context; `messages` hold what people wrote. All are checked.
        `private` is added to `system` only for a model on our own computer; `local_only` uses no other model."""
        for m in messages:
            scrubber.assert_no_identifiers(m["content"])
        for p in sorted(
            self.route(purpose), key=lambda p: p.name == avoid
        ):  # `avoid` goes last, the rest keep their order
            if not self._allowed(p, purpose, data_class, log, local_only):
                continue
            start = self.clock()
            status, reply = "ok", None
            try:
                text = f"{system}\n{private}" if private and p.data_policy == "self_hosted" else system
                reply = await p.chat(purpose, [{"role": "system", "content": text}, *messages], temperature)
                return parse_json(reply.text)
            except ProviderError as e:
                status = str(e)[:40]
            finally:
                self._result(p, status == "ok")
                log.append(
                    Run(
                        purpose, p.name, p.model, status, data_class, int((self.clock() - start) * 1000),
                        reply.tokens_in if reply else 0, reply.tokens_out if reply else 0,
                    )
                )  # fmt: skip
        raise AllProvidersDown(purpose)

    async def transcribe(self, audio: bytes, mime: str, *, data_class: DataClass, log: list[Run]) -> str:
        for p in self.route("stt"):
            if isinstance(p, OpenAICompatible) and self._allowed(p, "stt", data_class, log):
                try:
                    text = await p.transcribe(audio, mime)
                    self._result(p, True)
                    log.append(Run("stt", p.name, p.model, "ok", data_class))
                    return text
                except ProviderError as e:
                    self._result(p, False)
                    log.append(Run("stt", p.name, p.model, str(e)[:40], data_class))
        raise AllProvidersDown("stt")


def make_gateway(settings: Settings) -> AIGateway:
    data = read_yaml(Path(__file__).parent / "routes.yaml")
    providers: dict[str, Provider] = {"mock": Mock()}
    for name, c in data["providers"].items():
        key = getattr(settings, c["key"]) if "key" in c else None
        url = c.get("base_url") or (getattr(settings, c["url_from"]) if "url_from" in c else None)
        if url and (key or "key" not in c):
            secret = key.get_secret_value() if key else None
            kind = FineTuned if c.get("layout") == "nour" else OpenAICompatible
            limit = float(c.get("timeout_s", data["timeout_s"]))
            providers[name] = kind(name, c["model"], c["data_policy"], url, secret, limit, c.get("effort"))
    routes = {k: list(v) for k, v in data["routes"].items()}
    if settings.chat_model == "nour":
        routes["chat"].insert(routes["chat"].index("ollama"), "ollama_nour")  # after the fast hosted models
    if any(n in providers for n in routes["chat"] if n != "mock"):
        # The stand-in judge approves everything: fine for its own quotes, never for what a real model wrote.
        routes["judge"].remove("mock")
    return AIGateway(providers, routes, pilot=settings.app_env == "pilot")
