-- ---------------------------------------------------------------------------
-- 01 — Acquisition and activation funnel.
--
-- Reads the funnel as a strict sequence: each step counts only learners who
-- reached the previous one. The `drop_pct` column is the one to read — the
-- absolute counts always fall, and the question is where they fall fastest.
-- ---------------------------------------------------------------------------

WITH step_sets AS (
    SELECT
        COUNT(DISTINCT distinct_id) FILTER (WHERE event = 'app_opened')                   AS s1_opened,
        COUNT(DISTINCT distinct_id) FILTER (WHERE event = 'onboarding_started')           AS s2_started,
        COUNT(DISTINCT distinct_id) FILTER (WHERE event = 'onboarding_step_completed' AND step = 'identity')   AS s3_identity,
        COUNT(DISTINCT distinct_id) FILTER (WHERE event = 'onboarding_step_completed' AND step = 'commitment') AS s4_commitment,
        COUNT(DISTINCT distinct_id) FILTER (WHERE event = 'onboarding_step_completed' AND step = 'diagnosis')  AS s5_diagnosis,
        COUNT(DISTINCT distinct_id) FILTER (WHERE event = 'onboarding_completed')         AS s6_signed_up,
        COUNT(DISTINCT distinct_id) FILTER (WHERE event = 'mcq_attempted')                AS s7_any_mcq,
        COUNT(DISTINCT distinct_id) FILTER (WHERE event = 'mains_answer_started')         AS s8_answer_opened,
        COUNT(DISTINCT distinct_id) FILTER (WHERE event = 'mains_answer_submitted')       AS s9_answer_submitted,
        COUNT(DISTINCT distinct_id) FILTER (WHERE event = 'mains_evaluation_received')    AS s10_evaluated
    FROM events
),
unpivoted AS (
    SELECT 1  AS n, 'Opened the app'                AS step, s1_opened  AS learners FROM step_sets
    UNION ALL SELECT 2,  'Started onboarding',        s2_started    FROM step_sets
    UNION ALL SELECT 3,  'Step 1 — identity',         s3_identity   FROM step_sets
    UNION ALL SELECT 4,  'Step 2 — time commitment',  s4_commitment FROM step_sets
    UNION ALL SELECT 5,  'Step 3 — weak papers',      s5_diagnosis  FROM step_sets
    UNION ALL SELECT 6,  'Signed up',                 s6_signed_up  FROM step_sets
    UNION ALL SELECT 7,  'Attempted a prelims question',     s7_any_mcq    FROM step_sets
    UNION ALL SELECT 8,  'Opened an answer screen',   s8_answer_opened   FROM step_sets
    UNION ALL SELECT 9,  'Submitted an answer',       s9_answer_submitted FROM step_sets
    UNION ALL SELECT 10, 'Received an evaluation',    s10_evaluated FROM step_sets
)
SELECT
    n                                                                      AS "#",
    step                                                                   AS "Step",
    learners                                                               AS "Learners",
    ROUND(100.0 * learners / FIRST_VALUE(learners) OVER (ORDER BY n), 1)   AS "% of top",
    ROUND(100.0 * learners / LAG(learners) OVER (ORDER BY n), 1)           AS "% of prev",
    ROUND(100.0 - 100.0 * learners / LAG(learners) OVER (ORDER BY n), 1)   AS "Drop %"
FROM unpivoted
ORDER BY n;
