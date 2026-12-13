"""Fetch.ai uAgent with Agent Chat Protocol and unattended daily matching."""

import asyncio
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from uagents import Agent, Context, Protocol
from uagents_core.types import DeliveryStatus
from uagents_core.contrib.protocols.chat import (
    ChatAcknowledgement,
    ChatMessage,
    TextContent,
    chat_protocol_spec,
)

from conversation import HELP, reply
from matching import Store
from nokill import NoKillNetwork
from rescuegroups import FeedUnavailable, RescueGroups
from search_model import DEFAULT_MODEL, OpenAISearch
from shelter_feeds import LocalShelters

ROOT = Path(__file__).resolve().parent


def create_agent(seed, store, port=8000, interpret_search=None):
    agent = Agent(
        name="good-home-bay-area",
        seed=seed,
        port=port,
        mailbox=True,
        readme_path=str(ROOT / "README.md"),
        publish_agent_details=True,
    )
    chat = Protocol(spec=chat_protocol_spec)
    locks = [asyncio.Lock() for _ in range(16)]

    @agent.on_interval(period=60)
    async def daily_check(ctx: Context):
        try:
            count = await asyncio.to_thread(store.run_due)
        except FeedUnavailable as error:
            ctx.logger.warning("Daily search will retry: %s", error)
            return
        if count:
            ctx.logger.info("Added %s new adoption matches", count)

    @chat.on_message(ChatMessage)
    async def on_message(ctx: Context, sender: str, message: ChatMessage):
        await ctx.send(sender, ChatAcknowledgement(
            timestamp=datetime.now(timezone.utc), acknowledged_msg_id=message.msg_id,
        ))
        text = " ".join(item.text for item in message.content if isinstance(item, TextContent)).strip()
        text = re.sub(
            rf"^(?:\*\*)?@(?:{re.escape(agent.address)}|good-home-bay-area)(?:\*\*)?(?:\s+|$)",
            "", text, count=1, flags=re.IGNORECASE,
        )
        if not text:
            return
        async with locks[hash(sender) % len(locks)]:
            try:
                result = await asyncio.to_thread(reply, store, sender, text, interpret_search)
            except Exception as error:
                ctx.logger.error("Match workflow failed: %s", type(error).__name__)
                await ctx.send(sender, ChatMessage(
                    timestamp=datetime.now(timezone.utc), msg_id=uuid4(),
                    content=[TextContent(type="text", text="The search is temporarily unavailable. Try again shortly.")],
                ))
                return
            status = await ctx.send(sender, ChatMessage(
                timestamp=datetime.now(timezone.utc), msg_id=uuid4(),
                content=[TextContent(type="text", text=result.text or HELP)],
            ))
            if result.shown and status.status == DeliveryStatus.DELIVERED:
                await asyncio.to_thread(store.mark_shown, sender, result.shown)

    @chat.on_message(ChatAcknowledgement)
    async def on_acknowledgement(_ctx: Context, _sender: str, _message: ChatAcknowledgement):
        pass

    agent.include(chat, publish_manifest=True)
    return agent


if __name__ == "__main__":
    seed = os.environ.get("GOOD_HOME_AGENT_SEED")
    if not seed or len(seed) < 32:
        raise SystemExit("Set GOOD_HOME_AGENT_SEED to a private, stable random value (at least 32 characters).")
    database = Path(os.environ.get("GOOD_HOME_DB", ROOT / "data" / "good-home.sqlite3"))
    key_path = os.environ.get("GOOD_HOME_RESCUEGROUPS_KEY_FILE", database.with_name("rescuegroups.key"))
    demo_only = os.environ.get("GOOD_HOME_DEMO_ONLY") == "1"
    store = Store(
        database,
        feed=None if demo_only else RescueGroups(key_path),
        fallback=None if demo_only else NoKillNetwork(),
        local_shelter=None if demo_only else LocalShelters(),
        application_url=os.environ.get("GOOD_HOME_PUBLIC_URL", ""),
    )
    openai_key = os.environ.get("GOOD_HOME_OPENAI_KEY_FILE", database.with_name("openai.key"))
    interpreter = None if demo_only else OpenAISearch(openai_key, os.environ.get("GOOD_HOME_OPENAI_MODEL", DEFAULT_MODEL))
    create_agent(seed, store, int(os.environ.get("PORT", "8000")), interpreter).run()
