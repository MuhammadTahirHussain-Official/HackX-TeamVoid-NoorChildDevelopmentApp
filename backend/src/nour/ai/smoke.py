"""`make ai-smoke`: one tiny fictional question to every configured provider. Never prints a key."""

from __future__ import annotations

import asyncio

from nour.ai.gateway import make_gateway
from nour.config import get_settings


async def main() -> None:
    for name, p in make_gateway(get_settings()).providers.items():
        if "whisper" in name:  # speech only, it has no chat
            continue
        try:
            r = await p.chat(
                "chat", [{"role": "user", "content": 'Reply with this JSON only: {"ok": true}'}], 0
            )
            print(f"{name} ({p.model}, {p.data_policy}): {'ok' if r.text else 'empty reply'}")
        except Exception as e:  # each provider is reported, one failure must not hide the others
            print(f"{name} ({p.model}): failed, {e or type(e).__name__}")


if __name__ == "__main__":
    asyncio.run(main())
