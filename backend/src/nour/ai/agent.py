"""A small agent loop: the model looks things up with read-only tools, then hands in a decision that code checks.

The model can only name a tool or finish. It never changes anything, and it never sees more than a tool returns.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from typing import Any

from nour.ai.gateway import AIGateway, AllProvidersDown, DataClass, Run
from nour.core.placeholders import Scrubber

MAX_STEPS = 4
MAX_BAD = 2
Tool = Callable[[str], object]


class AgentFailed(RuntimeError):
    """No usable decision. The caller falls back to its fixed rules."""


async def run_agent[T](
    gateway: AIGateway, purpose: str, system: str, task: str, tools: Mapping[str, Tool], finish: Callable[[dict[str, Any]], T],
    *, data_class: DataClass, scrubber: Scrubber, log: list[Run], check: str | None = None,
) -> T:  # fmt: skip
    """`finish` raises ValueError with a reason when the decision breaks a rule; the model gets one more try.

    `check` is the instruction for a second model, which must agree before the decision is used.
    """
    messages = [{"role": "user", "content": scrubber.scrub(task)}]
    bad = 0
    for _ in range(MAX_STEPS):
        try:
            reply = await gateway.chat_json(
                purpose, system, messages, data_class=data_class, scrubber=scrubber, log=log, temperature=0.2
            )
        except AllProvidersDown as e:
            raise AgentFailed("no_model") from e
        name = reply.get("tool")
        if isinstance(name, str) and name in tools:
            answer = json.dumps(tools[name](str(reply.get("input", ""))), ensure_ascii=False)
        else:
            try:
                result = finish(reply)
            except (ValueError, KeyError, TypeError, AttributeError) as e:
                bad += 1
                if bad == MAX_BAD:
                    raise AgentFailed("bad_decision") from e
                answer = f"Not accepted: {e if isinstance(e, ValueError) else 'wrong format'}. Try again."
            else:
                if check:
                    await _second_opinion(gateway, check, task, reply, data_class, scrubber, log)
                return result
        messages += [
            {"role": "assistant", "content": scrubber.scrub(json.dumps(reply, ensure_ascii=False))},
            {"role": "user", "content": scrubber.scrub(answer)},
        ]
    raise AgentFailed("too_many_steps")


async def _second_opinion(
    gateway: AIGateway, check: str, task: str, decision: dict[str, Any], data_class: DataClass, scrubber: Scrubber,
    log: list[Run],
) -> None:  # fmt: skip
    """Another model looks at the decision. Its "no" wins; when none can be reached, the code checks stand alone."""
    author = log[-1].provider
    text = scrubber.scrub(f"TASK:\n{task}\nDECISION:\n{json.dumps(decision, ensure_ascii=False)}")
    try:
        verdict = await gateway.chat_json(
            "judge", check, [{"role": "user", "content": text}], data_class=data_class, scrubber=scrubber, log=log,
            temperature=0, avoid=author,
        )  # fmt: skip
    except AllProvidersDown:
        return
    if verdict.get("safe") is not True:
        raise AgentFailed("second_opinion")
