-- ---------------------------------------------------------------------------
-- 07 — EXP-01 guardrail.
--
-- The ramp makes the first answer smaller. The obvious way for it to backfire
-- is that learners write a short answer, decide the product is trivial, and
-- write fewer answers overall. A primary metric that moves while the guardrail
-- breaks is not a win, and this query is the reason to look before shipping.
--
-- Continuous metric, so this is a Welch two-sample t statistic rather than the
-- z-test used for the proportions in 06.
-- ---------------------------------------------------------------------------

-- NOTE ON MEDIANS. DuckDB's MEDIAN() is a DISCRETE quantile: it returns an
-- actual element of the set. On an even-sized set with ties, which element it
-- returns depends on scan order, and with parallel execution that varies
-- between runs. Committed results then fail a byte-comparison in CI for no
-- real reason. QUANTILE_CONT(x, 0.5) interpolates and is deterministic, so
-- every median in this repository uses it.

WITH arm AS (
    SELECT
        variant,
        COUNT(*)                        AS n,
        AVG(mains_evaluated)            AS mean_answers,
        VAR_SAMP(mains_evaluated)       AS var_answers,
        AVG(active_days)                AS mean_active_days,
        AVG(mcq_total)                  AS mean_mcq,
        QUANTILE_CONT(longest_streak, 0.5)          AS median_streak
    FROM learners
    WHERE in_experiment
    GROUP BY 1
),
pair AS (
    SELECT
        MAX(n)                FILTER (WHERE variant = 'control')   AS nc,
        MAX(n)                FILTER (WHERE variant = 'treatment') AS nt,
        MAX(mean_answers)     FILTER (WHERE variant = 'control')   AS mc,
        MAX(mean_answers)     FILTER (WHERE variant = 'treatment') AS mt,
        MAX(var_answers)      FILTER (WHERE variant = 'control')   AS vc,
        MAX(var_answers)      FILTER (WHERE variant = 'treatment') AS vt,
        MAX(mean_active_days) FILTER (WHERE variant = 'control')   AS dc,
        MAX(mean_active_days) FILTER (WHERE variant = 'treatment') AS dt,
        MAX(mean_mcq)         FILTER (WHERE variant = 'control')   AS qc,
        MAX(mean_mcq)         FILTER (WHERE variant = 'treatment') AS qt
    FROM arm
)
SELECT
    'Answers evaluated per learner'                                     AS "Guardrail",
    ROUND(mc, 2)                                                        AS "Control",
    ROUND(mt, 2)                                                        AS "Treatment",
    ROUND(mt - mc, 2)                                                   AS "Delta",
    ROUND((mt - mc) / NULLIF(SQRT(vc / nc + vt / nt), 0), 2)            AS "t",
    CASE WHEN two_sided_p((mt - mc) / NULLIF(SQRT(vc / nc + vt / nt), 0)) < 0.05
         THEN 'moved' ELSE 'held' END                                   AS "Verdict"
FROM pair
UNION ALL
SELECT 'Active days per learner', ROUND(dc, 2), ROUND(dt, 2), ROUND(dt - dc, 2), NULL,
       CASE WHEN dt >= dc * 0.95 THEN 'held' ELSE 'moved' END FROM pair
UNION ALL
SELECT 'Prelims attempted per learner', ROUND(qc, 1), ROUND(qt, 1), ROUND(qt - qc, 1), NULL,
       CASE WHEN qt >= qc * 0.95 THEN 'held' ELSE 'moved' END FROM pair;
