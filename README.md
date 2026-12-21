# Race-control amendments

**Could car 07 pit on lap 4?** At message 13 the general closure and a car-specific exception disagree. Message 14 withdraws the exception. The final record closes lap 4 while leaving lap 5 available.

![The general closure changes twice. The exception is withdrawn.](changes.svg)

## Replay the briefing

Python 3.10+ and its standard library are sufficient. The six notices are invented. This is an offline exercise in decision history. It does not interpret official race instructions.

```sh
python control.py synthetic.json --car 07 --at 13
python control.py synthetic.json --car 07 --since 13
python -m unittest -v
```

- **active** lists applicable instructions by original message ID through the inclusive sequence cutoff. **events** shows every thread after the previous cutoff, including withdrawals and changed fields as before/after pairs. It includes other cars so a change of audience remains visible.
- **timeline** groups consecutive laps with identical instructions and evidence for the chosen car. A null value means no explicit instruction. **conflicts** names the disagreeing sources. The model never assumes that a car-specific exception wins.
- **changed_laps** compares the two snapshots. Try `--since 12 --at 14`. Two messages arrive and cancel out, leaving the same effective instructions.
- **retrospective** compares what was known at each lap start with the revised record through the latest visible receipt lap. Lap 3 originally appeared closed. Message F corrected that after the fact. Both comparisons assume open pits and green running outside explicit instructions.

## Supply a local log

Follow [synthetic.json](synthetic.json). Keep authorised inputs under `local-data/` with their source and acquisition details. The report hashes the entire source file. The tool validates the whole log before selecting a snapshot.

Use 1–200 laps and up to 5,000 messages. Sequence numbers are unique positive integers up to one billion. Receipt laps must progress or stay level in sequence order. Messages count as known at the start of their receipt lap. IDs are case-sensitive strings of 1–48 ASCII letters, digits, hyphens or underscores.

A new instruction includes an inclusive lap range, a note and an audience. Pit actions are open or closed for one car or * for everyone. Phase actions are green, sc or vsc for everyone. Each amendment replaces the entire current instruction. Point `replaces` at the latest message in its thread. A withdrawal ends the thread. Missing links, forks and attempts to restore a withdrawn instruction fail validation.

## Test the strategy consequence

Use the [simulator with first-stop comparisons](https://github.com/YukiShinobi/Race-strategy-simulator/tree/2043b2815444bffd13baa22c710871e1117a6d1e) in a sibling directory. The [public demo](https://yuki-motorsport-lab.vercel.app/#strategy) shows the original scenario.

```sh
sim=../Race-strategy-simulator
python check_strategy.py "$sim"
mkdir -p local-data
python control.py synthetic.json --car 07 --scenario "$sim/synthetic-rain.json" > local-data/revised.json &&
  python "$sim/scenario.py" local-data/revised.json --first-stops
```

Stops after laps 4 and 5 originally tie at **1,198,150 ms**. Removing lap 4 shifts the preferred call to lap 5 at zero simulated time cost. The example uses fixed safety-car pace on both laps.

An export requires equal race lengths and no unresolved conflicts. Adding `--at 13` blocks this export. Closures shrink the original pit windows. An open notice cannot add a stop outside those windows. Explicit phases replace the scenario phase only on the covered laps. Supply the matching neutralised lap times in the model. Weather and tyre assumptions are preserved. The simulator checks the resulting plan for feasibility.

## Connected strategy decision audit

Run the complete workflow from rainfall observations, garage scan evidence and notice history to a fitted strategy. The original tools remain independently runnable. The report provides an interactive lap ledger, first-stop alternatives, physical set IDs, conflict evidence and reproducibility hashes, with no server or external requests.

For the bundled twelve-lap scenario, all inputs are synthetic. Use Python 3.10 or later and the following exact revisions of your sibling checkouts.

| Component | Reproducible version |
| --- | --- |
| [Rainfall consensus](https://github.com/YukiShinobi/f1-20261221-19-weather-feed-consensus/tree/498172e50db408588e6252daac66261638323f6d) | `498172e` |
| [Tyre allocation](https://github.com/YukiShinobi/f1-20261221-11-tyre-tag-reconciler/tree/46314be640b158e8e33249eebaa81144218e9ffc) | `46314be` |
| [Strategy optimizer](https://github.com/YukiShinobi/Race-strategy-simulator/tree/2043b2815444bffd13baa22c710871e1117a6d1e) | `2043b28` (review branch) |

From this repository, adjust the sibling directory paths if needed.

```sh
mkdir -p local-data
python decision_lab.py \
  --weather ../f1-20261221-19-weather-feed-consensus \
  --tyres ../f1-20261221-11-tyre-tag-reconciler \
  --simulator ../Race-strategy-simulator \
  --html local-data/decision-report.html > local-data/decision-audit.json
```

Open the generated HTML file in a browser. It refuses to overwrite an existing report. The JSON includes the full returned lap ledger and source digests. The public portfolio demo remains the original standalone scenario.

| Visible notice | First stop after lap | Modelled change vs baseline |
| --- | ---: | ---: |
| No notices (sequence 0) | 4 | 0 ms |
| Closure A (sequence 10) | 6 | +21,400 ms |
| Amendment C (sequence 12) | 5 | 0 ms |
| Conflicting exception D (sequence 13) | Blocked | — |
| Final correction F (sequence 15) | 5 | 0 ms |

Hill reports a solitary 13 mm/h spike on lap 3. The other two gauges agree it is dry. Consensus shifts to wet on lap 6. The fresh inventory allows S1 at the start and I1 from lap 6. The report retains the conflicting instruction instead of inventing a pit choice. In the final case, lap 5 remains tied with the original optimum at 1,198,150 ms, so changing the stop costs no simulated time.

**Method and limits.** These are full-race counterfactuals under the same retrospective weather, scan round and base model, with only visible race-control instructions varying. The base includes the original neutralisation assumption. These comparisons do not represent live knowledge of future weather or decisions locked mid-race. Modelled costs are not race predictions. No input source is certified. Preserve source rights and acquisition details with private files under local-data/. For custom inputs use the `--log`, `--base`, `--readings`, `--checkpoints`, `--allocation`, `--scans`, `--stations` and `--car` options. Every lap needs a conclusive rainfall observation, and the model must cover the same race length. Large logs require selecting up to 20 receipt sequences with repeated `--at`. Each dependency script runs from a temporary byte-for-byte snapshot with a timeout. The report stores SHA-256 digests for both inputs and code; use checkouts you trust.

### Reproduce the evidence

```sh
python -m unittest -v
python check_decision_lab.py \
  --weather ../f1-20261221-19-weather-feed-consensus \
  --tyres ../f1-20261221-11-tyre-tag-reconciler \
  --simulator ../Race-strategy-simulator
```

The check compares the known baseline, closure penalty, blocked conflict, revised call and distinct fitted sets across the actual project interfaces. The browser check additionally tests selection, conflict gating, tyre fitment, mobile width and offline operation.
