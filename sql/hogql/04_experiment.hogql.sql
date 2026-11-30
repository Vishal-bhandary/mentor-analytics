-- EXP-01 first-answer ramp: raw counts for the two-proportion test.
--
-- PostHog's Experiments product computes significance itself and should be the
-- default. This returns the four numbers the test needs (x and n per arm) so
-- the result can be reproduced outside PostHog — which matters when the
-- decision is contested, and the decision on this experiment was to NOT ship.
--
-- Exposure comes from the $feature_flag_called event, which is PostHog's own
-- convention; the product emits it from `assignVariant()`.

WITH exposure AS (
    SELECT
        person_id,
        argMin(properties.$feature_flag_response, timestamp) AS variant
    FROM events
    WHERE event = '$feature_flag_called'
      AND properties.$feature_flag = 'first_answer_ramp'
      AND timestamp >= now() - INTERVAL 90 DAY
    GROUP BY person_id
),
first_answer AS (
    SELECT
        person_id,
        argMin(properties.question_id, timestamp) AS question_id,
        min(timestamp)                            AS started_at
    FROM events
    WHERE event = 'mains_answer_started'
      AND timestamp >= now() - INTERVAL 90 DAY
    GROUP BY person_id
)
SELECT
    x.variant                                                    AS variant,
    count()                                                      AS n_opened_first,
    countIf(ev.person_id != '')                                  AS n_completed_first,
    round(100.0 * countIf(ev.person_id != '') / count(), 1)      AS completion_pct
FROM first_answer f
INNER JOIN exposure x ON x.person_id = f.person_id
LEFT JOIN (
    SELECT person_id, properties.question_id AS question_id, timestamp
    FROM events
    WHERE event = 'mains_evaluation_received'
      AND timestamp >= now() - INTERVAL 90 DAY
) ev
   ON ev.person_id = f.person_id
  AND ev.question_id = f.question_id
  AND ev.timestamp BETWEEN f.started_at AND f.started_at + INTERVAL 24 HOUR
GROUP BY x.variant
ORDER BY x.variant
