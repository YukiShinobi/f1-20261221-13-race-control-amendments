import json
from pathlib import Path
import unittest

from control import review, unique


def sample():
    return json.loads(Path(__file__).with_name("synthetic.json").read_bytes())


BASE = {"laps": 12, "pit_windows": [[3, 6], [8, 10]], "sc_lap_ms": 125000}


class ControlTests(unittest.TestCase):
    def test_reconstruct_unsorted_chain_and_show_only_edits(self):
        log = sample()
        log["messages"].reverse()
        result = review(log, "07", since=14)
        self.assertEqual(result["active"]["A"]["id"], "F")
        event, = result["events"]
        self.assertEqual((event["root"], event["replaces"]), ("A", "C"))
        self.assertEqual(set(event["changes"]), {"first", "note"})
        self.assertEqual(event["changes"]["first"], [3, 4])

    def test_no_future_evidence(self):
        log = sample()
        short = dict(log, messages=log["messages"][:2])
        self.assertEqual(review(log, "07", at=11), review(short, "07"))
        self.assertEqual(review(log, "07", at=0)["active"], {})

    def test_withdrawal_does_not_restore_previous_version(self):
        log = sample()
        log["messages"].append(dict(id="G", seq=16, received=7, replaces="F", withdraw=True))
        result = review(log, "07", since=15)
        self.assertEqual(set(result["active"]), {"B"})
        self.assertEqual(result["events"][0]["kind"], "withdrawn")
        self.assertEqual(result["changed_laps"][0]["detail"]["pit"], ["closed", "open"])

    def test_no_orphan_cycle_fork_or_revival(self):
        for parent in ("X", "F", "A", "D", "E"):
            log = sample()
            log["messages"][-1]["replaces"] = parent
            with self.assertRaises(ValueError):
                review(log, "07")

    def test_scope_and_conflict_evidence(self):
        log = sample()
        conflict, = review(log, "07", at=13)["conflicts"]
        self.assertEqual(conflict, dict(first=4, last=4, detail={"pit": {"closed": ["C"], "open": ["D"]}}))
        self.assertEqual(review(log, "7", at=13)["conflicts"], [])
        self.assertEqual(review(log, "07", at=14)["conflicts"], [])
        with self.assertRaisesRegex(ValueError, "lap 4"):
            review(log, "07", at=13, base=BASE)

    def test_agreement_is_not_conflict(self):
        log = sample()
        log["messages"][3]["action"] = "closed"
        r = review(log, "07", at=13)
        self.assertEqual(r["conflicts"], [])
        row = next(s for s in r["timeline"] if s["first"] == 4)
        self.assertEqual(row["detail"]["pit"]["evidence"]["closed"], ["C", "D"])

    def test_net_window_and_transient_change(self):
        r = review(sample(), "07", since=12, at=14)
        self.assertEqual([e["id"] for e in r["events"]], ["D", "E"])
        self.assertEqual(r["changed_laps"], [])
        diff, = review(sample(), "07", since=10, at=11)["changed_laps"]
        self.assertEqual(diff, dict(first=4, last=5, detail={"phase": ["green", "sc"]}))

    def test_receipt_replay_distinguishes_retroactive_and_advance_changes(self):
        r = review(sample(), "07", since=14)
        self.assertEqual([x["first"] for x in r["retrospective"]], [3, 4])
        self.assertEqual([x["first"] for x in r["changed_laps"]], [3])
        self.assertEqual(review(sample(), "07", at=12)["retrospective"], [])

    def test_existing_windows_and_weather_preserved(self):
        config = dict(BASE, wet=[[6, 12]])
        model = review(sample(), "07", base=config)
        self.assertEqual(model["pit_windows"], [[3, 3], [5, 6], [8, 10]])
        self.assertEqual(model["wet"], [[6, 12]])
        self.assertEqual(model["safety_car"], [[4, 5]])
        self.assertEqual(config["pit_windows"][0], [3, 6])
        self.assertEqual(review(sample(), "07", base=dict(BASE, pit_windows=[]))["pit_windows"], [])

    def test_vsc_replaces_sc_only_in_range(self):
        log = sample()
        log["messages"][1]["action"] = "vsc"
        original = dict(BASE, safety_car=[[3, 6]])
        with self.assertRaisesRegex(ValueError, "vsc_lap_ms"):
            review(log, "07", base=original)
        model = review(log, "07", base=dict(original, vsc_lap_ms=108000))
        self.assertEqual(model["vsc"], [[4, 5]])
        self.assertEqual(model["safety_car"], [[3, 3], [6, 6]])

    def test_no_message_defaults_and_last_lap(self):
        self.assertEqual(review(dict(laps=1, messages=[]), "07", base={"laps": 1})["pit_windows"], [])
        self.assertEqual(review(sample(), "07", base={"laps": 12}, at=10)["pit_windows"],
                         [[1, 2], [6, 11]])

    def test_malformed_input_rejected(self):
        for mutation in (dict(seq=10), dict(received=1), dict(first=0), dict(id="A"),
                         dict(first=True), dict(action="slow"), dict(car="07"), dict(typo=True)):
            log = sample()
            log["messages"][1].update(mutation)
            with self.assertRaises(ValueError):
                review(log, "07")
        with self.assertRaises(ValueError):
            review(sample(), "07", at=10, since=11)
        with self.assertRaises(ValueError):
            json.loads('{"seq":1,"seq":2}', object_pairs_hook=unique)
        with self.assertRaises(ValueError):
            review(sample(), "07", base=dict(BASE, laps=11))
