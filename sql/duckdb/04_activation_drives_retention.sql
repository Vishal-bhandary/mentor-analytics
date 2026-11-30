-- ---------------------------------------------------------------------------
-- 04 — Does activation actually predict retention?
--
-- The activation definition in metrics.md asserts that a learner who both
-- practises prelims AND gets one answer evaluated inside 48 hours is the one
-- who comes back. That assertion is the justification for every activation
-- fix, so it is worth checking rather than assuming.
--
-- This is observational: activated learners are not a random sample, they are
-- the keen ones. It establishes that the definition selects a retained group,
-- not that activation CAUSES retention. The experiment in 06 is what moves
-- that needle, and it is the only causal claim in this repo.
-- ---------------------------------------------------------------------------

WITH bounds AS (SELECT MAX(ts)::DATE AS last_day FROM events),
seen AS (
    SELECT DISTINCT l.distinct_id,
           DATE_DIFF('day', l.signup_date, e.event_date) AS day_n
    FROM learners l JOIN events e USING (distinct_id)
    WHERE e.event = 'app_opened'
),
per_learner AS (
    SELECT
        l.distinct_id,
        l.is_activated,
        l.mcq_48h >= 5                                   AS did_prelims,
        l.mains_48h >= 1                                 AS did_mains,
        DATE_DIFF('day', l.signup_date, b.last_day)      AS observable_days,
        EXISTS (SELECT 1 FROM seen s WHERE s.distinct_id = l.distinct_id AND s.day_n = 7)  AS back_d7,
        EXISTS (SELECT 1 FROM seen s WHERE s.distinct_id = l.distinct_id AND s.day_n = 14) AS back_d14,
        l.active_days,
        l.mains_evaluated
    FROM learners l CROSS JOIN bounds b
)
SELECT
    CASE
        WHEN did_prelims AND did_mains THEN 'Activated (both)'
        WHEN did_prelims              THEN 'Prelims only'
        WHEN did_mains                THEN 'Mains only'
        ELSE                               'Neither'
    END                                                              AS "48h behaviour",
    COUNT(*)                                                         AS "Learners",
    ROUND(100.0 * COUNT(*) FILTER (WHERE back_d7) / NULLIF(COUNT(*) FILTER (WHERE observable_days >= 7), 0), 1)   AS "D7 %",
    ROUND(100.0 * COUNT(*) FILTER (WHERE back_d14) / NULLIF(COUNT(*) FILTER (WHERE observable_days >= 14), 0), 1) AS "D14 %",
    ROUND(AVG(active_days), 1)                                       AS "Avg active days",
    ROUND(AVG(mains_evaluated), 2)                                   AS "Avg answers evaluated"
FROM per_learner
GROUP BY 1
ORDER BY "D7 %" DESC NULLS LAST;
