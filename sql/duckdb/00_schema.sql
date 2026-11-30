-- ---------------------------------------------------------------------------
-- Schema. Loads the raw event stream and builds the two views every other
-- query reads.
--
-- Event properties arrive as a JSON column, which is how PostHog exports them.
-- Flattening into typed columns here means the analysis queries never carry
-- json_extract noise, and a renamed property breaks in exactly one file.
-- ---------------------------------------------------------------------------

CREATE OR REPLACE TABLE raw_events AS
SELECT
    distinct_id,
    event,
    CAST(timestamp AS TIMESTAMPTZ) AS ts,
    properties
FROM read_csv_auto(getvariable('events_path'), header = true);

-- Typed projection of the properties that the analysis actually uses.
CREATE OR REPLACE VIEW events AS
SELECT
    distinct_id,
    event,
    ts,
    ts::DATE                                                          AS event_date,
    json_extract_string(properties, '$.question_id')                  AS question_id,
    json_extract_string(properties, '$.paper')                        AS paper,
    json_extract_string(properties, '$.topic_id')                     AS topic_id,
    json_extract_string(properties, '$.difficulty')                   AS difficulty,
    json_extract_string(properties, '$.step')                         AS step,
    json_extract_string(properties, '$.last_step')                    AS last_step,
    json_extract_string(properties, '$.stage')                        AS stage,
    json_extract_string(properties, '$.kind')                         AS task_kind,
    json_extract_string(properties, '$."$feature_flag"')              AS feature_flag,
    json_extract_string(properties, '$."$feature_flag_response"')     AS variant,
    TRY_CAST(json_extract_string(properties, '$.is_correct')   AS BOOLEAN) AS is_correct,
    TRY_CAST(json_extract_string(properties, '$.is_revision')  AS BOOLEAN) AS is_revision,
    TRY_CAST(json_extract_string(properties, '$.marks')        AS INTEGER) AS marks,
    TRY_CAST(json_extract_string(properties, '$.word_count')   AS INTEGER) AS word_count,
    TRY_CAST(json_extract_string(properties, '$.ms_spent')     AS BIGINT)  AS ms_spent,
    TRY_CAST(json_extract_string(properties, '$.ms_on_step')   AS BIGINT)  AS ms_on_step,
    TRY_CAST(json_extract_string(properties, '$.percentage')   AS DOUBLE)  AS percentage,
    TRY_CAST(json_extract_string(properties, '$.streak_length') AS INTEGER) AS streak_length,
    TRY_CAST(json_extract_string(properties, '$.daily_minutes') AS INTEGER) AS daily_minutes,
    TRY_CAST(json_extract_string(properties, '$.days_since_signup') AS INTEGER) AS days_since_signup
FROM raw_events;

-- ---------------------------------------------------------------------------
-- The learner spine.
--
-- One row per learner who completed onboarding, carrying signup time, the
-- activation flag, and experiment assignment. Every downstream query joins
-- here rather than recomputing "when did this person sign up", which is how
-- two dashboards end up disagreeing about the same number.
--
-- ACTIVATION is defined once, here, exactly as metrics.md states it:
--   onboarding_completed AND >= 5 mcq_attempted AND >= 1 mains_evaluation_received,
--   all within 48 hours of signup.
-- ---------------------------------------------------------------------------

CREATE OR REPLACE VIEW learners AS
WITH signup AS (
    SELECT distinct_id, MIN(ts) AS signed_up_at
    FROM events
    WHERE event = 'onboarding_completed'
    GROUP BY 1
),
profile AS (
    SELECT DISTINCT ON (distinct_id) distinct_id, stage, daily_minutes
    FROM events
    WHERE event = 'onboarding_completed'
    ORDER BY distinct_id, ts
),
assignment AS (
    SELECT distinct_id, ANY_VALUE(variant) AS variant
    FROM events
    WHERE event = '$feature_flag_called' AND feature_flag = 'first_answer_ramp'
    GROUP BY 1
),
window_48h AS (
    SELECT
        s.distinct_id,
        COUNT(*) FILTER (WHERE e.event = 'mcq_attempted')              AS mcq_48h,
        COUNT(*) FILTER (WHERE e.event = 'mains_evaluation_received')  AS mains_48h
    FROM signup s
    JOIN events e
      ON e.distinct_id = s.distinct_id
     AND e.ts >= s.signed_up_at
     AND e.ts <  s.signed_up_at + INTERVAL 48 HOUR
    GROUP BY 1
),
lifetime AS (
    SELECT
        distinct_id,
        COUNT(*) FILTER (WHERE event = 'mcq_attempted')                AS mcq_total,
        COUNT(*) FILTER (WHERE event = 'mains_answer_started')         AS mains_started,
        COUNT(*) FILTER (WHERE event = 'mains_answer_abandoned')       AS mains_abandoned,
        COUNT(*) FILTER (WHERE event = 'mains_evaluation_received')    AS mains_evaluated,
        COUNT(DISTINCT event_date) FILTER (WHERE event = 'task_completed') AS active_days,
        MAX(streak_length)                                             AS longest_streak,
        MAX(ts)                                                        AS last_seen_at
    FROM events
    GROUP BY 1
)
SELECT
    s.distinct_id,
    s.signed_up_at,
    s.signed_up_at::DATE                                     AS signup_date,
    DATE_TRUNC('week', s.signed_up_at)::DATE                 AS signup_week,
    p.stage,
    p.daily_minutes,
    a.variant,
    a.variant IS NOT NULL                                    AS in_experiment,
    COALESCE(w.mcq_48h, 0)                                   AS mcq_48h,
    COALESCE(w.mains_48h, 0)                                 AS mains_48h,
    (COALESCE(w.mcq_48h, 0) >= 5 AND COALESCE(w.mains_48h, 0) >= 1) AS is_activated,
    l.mcq_total,
    l.mains_started,
    l.mains_abandoned,
    l.mains_evaluated,
    l.active_days,
    l.longest_streak,
    l.last_seen_at
FROM signup s
LEFT JOIN profile    p USING (distinct_id)
LEFT JOIN assignment a USING (distinct_id)
LEFT JOIN window_48h w USING (distinct_id)
LEFT JOIN lifetime   l USING (distinct_id);

-- ---------------------------------------------------------------------------
-- Statistics helpers.
--
-- DuckDB has no erf(), so the normal CDF is built from the Abramowitz &
-- Stegun 7.1.26 rational approximation (|error| < 1.5e-7, which is four orders
-- of magnitude finer than any p-value we would act on). Keeping the test in
-- SQL means the experiment readout is one query rather than a query plus a
-- notebook nobody re-runs.
-- ---------------------------------------------------------------------------

CREATE OR REPLACE MACRO erf_approx(x) AS (
    SIGN(x) * (
        1 - (
              0.254829592  * (1 / (1 + 0.3275911 * ABS(x)))
            - 0.284496736  * POWER(1 / (1 + 0.3275911 * ABS(x)), 2)
            + 1.421413741  * POWER(1 / (1 + 0.3275911 * ABS(x)), 3)
            - 1.453152027  * POWER(1 / (1 + 0.3275911 * ABS(x)), 4)
            + 1.061405429  * POWER(1 / (1 + 0.3275911 * ABS(x)), 5)
        ) * EXP(-(x * x))
    )
);

-- Two-sided p-value for a z statistic.
CREATE OR REPLACE MACRO two_sided_p(z) AS (
    1 - erf_approx(ABS(z) / SQRT(2))
);
