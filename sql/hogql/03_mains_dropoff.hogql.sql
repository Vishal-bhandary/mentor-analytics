-- Where the answer-writing funnel leaks: completion by attempt number and
-- question size.
--
-- This is the query that located the actual problem. The funnel says "26.7% of
-- learners never open an answer screen"; this says "the ones who do open it
-- quit on their first 15-marker and almost nowhere else".

WITH starts AS (
    SELECT
        person_id,
        properties.question_id                                           AS question_id,
        toInt(properties.marks)                                          AS marks,
        timestamp                                                        AS started_at,
        row_number() OVER (PARTITION BY person_id ORDER BY timestamp)    AS attempt_no
    FROM events
    WHERE event = 'mains_answer_started'
      AND timestamp >= now() - INTERVAL 90 DAY
),
evals AS (
    SELECT
        person_id,
        properties.question_id AS question_id,
        timestamp              AS evaluated_at
    FROM events
    WHERE event = 'mains_evaluation_received'
      AND timestamp >= now() - INTERVAL 90 DAY
)
SELECT
    multiIf(s.attempt_no = 1, 'First ever answer',
            s.attempt_no <= 3, 'Answers 2-3',
            'Answers 4+')                                                AS attempt_band,
    s.marks                                                              AS marks,
    count()                                                              AS opened,
    countIf(e.person_id != '')                                           AS evaluated,
    round(100.0 * countIf(e.person_id != '') / count(), 1)               AS completion_pct
FROM starts s
LEFT JOIN evals e
       ON e.person_id = s.person_id
      AND e.question_id = s.question_id
      AND e.evaluated_at BETWEEN s.started_at AND s.started_at + INTERVAL 24 HOUR
GROUP BY attempt_band, s.marks
ORDER BY attempt_band, s.marks
