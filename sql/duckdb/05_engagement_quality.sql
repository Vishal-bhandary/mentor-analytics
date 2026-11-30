-- ---------------------------------------------------------------------------
-- 05 — Engagement quality: onboarding friction, topic accuracy, streak survival.
--
-- Three small questions in one file because each is a single aggregate and
-- none deserves its own.
-- ---------------------------------------------------------------------------

-- (a) Which onboarding step costs the most time, and which loses the most people?
-- NOTE ON MEDIANS. DuckDB's MEDIAN() is a DISCRETE quantile: it returns an
-- actual element of the set. On an even-sized set with ties, which element it
-- returns depends on scan order, and with parallel execution that varies
-- between runs. Committed results then fail a byte-comparison in CI for no
-- real reason. QUANTILE_CONT(x, 0.5) interpolates and is deterministic, so
-- every median in this repository uses it.

SELECT
    'onboarding_step' AS section,
    step                                                   AS label,
    COUNT(*)                                               AS n,
    ROUND(QUANTILE_CONT(ms_on_step, 0.5) / 1000.0, 1)                  AS median_seconds,
    ROUND(QUANTILE_CONT(ms_on_step, 0.9) / 1000.0, 1)      AS p90_seconds,
    NULL                                                   AS extra
FROM events
WHERE event = 'onboarding_step_completed'
GROUP BY 1, 2

UNION ALL

-- (b) Where learners abandon onboarding.
SELECT
    'onboarding_abandon',
    last_step,
    COUNT(*),
    NULL, NULL,
    ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (), 1)
FROM events
WHERE event = 'onboarding_abandoned'
GROUP BY 1, 2

UNION ALL

-- (c) Accuracy by difficulty — a sanity check that the question bank is
--     actually graded, not labelled at random.
SELECT
    'accuracy_by_difficulty',
    difficulty,
    COUNT(*),
    ROUND(100.0 * COUNT(*) FILTER (WHERE is_correct) / COUNT(*), 1),
    NULL, NULL
FROM events
WHERE event = 'mcq_attempted' AND difficulty IS NOT NULL
GROUP BY 1, 2

UNION ALL

-- (d) Streak survival: of learners who reached a streak of N, what share
--     reached N+1? The cliff is where the retention mechanic stops working.
SELECT
    'streak_survival',
    CAST(streak_length AS VARCHAR),
    COUNT(DISTINCT distinct_id),
    NULL, NULL, NULL
FROM events
WHERE event = 'streak_extended' AND streak_length <= 14
GROUP BY 1, 2
ORDER BY section, label;
