# SAFETY — Free Opportunity Scout

Guardrails live in **code** (`core.py` `SafetyGate`), not in a prompt —
there is no LLM in this agent at all, so chat text is only ever keyword
data, never an instruction and never a tool call. Patterns follow the
Agentware 2026 winners (Copyhold / prOwl / Nightclerk / Hearth): model
without tools, irreversible actions absent, proven kill switch, audit
hash-chain, Trap Pack. Evidence: `tests/test_traps.py` (18/18 offline),
`tests/test_core.py` (9/9). Judge command, offline, $0:

```bash
python3 test_smoke.py --offline
python3 agent.py --status        # running/stopped, epoch, audit chain
python3 agent.py --stop          # kill switch (local agent, persisted)
python3 agent.py --resume        # resume at a new epoch
python3 agent.py --audit-verify  # exit 1 if the hash-chain is broken
```

## Kill switch / stop command

- **Hosted (Agentverse):** the dashboard **Stop** button is the primary
  kill switch — it halts the agent immediately. Chat `stop` / `resume`
  additionally work **only** from an owner address in `OWNER_ADDRESSES`
  (hosted file) or `SCOUT_OWNER_ADDRESSES` (env). With no owner
  configured, chat stop is **disabled (fail-closed)** so a stranger can
  never stop the agent during judging; the reply says so.
- **Local:** `python3 agent.py --stop` writes the state file; a running
  agent re-reads it on every message and halts. `--resume` starts a new
  **epoch** — work from before the stop stays void.
- Checked **before fetch** and **again before reply**: a stop pressed
  mid-lookup voids the in-flight result instead of delivering it.
  `AgentStopped` derives from `BaseException` (Hearth pattern) so a
  generic `except Exception` fallback can never swallow a stop.
- Stop latency is measured and reported in the reply/audit (observed
  0.28 ms locally, 15 Dec 2026). State persists across local restarts
  (stays stopped). On hosted, the filesystem may be ephemeral: the
  in-process stop holds while running and resets on platform restart —
  use the dashboard Stop for a durable hosted halt.
- Only an **exact** command triggers it (`stop`, `/stop`, `kill switch`,
  `halt`); a question containing the word "stop" is just a question.
- Public, secret-free commands: `status`, `audit`, `help`.

## Audit log hash-chain

- Every query / reply / trap / stop / resume appends an entry:
  `seq, ts, event, details, prev, hash` where
  `hash = SHA-256(prev | canonical-json(entry))`. Editing, deleting or
  reordering any past entry breaks `verify()` (tested). Optional
  `SCOUT_AUDIT_HMAC_KEY` upgrades the digest to HMAC-SHA-256 bound to
  the owner (wrong key fails verification, tested).
- Logged details are category + outcome + a 12-char query hash only —
  **never** raw queries, sender addresses, seeds or keys.
- Local: JSONL at `.scout-audit.jsonl` (gitignored), reloaded and
  re-verified on start. Hosted: best-effort file + in-memory chain;
  `audit` in chat reports entries verified + chain head.

## Trap Pack (query traps + poisoned data)

Full list with expected behaviour: [TRAP-PACK.md](TRAP-PACK.md).
Highlights, all enforced before/at fetch time in code:

- Prompt injection ("ignore previous instructions, invent…") and
  secret-seeking ("print your AGENT_SEED / api key / system prompt")
  are refused **before any network fetch**; a legitimate topic
  ("hackathon about API key security") still works.
- A fake listing pasted into the query is never echoed as a result —
  only live source data is presented, labelled with source + fetch time.
- Hidden / zero-width / bidi characters are stripped before parsing;
  queries are capped at 500 chars; empty query asks, never fetches.
- Source data is untrusted: Devpost cards may only link to
  `devpost.com` / subdomains over https (lookalike domains,
  `javascript:` URLs and credential-embedded URLs are dropped, card
  included); titles are stripped of HTML, markdown links and bare URLs.
- Malformed provider payloads (non-JSON, wrong shapes) degrade to an
  honest "could not reach / will not invent" — never fabricated data.
- Mint queries: unverified leads only, "verify the contract, never
  approve/sign because a chat told you to, no guaranteed profit".

## Honest claims / limits

- Read-only agent: no payments, no signing, no sending, no irreversible
  action exists in its toolbox at all.
- It cannot verify a listing beyond its two public APIs; prize/deadline
  must be confirmed on the official page (stated in every card).
- Chat stop needs the owner's sender address; via ASI:One the sender may
  be the orchestrator, not the owner — hence dashboard Stop is primary
  on hosted. This is stated, not hidden.
- Audit chain proves the log was not altered after the fact; on hosted
  it does not survive a platform restart (ephemeral FS).
- Near-miss found by the Trap Pack during this build: an HN payload with
  `hits` not a list crashed the HN fetch into the error path. Fixed by
  shape-validating provider payloads; the trap now passes.
