# Free Opportunity Scout — ASI:One / Agentverse agent

A specialist agent for **Merry Shipmas — Fetch.ai track** ("Get your agent
hired", $1,500: 1st $1,000 / 2nd $500, deadline **20 Dec 2026 14:59 WIB**).

**Live agent:** `free-opportunity-scout` is **Active/Running** on
Agentverse since 16 Dec 2026 13:40 WIB, registered on the Almanac.
Agent address:
`agent1qvqcpm8lvz24rcxazmhuftvfe60g50a0wq7vwcagrl6ywdshg7v8z3f9l6d`
(handle `@blank-agent-975`; ASI:One indexing takes ~8–24h).

Ask it for a free hackathon / opportunity and it does a **live lookup**
against free public APIs, filters and ranks the results, and returns a
structured card: name, prize, deadline, link, why it fits — plus an
alternative. **No LLM, no API key, deterministic.** If its sources are down
or nothing matches, it says so honestly instead of inventing a listing.

**Example prompt (1 line, for the submission form):**

> Find me a free AI hackathon online with a cash prize and a deadline this month.

Other queries it understands: `web3 hackathon gratis`, `game jam with cash
prizes`, `any free mint today?` (mint answers are labelled unverified leads
with a verify-the-contract warning), or any keyword (`cooking hackathon`).
Chat commands: `status`, `audit`, `help` (public); `stop` / `resume`
(owner-only kill switch, fail-closed when no owner is configured).

## Run locally (stdlib only, no install)

```bash
python3 agent.py --local-test "find me a free AI hackathon online"
python3 test_smoke.py            # offline tests + Trap Pack + one live lookup
python3 test_smoke.py --offline  # judge command: offline, $0, no keys
python3 tests/test_traps.py      # Trap Pack only (18 adversarial cases)
python3 agent.py --status        # running/stopped, epoch, audit chain
python3 agent.py --stop          # kill switch (persisted, epoch++)
python3 agent.py --resume
python3 agent.py --audit-verify  # verify audit hash-chain
```

## Run as an Agentverse agent

Hosted (easiest, phone-friendly): paste **`hosted_agent.py`** (single file)
into a new Hosted Agent on Agentverse and start it.

Local / own server (mailbox):

```bash
pip install -r requirements.txt
AGENT_SEED="<your own secret seed>" AGENT_MAILBOX=true python3 agent.py
AGENT_SEED="<same seed>" python3 register_stub.py   # prints agent1q... address only
```

Keep `AGENT_SEED` **stable from day 1** — it fixes the `agent1q...` address.
Never commit it, never paste it in chat.

## Architecture

| File | Role |
|---|---|
| `core.py` | All logic, stdlib only: query parsing (ai/web3/game/mint/general), parallel live fetch, defensive parsing, filter+rank, card formatting, honest fallback, **SafetyGate: owner-only kill switch (epoch, persisted), SHA-256 audit hash-chain, injection/secret traps, hidden-text stripping, allowlisted source links** |
| `build_hosted.py` | Regenerates `hosted_agent.py` from `core.py` + hosted adapter (never hand-edit the paste file) |
| `SAFETY.md` / `TRAP-PACK.md` | Kill switch + audit design, honest limits, 18-case Trap Pack with expected behaviour |
| `agent.py` | uAgents adapter: Agent Chat Protocol, instant `ChatAcknowledgement`, 15s `asyncio.wait_for` guard, mailbox + `publish_manifest=True`, `--local-test` without uAgents installed |
| `hosted_agent.py` | Single-file paste version for Agentverse hosted agents (generated from `core.py` + hosted adapter) |
| `register_stub.py` | Prints the derived `agent1q...` address + checklist; registers nothing, prints no seed |
| `tests/test_core.py` | 9 offline tests, mock HTTP: success, query change re-ranks, API failure, empty-result HN fallback, mint warning, deadline/prize parsing |
| `tests/test_traps.py` | 18 Trap Pack tests: prompt injection, secret-seeking, fake listing echo, hidden text, poisoned/lookalike source data, malformed payloads, kill switch (owner-only, in-flight void, persistence), audit tamper detection |
| `test_smoke.py` | Offline tests + Trap Pack + live lookup with response-time check |

**Live sources** (both free, no key; verified from the build VM 14 Dec 2026,
Devpost HTTP 200 ~1.9s, HN Algolia HTTP 200 ~1.4s):

- Devpost public API — `https://devpost.com/api/hackathons?status[]=open&challenge_type[]=online`
  (filtered: open, online, not invite-only, deadline not passed when known;
  ranked by keyword match → prize → time left)
- Hacker News Algolia API — `https://hn.algolia.com/api/v1/search_by_date`
  (fallback/alternative leads, always labelled **unverified**, title must
  actually mention the topic)

**Latency:** both sources fetched in parallel, 5s timeout each; observed
live replies 2.1–2.8s. Acknowledgement is sent before any lookup; hard
guard 15s (SLA target 4–12s, limit <20s).

## Safety (guardrails in code, not in a prompt)

There is no LLM to jailbreak: chat text only ever becomes keyword data.
On top of that, `SafetyGate` in `core.py` enforces — and
`tests/test_traps.py` proves (18/18):

- **Kill switch:** owner-only exact `stop`/`resume` commands (fail-closed
  with no owner configured, so strangers cannot stop it during judging;
  on Agentverse hosted the dashboard Stop button is the primary halt),
  epoch counter, persisted stopped state, checked before fetch and
  before reply so in-flight work is voided (`AgentStopped` is a
  `BaseException`). Stop latency is measured, not claimed.
- **Audit hash-chain:** every query/reply/trap/stop appends a SHA-256
  hash-chained entry (optional HMAC); tampering breaks verification.
  Only category + outcome + query hash are logged — never raw queries
  or secrets. Ask the agent `audit` or run `--audit-verify`.
- **Traps refused before fetch:** instruction-override and
  secret-seeking queries; hidden/bidi text stripped; source data
  sanitised with allowlisted https links only (lookalike domains
  dropped). Full design + limits: [SAFETY.md](SAFETY.md),
  [TRAP-PACK.md](TRAP-PACK.md).

## Honest limitations

- Devpost's search is narrow; the agent merges the general open/online list
  and re-ranks client-side, and refuses to present an unrelated hackathon
  as the answer for a specific category.
- Prize/deadline come from Devpost listing fields; always confirm rules,
  eligibility (incl. country) and the exact deadline on the official page.
- Mint queries return community leads only — never a recommendation.
  Verify the official contract, price = 0, and socials before minting.
- No memory between chats, no personalisation, English-first replies.
- Deployed as a Hosted Agent on Agentverse (Active since 16 Dec 2026,
  address above); the ASI:One direct handle appears after indexing
  (~8–24h).
- Chat `stop` needs the owner's sender address configured; on hosted the
  dashboard Stop button is the durable kill switch, and the audit chain
  resets if the platform restarts the agent (ephemeral FS). See SAFETY.md.

## Sources

- Challenge brief: https://merryshipmas.com/challenges (verified by the
  coordinator 14 Dec 2026; see RESEARCH.md)
- Agent Chat Protocol docs: https://docs.agentverse.ai/documentation/getting-started/enable-chat-protocol
- Starter reference: https://github.com/nerdconf/shipmas-starter/tree/main/fetch-agent
  (adapter here was written from the official docs, not copied)
- Devpost API + HN Algolia API: live-verified 14 Dec 2026 (see above)
