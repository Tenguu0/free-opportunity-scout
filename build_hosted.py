"""Regenerate hosted_agent.py (single-file Agentverse paste) from core.py.

    python3 build_hosted.py

core.py stays the source of truth; never hand-edit hosted_agent.py.
"""
from pathlib import Path

HERE = Path(__file__).resolve().parent

HEADER = '''"""Free Opportunity Scout — SINGLE-FILE version for Agentverse hosted agents.

Paste this whole file into a new Hosted Agent on Agentverse, then Start it.
Generated from core.py + the hosted adapter by build_hosted.py; core.py /
agent.py remain the source of truth for local runs and tests.
No LLM, no API key. Owner-only kill switch + hash-chained audit included
(see SAFETY.md). Chat commands: status, audit, help; owner-only stop/resume.
"""

'''

ADAPTER = '''
# --------------------------------------------------------------------------
# Agentverse hosted adapter (single-file paste version)
# On Agentverse hosted agents, identity/mailbox are managed by the platform,
# so Agent() needs no seed here. Locally, prefer agent.py + AGENT_SEED.
#
# KILL SWITCH on hosted: the Agentverse dashboard Stop button halts this
# agent immediately and is the primary kill switch. Chat "stop"/"resume"
# additionally work ONLY from an owner address listed below (fail-closed
# when empty, so strangers cannot stop the agent). Fill OWNER_ADDRESSES
# with your own agent1q... sender address if you know it; otherwise leave
# it empty and use the dashboard Stop button. State/audit files are best
# effort on hosted (ephemeral FS): the in-process stop and hash-chain hold
# while running, and reset on platform restart — see SAFETY.md.
# --------------------------------------------------------------------------
import asyncio
from datetime import datetime, timezone
from uuid import uuid4

from uagents import Agent, Context, Protocol
from uagents_core.contrib.protocols.chat import (
    ChatAcknowledgement,
    ChatMessage,
    EndSessionContent,
    TextContent,
    chat_protocol_spec,
)

OWNER_ADDRESSES = []  # e.g. ["agent1q..."] — owner sender(s) allowed to stop

agent = Agent()
protocol = Protocol(spec=chat_protocol_spec)
safety = SafetyGate.from_env(owner_addresses=OWNER_ADDRESSES)
safety.audit.append("agent_start", name="free-opportunity-scout",
                    epoch=safety.kill.epoch)


def _text_chat(text):
    return ChatMessage(
        timestamp=datetime.now(timezone.utc),
        msg_id=uuid4(),
        content=[TextContent(type="text", text=text),
                 EndSessionContent(type="end-session")],
    )


@protocol.on_message(ChatMessage)
async def handle_message(ctx: Context, sender: str, msg: ChatMessage):
    await ctx.send(sender, ChatAcknowledgement(
        timestamp=datetime.now(timezone.utc), acknowledged_msg_id=msg.msg_id))
    text = (msg.text() or "").strip()
    try:
        reply = await asyncio.wait_for(
            asyncio.to_thread(scout, text, None, None, safety, sender),
            timeout=15.0)
    except AgentStopped:
        reply = ("I am stopped by my owner (kill switch on, epoch "
                 f"{safety.kill.epoch}). No lookup was performed.")
    except asyncio.TimeoutError:
        reply = ("My live sources took too long (>15s), so I stopped rather "
                 "than guess. Please ask again — or browse "
                 "https://devpost.com/hackathons (Online, Open).")
    except Exception as exc:
        ctx.logger.exception("scout failed")
        reply = f"Something went wrong on my side ({type(exc).__name__}). Please retry."
    await ctx.send(sender, _text_chat(reply))


@protocol.on_message(ChatAcknowledgement)
async def handle_ack(ctx: Context, sender: str, msg: ChatAcknowledgement):
    pass


agent.include(protocol, publish_manifest=True)

if __name__ == "__main__":
    agent.run()
'''


def main() -> int:
    core = (HERE / "core.py").read_text(encoding="utf-8")
    # Strip core's own module docstring + __future__ import: the hosted file
    # carries its own header, and __future__ must be the first statement.
    body = core.split('"""', 2)[2].lstrip("\n")
    body = body.replace("from __future__ import annotations\n\n", "", 1)
    out = HEADER + body.rstrip() + "\n" + ADAPTER
    (HERE / "hosted_agent.py").write_text(out, encoding="utf-8")
    compile(out, "hosted_agent.py", "exec")  # syntax check, no import
    print(f"hosted_agent.py regenerated ({len(out.splitlines())} lines, "
          f"{len(out)} bytes), syntax OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
