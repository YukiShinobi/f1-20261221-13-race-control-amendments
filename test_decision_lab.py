import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from decision_lab import assemble, parse, render, ROOT


class AuditTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        directory = Path(self.temp.name)
        self.kwargs = dict(weather=directory, tyres=directory, simulator=directory,
                           log=ROOT / "synthetic.json", base=directory / "base.json",
                           readings=ROOT / "lab-rain.csv", checkpoints=ROOT / "lab-checkpoints.csv",
                           allocation=directory / "alloc.csv", scans=directory / "scan.csv",
                           stations=["pit", "east", "hill"], car="07")
        for name in ["weather.py","tyres.py","scenario.py","alloc.csv","scan.csv"]:
            (directory / name).write_bytes(b"test source")
        self.kwargs["base"].write_text(json.dumps({"laps":12,"sc_lap_ms":125000}))
        self.rain = dict(scenario={"laps":12,"wet":[[6,12]]}, excursions=[], health={},policy={})
        self.stock = {"stock":{"07":{"soft":{"fresh":1}}}}
        self.plan = dict(total_ms=100, stops=[5], compounds=["soft","inter"],ledger=[])
        self.picks = [{"first_lap":1,"set":"S1","compound":"soft","age":0}]

    def stub(self, program, *args):
        if program.name == "weather.py":
            return self.rain
        if program.name == "tyres.py":
            if "--scenario" in args:
                return json.loads(args[-1].read_bytes())
            if "--plans" in args:
                return self.picks
            return self.stock
        if program.name == "scenario.py":
            if "--first-stops" in args:
                return [dict(first_stop=5,gap_ms=0)]
            return [self.plan]
        raise AssertionError(program)

    def test_conflicting_snapshot_has_no_plan_and_no_solver_calls(self):
        with patch("decision_lab.invoke", side_effect=self.stub) as invoke:
            result = assemble(**self.kwargs,cutoffs=[0,13,15])
        self.assertEqual([r["status"] for r in result["snapshots"]],
                         ["feasible","conflict","feasible"])
        self.assertEqual(sum(c.args[0].name=="scenario.py" for c in invoke.call_args_list),4)
        self.assertEqual(result["snapshots"][1]["calls"], [])
        self.assertEqual(result["snapshots"][0]["delta_ms"], 0)
        self.assertEqual(len(result["input_sha256"]["notices.json"]),64)

    def test_unresolved_rain_aborts_before_using_stock(self):
        self.rain["scenario"] = None
        with patch("decision_lab.invoke", side_effect=self.stub) as invoke:
            with self.assertRaisesRegex(ValueError,"cover every model lap"):
                assemble(**self.kwargs)
        self.assertEqual(invoke.call_count,1)

    def test_explain_no_feasible_plan_but_do_not_mask_bad_inputs(self):
        def stub(program,*args):
            if program.name == "scenario.py":
                raise ValueError("no feasible strategy within tyre constraints, pit windows and two stops")
            return self.stub(program,*args)
        with patch("decision_lab.invoke",side_effect=stub):
            r = assemble(**self.kwargs,cutoffs=[0,13,15])
            self.assertEqual([s["status"] for s in r["snapshots"]],
                             ["infeasible","conflict","infeasible"])
            self.assertIsNone(r["baseline_sequence"])
        def unexpected(program,*args):
            if program.name == "scenario.py":
                raise ValueError("unrecognised compound")
            return self.stub(program,*args)
        with patch("decision_lab.invoke",side_effect=unexpected):
            with self.assertRaisesRegex(ValueError,"unrecognised compound"):
                assemble(**self.kwargs,cutoffs=[0])

    def test_invalid_cutoff_and_length_fail_before_running_tools(self):
        with patch("decision_lab.invoke") as invoke:
            with self.assertRaisesRegex(ValueError,"recorded sequences"):
                assemble(**self.kwargs,cutoffs=[99])
            self.kwargs["base"].write_text('{"laps":3}')
            with self.assertRaisesRegex(ValueError,"identical laps"):
                assemble(**self.kwargs,cutoffs=[0])
        invoke.assert_not_called()

    def test_missing_stock_is_reported_before_optimisation(self):
        self.stock["stock"] = {"08":{}}
        with patch("decision_lab.invoke",side_effect=self.stub) as invoke:
            with self.assertRaisesRegex(ValueError,"no tyre allocation"):
                assemble(**self.kwargs)
        self.assertEqual(invoke.call_count,2)

    def test_html_payload_and_summary_do_not_inject_markup(self):
        with patch("decision_lab.invoke",side_effect=self.stub):
            r = assemble(**self.kwargs,cutoffs=[0])
        r["snapshots"][0]["message"] = '</script><img src=x onerror=alert(1)>'
        out = render(r)
        self.assertNotIn(r["snapshots"][0]["message"],out)
        self.assertIn("&lt;/script&gt;",out)
        self.assertIn("\\u003c/script>",out)
        self.assertIn("select",out)
        self.assertNotIn("<!-- REPORT_DATA -->",out)

    def test_strict_json(self):
        for bad in ('{"laps":1,"laps":2}', '{"x":NaN}'):
            with self.assertRaises(ValueError):
                parse(bad)


if __name__ == "__main__":
    unittest.main()
