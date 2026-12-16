"""Free Opportunity Scout — ASI:One / Agentverse adapter (Agent Chat Protocol).

Core logic lives in core.py (stdlib only, no LLM, no API key). This file is
only the transport adapter:

  - ChatAcknowledgement is sent instantly, before any lookup.
  - The lookup runs in a thread with a 15s asyncio.wait_for guard
    (core itself targets <6s: two parallel 5s-timeout HTTP calls).
  - AGENT_SEED comes from the environment and must stay stable from day 1
    so the agent1q... address never changes. Never commit it, never paste
    it in chat.
  - mailbox + publish_manifest=True so Agentverse can index the agent for
    ASI:One discovery (indexing takes ~8-24h — register early).
  - SafetyGate (core.py): owner-only chat stop/resume (SCOUT_OWNER_ADDRESSES),
    public status/audit commands, kill switch checked before fetch and
    before reply, hash-chained audit log. CLI kill switch for a running
    local agent: python3 agent.py --stop | --resume | --status

Local test without uAgents installed (stdlib only):
    python3 agent.py --local-test "find me a free AI hackathon online"

Run as an agent (needs: pip install -r requirements.txt):
    AGENT_SEED="<your own secret seed>" python3 agent.py

Adapter written from the official docs:
https://docs.agentverse.ai/documentation/getting-started/enable-chat-protocol
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
import time

from core import AgentStopped, SafetyGate, scout

AGENT_NAME = os.environ.get("AGENT_NAME", "free-opportunity-scout")
GUARD_SECONDS = 15.0


def local_test(query: str) -> int:
    start = time.time()
    safety = SafetyGate.from_env()
    try:
        # Local CLI is the owner, so stop/resume/status work here too.
        print(scout(query, safety=safety, sender=_cli_owner(safety)))
    except AgentStopped as exc:
        print(f"Stopped: {exc}. Resume with: python3 agent.py --resume")
        return 3
    print(f"\n[local-test] responded in {time.time() - start:.2f}s")
    return 0


def _cli_owner(safety: SafetyGate) -> str:
    """The local shell is trusted (same trust as the state file), so CLI
    commands act as owner even before SCOUT_OWNER_ADDRESSES is set."""
    if not safety.owners:
        safety.owners.add("cli-owner")
    return next(iter(safety.owners))


def safety_cli(action: str) -> int:
    safety = SafetyGate.from_env()
    if action == "stop":
        ms = safety.kill.stop()
        safety.audit.append("kill_switch_stop", epoch=safety.kill.epoch,
                            stop_ms=round(ms, 3), via="cli")
        print(f"Stopped in {ms:.2f} ms (epoch {safety.kill.epoch}). "
              "A running local agent sees this on its next message.")
    elif action == "resume":
        safety.kill.resume()
        safety.audit.append("kill_switch_resume", epoch=safety.kill.epoch,
                            via="cli")
        print(f"Resumed (epoch {safety.kill.epoch}).")
    elif action == "audit-verify":
        ok, detail = safety.audit.verify()
        print(f"Audit hash-chain: {'OK' if ok else 'BROKEN'} — {detail}; "
              f"head {safety.audit.head}")
        return 0 if ok else 1
    print(safety.status_text())
    return 0


def build_agent():
    """Import uAgents lazily so --local-test works stdlib-only."""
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

    seed = os.environ.get("AGENT_SEED")
    if not seed:
        raise SystemExit(
            "AGENT_SEED is not set. Create your own secret seed phrase, keep it "
            "stable forever (it fixes your agent1q... address), and pass it via "
            "the environment — never commit it or paste it in chat."
        )
    mailbox = os.environ.get("AGENT_MAILBOX", "true").lower() not in ("0", "false", "no")

    agent = Agent(
        name=AGENT_NAME,
        seed=seed,
        port=int(os.environ.get("AGENT_PORT", "8001")),
        mailbox=mailbox,
        publish_agent_details=True,
    )
    protocol = Protocol(spec=chat_protocol_spec)
    safety = SafetyGate.from_env()
    safety.audit.append("agent_start", name=AGENT_NAME, epoch=safety.kill.epoch)

    def text_chat(text: str) -> ChatMessage:
        return ChatMessage(
            timestamp=datetime.now(timezone.utc),
            msg_id=uuid4(),
            content=[TextContent(type="text", text=text),
                     EndSessionContent(type="end-session")],
        )

    @protocol.on_message(ChatMessage)
    async def handle_message(ctx: Context, sender: str, msg: ChatMessage):
        # Instant acknowledgement first — SLA clock starts here.
        await ctx.send(
            sender,
            ChatAcknowledgement(
                timestamp=datetime.now(timezone.utc),
                acknowledged_msg_id=msg.msg_id,
            ),
        )
        text = (msg.text() or "").strip()
        try:
            reply = await asyncio.wait_for(
                asyncio.to_thread(scout, text, None, None, safety, sender),
                timeout=GUARD_SECONDS
            )
        except AgentStopped:
            # Kill switch: void the lookup, answer only with the stop state.
            reply = ("I am stopped by my owner (kill switch on, epoch "
                     f"{safety.kill.epoch}). No lookup was performed.")
        except asyncio.TimeoutError:
            reply = (
                "My live sources took too long (>15s), so I stopped rather "
                "than guess. Please ask again — or browse "
                "https://devpost.com/hackathons (Online, Open)."
            )
        except Exception as exc:  # never crash the handler
            ctx.logger.exception("scout failed")
            reply = f"Something went wrong on my side ({type(exc).__name__}). Please retry."
        await ctx.send(sender, text_chat(reply))

    @protocol.on_message(ChatAcknowledgement)
    async def handle_ack(ctx: Context, sender: str, msg: ChatAcknowledgement):
        pass  # read receipts only

    agent.include(protocol, publish_manifest=True)
    return agent


def main() -> int:
    parser = argparse.ArgumentParser(description="Free Opportunity Scout agent")
    parser.add_argument("--local-test", metavar="QUERY",
                        help="run one query against live APIs and print the card")
    for flag, help_text in (
        ("--stop", "kill switch: stop a running local agent (persisted)"),
        ("--resume", "resume after --stop (new epoch)"),
        ("--status", "print running/stopped, epoch and audit chain state"),
        ("--audit-verify", "verify the audit hash-chain; exit 1 if broken"),
    ):
        parser.add_argument(flag, action="store_true", help=help_text)
    args = parser.parse_args()
    for action in ("stop", "resume", "status", "audit_verify"):
        if getattr(args, action):
            return safety_cli(action.replace("_", "-"))
    if args.local_test is not None:
        return local_test(args.local_test)
    agent = build_agent()
    print(f"Starting {AGENT_NAME} at {agent.address}")
    agent.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
