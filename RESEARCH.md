# RESEARCH — Fetch.ai track, Merry Shipmas

Primary sources only. Brief facts below were verified by the coordinator
from the official challenge page on 14 Dec 2026; protocol facts were
re-read from the official Agentverse docs during this build; API facts
were live-tested from the build VM on 14 Dec 2026.

## Brief (official)

- Source: https://merryshipmas.com/challenges (verified 14 Dec 2026)
- Track: **Fetch.ai — "Get your agent hired"**, $1,500 cash
  (1st $1,000 / 2nd $500). Deadline **20 Dec 2026 14:59 WIB**
  (19 Dec 23:59 PT).
- Required: agent on **ASI:One** via Agentverse **Agent Chat Protocol
  (ACP)**; verified `agent1q...` address; direct handle
  `https://asi1.ai/ai/<handle>`; 1-line example prompt.
- At least **1 real task** (external API / tool / live lookup); instant
  `ChatAcknowledgement`; SLA <20s (target 4–12s, guard 15s);
  `LLM_TIMEOUT 12` if an LLM is used (this agent uses none).
- Scoring: **40% Move / 20% Works / 20% Users / 20% Craft**, plus a peer
  feedback gate (**2 given / 2 received / 1 …** — complete 2/2/1 before
  the deadline; confirm exact counts in the submission app).
- Agentverse → ASI:One indexing takes **8–24 hours**; keep `AGENT_SEED`
  stable from day 1 so the address never changes.
- Official starter: https://github.com/nerdconf/shipmas-starter/tree/main/fetch-agent
  (uAgents, `register_stub.py`, `agent.py --local-test`, `test_smoke.py`,
  `AGENT_MAILBOX=true`, `publish_manifest=True`) — this build mirrors that
  shape but the adapter was written from the docs, not copied.

## Protocol (official docs)

- Source: https://docs.agentverse.ai/documentation/getting-started/enable-chat-protocol
  (read during this build, page updated 2026-08-07)
- ASI:One connects to agents as domain experts via ACP. Pattern:
  `Protocol(spec=chat_protocol_spec)`, `@protocol.on_message(ChatMessage)`
  handler that first sends `ChatAcknowledgement(... acknowledged_msg_id=msg.msg_id)`,
  reads `msg.text()`, replies with `ChatMessage` + `TextContent` (+
  `EndSessionContent`), `@protocol.on_message(ChatAcknowledgement)` no-op,
  `agent.include(protocol, publish_manifest=True)`.
- Hosted agents: `Agent()` with no key needed; the agent must be **running**
  to answer. Local/mailbox agents: `Agent(name, seed, port, mailbox=True,
  publish_agent_details=True)` — seed fixes the address
  (https://uagents.fetch.ai/docs/examples/asi-1 and
  https://uagents.fetch.ai/docs/getting-started/create).

## Live data sources (tested 14 Dec 2026 from build VM)

- **Devpost** `GET https://devpost.com/api/hackathons?status[]=open&challenge_type[]=online&order_by=deadline`
  → HTTP 200 in ~1.9s, JSON `hackathons[]` with `title`, `url`,
  `open_state`, `displayed_location.location`, `submission_period_dates`
  (e.g. "Nov 19 - Dec 14, 2026", "Dec 02 - 14, 2026"),
  `time_left_to_submission`, `prize_amount` (HTML, e.g.
  `$<span data-currency-value>50,000</span>`), `themes[]`,
  `registrations_count`, `invite_only`. No API key.
  Caveat found live: `search=` is narrow — multi-word queries return 0;
  single keyword + client-side re-ranking works.
- **HN Algolia** `GET https://hn.algolia.com/api/v1/search_by_date?query=hackathon&tags=story`
  → HTTP 200 in ~1.4s, `hits[]` with `title`, `url`, `created_at`,
  `points`. No API key. Caveat: fuzzy matching returns off-topic titles,
  so results are title-filtered and labelled unverified.

## Why this agent fits the scoring

- **Move (40%)** — a real, hireable job: "find me a free opportunity that
  is actually open, online, and worth entering." Live data, not a canned
  answer; the reply changes with the query and with the day.
- **Works (20%)** — instant ack, observed 2.1–2.8s replies, 15s guard,
  honest fallback, offline tests for success / query-change / API-down.
- **Users (20%)** — broad audience (any builder/hunter), 1-line example
  prompt, structured card that is easy to act on and to give feedback on.
- **Craft (20%)** — deterministic, no LLM cost/latency, relevance gate
  (never dresses up an unrelated listing), source + fetch-time labelling,
  mint safety warning, clean core/adapter split.
- **Risk** — indexing lag (mitigated: register today, hosted so it stays
  online), Devpost API shape changes (mitigated: defensive parsing +
  HN fallback), peer-feedback gate (owner action, see ZULFAN-STEPS.md).
