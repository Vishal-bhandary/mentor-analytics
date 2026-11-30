-- ---------------------------------------------------------------------------
-- 08 — Power analysis for EXP-01.
--
-- Run AFTER seeing an inconclusive result, to answer the only two questions
-- that matter at that point:
--
--   1. What is the smallest effect this test could have detected? (MDE)
--   2. How many learners per arm would it take to detect the effect we
--      actually observed?
--
-- If the observed effect is smaller than the MDE, "not significant" means
-- "we could not have seen it either way", which is a statement about the
-- experiment, not about the feature. Reporting p > 0.05 without this is how a
-- real effect gets abandoned.
--
-- Two-sided alpha = 0.05 (z = 1.959964), power = 0.80 (z = 0.8416212).
-- Per-arm n for a difference in proportions:
--     n = (z_a * sqrt(2 p_bar q_bar) + z_b * sqrt(p1 q1 + p2 q2))^2 / delta^2
-- ---------------------------------------------------------------------------

WITH first_attempt AS (
    SELECT
        l.variant, e.distinct_id, e.question_id, e.ts AS started_at,
        ROW_NUMBER() OVER (PARTITION BY e.distinct_id ORDER BY e.ts) AS attempt_no
    FROM events e JOIN learners l USING (distinct_id)
    WHERE e.event = 'mains_answer_started' AND l.in_experiment
),
observed AS (
    SELECT
        variant,
        COUNT(*) AS n,
        COUNT(*) FILTER (WHERE EXISTS (
            SELECT 1 FROM events ev
            WHERE ev.distinct_id = f.distinct_id
              AND ev.event = 'mains_evaluation_received'
              AND ev.question_id = f.question_id
              AND ev.ts BETWEEN f.started_at AND f.started_at + INTERVAL 24 HOUR
        )) AS x
    FROM first_attempt f WHERE attempt_no = 1 GROUP BY 1
),
p AS (
    SELECT
        MAX(n) FILTER (WHERE variant = 'control')   AS n1,
        MAX(x) FILTER (WHERE variant = 'control')   AS x1,
        MAX(n) FILTER (WHERE variant = 'treatment') AS n2,
        MAX(x) FILTER (WHERE variant = 'treatment') AS x2
    FROM observed
),
calc AS (
    SELECT
        n1, n2,
        x1::DOUBLE / n1 AS p1,
        x2::DOUBLE / n2 AS p2,
        (x1 + x2)::DOUBLE / (n1 + n2) AS pbar,
        1.959964 AS za, 0.8416212 AS zb
    FROM p
),
derived AS (
    SELECT
        *,
        p2 - p1 AS delta,
        -- MDE at the n we actually have (harmonic-mean arm size).
        (za + zb) * SQRT(2 * pbar * (1 - pbar) * (1.0 / n1 + 1.0 / n2) / 2 * 2) AS mde,
        -- Per-arm n required to detect the OBSERVED delta at 80% power.
        POWER(
            za * SQRT(2 * pbar * (1 - pbar))
          + zb * SQRT(p1 * (1 - p1) + p2 * (1 - p2)), 2
        ) / POWER(NULLIF(p2 - p1, 0), 2) AS n_required
    FROM calc
)
SELECT 'Control arm (opened a first answer)' AS "Quantity", CAST(n1 AS VARCHAR) AS "Value" FROM derived
UNION ALL SELECT 'Treatment arm (opened a first answer)', CAST(n2 AS VARCHAR) FROM derived
UNION ALL SELECT 'Control completion rate',   ROUND(100 * p1, 1) || '%' FROM derived
UNION ALL SELECT 'Treatment completion rate', ROUND(100 * p2, 1) || '%' FROM derived
UNION ALL SELECT 'Observed effect',           ROUND(100 * delta, 1) || ' pp' FROM derived
UNION ALL SELECT 'Minimum detectable effect at this n (80% power)', ROUND(100 * mde, 1) || ' pp' FROM derived
UNION ALL SELECT 'Was the observed effect detectable?',
                 CASE WHEN ABS(delta) >= mde THEN 'yes' ELSE 'no — the test was underpowered for it' END FROM derived
UNION ALL SELECT 'Per-arm first-answers needed to detect it', CAST(CEIL(n_required) AS VARCHAR) FROM derived
UNION ALL SELECT 'Multiple of current sample required', ROUND(n_required / ((n1 + n2) / 2.0), 1) || 'x' FROM derived;
