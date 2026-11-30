# Funnel and retention teardown

A full pass over the [Mentor](https://github.com/Vishal-bhandary/ai-exam-mentor)
product: instrument it, find where learners fall out, build a fix for the
biggest leak, run it as an experiment, and read the result honestly.

> **The data is synthetic.** The product has no users. Every number below comes
> from a behavioural simulation in
> [`python/generate_events.py`](../python/generate_events.py), which encodes
> stated assumptions about how learners behave. Recovering an effect that the
> simulation injected is a test of the measurement pipeline, not evidence about
> the world. The generator says this at the top of the file, every result file
> repeats it, and this document will not stop repeating it either.
>
> What this *does* demonstrate: the event taxonomy survives real queries, the
> activation and retention definitions are computable exactly as written, the
> funnel and cohort SQL is correct, and the decision procedure — including the
> decision *not* to ship — runs end to end.

---

## 1. The population

| | |
|---|---|
| Learners who opened the app | 1,100 |
| Completed onboarding (signups) | 737 |
| Events | 168,347 |
| Window | 90 days |
| Baseline cohort (phase 1, control only) | 601 |
| Experiment cohort (phase 2, randomised) | 499 — 255 control, 244 treatment |

Phase 1 is control-only on purpose, so the diagnostic work has a clean baseline
that the treatment cannot flatter.

---

## 2. Finding one — the funnel does not leak where you would guess

[Full result →](../results/01_activation_funnel.md)

| # | Step | Learners | % of prev | **Drop** |
|---|---|---|---|---|
| 1 | Opened the app | 1,100 | — | — |
| 2 | Started onboarding | 1,030 | 93.6% | 6.4% |
| 3 | Step 1 — identity | 865 | 84.0% | **16.0%** |
| 4 | Step 2 — time commitment | 793 | 91.7% | 8.3% |
| 5 | Step 3 — weak papers | 737 | 92.9% | 7.1% |
| 6 | Signed up | 737 | 100% | 0% |
| 7 | Attempted a prelims question | 737 | 100% | 0% |
| 8 | **Opened an answer screen** | 540 | **73.3%** | **26.7%** |
| 9 | Submitted an answer | 508 | 94.1% | 5.9% |
| 10 | Received an evaluation | 508 | 100% | 0% |

Two things stand out, and the second is the one worth working on.

**Onboarding step 1 loses 16%** — more than steps 2 and 3 combined, and 56% of
all onboarding abandonment happens there
([engagement detail](../results/05_engagement_quality.md)). Median time on that
step is 5.3 seconds. People are not struggling with the question; they are
deciding whether to bother at all. That is a landing-page problem, not a form
problem, and no amount of field reordering fixes it.

**Opening an answer screen loses 26.7%** — the single largest drop in the
funnel, and it sits directly on the product's reason to exist. Note what
happens *after* it: once a learner opens the screen and submits, evaluation is
effectively guaranteed (94.1% then 100%). The leak is entirely at the point of
starting.

Everyone who signs up attempts a prelims question. Nobody falls out there. The
prelims loop is not the problem; the answer-writing loop is.

---

## 3. Finding two — it is the *first* answer, and it scales with size

[Full result →](../results/03_mains_dropoff.md)

Segmenting every answer-screen open by attempt number and question size, on the
baseline cohort only:

| Attempt | Marks | Opened | Evaluated | **Completion** | Median words written before quitting | Median seconds on screen |
|---|---|---|---|---|---|---|
| **First ever** | **15** | 191 | 74 | **38.7%** | 43 | 92 |
| **First ever** | **10** | 96 | 55 | **57.3%** | 33 | 99 |
| Answers 2–3 | 15 | 351 | 190 | 54.1% | 52 | 92 |
| Answers 2–3 | 10 | 212 | 139 | 65.6% | 32 | 79 |
| Answers 4+ | 15 | 1,431 | 901 | 63.0% | 51 | 99 |
| Answers 4+ | 10 | 716 | 515 | 71.9% | 31 | 99 |

Three patterns, all consistent:

1. **The first answer is the hardest.** 38.7% completion on a 15-marker, rising
   to 63.0% by the fourth. Learners who get through one answer mostly keep
   going.
2. **Size matters at every stage.** A 10-marker completes 9–19 points better
   than a 15-marker at the same attempt number.
3. **The two effects compound.** The worst cell in the table is a learner's
   first ever answer on a 15-marker — 38.7%. The best is an experienced learner
   on a 10-marker — 71.9%. That is a 33-point spread on the same mechanic.

The abandonment profile says what is happening: a median of 43 words written
against a 250-word limit, after about 90 seconds. These are not people who
tried and failed. They opened the box, estimated the cost, and left.

---

## 4. Finding three — activation selects hard for retention

[Full result →](../results/04_activation_drives_retention.md)

The activation definition asserts that doing *both* things within 48 hours is
what matters. Segmenting by what learners actually did:

| 48-hour behaviour | Learners | D7 | D14 | Avg active days | Avg answers evaluated |
|---|---|---|---|---|---|
| **Activated (prelims + an answer)** | 257 | **57.2%** | 28.4% | 11.8 | 8.87 |
| Prelims only | 304 | 28.6% | 21.7% | 7.2 | 2.21 |
| Neither | 169 | 26.0% | 11.2% | 5.5 | 2.46 |
| Mains only | 7 | 42.9% | 42.9% | 11.3 | 7.86 |

Activated learners return at **twice** the rate. And "prelims only" learners
retain barely better than learners who did nothing — doing a quiz is not, by
itself, the thing that makes the product stick.

**This is observational and I am not going to pretend otherwise.** Activated
learners are the keen ones; keenness causes both the activation and the return.
The table establishes that the definition *selects* a retained group, which is
what an activation metric is for. It does not establish that pushing someone
over the threshold makes them retain. Only an experiment does that, which is
the next section.

The "Mains only" row has n = 7 and is in the table because deleting an
inconvenient small cell is worse than showing it. It is not evidence of
anything.

---

## 5. The fix, and what happened

**Built:** constrain a learner's *first ever* Mains question to a 10-mark,
150-word item instead of whatever the planner's priority ordering picks
(usually a 250-word 15-marker). Roughly 40% less to write before the product
can show the learner what it does.

Implemented in
[`src/lib/planner.ts`](https://github.com/Vishal-bhandary/ai-exam-mentor/blob/main/src/lib/planner.ts),
behind a flag, randomised 50/50 on new signups in phase 2.

### Readout — [full result](../results/06_experiment_results.md)

| Metric | Role | Control | Treatment | Lift | 95% CI | p | Significant |
|---|---|---|---|---|---|---|---|
| First-answer completion | primary | 44.4% (63/142) | 51.4% (57/111) | **+7.0pp** | [−5.4, +19.4] | 0.27 | no |
| Activation within 48h | secondary | 37.1% (66/178) | 38.5% (62/161) | +1.4pp | [−8.9, +11.8] | 0.79 | no |
| D7 return | secondary | 42.1% (75/178) | 35.4% (57/161) | −6.7pp | [−17.1, +3.6] | 0.20 | no |

### Guardrails — [full result](../results/07_guardrail.md)

| Guardrail | Control | Treatment | Delta | Verdict |
|---|---|---|---|---|
| Answers evaluated per learner | 4.80 | 4.48 | −0.33 | held (t = −0.64) |
| Active days per learner | 7.90 | 7.91 | +0.01 | held |
| Prelims attempted per learner | 80.4 | 74.7 | −5.7 | directional, watch |

---

## 6. The decision: do not ship

[Power analysis →](../results/08_power.md)

| | |
|---|---|
| Observed effect | 7.0 pp |
| **Minimum detectable effect at this sample** | **25.1 pp** |
| Could this test have detected the observed effect? | **No** |
| First answers per arm needed to detect it at 80% power | 802 |
| Multiple of current sample | 6.3× |

This is the part that matters, and it is the part most readouts skip.

"p = 0.27, not significant" is routinely read as "the fix did not work." Here it
means something different and much more specific: **the smallest effect this
test could have resolved was 25 percentage points, and the effect is 7.** The
experiment was never capable of answering the question. Reporting it as a
failure would discard a directionally correct effect whose magnitude matches
the observational gap in section 3 almost exactly.

So the decision is three parts:

1. **Keep the flag at 50% and keep accruing.** At the current rate of first
   answers this needs roughly six more weeks to reach the required sample.
2. **Do not ship to 100%.** An effect we cannot measure is an effect we cannot
   defend later when someone asks to remove it. Shipping on a directional
   reading is how a codebase accumulates features nobody can justify.
3. **Set the stopping condition now, in writing.** D7 is −6.7pp. That is noise
   at this sample — the interval spans zero — but it points the wrong way, and
   a smaller first answer is exactly the kind of change that could trade
   activation for depth. **If D7 is still negative when the primary metric
   reaches significance, the ramp does not ship regardless of the primary.**
   Writing that down before the data arrives is the only thing that stops it
   being rationalised afterwards.

---

## 7. What I would do next, in order

1. **Fix onboarding step 1, not steps 2 and 3.** 56% of onboarding abandonment
   happens on the first screen after a median of 5.3 seconds. That is a
   pre-commitment problem. The test is a landing experience that shows the
   product working before asking for anything — not a shorter form.
2. **Attack the first answer directly, not just its size.** The ramp reduces
   the cost of the first answer. It does not reduce the *uncertainty*, which is
   what a 90-second, 43-word abandonment looks like. Candidates: a worked
   example alongside the blank box, a partial evaluation at 50 words so the
   learner sees the payoff before finishing, or a 3-sentence "skeleton answer"
   mode that still returns rubric feedback.
3. **Run EXP-05 before anything else, because it needs no code.** Segmenting
   D7 and D14 by the `daily_minutes` a learner selected at onboarding is
   already computable from the existing events. Experiments that need no
   release are the ones to run first.
4. **Stop reporting streak length as an engagement metric.** 735 learners reach
   a 1-day streak, 32 reach 10, 10 reach 14. The distribution is doing what a
   streak distribution always does, and it tracks keenness rather than
   learning. The north star stays answers evaluated per active learner.

---

## 8. Reproduce it

```bash
pip install -r python/requirements.txt
```

```bash
python python/generate_events.py --out data/events.csv --seed 20261130
```

```bash
python python/run_analysis.py
```

The generator is seeded, so the numbers in this document regenerate exactly. CI
runs `python python/run_analysis.py --check`, which fails the build if any
committed result file no longer matches what the committed generator and
queries produce — so a query change that silently moves a number cannot merge.
