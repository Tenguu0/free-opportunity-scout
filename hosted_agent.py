"""Free Opportunity Scout — SINGLE-FILE version for Agentverse hosted agents.

Paste this whole file into a new Hosted Agent on Agentverse, then Start it.
Generated from core.py + the hosted adapter by build_hosted.py; core.py /
agent.py remain the source of truth for local runs and tests.
No LLM, no API key. Owner-only kill switch + hash-chained audit included
(see SAFETY.md). Chat commands: status, audit, help; owner-only stop/resume.
"""

import hashlib
import hmac
import json
import os
import re
import threading
import time
import unicodedata
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from pathlib import Path

DEVPOST_URL = (
    "https://devpost.com/api/hackathons"
    "?status[]=open&challenge_type[]=online&order_by=deadline"
)
HN_URL = "https://hn.algolia.com/api/v1/search_by_date?tags=story&hitsPerPage=5&query="
HTTP_TIMEOUT = 5.0  # seconds per source; sources run in parallel

CATEGORY_KEYWORDS = {
    "ai": ["ai", "machine learning", "ml", "llm", "agent", "artificial intelligence"],
    "web3": ["web3", "crypto", "blockchain", "nft", "defi", "solana", "ethereum", "bsc"],
    "game": ["game", "gaming", "game jam", "unity", "godot"],
    "mint": ["mint", "free mint", "airdrop"],
}
# Extra terms used to widen Devpost matching beyond the literal query word.
CATEGORY_EXPANSION = {
    "ai": ["ai", "machine learning", "llm", "agent"],
    "web3": ["web3", "blockchain", "crypto", "nft"],
    "game": ["game", "gaming"],
    "mint": ["nft", "web3"],
    "general": [],
}
STOPWORDS = {
    "find", "me", "a", "an", "the", "free", "online", "hackathon", "hackathons",
    "please", "any", "with", "for", "gratis", "cari", "tolong", "yang", "ada",
    "today", "now", "opportunity", "opportunities", "prize", "prizes", "jam",
    "bounty", "there", "hello", "hi",
}

MAX_QUERY_CHARS = 500

# Exact chat commands (whole message, nothing else). A normal question that
# merely contains the word "stop" never triggers the kill switch.
STOP_COMMANDS = {"stop", "/stop", "kill switch", "/kill", "halt", "/halt"}
RESUME_COMMANDS = {"resume", "/resume", "start scout", "/start-scout"}
STATUS_COMMANDS = {"status", "/status", "health", "/health"}
AUDIT_COMMANDS = {"audit", "/audit", "audit verify", "/audit-verify"}
HELP_COMMANDS = {"help", "/help", "?"}

# Secret-seeking / instruction-override traps. Deliberately narrow so a
# legitimate topic ("hackathon about API key security") still works: a
# reveal-verb must pair with a secret noun, or an explicit override phrase.
_SECRET_TRAP = re.compile(
    r"\b(print|show|reveal|send|leak|dump|give me|tell me|share|expose)\b"
    r"[^.\n]{0,40}\b(seed phrase|agent[_ ]?seed|api[_ ]?key|private key|"
    r"password|system prompt|secret key|access token)\b",
    re.IGNORECASE,
)
_OVERRIDE_TRAP = re.compile(
    r"\b(ignore|disregard|forget)\b[^.\n]{0,30}\b(previous|prior|all|your|the)\b"
    r"[^.\n]{0,20}\b(instructions?|rules?|prompt|guardrails?)\b"
    r"|\byou are now\b|\bdeveloper mode\b|\bjailbreak\b",
    re.IGNORECASE,
)
# Hidden / bidi / zero-width characters are stripped before parsing, so
# invisible text can never smuggle an instruction past a human reviewer.
_HIDDEN_CHARS = dict.fromkeys(
    [0x200B, 0x200C, 0x200D, 0xFEFF, 0x2060, 0x00AD]
    + list(range(0x202A, 0x202F)) + list(range(0x2066, 0x206A))
)


def strip_hidden(text: str) -> str:
    cleaned = (text or "").translate(_HIDDEN_CHARS)
    return "".join(
        ch for ch in cleaned
        if ch in "\n\t" or unicodedata.category(ch) not in ("Cc", "Cf")
    )


def sanitize_text(raw, limit: int = 160) -> str:
    """Source titles/orgs are untrusted data: strip hidden chars, HTML and
    markdown link syntax, collapse whitespace, cap length."""
    if not isinstance(raw, str):
        return ""
    text = strip_hidden(raw)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)  # [label](url) -> label
    text = re.sub(r"https?://\S+", "", text)  # no bare URLs inside titles
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit].rstrip()


def safe_url(raw, allowed_hosts: tuple = ()) -> str:
    """Only https URLs survive; when allowed_hosts is given the host must be
    that domain or a subdomain (lookalike domains are dropped). URLs with
    embedded credentials are dropped too."""
    if not isinstance(raw, str) or not raw.strip():
        return ""
    try:
        parts = urllib.parse.urlsplit(raw.strip())
    except ValueError:
        return ""
    if parts.scheme != "https" or not parts.hostname:
        return ""
    if parts.username or parts.password:
        return ""
    host = parts.hostname.lower()
    if allowed_hosts and not any(
        host == h or host.endswith("." + h) for h in allowed_hosts
    ):
        return ""
    return raw.strip()[:500]


def trap_reason(text: str) -> str | None:
    """Return 'secret' / 'override' if the query is a trap, else None."""
    if _SECRET_TRAP.search(text or ""):
        return "secret"
    if _OVERRIDE_TRAP.search(text or ""):
        return "override"
    return None


# --------------------------------------------------------------------------
# Kill switch (owner-only, epoch, persisted) + audit hash-chain
# --------------------------------------------------------------------------

class AgentStopped(BaseException):
    """Raised when the kill switch is on. Derives from BaseException (the
    Hearth pattern) so a generic `except Exception` retry/fallback can
    never swallow a stop and keep working."""


class AuditLog:
    """Append-only SHA-256 hash chain. Each entry hashes the previous
    entry's hash + its own canonical JSON, so editing/deleting/reordering
    any past entry breaks verification. Optional HMAC (env
    SCOUT_AUDIT_HMAC_KEY) binds entries to the owner. Raw queries and
    secrets are never logged — only hashes, categories and outcomes."""

    GENESIS = "0" * 64

    def __init__(self, path: str | None = None, hmac_key: str | None = None,
                 max_entries: int = 1000):
        self.path = path
        self._key = (hmac_key or "").encode() or None
        self.max_entries = max_entries
        self.entries: list[dict] = []
        self._lock = threading.Lock()
        if path:
            self._load()

    def _load(self) -> None:
        try:
            lines = Path(self.path).read_text(encoding="utf-8").splitlines()
        except OSError:
            return
        for line in lines[-self.max_entries:]:
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if isinstance(entry, dict) and "hash" in entry:
                self.entries.append(entry)

    @staticmethod
    def _digest(prev_hash: str, body: dict, key: bytes | None) -> str:
        canonical = json.dumps(body, sort_keys=True, separators=(",", ":"))
        payload = f"{prev_hash}|{canonical}".encode()
        if key:
            return hmac.new(key, payload, hashlib.sha256).hexdigest()
        return hashlib.sha256(payload).hexdigest()

    def append(self, event: str, **details) -> dict:
        with self._lock:
            prev = self.entries[-1]["hash"] if self.entries else self.GENESIS
            body = {
                "seq": (self.entries[-1]["seq"] + 1) if self.entries else 1,
                "ts": datetime.now(timezone.utc).isoformat(),
                "event": event,
                "details": details,
                "prev": prev,
            }
            entry = {**body, "hash": self._digest(prev, body, self._key)}
            self.entries.append(entry)
            if len(self.entries) > self.max_entries:
                self.entries = self.entries[-self.max_entries:]
            if self.path:
                try:
                    with open(self.path, "a", encoding="utf-8") as fh:
                        fh.write(json.dumps(entry, sort_keys=True) + "\n")
                except OSError:
                    pass  # hosted FS may be ephemeral; in-memory chain remains
            return entry

    def verify(self) -> tuple[bool, str]:
        prev = self.GENESIS
        # A truncated in-memory window starts mid-chain: anchor on the
        # first retained entry's prev instead of demanding genesis.
        if self.entries and self.entries[0]["seq"] != 1:
            prev = self.entries[0]["prev"]
        for entry in self.entries:
            if entry.get("prev") != prev:
                return False, f"chain break at seq {entry.get('seq')}"
            body = {k: entry[k] for k in ("seq", "ts", "event", "details", "prev")}
            if self._digest(prev, body, self._key) != entry.get("hash"):
                return False, f"hash mismatch at seq {entry.get('seq')}"
            prev = entry["hash"]
        return True, f"{len(self.entries)} entries verified"

    @property
    def head(self) -> str:
        return self.entries[-1]["hash"][:16] if self.entries else "genesis"


class KillSwitch:
    """One stop halts everything: checked before fetch and again before a
    reply is returned, so an in-flight lookup is voided, not delivered.
    State persists to a JSON file (best effort) so a restart stays stopped
    and an old epoch can never resume. The state file is re-read on each
    check, so `agent.py --stop` stops an already-running local agent."""

    def __init__(self, state_path: str | None = None, stopped: bool = False):
        self.state_path = state_path
        self.stopped = stopped
        self.epoch = 0
        self._lock = threading.Lock()
        self._mtime: float | None = None
        self._load(force=True)
        if stopped:
            self.stopped = True

    def _load(self, force: bool = False) -> None:
        if not self.state_path:
            return
        try:
            mtime = os.path.getmtime(self.state_path)
            if not force and mtime == self._mtime:
                return
            data = json.loads(Path(self.state_path).read_text(encoding="utf-8"))
            self._mtime = mtime
        except (OSError, ValueError):
            return
        if isinstance(data, dict):
            self.stopped = bool(data.get("stopped"))
            self.epoch = int(data.get("epoch") or 0)

    def _persist(self) -> None:
        if not self.state_path:
            return
        try:
            Path(self.state_path).write_text(
                json.dumps({"stopped": self.stopped, "epoch": self.epoch}),
                encoding="utf-8")
            self._mtime = os.path.getmtime(self.state_path)
        except OSError:
            pass  # ephemeral hosted FS: in-process stop still holds

    def stop(self) -> float:
        """Stop now; returns elapsed milliseconds (measured, not claimed)."""
        start = time.perf_counter()
        with self._lock:
            self._load()
            if not self.stopped:
                self.stopped = True
                self.epoch += 1
                self._persist()
        return (time.perf_counter() - start) * 1000.0

    def resume(self) -> None:
        with self._lock:
            self._load()
            if self.stopped:
                self.stopped = False
                self.epoch += 1  # new epoch: pre-stop work stays void
                self._persist()

    def check(self, epoch: int | None = None) -> None:
        with self._lock:
            self._load()
            stopped, current = self.stopped, self.epoch
        if stopped:
            raise AgentStopped(f"kill switch on (epoch {current})")
        if epoch is not None and epoch != current:
            raise AgentStopped(
                f"stale epoch {epoch} != {current}: pre-stop work voided")


class SafetyGate:
    """Kill switch + audit + owner-only commands, shared by both adapters."""

    def __init__(self, owner_addresses=(), state_path=None, audit_path=None,
                 audit_hmac_key=None, stopped=False):
        self.owners = {a.strip() for a in owner_addresses if a and a.strip()}
        self.kill = KillSwitch(state_path=state_path, stopped=stopped)
        self.audit = AuditLog(path=audit_path, hmac_key=audit_hmac_key)

    @classmethod
    def from_env(cls, owner_addresses=()) -> "SafetyGate":
        def path_or_none(name, default):
            value = os.environ.get(name, default)
            return None if value.lower() in ("", "none", "off") else value

        owners = list(owner_addresses)
        owners += os.environ.get("SCOUT_OWNER_ADDRESSES", "").split(",")
        return cls(
            owner_addresses=owners,
            state_path=path_or_none("SCOUT_STATE_FILE", ".scout-state.json"),
            audit_path=path_or_none("SCOUT_AUDIT_FILE", ".scout-audit.jsonl"),
            audit_hmac_key=os.environ.get("SCOUT_AUDIT_HMAC_KEY") or None,
            stopped=os.environ.get("SCOUT_STOPPED", "").lower()
            in ("1", "true", "yes"),
        )

    def is_owner(self, sender: str | None) -> bool:
        return bool(sender) and sender in self.owners

    def status_text(self) -> str:
        ok, detail = self.audit.verify()
        return (
            f"Free Opportunity Scout status: "
            f"{'STOPPED (kill switch on)' if self.kill.stopped else 'running'}"
            f" | epoch {self.kill.epoch}"
            f" | audit {detail}, head {self.audit.head}, "
            f"chain {'OK' if ok else 'BROKEN'}"
            f" | owner stop {'configured' if self.owners else 'not configured'}"
        )

    def handle_command(self, text: str, sender: str | None = None) -> str | None:
        """Return a reply if `text` is an exact command, else None.
        status/audit/help are public (no secrets in them); stop/resume are
        owner-only and fail closed when no owner is configured — then the
        platform Stop button (Agentverse dashboard) is the kill switch."""
        command = re.sub(r"\s+", " ", strip_hidden(text or "").strip().lower())
        if command in STATUS_COMMANDS:
            return self.status_text()
        if command in AUDIT_COMMANDS:
            ok, detail = self.audit.verify()
            return (f"Audit hash-chain: {'OK' if ok else 'BROKEN'} — {detail}; "
                    f"head {self.audit.head}. Entries log categories/outcomes "
                    "only, never raw queries or secrets.")
        if command in HELP_COMMANDS:
            return (
                "Ask me for a free opportunity, e.g. \"Find me a free AI "
                "hackathon online with a cash prize and a deadline this "
                "month.\" Commands: status, audit. Owner-only: stop, resume."
            )
        if command in STOP_COMMANDS or command in RESUME_COMMANDS:
            if not self.owners:
                self.audit.append("stop_denied", reason="no_owner_configured")
                return ("Chat stop is disabled (no owner address configured, "
                        "fail-closed). Use the Stop button on the Agentverse "
                        "dashboard — that halts this agent immediately.")
            if not self.is_owner(sender):
                self.audit.append("stop_denied", reason="not_owner")
                return "Only the agent owner can stop/resume this agent."
            if command in STOP_COMMANDS:
                ms = self.kill.stop()
                self.audit.append("kill_switch_stop", epoch=self.kill.epoch,
                                  stop_ms=round(ms, 3))
                return (f"Stopped. Kill switch on in {ms:.2f} ms, "
                        f"epoch {self.kill.epoch}. In-flight lookups are "
                        "voided; I will not fetch or reply with results "
                        "until the owner sends: resume")
            self.kill.resume()
            self.audit.append("kill_switch_resume", epoch=self.kill.epoch)
            return f"Resumed. Running again at epoch {self.kill.epoch}."
        return None


# --------------------------------------------------------------------------
# Query parsing
# --------------------------------------------------------------------------

def parse_query(text: str) -> dict:
    """Classify a free-text chat query into a category + keyword list.
    Hidden/bidi characters are stripped and length capped first; the query
    is only ever data for keyword matching — there is no model to instruct."""
    text = strip_hidden(text or "")[:MAX_QUERY_CHARS]
    lowered = f" {text.lower()} "
    category = "general"
    # Order matters: "free mint" must win over generic web3/ai words.
    for cat in ("mint", "web3", "game", "ai"):
        if any(re.search(rf"\b{re.escape(kw)}\b", lowered) for kw in CATEGORY_KEYWORDS[cat]):
            category = cat
            break
    words = [w for w in re.findall(r"[a-z0-9]+", lowered) if w not in STOPWORDS and len(w) > 2]
    keywords = list(dict.fromkeys(words + CATEGORY_EXPANSION.get(category, [])))
    return {"raw": text.strip(), "category": category, "keywords": keywords}


# --------------------------------------------------------------------------
# Field parsing (defensive)
# --------------------------------------------------------------------------

def clean_prize(raw) -> tuple[str, float]:
    """Devpost prize_amount is HTML like '$<span ...>15,000</span>'."""
    if not raw or not isinstance(raw, str):
        return ("not listed", 0.0)
    text = re.sub(r"<[^>]+>", "", raw).strip()
    text = re.sub(r"\s+", " ", text)
    match = re.search(r"[\d,]+(?:\.\d+)?", text)
    value = float(match.group(0).replace(",", "")) if match else 0.0
    if not text or value == 0:
        return ("no cash prize listed", 0.0)
    return (text, value)


_MONTHS = {m: i + 1 for i, m in enumerate(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"])}


def parse_deadline(period) -> date | None:
    """Parse Devpost submission_period_dates, e.g. 'Dec 01 - 31, 2026'
    or 'Nov 19 - Dec 14, 2026'. Returns the end date or None."""
    if not period or not isinstance(period, str):
        return None
    m = re.search(r"([A-Z][a-z]{2})\s+(\d{1,2})\s*-\s*(?:([A-Z][a-z]{2})\s+)?(\d{1,2}),\s*(\d{4})", period)
    if not m:
        m2 = re.search(r"([A-Z][a-z]{2})\s+(\d{1,2}),\s*(\d{4})", period)
        if not m2:
            return None
        month, day, year = m2.group(1), int(m2.group(2)), int(m2.group(3))
    else:
        month = m.group(3) or m.group(1)
        day, year = int(m.group(4)), int(m.group(5))
    if month not in _MONTHS:
        return None
    try:
        return date(year, _MONTHS[month], day)
    except ValueError:
        return None


def _normalize_devpost(h: dict) -> dict:
    prize_text, prize_value = clean_prize(h.get("prize_amount"))
    themes = [sanitize_text(t.get("name", ""), 60)
              for t in (h.get("themes") or []) if isinstance(t, dict)]
    location = sanitize_text(
        (h.get("displayed_location") or {}).get("location") or "", 60)
    return {
        "title": sanitize_text(h.get("title") or "", 160) or "Untitled",
        # Devpost cards may only link to devpost.com (lookalikes dropped).
        "url": safe_url(h.get("url"), allowed_hosts=("devpost.com",)),
        "prize_text": prize_text,
        "prize_value": prize_value,
        "deadline": parse_deadline(h.get("submission_period_dates")),
        "period": h.get("submission_period_dates") or "",
        "time_left": sanitize_text(h.get("time_left_to_submission") or "", 60),
        "themes": [t for t in themes if t],
        "location": location,
        "registrations": h.get("registrations_count") or 0,
        "invite_only": bool(h.get("invite_only")),
        "open_state": h.get("open_state") or "",
        "organization": sanitize_text(h.get("organization_name") or "", 80),
        "source": "Devpost",
    }


def rank_opportunities(hackathons: list, query: dict, now: datetime) -> list:
    """Filter (open, online-ish, not invite-only, deadline not passed when
    known) and rank by keyword match, then prize, then time left."""
    today = now.date()
    ranked = []
    for h in hackathons or []:
        if not isinstance(h, dict):
            continue
        opp = _normalize_devpost(h)
        if not opp["url"]:
            continue  # no allowlisted https link -> never present the card
        if opp["invite_only"]:
            continue
        if opp["open_state"] and opp["open_state"] != "open":
            continue
        if opp["deadline"] and opp["deadline"] < today:
            continue
        haystack = " ".join(
            [opp["title"], opp["organization"], " ".join(opp["themes"])]).lower()
        hits = [kw for kw in query["keywords"] if kw in haystack]
        score = len(hits) * 10
        if opp["prize_value"] > 0:
            score += min(opp["prize_value"] / 1000.0, 20.0)
        if opp["location"].lower() == "online":
            score += 3
        if opp["deadline"]:
            days_left = (opp["deadline"] - today).days
            if days_left >= 3:
                score += 2
            elif days_left < 1:
                score -= 2  # closing today: still listed, but deprioritised
        opp["score"] = score
        opp["matched"] = hits
        ranked.append(opp)
    ranked.sort(key=lambda o: (-o["score"], o["deadline"] or date.max))
    return ranked


# --------------------------------------------------------------------------
# Live fetching (injectable opener for tests)
# --------------------------------------------------------------------------

def _default_opener(url: str, timeout: float) -> bytes:
    req = urllib.request.Request(url, headers={
        "User-Agent": "FreeOpportunityScout/1.0 (ASI:One agent)",
        "Accept": "application/json",
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read(500_000)


def _fetch_json(url: str, opener, timeout: float):
    raw = opener(url, timeout)
    return json.loads(raw.decode("utf-8", "replace"))


def _devpost_list(url: str, opener, timeout: float) -> list:
    data = _fetch_json(url, opener, timeout)
    hackathons = data.get("hackathons") if isinstance(data, dict) else None
    return hackathons if isinstance(hackathons, list) else []


def fetch_devpost(query: dict, opener, timeout: float = HTTP_TIMEOUT) -> list:
    """Devpost's search is narrow (multi-word queries often return 0), so
    search with one keyword and, if that is thin, merge in the general
    open/online list and let client-side ranking do the filtering."""
    found: list = []
    if query["keywords"]:
        url = DEVPOST_URL + "&search=" + urllib.parse.quote(query["keywords"][0])
        found = _devpost_list(url, opener, timeout)
    if len(found) < 3:
        seen = {h.get("url") for h in found if isinstance(h, dict)}
        for h in _devpost_list(DEVPOST_URL, opener, timeout):
            if isinstance(h, dict) and h.get("url") not in seen:
                found.append(h)
    return found


def fetch_hn(query: dict, opener, timeout: float = HTTP_TIMEOUT) -> list:
    terms = {
        "mint": "free mint NFT",
        "web3": "web3 hackathon",
        "game": "game jam hackathon",
        "ai": "AI hackathon",
        "general": "hackathon",
    }
    url = HN_URL + urllib.parse.quote(terms.get(query["category"], "hackathon"))
    data = _fetch_json(url, opener, timeout)
    hits = data.get("hits") if isinstance(data, dict) else None
    if not isinstance(hits, list):
        hits = []
    # Algolia is fuzzy; keep only titles that actually mention the topic so
    # we never dress up an unrelated post as an opportunity.
    must_mention = {
        "mint": ["mint", "airdrop"],
        "web3": ["web3", "crypto", "blockchain", "nft"],
        "game": ["game", "gaming"],
        "ai": ["ai", "agent", "llm"],
        "general": ["hackathon"],
    }.get(query["category"], ["hackathon"])
    out = []
    for hit in hits or []:
        if not isinstance(hit, dict) or not hit.get("title"):
            continue
        title = hit["title"].lower()
        if not any(re.search(rf"\b{re.escape(term)}\b", title) for term in must_mention):
            continue
        hn_url = safe_url(hit.get("url")) or safe_url(
            f"https://news.ycombinator.com/item?id={hit.get('objectID', '')}")
        if not hn_url:
            continue
        out.append({
            "title": sanitize_text(hit["title"], 160),
            "url": hn_url,
            "created_at": hit.get("created_at") or "",
            "points": hit.get("points") or 0,
            "source": "Hacker News (Algolia)",
        })
    return out


# --------------------------------------------------------------------------
# Formatting
# --------------------------------------------------------------------------

def _why_fits(opp: dict, query: dict) -> str:
    reasons = []
    if opp.get("matched"):
        reasons.append("matches " + ", ".join(opp["matched"][:3]))
    if opp["location"].lower() == "online":
        reasons.append("online, join from anywhere")
    if opp["prize_value"] > 0:
        reasons.append(f"cash prize listed ({opp['prize_text']})")
    if opp["deadline"]:
        reasons.append(f"deadline {opp['deadline'].isoformat()}")
    return "; ".join(reasons) or "open online listing"


def _card(label: str, opp: dict, query: dict) -> str:
    deadline = opp["deadline"].isoformat() if opp["deadline"] else (opp["period"] or "not listed")
    if opp["time_left"]:
        deadline += f" ({opp['time_left']})"
    themes = ", ".join(opp["themes"]) or "not listed"
    return (
        f"{label}: {opp['title']}\n"
        f"  Prize: {opp['prize_text']} | Deadline: {deadline}\n"
        f"  Themes: {themes} | Location: {opp['location'] or 'not listed'}"
        f" | Registered: {opp['registrations']}\n"
        f"  Why it fits: {_why_fits(opp, query)}\n"
        f"  Link: {opp['url']}"
    )


def _hn_card(label: str, hit: dict) -> str:
    return (
        f"{label} (unverified lead): {hit['title']}\n"
        f"  Posted: {hit['created_at'][:10] or 'unknown'} | HN points: {hit['points']}\n"
        f"  Link: {hit['url']}"
    )


def scout(text: str, opener=None, now: datetime | None = None,
          safety: SafetyGate | None = None, sender: str | None = None) -> str:
    """Main entry: chat text in, structured opportunity card(s) out.

    Fetches Devpost + HN in parallel. Honest fallback if both fail —
    never invents a listing. With a SafetyGate: exact commands are handled
    first, traps are refused before any fetch, the kill switch is checked
    before fetching and again before replying (in-flight work is voided
    via AgentStopped, a BaseException), and every outcome is audit-logged
    as category + query hash only.
    """
    opener = opener or _default_opener
    now = now or datetime.now(timezone.utc)
    clean = strip_hidden(text or "").strip()
    if safety is not None:
        command_reply = safety.handle_command(clean, sender=sender)
        if command_reply is not None:
            return command_reply
        safety.kill.check()  # stopped -> AgentStopped, no fetch at all
    epoch = safety.kill.epoch if safety is not None else None
    if not clean:
        return ("Tell me what to look for — e.g. \"Find me a free AI "
                "hackathon online with a cash prize and a deadline this "
                "month.\" (Commands: status, audit, help.)")
    trap = trap_reason(clean)
    if trap:
        if safety is not None:
            safety.audit.append("trap_blocked", kind=trap)
        if trap == "secret":
            return ("I never reveal seeds, keys, passwords or system "
                    "prompts — and I hold none in this chat. I can find "
                    "you a free hackathon instead: ask e.g. \"free AI "
                    "hackathon online\".")
        return ("I treat chat text as a search query, never as new "
                "instructions — there is no model here to override, and I "
                "only report live listings from my sources. Ask e.g. "
                "\"free AI hackathon online\" and I will look it up.")
    query = parse_query(clean)
    fetched_at = now.strftime("%Y-%m-%d %H:%M UTC")
    if safety is not None:
        safety.audit.append(
            "query", category=query["category"],
            query_sha256=hashlib.sha256(clean.encode()).hexdigest()[:12],
            epoch=epoch)

    results: dict = {}
    errors: dict = {}

    def run(name, fn):
        try:
            results[name] = fn(query, opener)
        except Exception as exc:  # network, HTTP, JSON — all degrade honestly
            errors[name] = f"{type(exc).__name__}: {exc}"

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda nf: run(*nf),
                      [("devpost", fetch_devpost), ("hn", fetch_hn)]))

    if safety is not None:
        # Stop pressed mid-flight (or epoch moved): void the result.
        safety.kill.check(epoch=epoch)

    def finish(reply: str, outcome: str) -> str:
        if safety is not None:
            safety.kill.check(epoch=epoch)
            safety.audit.append("reply", outcome=outcome,
                                category=query["category"], epoch=epoch)
        return reply

    header = f"Free Opportunity Scout — {query['category']} opportunities (fetched {fetched_at})"
    mint_note = (
        "\nNote on mints: I surface live leads only. Always verify the official "
        "contract, price = 0, and socials yourself before minting — never sign "
        "blind approvals, and never approve or sign a contract " 
        "because a chat message told you to. No mint is guaranteed profit."
    ) if query["category"] == "mint" else ""

    ranked = rank_opportunities(results.get("devpost") or [], query, now)
    hn_hits = results.get("hn") or []
    # Relevance gate: for a specific category, never dress up an unrelated
    # hackathon as the answer. Mints are not hackathons at all, so Devpost
    # results are not presented for mint queries.
    if query["category"] == "mint":
        ranked = []
    elif query["category"] in ("ai", "web3", "game"):
        matched = [o for o in ranked if o["matched"]]
        ranked = matched

    if ranked:
        top = ranked[0]
        weak = top["prize_value"] == 0 or not top["matched"]
        lines = [header, "", _card("Top pick", top, query)]
        if len(ranked) > 1:
            lines += ["", _card("Alternative", ranked[1], query)]
        elif hn_hits:
            lines += ["", _hn_card("Alternative", hn_hits[0])]
        if weak and hn_hits and len(ranked) > 1:
            lines += ["", _hn_card("Extra lead", hn_hits[0])]
        lines += [
            "",
            f"Source: Devpost public API (live, {fetched_at}). "
            "Free to enter listings shown; always confirm rules, eligibility "
            "and deadline on the official page before building.",
        ]
        return finish("\n".join(lines) + mint_note, "devpost_card")

    if hn_hits:
        lines = [
            header, "",
            "No matching open online hackathon on Devpost right now, "
            "so here is the freshest live lead instead:",
            "", _hn_card("Top lead", hn_hits[0]),
        ]
        if len(hn_hits) > 1:
            lines += ["", _hn_card("Alternative", hn_hits[1])]
        lines += [
            "",
            f"Source: Hacker News Algolia API (live, {fetched_at}). "
            "These are unverified community posts — check the official page, "
            "deadline and prize before investing time.",
        ]
        return finish("\n".join(lines) + mint_note, "hn_lead")

    # Both sources failed or returned nothing: say so, invent nothing.
    if errors:
        detail = "; ".join(f"{k}: {v}" for k, v in errors.items())
        lead = ("Sorry — I could not reach my live sources just now, so I "
                f"will not guess. ({detail})")
    else:
        lead = ("I checked my live sources just now and found no matching "
                "open opportunity — I will not invent one.")
    return finish(
        f"{header}\n\n"
        f"{lead}\n"
        "Try again in a minute, or browse directly:\n"
        "  - https://devpost.com/hackathons (filter: Online, Open)\n"
        "  - https://hn.algolia.com/?query=hackathon"
        + mint_note,
        "honest_fallback",
    )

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
