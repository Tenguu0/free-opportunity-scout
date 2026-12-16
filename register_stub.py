"""Print the agent address + registration checklist WITHOUT registering.

Safe by design: this script never sends anything anywhere and never prints
your seed. Use it to confirm the stable agent1q... address your AGENT_SEED
produces before you connect the mailbox on Agentverse.

    AGENT_SEED="<your own secret seed>" python3 register_stub.py

Requires uagents (pip install -r requirements.txt) because the address is
derived by the uAgents identity code. The actual registration steps are in
ZULFAN-STEPS.md (Agentverse hosted agent or mailbox connect, then wait
8-24h for ASI:One indexing).
"""

import os
import sys


def main() -> int:
    seed = os.environ.get("AGENT_SEED")
    if not seed:
        print("AGENT_SEED is not set. Set your own secret seed in the "
              "environment first (never commit it, never paste it in chat).")
        return 2
    try:
        from uagents.crypto import Identity
    except ImportError:
        print("uagents is not installed. Run: pip install -r requirements.txt")
        return 2
    identity = Identity.from_seed(seed, 0)
    print(f"Agent name : {os.environ.get('AGENT_NAME', 'free-opportunity-scout')}")
    print(f"Address    : {identity.address}")
    print()
    print("Next (see ZULFAN-STEPS.md):")
    print("  1. Create/connect this agent on Agentverse (hosted, or mailbox).")
    print("  2. Keep the SAME AGENT_SEED forever — changing it changes the address.")
    print("  3. Wait 8-24h for Agentverse -> ASI:One indexing.")
    print("  4. Verify your direct handle https://asi1.ai/ai/<handle> answers.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
