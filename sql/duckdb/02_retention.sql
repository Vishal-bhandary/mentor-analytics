-- ---------------------------------------------------------------------------
-- 02 — Retention by weekly signup cohort.
--
-- DN = the learner has an `app_opened` on the day exactly N days after signup.
-- Cohorts are censored: a learner who signed up 6 days ago cannot have a D7,
-- so their cohort shows NULL rather than 0. Counting an un-observable day as a
-- zero is the single most common way a retention curve is made to look worse
-- than it is.
-- ---------------------------------------------------------------------------

WITH bounds AS (SELECT MAX(ts)::DATE AS last_day FROM events),
activity AS (
    SELECT DISTINCT
        l.distinct_id,
        l.signup_week,
        l.signup_date,
        DATE_DIFF('day', l.signup_date, e.event_date) AS day_n
    FROM learners l
    JOIN events e USING (distinct_id)
    WHERE e.event = 'app_opened'
),
cohort AS (
    SELECT
        l.signup_week,
        COUNT(*)                                                              AS cohort_size,
        COUNT(*) FILTER (WHERE DATE_DIFF('day', l.signup_date, b.last_day) >= 1)  AS obs_d1,
        COUNT(*) FILTER (WHERE DATE_DIFF('day', l.signup_date, b.last_day) >= 3)  AS obs_d3,
        COUNT(*) FILTER (WHERE DATE_DIFF('day', l.signup_date, b.last_day) >= 7)  AS obs_d7,
        COUNT(*) FILTER (WHERE DATE_DIFF('day', l.signup_date, b.last_day) >= 14) AS obs_d14,
        COUNT(*) FILTER (WHERE DATE_DIFF('day', l.signup_date, b.last_day) >= 30) AS obs_d30
    FROM learners l CROSS JOIN bounds b
    GROUP BY 1
),
hits AS (
    SELECT
        signup_week,
        COUNT(DISTINCT distinct_id) FILTER (WHERE day_n = 1)  AS d1,
        COUNT(DISTINCT distinct_id) FILTER (WHERE day_n = 3)  AS d3,
        COUNT(DISTINCT distinct_id) FILTER (WHERE day_n = 7)  AS d7,
        COUNT(DISTINCT distinct_id) FILTER (WHERE day_n = 14) AS d14,
        COUNT(DISTINCT distinct_id) FILTER (WHERE day_n = 30) AS d30
    FROM activity GROUP BY 1
)
SELECT
    c.signup_week                                                    AS "Signup week",
    c.cohort_size                                                    AS "Size",
    CASE WHEN c.obs_d1  = 0 THEN NULL ELSE ROUND(100.0 * h.d1  / c.obs_d1,  1) END AS "D1 %",
    CASE WHEN c.obs_d3  = 0 THEN NULL ELSE ROUND(100.0 * h.d3  / c.obs_d3,  1) END AS "D3 %",
    CASE WHEN c.obs_d7  = 0 THEN NULL ELSE ROUND(100.0 * h.d7  / c.obs_d7,  1) END AS "D7 %",
    CASE WHEN c.obs_d14 = 0 THEN NULL ELSE ROUND(100.0 * h.d14 / c.obs_d14, 1) END AS "D14 %",
    CASE WHEN c.obs_d30 = 0 THEN NULL ELSE ROUND(100.0 * h.d30 / c.obs_d30, 1) END AS "D30 %"
FROM cohort c LEFT JOIN hits h USING (signup_week)
ORDER BY 1;
