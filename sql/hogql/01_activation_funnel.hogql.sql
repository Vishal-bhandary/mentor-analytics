-- Acquisition and activation funnel.
--
-- PostHog's Funnels UI does this natively and should be the default. This
-- exists for the thing the UI cannot do: put the funnel next to a custom
-- activation definition in one result, so the number on a dashboard and the
-- number in a readout cannot drift apart.
--
-- Adjust the interval in the WHERE clause to the window you care about.

SELECT
    uniqIf(person_id, event = 'app_opened')                                   AS opened_app,
    uniqIf(person_id, event = 'onboarding_started')                           AS started_onboarding,
    uniqIf(person_id, event = 'onboarding_step_completed'
                      AND properties.step = 'identity')                       AS step_identity,
    uniqIf(person_id, event = 'onboarding_step_completed'
                      AND properties.step = 'commitment')                     AS step_commitment,
    uniqIf(person_id, event = 'onboarding_step_completed'
                      AND properties.step = 'diagnosis')                      AS step_diagnosis,
    uniqIf(person_id, event = 'onboarding_completed')                         AS signed_up,
    uniqIf(person_id, event = 'mcq_attempted')                                AS attempted_prelims,
    uniqIf(person_id, event = 'mains_answer_started')                         AS opened_answer,
    uniqIf(person_id, event = 'mains_answer_submitted')                       AS submitted_answer,
    uniqIf(person_id, event = 'mains_evaluation_received')                    AS received_evaluation
FROM events
WHERE timestamp >= now() - INTERVAL 90 DAY
