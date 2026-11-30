-- ---------------------------------------------------------------------------
-- 03 — Where the answer-writing funnel leaks.
--
-- The funnel in 01 shows the largest single drop between opening an answer
-- screen and receiving an evaluation. This query asks the only question that
-- matters next: is it the same for every answer, or is it concentrated
-- somewhere specific?
--
-- Baseline cohort only (learners not randomised into the experiment), so the
-- treatment cannot flatter the diagnosis that motivated it.
-- ---------------------------------------------------------------------------

-- NOTE ON MEDIANS. DuckDB's MEDIAN() is a DISCRETE quantile: it returns an
-- actual element of the set. On an even-sized set with ties, which element it
-- returns depends on scan order, and with parallel execution that varies
-- between runs. Committed results then fail a byte-comparison in CI for no
-- real reason. QUANTILE_CONT(x, 0.5) interpolates and is deterministic, so
-- every median in this repository uses it.
--
-- The same class of bug: a correlated subquery with LIMIT 1 and no ORDER BY
-- returns an ARBITRARY row when a learner abandoned the same question twice
-- inside the window. Both subqueries below order by timestamp.

WITH attempts AS (
    SELECT
        e.distinct_id,
        e.question_id,
        e.ts AS started_at,
        -- Which attempt is this for the learner? The first is the one under
        -- suspicion, because it is the only one where the learner has no
        -- evidence the effort is repaid.
        ROW_NUMBER() OVER (PARTITION BY e.distinct_id ORDER BY e.ts) AS attempt_no,
        e.marks
    FROM events e
    JOIN learners l USING (distinct_id)
    WHERE e.event = 'mains_answer_started'
      AND NOT l.in_experiment
),
resolved AS (
    SELECT
        a.*,
        -- An attempt resolves if an evaluation for the same question arrives
        -- within 24 hours. Anything else is abandonment, including the learner
        -- who comes back three days later and starts fresh.
        EXISTS (
            SELECT 1 FROM events ev
            WHERE ev.distinct_id = a.distinct_id
              AND ev.event = 'mains_evaluation_received'
              AND ev.question_id = a.question_id
              AND ev.ts BETWEEN a.started_at AND a.started_at + INTERVAL 24 HOUR
        ) AS completed,
        (SELECT ab.word_count FROM events ab
          WHERE ab.distinct_id = a.distinct_id
            AND ab.event = 'mains_answer_abandoned'
            AND ab.question_id = a.question_id
            AND ab.ts BETWEEN a.started_at AND a.started_at + INTERVAL 24 HOUR
          ORDER BY ab.ts
          LIMIT 1) AS abandoned_at_words,
        (SELECT ab.ms_spent FROM events ab
          WHERE ab.distinct_id = a.distinct_id
            AND ab.event = 'mains_answer_abandoned'
            AND ab.question_id = a.question_id
            AND ab.ts BETWEEN a.started_at AND a.started_at + INTERVAL 24 HOUR
          ORDER BY ab.ts
          LIMIT 1) AS abandoned_after_ms
    FROM attempts a
)
SELECT
    CASE WHEN attempt_no = 1 THEN 'First ever answer'
         WHEN attempt_no <= 3 THEN 'Answers 2-3'
         ELSE 'Answers 4+' END                                  AS "Attempt",
    marks                                                       AS "Marks",
    COUNT(*)                                                    AS "Opened",
    COUNT(*) FILTER (WHERE completed)                           AS "Evaluated",
    ROUND(100.0 * COUNT(*) FILTER (WHERE completed) / COUNT(*), 1) AS "Completion %",
    ROUND(100.0 * COUNT(*) FILTER (WHERE NOT completed) / COUNT(*), 1) AS "Abandon %",
    ROUND(QUANTILE_CONT(abandoned_at_words, 0.5) FILTER (WHERE NOT completed), 0)  AS "Median words written",
    ROUND(QUANTILE_CONT(abandoned_after_ms, 0.5) FILTER (WHERE NOT completed) / 1000.0, 0) AS "Median seconds on screen"
FROM resolved
GROUP BY 1, 2
ORDER BY
    CASE WHEN "Attempt" = 'First ever answer' THEN 1 WHEN "Attempt" = 'Answers 2-3' THEN 2 ELSE 3 END,
    marks;
