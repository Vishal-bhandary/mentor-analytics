"""
Synthetic event generator for the Mentor product.

READ THIS BEFORE READING ANY NUMBER PRODUCED DOWNSTREAM
-------------------------------------------------------
This is a behavioural simulation, not real traffic. It exists because the
product it instruments has no users yet, and an analytics pipeline that has
never been run against data is not an analytics pipeline.

What this DOES establish:
  * the event taxonomy survives contact with real queries
  * the funnel, retention and cohort SQL is correct and runs
  * the activation and retention definitions are computable as written
  * the before/after measurement procedure works end to end

What this does NOT establish:
  * anything whatsoever about how real UPSC aspirants behave

The generator encodes a HYPOTHESIS — that Mains answer abandonment scales with
how much there is to write, and is worst on a learner's first ever answer. The
SQL then recovers that hypothesis from the events. Recovering an effect you
injected is a test of the instrument, not evidence about the world. It is
written down here so nobody downstream mistakes one for the other.

Every behavioural parameter below is declared in PARAMS with the reasoning for
its value. They are plausible, not measured.

Usage:  python generate_events.py --out ../data/events.csv --seed 20261130
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import random
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

# ---------------------------------------------------------------------------
# Behavioural parameters. Each is a stated assumption, not a measurement.
# ---------------------------------------------------------------------------

PARAMS = {
    # --- population
    "n_learners": 1100,
    "study_days": 90,
    # Phase 1: everyone on control, the period the funnel analysis is run on.
    # Phase 2: 50/50 split on the first-answer ramp.
    "phase1_days": 40,

    # --- onboarding. Three steps; later steps are cheaper because the learner
    # has already committed effort (sunk-cost + each step is one question).
    "p_start_onboarding": 0.93,
    "p_complete_step": [0.86, 0.91, 0.94],

    # --- daily return. Geometric-ish decay on top of a per-learner diligence
    # draw; activation materially flattens the curve.
    "return_decay_halflife_days": 9.0,
    "activation_retention_multiplier": 1.85,
    "streak_retention_bonus_per_day": 0.012,
    "streak_bonus_cap": 0.18,

    # --- prelims. Ability is a per-learner latent; accuracy is ability plus
    # a small difficulty effect.
    "mcq_accuracy_by_difficulty": {"easy": 0.14, "moderate": 0.0, "hard": -0.16},
    "p_abandon_mcq_set_midway": 0.09,

    # --- MAINS ABANDONMENT. This is the mechanism the whole teardown is about.
    #
    #   P(abandon) = base
    #              + aversion_weight * writing_aversion * (word_limit / 250)
    #              + first_ever_penalty   (only on the learner's first answer)
    #
    # The first-ever penalty encodes the cold-start problem: a learner facing a
    # blank box for the first time has no evidence the effort will be repaid.
    "mains_abandon_base": 0.10,
    "mains_abandon_aversion_weight": 0.46,
    "mains_abandon_first_ever_penalty": 0.24,
    "mains_abandon_floor": 0.03,
    "mains_abandon_ceiling": 0.93,

    # --- monetisation
    "p_paywall_view_per_day_after_7": 0.22,
    "p_upgrade_click_given_view": 0.11,
}

PAPERS = ["GS1", "GS2", "GS3", "GS4", "CSAT"]
DIFFICULTIES = ["easy", "moderate", "hard"]
TOPICS = [
    "gs1.modern-history", "gs1.freedom-struggle", "gs1.physical-geo", "gs1.indian-geo",
    "gs2.constitution", "gs2.parliament", "gs2.judiciary", "gs2.federalism", "gs2.governance",
    "gs3.macro", "gs3.monetary", "gs3.environment", "gs3.scitech", "gs3.agri",
    "gs4.probity", "gs4.case-studies", "csat.quant", "csat.reasoning",
]

# Question bank shape, mirroring src/data/mains.ts in the product repo.
MAINS_BANK = [
    ("m.gs2.001", "GS2", 15, 250), ("m.gs4.001", "GS4", 15, 250),
    ("m.gs3.001", "GS3", 15, 250), ("m.gs1.001", "GS1", 10, 150),
    ("m.gs2.002", "GS2", 15, 250), ("m.gs3.002", "GS3", 15, 250),
    ("m.gs4.002", "GS4", 10, 150), ("m.gs1.002", "GS1", 10, 150),
]

BUDGET = {30: (5, 0), 60: (10, 1), 120: (15, 1)}

EPOCH = datetime(2026, 9, 1, tzinfo=timezone.utc)


@dataclass
class Learner:
    did: str
    signup_day: int
    daily_minutes: int
    stage: str
    attempt_year: int
    weak_papers: list[str]
    diligence: float          # drives daily return
    ability: float            # drives MCQ accuracy
    writing_aversion: float   # drives Mains abandonment
    variant: str              # 'control' | 'treatment'
    in_experiment: bool       # randomised during phase 2
    # mutable state
    mains_done: int = 0
    mcq_done: int = 0
    streak: int = 0
    last_active_day: int | None = None
    activated_day: int | None = None
    answered_ids: set[str] = field(default_factory=set)
    onboarded: bool = False


def ts(day: int, hour: float) -> str:
    return (EPOCH + timedelta(days=day, hours=hour)).isoformat()


class Writer:
    def __init__(self, path: str):
        self.f = open(path, "w", newline="", encoding="utf-8")
        self.w = csv.writer(self.f)
        self.w.writerow(["distinct_id", "event", "timestamp", "properties"])
        self.n = 0

    def emit(self, did: str, event: str, day: int, hour: float, **props) -> None:
        self.w.writerow([did, event, ts(day, hour), json.dumps(props, separators=(",", ":"))])
        self.n += 1

    def close(self) -> None:
        self.f.close()


def p_mains_abandon(L: Learner, word_limit: int, is_first_ever: bool) -> float:
    p = (
        PARAMS["mains_abandon_base"]
        + PARAMS["mains_abandon_aversion_weight"] * L.writing_aversion * (word_limit / 250)
        + (PARAMS["mains_abandon_first_ever_penalty"] if is_first_ever else 0.0)
    )
    return min(PARAMS["mains_abandon_ceiling"], max(PARAMS["mains_abandon_floor"], p))


def pick_mains(L: Learner) -> tuple[str, str, int, int]:
    """Mirrors planner.ts, including the first-answer ramp under treatment."""
    unseen = [m for m in MAINS_BANK if m[0] not in L.answered_ids]
    if not unseen:
        unseen = MAINS_BANK
    is_first_ever = L.mains_done == 0
    if is_first_ever and L.variant == "treatment":
        ramped = [m for m in unseen if m[2] == 10]
        if ramped:
            return random.choice(ramped)
    return random.choice(unseen)


def p_return(L: Learner, day: int) -> float:
    d = day - L.signup_day
    if d <= 0:
        return 1.0
    decay = 0.5 ** (d / PARAMS["return_decay_halflife_days"])
    p = L.diligence * decay
    if L.activated_day is not None and day >= L.activated_day:
        p *= PARAMS["activation_retention_multiplier"]
    p += min(PARAMS["streak_bonus_cap"], L.streak * PARAMS["streak_retention_bonus_per_day"])
    return min(0.97, p)


def run_onboarding(w: Writer, L: Learner) -> bool:
    h = random.uniform(7, 22)
    w.emit(L.did, "app_opened", L.signup_day, h, is_first_open=True, days_since_signup=0)
    if random.random() > PARAMS["p_start_onboarding"]:
        return False
    w.emit(L.did, "onboarding_started", L.signup_day, h + 0.01)

    steps = ["identity", "commitment", "diagnosis"]
    for i, step in enumerate(steps):
        if random.random() > PARAMS["p_complete_step"][i]:
            w.emit(L.did, "onboarding_abandoned", L.signup_day, h + 0.02 * (i + 1),
                   last_step=step, step_index=i)
            return False
        # Time on step: the commitment question takes longest — it asks the
        # learner to make a promise, and people hesitate before promising.
        ms = int(random.lognormvariate(math.log(9000 if i == 1 else 5200), 0.62))
        w.emit(L.did, "onboarding_step_completed", L.signup_day, h + 0.02 * (i + 1),
               step=step, step_index=i, ms_on_step=ms)

    w.emit(L.did, "onboarding_completed", L.signup_day, h + 0.1,
           attempt_year=L.attempt_year, daily_minutes=L.daily_minutes,
           stage=L.stage, weak_paper_count=len(L.weak_papers))
    L.onboarded = True
    return True


def run_day(w: Writer, L: Learner, day: int) -> None:
    h = random.uniform(6, 23)
    d_since = day - L.signup_day
    if d_since > 0:
        w.emit(L.did, "app_opened", day, h, is_first_open=False, days_since_signup=d_since)

    n_mcq, n_mains = BUDGET[L.daily_minutes]
    w.emit(L.did, "plan_generated", day, h + 0.01, date=(EPOCH + timedelta(days=day)).date().isoformat(),
           task_count=2 + n_mains, est_minutes=n_mcq * 2 + n_mains * 18)

    # Exposure is emitted only for learners actually randomised into the
    # experiment — those who signed up during phase 2. A phase-1 learner still
    # active in phase 2 was never randomised, and including them would
    # contaminate the treatment comparison with a cohort that self-selected by
    # surviving 40 days.
    if L.in_experiment:
        w.emit(L.did, "$feature_flag_called", day, h + 0.015,
               **{"$feature_flag": "first_answer_ramp", "$feature_flag_response": L.variant})

    tasks_done = 0
    cursor = h + 0.05

    # --- prelims block
    w.emit(L.did, "task_started", day, cursor, task_id=f"d{day}:prelims", kind="prelims", topic_id=random.choice(TOPICS))
    attempted = correct = 0
    for k in range(n_mcq):
        if k > 0 and random.random() < PARAMS["p_abandon_mcq_set_midway"] * 0.25:
            break
        diff = random.choices(DIFFICULTIES, weights=[0.3, 0.5, 0.2])[0]
        topic = random.choice(TOPICS)
        p_ok = min(0.95, max(0.05, L.ability + PARAMS["mcq_accuracy_by_difficulty"][diff]))
        ok = random.random() < p_ok
        ms = int(random.lognormvariate(math.log(31000), 0.55))
        cursor += ms / 3_600_000
        w.emit(L.did, "mcq_attempted", day, cursor, mcq_id=f"q.{topic.split('.')[0]}.{k:03d}",
               topic_id=topic, paper=topic.split(".")[0].upper().replace("CSAT", "CSAT"),
               difficulty=diff, is_correct=ok, ms_spent=ms, is_revision=d_since > 1 and random.random() < 0.35)
        attempted += 1
        correct += int(ok)
        if ok and random.random() < 0.18:
            w.emit(L.did, "mcq_explanation_expanded", day, cursor + 0.001, mcq_id=f"q.{topic.split('.')[0]}.{k:03d}", was_correct=True)
        elif not ok and random.random() < 0.52:
            w.emit(L.did, "mcq_explanation_expanded", day, cursor + 0.001, mcq_id=f"q.{topic.split('.')[0]}.{k:03d}", was_correct=False)

    L.mcq_done += attempted
    if attempted == n_mcq:
        w.emit(L.did, "mcq_set_completed", day, cursor + 0.01, attempted=attempted, correct=correct,
               accuracy=round(correct / attempted, 4) if attempted else 0)
        w.emit(L.did, "task_completed", day, cursor + 0.02, task_id=f"d{day}:prelims", kind="prelims",
               topic_id=topic, ms_spent=int((cursor - h) * 3_600_000))
        tasks_done += 1
    cursor += 0.05

    # --- mains block. The mechanism under study.
    if n_mains:
        qid, paper, marks, limit = pick_mains(L)
        is_first_ever = L.mains_done == 0
        w.emit(L.did, "task_started", day, cursor, task_id=f"d{day}:mains", kind="mains", topic_id=qid)
        w.emit(L.did, "mains_answer_started", day, cursor + 0.001, question_id=qid, paper=paper, marks=marks)

        if random.random() < p_mains_abandon(L, limit, is_first_ever):
            # Abandoners stop part-way. Word count written before quitting is a
            # fraction of the limit; time on screen is short.
            written = int(limit * random.betavariate(1.3, 4.0))
            w.emit(L.did, "mains_answer_abandoned", day, cursor + 0.04,
                   question_id=qid, word_count=written, ms_spent=int(random.lognormvariate(math.log(95_000), 0.8)))
        else:
            ms = int(random.lognormvariate(math.log(limit * 2600), 0.45))
            words = max(40, int(random.gauss(limit * 0.93, limit * 0.17)))
            cursor += ms / 3_600_000
            w.emit(L.did, "mains_answer_submitted", day, cursor, question_id=qid, paper=paper,
                   word_count=words, ms_spent=ms, within_word_limit=words <= limit * 1.1)
            total_max = marks
            quality = min(0.97, max(0.05, random.gauss(0.40 + L.ability * 0.42 + min(L.mains_done, 8) * 0.016, 0.13)))
            awarded = round(quality * total_max * 2) / 2
            w.emit(L.did, "mains_evaluation_received", day, cursor + 0.005, question_id=qid, paper=paper,
                   total_awarded=awarded, total_max=total_max, percentage=round(awarded / total_max * 100),
                   engine="rubric-offline", latency_ms=random.randint(3, 48))
            if random.random() < 0.46:
                w.emit(L.did, "model_answer_viewed", day, cursor + 0.01, question_id=qid, after_submission=True)
            w.emit(L.did, "task_completed", day, cursor + 0.02, task_id=f"d{day}:mains", kind="mains",
                   topic_id=qid, ms_spent=ms)
            L.mains_done += 1
            L.answered_ids.add(qid)
            tasks_done += 1
        cursor += 0.05

    # --- revision
    if d_since >= 1 and L.mcq_done > 5:
        due = min(20, int(L.mcq_done * 0.26))
        if due:
            w.emit(L.did, "revision_due_shown", day, h + 0.02, due_count=due)
            if random.random() < 0.46 + L.diligence * 0.3:
                w.emit(L.did, "revision_session_completed", day, cursor,
                       item_count=due, recalled=int(due * min(0.95, max(0.1, random.gauss(L.ability + 0.1, 0.12)))))
                tasks_done += 1

    # --- streak + day completion
    if tasks_done:
        if L.last_active_day is not None and day - L.last_active_day > 1:
            w.emit(L.did, "streak_broken", day, cursor + 0.03, previous_length=L.streak,
                   days_missed=day - L.last_active_day - 1)
            L.streak = 1
        else:
            L.streak += 1
        w.emit(L.did, "streak_extended", day, cursor + 0.04, streak_length=L.streak)
        L.last_active_day = day
        if tasks_done >= 2 + (1 if n_mains else 0):
            w.emit(L.did, "day_completed", day, cursor + 0.05,
                   date=(EPOCH + timedelta(days=day)).date().isoformat(),
                   tasks_completed=tasks_done, tasks_total=2 + n_mains)

    # --- activation check (the definition in metrics.md, evaluated continuously)
    if L.activated_day is None and L.mcq_done >= 5 and L.mains_done >= 1 and d_since <= 2:
        L.activated_day = day

    # --- monetisation surface
    if d_since >= 7 and random.random() < PARAMS["p_paywall_view_per_day_after_7"]:
        w.emit(L.did, "paywall_viewed", day, cursor + 0.1, trigger="daily_limit", day_index=d_since)
        if random.random() < PARAMS["p_upgrade_click_given_view"] * (1.7 if L.activated_day is not None else 0.6):
            w.emit(L.did, "plan_upgrade_clicked", day, cursor + 0.11, plan="monthly", trigger="daily_limit")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="../data/events.csv")
    ap.add_argument("--seed", type=int, default=20261130)
    args = ap.parse_args()

    random.seed(args.seed)
    w = Writer(args.out)

    learners: list[Learner] = []
    for i in range(PARAMS["n_learners"]):
        # Signups spread roughly uniformly across the acquisition window. A
        # front-loaded distribution would leave the phase-2 experiment
        # underpowered, which is a property of the simulation rather than of
        # the product, and would make the measured lift meaningless.
        signup_day = random.randint(0, PARAMS["study_days"] - 16)
        # Phase 1 is control-only so the funnel analysis has a clean baseline.
        # From phase 2 onward signups are randomised 50/50.
        in_experiment = signup_day >= PARAMS["phase1_days"]
        variant = random.choice(["control", "treatment"]) if in_experiment else "control"
        learners.append(Learner(
            did=f"L{i:05d}",
            signup_day=signup_day,
            daily_minutes=random.choices([30, 60, 120], weights=[0.27, 0.52, 0.21])[0],
            stage=random.choices(["first-attempt", "repeater", "working-professional"], weights=[0.5, 0.26, 0.24])[0],
            attempt_year=random.choices([2027, 2028, 2029], weights=[0.55, 0.33, 0.12])[0],
            weak_papers=random.sample(PAPERS, random.randint(0, 3)),
            diligence=random.betavariate(2.1, 2.6),
            ability=random.betavariate(5.0, 4.0) * 0.62 + 0.19,
            writing_aversion=random.betavariate(2.4, 2.0),
            variant=variant,
            in_experiment=in_experiment,
        ))

    for L in learners:
        if not run_onboarding(w, L):
            continue
        run_day(w, L, L.signup_day)
        for day in range(L.signup_day + 1, PARAMS["study_days"]):
            if random.random() < p_return(L, day):
                run_day(w, L, day)

    w.close()
    print(f"learners:        {len(learners)}")
    print(f"onboarded:       {sum(1 for L in learners if L.onboarded)}")
    exp = [L for L in learners if L.in_experiment]
    print(f"baseline cohort: {sum(1 for L in learners if not L.in_experiment)}  (phase 1, control only)")
    print(f"experiment:      {len(exp)}  "
          f"(control {sum(1 for L in exp if L.variant == 'control')}, "
          f"treatment {sum(1 for L in exp if L.variant == 'treatment')})")
    print(f"events written:  {w.n:,}  -> {args.out}")


if __name__ == "__main__":
    main()
