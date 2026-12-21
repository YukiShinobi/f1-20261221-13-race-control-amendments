"""Reproduce the cross-project evidence with the pinned sibling checkouts."""
import argparse
from pathlib import Path

from decision_lab import assemble, ROOT


def check(weather, tyres, simulator):
    r = assemble(weather=weather, tyres=tyres, simulator=simulator,
                 log=ROOT/"synthetic.json", base=simulator/"synthetic-rain.json",
                 readings=ROOT/"lab-rain.csv", checkpoints=ROOT/"lab-checkpoints.csv",
                 allocation=tyres/"allocation.csv", scans=tyres/"recheck.csv",
                 stations=["pit","east","hill"], car="07")
    snapshots = {s["sequence"]:s for s in r["snapshots"]}
    evidence = [
        r["rainfall"]["wet"] == [[6,12]],
        r["rainfall"]["excursions"][0]["kind"] == "isolated",
        snapshots[0]["plan"]["stops"] == [4],
        snapshots[10]["plan"]["stops"] == [6],
        snapshots[10]["delta_ms"] == 21400,
        snapshots[13]["status"] == "conflict",
        snapshots[13]["plan"] is None,
        snapshots[15]["plan"]["stops"] == [5],
        snapshots[15]["delta_ms"] == 0,
        [p["set"] for p in snapshots[15]["picks"]] == ["S1","I1"],
        snapshots[15]["picks"][1]["first_lap"] == 6,
    ]
    if not all(evidence):
        raise RuntimeError("the synthetic scenario changed: inspect every receipt snapshot")
    print("PASS: rainfall spike, 21.4 s initial penalty, blocked conflict, revised zero-cost stop and distinct fitted sets.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--weather",required=True,type=Path)
    parser.add_argument("--tyres",required=True,type=Path)
    parser.add_argument("--simulator",required=True,type=Path)
    args = parser.parse_args()
    check(args.weather,args.tyres,args.simulator)
