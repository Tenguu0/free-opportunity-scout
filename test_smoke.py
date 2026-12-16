"""Smoke test: offline unit tests + one live lookup (stdlib only).

    python3 test_smoke.py            # offline tests + live query
    python3 test_smoke.py --offline  # offline tests only

Exit code 0 only if everything that ran passed. The live part prints the
real card and response time so a human can eyeball that data is genuine.
"""

import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main() -> int:
    offline = "--offline" in sys.argv
    print("== offline tests (mock HTTP) + Trap Pack ==")
    for name in ("test_core.py", "test_traps.py"):
        result = subprocess.run([sys.executable, str(HERE / "tests" / name)])
        if result.returncode != 0:
            print(f"SMOKE FAIL: {name} failed")
            return 1
    if offline:
        print("SMOKE OK (offline only)")
        return 0

    print("\n== live lookup ==")
    sys.path.insert(0, str(HERE))
    from core import scout

    start = time.time()
    out = scout("find me a free AI hackathon online")
    elapsed = time.time() - start
    print(out)
    print(f"\n[live] responded in {elapsed:.2f}s")
    if "could not reach" in out:
        print("SMOKE FAIL: live sources unreachable")
        return 1
    if elapsed > 15:
        print("SMOKE FAIL: exceeded 15s guard")
        return 1
    print("SMOKE OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
