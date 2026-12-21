"""Optional offline check against a local strategy simulator checkout."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from control import review


def check(directory):
    log = json.loads(Path(__file__).with_name("synthetic.json").read_bytes())
    base = json.loads((directory / "synthetic-rain.json").read_bytes())

    def run(scenario):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "model.json"
            path.write_text(json.dumps(scenario), encoding="utf-8")
            output = subprocess.check_output(
                [sys.executable, str(directory / "scenario.py"), str(path), "--first-stops"],
                timeout=30)
            return {plan["first_stop"]: plan["total_ms"] for plan in json.loads(output)}

    before = run(base)
    after = run(review(log, "07", base=base))
    if 4 in after or before[4] != before[5] or after[5] != min(before.values()) or after[5] != min(after.values()):
        raise RuntimeError("expected a tie on laps 4 and 5 with only lap 5 remaining eligible")
    print(f"Verified lap 4 exclusion. Lap 5 retains the best time of {after[5]} ms.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("simulator", type=Path)
    check(parser.parse_args().simulator)
