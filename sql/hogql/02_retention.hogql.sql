-- Retention by weekly signup cohort.
--
-- PostHog's Retention insight covers the common case. Use this when you need
-- the cohort grid joined to a property the insight cannot break down by, or
-- when you need the censoring handled explicitly.
--
-- CENSORING: a learner who signed up four days ago cannot have a D7. The
-- `observable_*` counts are the denominators; dividing by cohort size instead
-- is the most common way a retention curve is made to look worse than it is.

WITH signups AS (
    SELECT
        person_id,
        min(timestamp)                           AS signed_up_at,
        toStartOfWeek(min(timestamp))            AS signup_week
    FROM events
    WHERE event = 'onboarding_completed'
      AND timestamp >= now() - INTERVAL 90 DAY
    GROUP BY person_id
),
opens AS (
    SELECT DISTINCT
        e.person_id                                                   AS person_id,
        s.signup_week                                                 AS signup_week,
        dateDiff('day', toDate(s.signed_up_at), toDate(e.timestamp))  AS day_n
    FROM events e
    INNER JOIN signups s ON s.person_id = e.person_id
    WHERE e.event = 'app_opened'
      AND e.timestamp >= now() - INTERVAL 90 DAY
)
SELECT
    s.signup_week                                                      AS signup_week,
    count(DISTINCT s.person_id)                                        AS cohort_size,
    round(100.0 * uniqIf(o.person_id, o.day_n = 1)
          / nullIf(countIf(dateDiff('day', toDate(s.signed_up_at), today()) >= 1), 0), 1)  AS d1_pct,
    round(100.0 * uniqIf(o.person_id, o.day_n = 7)
          / nullIf(countIf(dateDiff('day', toDate(s.signed_up_at), today()) >= 7), 0), 1)  AS d7_pct,
    round(100.0 * uniqIf(o.person_id, o.day_n = 30)
          / nullIf(countIf(dateDiff('day', toDate(s.signed_up_at), today()) >= 30), 0), 1) AS d30_pct
FROM signups s
LEFT JOIN opens o ON o.person_id = s.person_id
GROUP BY s.signup_week
ORDER BY s.signup_week
