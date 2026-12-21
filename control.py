"""Review structured race-control amendments in receipt order, offline."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re


ACTIONS = {"pit": {"open", "closed"}, "phase": {"green", "sc", "vsc"}}
FIELDS = ("car", "topic", "action", "first", "last", "note")
DEFAULTS = {"pit": "open", "phase": "green"}


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON field {key}")
        result[key] = value
    return result


def number(value, low, high, label):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"expected {label} in {low}..{high}")
    return value


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch("[A-Za-z0-9_-]{1,48}", value):
        raise ValueError("expected an ASCII identifier")
    return value


def validate(log):
    if not isinstance(log, dict) or set(log) != {"laps", "messages"}:
        raise ValueError("expected laps and messages")
    laps = number(log["laps"], 1, 200, "race length")
    messages = log["messages"]
    if not isinstance(messages, list) or len(messages) > 5000:
        raise ValueError("expected at most 5000 messages")
    seen = set()
    for msg in messages:
        if not isinstance(msg, dict):
            raise ValueError("expected a message object")
        code = identifier(msg.get("id"))
        if code in seen:
            raise ValueError(f"duplicate message {code}")
        seen.add(code)
        number(msg.get("seq"), 1, 10**9, "sequence")
        number(msg.get("received"), 1, laps, "receipt lap")
        keys = {"id", "seq", "received"}
        if "replaces" in msg:
            identifier(msg["replaces"])
            keys.add("replaces")
        if "withdraw" in msg:
            if msg["withdraw"] is not True or "replaces" not in msg or set(msg) != keys | {"withdraw"}:
                raise ValueError(f"invalid withdrawal {code}")
            continue
        if set(msg) != keys | set(FIELDS):
            raise ValueError(f"expected complete instruction {code}")
        if msg["car"] != "*":
            identifier(msg["car"])
        if (not isinstance(msg["topic"], str) or msg["topic"] not in ACTIONS
                or not isinstance(msg["action"], str) or msg["action"] not in ACTIONS[msg["topic"]]):
            raise ValueError(f"unknown action in {code}")
        if msg["topic"] == "phase" and msg["car"] != "*":
            raise ValueError("race phase must apply to everyone")
        first = number(msg["first"], 1, laps, "first lap")
        number(msg["last"], first, laps, "last lap")
        if not isinstance(msg["note"], str) or not msg["note"].strip():
            raise ValueError("missing instruction text")

    ordered = sorted(messages, key=lambda m: m["seq"])
    active = set()
    seq, received = 0, 1
    for msg in ordered:
        if msg["seq"] == seq or msg["received"] < received:
            raise ValueError("duplicate sequence or reversed receipt lap")
        seq, received = msg["seq"], msg["received"]
        if "replaces" in msg:
            old = msg["replaces"]
            if old not in active:
                raise ValueError(f"{old} is unknown, superseded or withdrawn")
            active.remove(old)
        if not msg.get("withdraw"):
            active.add(msg["id"])
    return ordered


def history(messages):
    roots, active, events = {}, {}, []
    for msg in messages:
        key = msg["id"]
        parent = msg.get("replaces")
        root = roots[key] = roots[parent] if parent else key
        old = active.pop(root, {})
        kind = "issued" if not parent else "amended"
        if msg.get("withdraw"):
            kind = "withdrawn"
        else:
            active[root] = msg
        changes = {k: [old.get(k), msg.get(k)] for k in FIELDS if old.get(k) != msg.get(k)}
        events.append(dict(root=root, id=key, replaces=parent, seq=msg["seq"],
                           received=msg["received"], kind=kind, changes=changes))
    return active, events


def resolve(active, lap, car):
    """Keep all supporting IDs. No implicit precedence between unrelated threads."""
    groups = {"pit": {}, "phase": {}}
    for m in active.values():
        if m["car"] in ("*", car) and m["first"] <= lap <= m["last"]:
            groups[m["topic"]].setdefault(m["action"], []).append(m["id"])
    return {topic: dict(value=next(iter(votes), None) if len(votes) <= 1 else "conflict",
                        evidence=votes) for topic, votes in groups.items()}


def intervals(items):
    spans = []
    for lap, detail in items:
        if spans and spans[-1]["last"] == lap - 1 and spans[-1]["detail"] == detail:
            spans[-1]["last"] = lap
        else:
            spans.append(dict(first=lap, last=lap, detail=detail))
    return spans


def differences(before, after):
    for lap, (a, b) in enumerate(zip(before, after), 1):
        diff = {}
        for topic, fallback in DEFAULTS.items():
            previous = a[topic]["value"] or fallback
            current = b[topic]["value"] or fallback
            if previous != current:
                diff[topic] = [previous, current]
        if diff:
            yield lap, diff


def live_view(messages, laps, car):
    """Use only messages already received at the start of each lap."""
    current = {}
    cursor = 0
    for lap in range(1, laps + 1):
        while cursor < len(messages) and messages[cursor]["received"] <= lap:
            m = messages[cursor]
            current.pop(m.get("replaces"), None)
            if not m.get("withdraw"):
                current[m["id"]] = m
            cursor += 1
        yield resolve(current, lap, car)


def ranges(laps):
    return [[s["first"], s["last"]] for s in intervals((lap, True) for lap in sorted(laps))]


def expand(pairs, limit):
    result = set()
    if not isinstance(pairs, list):
        raise ValueError("expected scenario lap ranges")
    for pair in pairs:
        if not isinstance(pair, list) or len(pair) != 2:
            raise ValueError("expected an inclusive lap pair")
        first = number(pair[0], 1, limit, "first lap")
        last = number(pair[1], first, limit, "last lap")
        result.update(range(first, last + 1))
    return result


def project(timeline, base):
    """Apply explicit phase changes and intersect pit access with the model's windows."""
    laps = len(timeline)
    if not isinstance(base, dict) or type(base.get("laps")) is not int or base["laps"] != laps:
        raise ValueError("scenario length must match the log")
    pits = (expand(base["pit_windows"], laps - 1) if "pit_windows" in base
            else set(range(1, laps)))
    sc = expand(base.get("safety_car", []), laps)
    vsc = expand(base.get("vsc", []), laps)
    if sc & vsc:
        raise ValueError("base scenario has overlapping phases")
    for lap, decision in enumerate(timeline, 1):
        pit, phase = decision["pit"]["value"], decision["phase"]["value"]
        if "conflict" in (pit, phase):
            raise ValueError(f"resolve conflicting instructions on lap {lap}")
        if pit == "closed":
            pits.discard(lap)
        if phase:
            sc.discard(lap)
            vsc.discard(lap)
            if phase == "sc":
                sc.add(lap)
            if phase == "vsc":
                vsc.add(lap)
    for slow, field in ((sc, "sc_lap_ms"), (vsc, "vsc_lap_ms")):
        if slow:
            number(base.get(field), 1, 3600000, field)
    return dict(base, pit_windows=ranges(pits), safety_car=ranges(sc), vsc=ranges(vsc))


def review(log, car, at=None, since=0, base=None):
    identifier(car)
    messages = validate(log)
    laps = log["laps"]
    if at is None:
        at = messages[-1]["seq"] if messages else 0
    number(at, 0, 10**9, "cutoff")
    number(since, 0, at, "previous cutoff")
    visible = [m for m in messages if m["seq"] <= at]
    old, _ = history([m for m in visible if m["seq"] <= since])
    active, events = history(visible)
    before = [resolve(old, lap, car) for lap in range(1, laps + 1)]
    now = [resolve(active, lap, car) for lap in range(1, laps + 1)]
    if base is not None:
        return project(now, base)
    conflicts = [(i, {k: v["evidence"] for k, v in row.items() if v["value"] == "conflict"})
                 for i, row in enumerate(now, 1)]
    live = list(live_view(visible, laps, car))
    through = visible[-1]["received"] if visible else 0
    return dict(car=car, at=at, since=since,
                active={k: v for k, v in active.items() if v["car"] in ("*", car)},
                events=[e for e in events if e["seq"] > since],
                timeline=intervals(enumerate(now, 1)),
                conflicts=intervals((i, d) for i, d in conflicts if d),
                changed_laps=intervals(differences(before, now)),
                retrospective=intervals(differences(live[:through], now[:through])))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    parser.add_argument("--car", required=True)
    parser.add_argument("--at", type=int)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--since", type=int, default=0)
    mode.add_argument("--scenario", type=Path)
    args = parser.parse_args()
    try:
        data = args.log.read_bytes()
        scenario = None
        if args.scenario:
            scenario = json.loads(args.scenario.read_bytes(), object_pairs_hook=unique)
            if not isinstance(scenario, dict):
                raise ValueError("expected a scenario object")
        result = review(json.loads(data, object_pairs_hook=unique), args.car,
                        args.at, args.since, scenario)
        if scenario is None:
            result["log_sha256"] = sha256(data).hexdigest()
        print(json.dumps(result, indent=2, allow_nan=False))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
