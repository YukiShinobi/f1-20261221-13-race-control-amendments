"""Compare auditable strategy counterfactuals using locally checked-out portfolio tools."""
import argparse
from hashlib import sha256
from html import escape
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from control import review, unique, validate

ROOT = Path(__file__).resolve().parent


def digest(data):
    return sha256(data).hexdigest()


def parse(data):
    return json.loads(data, object_pairs_hook=unique,
                      parse_constant=lambda value: _invalid_constant(value))


def _invalid_constant(value):
    raise ValueError(f"invalid JSON constant {value}")


def write_json(path, data):
    path.write_text(json.dumps(data, allow_nan=False), encoding="utf-8")
    return path


def invoke(script, *arguments):
    completed = subprocess.run(
        [sys.executable, str(script), *map(str, arguments)],
        capture_output=True, text=True, timeout=45, check=False)
    if completed.returncode:
        raise ValueError(f"{script.name} rejected its input: {completed.stderr.strip()}")
    return parse(completed.stdout)


def assemble(*, weather, tyres, simulator, log, base, readings, checkpoints,
             allocation, scans, stations, car, cutoffs=None):
    """Hold weather and stock fixed while varying which notices are visible."""
    programs = {"weather.py": weather / "weather.py",
                "tyres.py": tyres / "tyres.py",
                "scenario.py": simulator / "scenario.py"}
    sources = {"notices.json": log, "base.json": base, "rain.csv": readings,
               "checkpoints.csv": checkpoints, "allocation.csv": allocation,
               "scans.csv": scans}
    inputs = {key: path.read_bytes() for key, path in sources.items()}
    program_bytes = {key: path.read_bytes() for key, path in programs.items()}
    control_source = (ROOT / "control.py").read_bytes()
    log_data = parse(inputs["notices.json"])
    messages = validate(log_data)
    all_seqs = [0] + [m["seq"] for m in messages]
    selected = sorted(set(cutoffs)) if cutoffs is not None else all_seqs
    if not selected or len(selected) > 20 or any(seq not in all_seqs for seq in selected):
        raise ValueError("select 1–20 recorded sequences (or 0); use repeated --at for large logs")
    model = parse(inputs["base.json"])
    if not isinstance(model, dict) or model.get("laps") != log_data["laps"]:
        raise ValueError("base scenario and notice log must cover identical laps")

    with tempfile.TemporaryDirectory() as temporary:
        local = Path(temporary)
        for name, data in {**inputs, **program_bytes}.items():
            (local / name).write_bytes(data)

        rain = invoke(local / "weather.py", local / "rain.csv", local / "checkpoints.csv",
                      "--stations", *stations)
        if rain["scenario"] is None or rain["scenario"]["laps"] != model["laps"]:
            raise ValueError("rainfall consensus must cover every model lap; resolve incomplete or split readings")
        # Supply weather evidence and use the base phase assumptions unchanged.
        model = dict(model, wet=rain["scenario"]["wet"])
        stock = invoke(local / "tyres.py", local / "allocation.csv", local / "scans.csv")
        if car not in stock["stock"]:
            raise ValueError("the selected car has no tyre allocation")
        constrained = invoke(local / "tyres.py", local / "allocation.csv", local / "scans.csv",
                             "--car", car, "--scenario", write_json(local / "model.json", model))

        snapshots = []
        for seq in selected:
            summary = review(log_data, car, seq, snapshots[-1]["sequence"] if snapshots else 0)
            row = {"sequence": seq,
                   "message": next((m["id"] for m in messages if m["seq"] == seq), None),
                   "received": next((m["received"] for m in messages if m["seq"] == seq), None),
                   "changes": summary["changed_laps"], "retrospective": summary["retrospective"],
                   "conflicts": summary["conflicts"]}
            snapshots.append(row)
            if row["conflicts"]:
                row.update(status="conflict", plan=None, picks=[], calls=[])
                continue
            try:
                revised = review(log_data, car, seq, base=constrained)
            except ValueError as exc:
                # Invalid model parameters should abort the audit, even for a single snapshot.
                raise ValueError(f"sequence {seq}: {exc}") from exc
            path = write_json(local / "model.json", revised)
            try:
                plans = invoke(local / "scenario.py", path)
            except ValueError as exc:
                if "no feasible strategy within tyre constraints, pit windows and two stops" not in str(exc):
                    raise
                row.update(status="infeasible", plan=None, picks=[], calls=[])
                continue
            best = plans[0]
            picks = invoke(local / "tyres.py", local / "allocation.csv", local / "scans.csv",
                           "--car", car, "--plans", write_json(local / "plans.json", plans))
            calls = invoke(local / "scenario.py", path, "--first-stops")
            row.update(status="feasible", plan=best, picks=picks, calls=calls,
                       pit_windows=revised["pit_windows"])
    first = next((r["plan"]["total_ms"] for r in snapshots if r["plan"] is not None), None)
    for row in snapshots:
        row["delta_ms"] = row["plan"]["total_ms"] - first if row["plan"] else None
    return {
        "method": "Full-race counterfactuals; fixed retrospective rainfall and scanned inventory",
        "car": car, "laps": model["laps"], "stations": stations,
        "rainfall": {"wet": rain["scenario"]["wet"], "excursions": rain["excursions"],
                     "health": rain["health"], "policy": rain["policy"]},
        "stock": stock["stock"][car],
        "input_sha256": {name: digest(data) for name, data in inputs.items()},
        "program_sha256": {name: digest(data) for name, data in
                           {**program_bytes, "control.py": control_source,
                            "decision_lab.py": Path(__file__).read_bytes(),
                            "decision_report.html": (ROOT / "decision_report.html").read_bytes()}.items()},
        "baseline_sequence": next((r["sequence"] for r in snapshots if r["plan"]), None),
        "snapshots": snapshots,
    }


def render(report):
    """Embed report data safely; table remains usable with scripts disabled."""
    payload = json.dumps(report, ensure_ascii=True, allow_nan=False).replace("<", "\\u003c")
    rows = []
    for row in report["snapshots"]:
        plan = row["plan"]
        stops = (", ".join(map(str, plan["stops"])) or "None") if plan else "—"
        total = f'{plan["total_ms"]:,} ms' if plan else "—"
        cells = [row["sequence"], row["message"] or "Baseline", row["status"],
                 stops, total, f'{row["delta_ms"]:+,} ms' if plan else "—"]
        rows.append("<tr>" + "".join("<td>" + escape(str(x)) + "</td>" for x in cells) + "</tr>")
    template = (ROOT / "decision_report.html").read_text(encoding="utf-8")
    return template.replace("<!-- SUMMARY_ROWS -->", "".join(rows)).replace(
        "<!-- REPORT_DATA -->", payload)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--weather", type=Path, required=True)
    parser.add_argument("--tyres", type=Path, required=True)
    parser.add_argument("--simulator", type=Path, required=True)
    parser.add_argument("--log", type=Path, default=ROOT / "synthetic.json")
    parser.add_argument("--base", type=Path)
    parser.add_argument("--readings", type=Path, default=ROOT / "lab-rain.csv")
    parser.add_argument("--checkpoints", type=Path, default=ROOT / "lab-checkpoints.csv")
    parser.add_argument("--allocation", type=Path)
    parser.add_argument("--scans", type=Path)
    parser.add_argument("--stations", nargs="+", default=["pit", "east", "hill"])
    parser.add_argument("--car", default="07")
    parser.add_argument("--at", type=int, action="append")
    parser.add_argument("--html", type=Path, help="write a new self-contained local report")
    args = parser.parse_args()
    try:
        report = assemble(weather=args.weather, tyres=args.tyres, simulator=args.simulator,
                          log=args.log, base=args.base or args.simulator / "synthetic-rain.json",
                          readings=args.readings, checkpoints=args.checkpoints,
                          allocation=args.allocation or args.tyres / "allocation.csv",
                          scans=args.scans or args.tyres / "recheck.csv",
                          stations=args.stations, car=args.car, cutoffs=args.at)
        if args.html:
            with args.html.open("x", encoding="utf-8") as stream:
                stream.write(render(report))
        print(json.dumps(report, indent=2, allow_nan=False))
    except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
