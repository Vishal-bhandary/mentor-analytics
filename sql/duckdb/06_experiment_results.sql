-- ---------------------------------------------------------------------------
-- 06 — EXP-01, first-answer ramp. Experiment readout.
--
-- Hypothesis: constraining a learner's FIRST EVER Mains question to a 10-mark,
-- 150-word item raises the answer completion rate without reducing the number
-- of answers they write later.
--
--   Primary metric  answer completion rate = evaluations / answer screens opened
--   Guardrail       answers evaluated per learner (must not fall)
--   Secondary       activation rate within 48h, D7 return
--
-- Population is the randomised phase-2 cohort only. Phase-1 learners were
-- never randomised and are excluded — including them would compare a
-- treatment arm against a cohort that self-selected by surviving 40 days.
--
-- The test is a two-proportion z-test. The 95% interval is on the DIFFERENCE
-- in proportions, which is the number a ship/no-ship decision is actually made
-- on; a p-value alone cannot tell you whether the effect is worth the code.
-- ---------------------------------------------------------------------------

WITH bounds AS (SELECT MAX(ts)::DATE AS last_day FROM events),
first_attempt AS (
    SELECT
        l.distinct_id,
        l.variant,
        e.question_id,
        e.marks,
        e.ts AS started_at,
        ROW_NUMBER() OVER (PARTITION BY e.distinct_id ORDER BY e.ts) AS attempt_no
    FROM events e
    JOIN learners l USING (distinct_id)
    WHERE e.event = 'mains_answer_started' AND l.in_experiment
),
first_only AS (
    SELECT
        f.*,
        EXISTS (
            SELECT 1 FROM events ev
            WHERE ev.distinct_id = f.distinct_id
              AND ev.event = 'mains_evaluation_received'
              AND ev.question_id = f.question_id
              AND ev.ts BETWEEN f.started_at AND f.started_at + INTERVAL 24 HOUR
        ) AS completed
    FROM first_attempt f
    WHERE f.attempt_no = 1
),
seen AS (
    SELECT DISTINCT l.distinct_id, DATE_DIFF('day', l.signup_date, e.event_date) AS day_n
    FROM learners l JOIN events e USING (distinct_id)
    WHERE e.event = 'app_opened'
),
arm AS (
    SELECT
        l.variant,
        COUNT(*)                                                       AS n_learners,
        COUNT(f.distinct_id)                                           AS n_opened_first,
        COUNT(*) FILTER (WHERE f.completed)                            AS n_completed_first,
        COUNT(*) FILTER (WHERE l.is_activated)                         AS n_activated,
        AVG(l.mains_evaluated)                                         AS avg_answers,
        COUNT(*) FILTER (WHERE EXISTS (SELECT 1 FROM seen s WHERE s.distinct_id = l.distinct_id AND s.day_n = 7)) AS n_back_d7,
        COUNT(*) FILTER (WHERE DATE_DIFF('day', l.signup_date, b.last_day) >= 7) AS n_observable_d7
    FROM learners l
    CROSS JOIN bounds b
    LEFT JOIN first_only f USING (distinct_id)
    WHERE l.in_experiment
    GROUP BY 1
),
pair AS (
    SELECT
        MAX(n_learners)       FILTER (WHERE variant = 'control')   AS nc,
        MAX(n_learners)       FILTER (WHERE variant = 'treatment') AS nt,
        MAX(n_opened_first)   FILTER (WHERE variant = 'control')   AS oc,
        MAX(n_opened_first)   FILTER (WHERE variant = 'treatment') AS ot,
        MAX(n_completed_first) FILTER (WHERE variant = 'control')  AS cc,
        MAX(n_completed_first) FILTER (WHERE variant = 'treatment') AS ct,
        MAX(n_activated)      FILTER (WHERE variant = 'control')   AS ac,
        MAX(n_activated)      FILTER (WHERE variant = 'treatment') AS at_act,
        MAX(avg_answers)      FILTER (WHERE variant = 'control')   AS gc,
        MAX(avg_answers)      FILTER (WHERE variant = 'treatment') AS gt,
        MAX(n_back_d7)        FILTER (WHERE variant = 'control')   AS rc,
        MAX(n_back_d7)        FILTER (WHERE variant = 'treatment') AS rt,
        MAX(n_observable_d7)  FILTER (WHERE variant = 'control')   AS vc,
        MAX(n_observable_d7)  FILTER (WHERE variant = 'treatment') AS vt
    FROM arm
),
metrics AS (
    SELECT 1 AS n, 'First-answer completion rate' AS metric, 'primary'   AS role, cc::DOUBLE AS x1, oc::DOUBLE AS m1, ct::DOUBLE AS x2, ot::DOUBLE AS m2 FROM pair
    UNION ALL
    SELECT 2, 'Activation within 48h',  'secondary', ac::DOUBLE, nc::DOUBLE, at_act::DOUBLE, nt::DOUBLE FROM pair
    UNION ALL
    SELECT 3, 'D7 return',              'secondary', rc::DOUBLE, vc::DOUBLE, rt::DOUBLE, vt::DOUBLE FROM pair
),
tested AS (
    SELECT
        n, metric, role, x1, m1, x2, m2,
        x1 / NULLIF(m1, 0)                       AS p1,
        x2 / NULLIF(m2, 0)                       AS p2,
        (x1 + x2) / NULLIF(m1 + m2, 0)           AS p_pool
    FROM metrics
),
stats AS (
    SELECT
        *,
        p2 - p1 AS diff,
        SQRT(p_pool * (1 - p_pool) * (1 / NULLIF(m1, 0) + 1 / NULLIF(m2, 0))) AS se_pooled,
        SQRT(p1 * (1 - p1) / NULLIF(m1, 0) + p2 * (1 - p2) / NULLIF(m2, 0))   AS se_diff
    FROM tested
)
SELECT
    metric                                              AS "Metric",
    role                                                AS "Role",
    ROUND(100 * p1, 1) || '%  (' || CAST(x1 AS INT) || '/' || CAST(m1 AS INT) || ')' AS "Control",
    ROUND(100 * p2, 1) || '%  (' || CAST(x2 AS INT) || '/' || CAST(m2 AS INT) || ')' AS "Treatment",
    ROUND(100 * diff, 1)                                AS "Lift (pp)",
    '[' || ROUND(100 * (diff - 1.96 * se_diff), 1) || ', ' || ROUND(100 * (diff + 1.96 * se_diff), 1) || ']' AS "95% CI (pp)",
    ROUND(diff / NULLIF(se_pooled, 0), 2)               AS "z",
    CASE WHEN two_sided_p(diff / NULLIF(se_pooled, 0)) < 0.001 THEN '< 0.001'
         ELSE CAST(ROUND(two_sided_p(diff / NULLIF(se_pooled, 0)), 3) AS VARCHAR) END AS "p",
    CASE WHEN two_sided_p(diff / NULLIF(se_pooled, 0)) < 0.05 THEN 'yes' ELSE 'no' END AS "Significant"
FROM stats
ORDER BY n;
