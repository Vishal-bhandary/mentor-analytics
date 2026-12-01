# mentor-analytics

**[Open the dashboard →](https://vishal-bhandary.github.io/mentor-analytics/)**

Instrumentation, funnel and cohort analysis, and one experiment on the
[Mentor](https://github.com/Vishal-bhandary/ai-exam-mentor) UPSC prep product:
find where learners fall out, build a fix for the biggest leak, run it as an
experiment, and read the result honestly.

![The dashboard](docs/screenshots/dashboard-light.png)

**→ [The full teardown](docs/teardown.md)** is the thing to read.

---

> ### The data is synthetic
>
> The product has no users. Every number here comes from a behavioural
> simulation in [`python/generate_events.py`](python/generate_events.py) that
> encodes stated assumptions about how learners behave. Recovering an effect
> the simulation injected is a test of the measurement pipeline, not evidence
> about the world.
>
> What it **does** demonstrate: the event taxonomy survives real queries, the
> activation and retention definitions are computable exactly as written, the
> SQL is correct, and the decision procedure — including the decision *not* to
> ship — runs end to end.

---

## What it found

**1. The funnel does not leak where you would guess.** 26.7% of signups never
open an answer screen — the largest single drop, sitting directly on the
product's reason to exist. Nobody falls out of the prelims loop at all.

**2. It is the *first* answer, and it scales with question size.**

| Attempt | Marks | Opened | Completion |
|---|---|---|---|
| **First ever** | **15** | 191 | **38.7%** |
| First ever | 10 | 96 | 57.3% |
| Answers 4+ | 15 | 1,431 | 63.0% |
| Answers 4+ | 10 | 716 | 71.9% |

A 33-point spread on the same mechanic. Abandoners write a median of 43 words
against a 250-word limit and leave after ~92 seconds: they did not try and
fail, they estimated the cost and left.

**3. Activated learners return at twice the rate** — 57.2% D7 against 28.6% for
learners who only did prelims. Observational, and labelled as such.

## What was done about it, and what happened

Built the fix — constrain a learner's first ever answer to a 10-mark, 150-word
item — and ran it 50/50.

| Metric | Control | Treatment | Lift | 95% CI | p |
|---|---|---|---|---|---|
| First-answer completion | 44.4% | 51.4% | **+7.0pp** | [−5.4, +19.4] | 0.27 |
| D7 return | 42.1% | 35.4% | −6.7pp | [−17.1, +3.6] | 0.20 |

**Decision: do not ship.** The minimum detectable effect at that sample was
**25.1 percentage points**; the observed effect was **7.0**. The test could not
have resolved the question either way — detecting a 7pp effect needs ~802 first
answers per arm, 6.3× what we had.

That is the part worth reading. "p = 0.27, not significant" routinely gets read
as "the fix did not work", and here it means something quite different. The
flag stays at 50% and keeps accruing, and the stopping condition is written
down in advance so it cannot be rationalised later.

[The reasoning in full →](docs/teardown.md#6-the-decision-do-not-ship)

---

## What is in here

```
docs/
├── teardown.md         the write-up — start here
└── posthog-setup.md    what changes when this points at a real project
sql/
├── duckdb/             the queries that run in CI and produce every number
└── hogql/              PostHog equivalents (written, not executed — see its README)
python/
├── generate_events.py  the behavioural simulation
├── run_analysis.py     runs every query, writes results/
└── build_dashboard.py  builds dashboard/index.html from the same queries
results/                committed query output, one file per query
dashboard/index.html    generated, deployed to GitHub Pages
data/                   the committed event stream
```

### The queries

| File | Question |
|---|---|
| `00_schema.sql` | Loads events, flattens properties, defines the learner spine and **the single definition of activation** that everything else joins to. |
| `01_activation_funnel.sql` | Where do learners fall out, step by step? |
| `02_retention.sql` | D1/D3/D7/D14/D30 by weekly cohort, with censoring handled explicitly. |
| `03_mains_dropoff.sql` | Is the answer-screen leak uniform, or concentrated? |
| `04_activation_drives_retention.sql` | Does the activation definition select a retained group? |
| `05_engagement_quality.sql` | Onboarding friction, accuracy by difficulty, streak survival. |
| `06_experiment_results.sql` | EXP-01 readout with a two-proportion z-test. |
| `07_guardrail.sql` | Did anything break while the primary moved? |
| `08_power.sql` | MDE at this sample, and the n required for the observed effect. |

DuckDB has no `erf()`, so the normal CDF is built from the Abramowitz & Stegun
7.1.26 approximation as a SQL macro — the significance test runs in-database
rather than in a notebook nobody re-runs.

## Run it

```bash
pip install -r python/requirements.txt
```

```bash
make
```

Or step by step:

```bash
python python/generate_events.py --out data/events.csv --seed 20261130
```

```bash
python python/run_analysis.py
```

```bash
python python/build_dashboard.py
```

## Reproducibility is enforced, not claimed

CI does three things, and each one fails the build:

1. **Regenerates the event stream from the seed** and asserts it is
   byte-identical to the committed one. Results can never be from a version of
   the generator that is no longer in the repo.
2. **Re-runs every query** and asserts each committed result file is unchanged.
   A query edit that silently moves a number cannot merge.
3. **Rebuilds the dashboard** and asserts it is not stale.

Getting step 2 to pass surfaced two genuine non-determinism bugs worth knowing
about:

- **DuckDB's `MEDIAN()` is a *discrete* quantile.** It returns an actual
  element of the set, and on an even-sized set with ties, which element depends
  on scan order — which varies under parallel execution. `QUANTILE_CONT(x, 0.5)`
  interpolates and is deterministic.
- **A correlated subquery with `LIMIT 1` and no `ORDER BY` returns an arbitrary
  row.** Where a learner abandoned the same question twice in the window, the
  reported median flipped between runs.

Neither changed a conclusion. Both would have made the committed numbers
unverifiable, which is the same thing as not having committed them.

---

## The sibling repositories

| Repo | What it is |
|---|---|
| [ai-exam-mentor](https://github.com/Vishal-bhandary/ai-exam-mentor) · [**live app →**](https://vishal-bhandary.github.io/ai-exam-mentor/) | The product. Its [`docs/metrics.md`](https://github.com/Vishal-bhandary/ai-exam-mentor/blob/main/docs/metrics.md) is the event taxonomy these queries read as the source of truth. |
| [llm-answer-eval](https://github.com/Vishal-bhandary/llm-answer-eval) · [**results →**](https://vishal-bhandary.github.io/llm-answer-eval/) | How far an LLM can be trusted to mark a Mains answer. |

---

Built by [Vishal Bhandary](https://github.com/Vishal-bhandary).
