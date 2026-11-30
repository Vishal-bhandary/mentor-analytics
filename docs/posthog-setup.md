# Wiring this to a real PostHog project

The teardown runs on synthetic data because the product has no users. This is
what changes when it has.

## 1. Point the product at a project

In [`ai-exam-mentor`](https://github.com/Vishal-bhandary/ai-exam-mentor), set
two variables and rebuild:

```bash
VITE_POSTHOG_KEY=phc_your_project_key
VITE_POSTHOG_HOST=https://us.i.posthog.com
```

For the deployed site these go in the repository's Actions secrets, which the
Pages workflow already reads. Without them the app runs with a no-op analytics
shim — which is what makes the public demo link safe to share.

The client is configured in `src/lib/analytics.ts` with three non-default
settings, each deliberate:

| Setting | Value | Why |
|---|---|---|
| `person_profiles` | `identified_only` | Anonymous events do not create person profiles, which is both cheaper and less data retained about people who never signed up. |
| `autocapture` | `false` | Autocapture produces a stream nobody can write a reliable funnel against. Every event in this product is declared by hand. |
| `capture_pageview` | `false` | It is a single-page app with no routes worth a pageview. `app_opened` carries the information that matters. |

## 2. Identity

`distinct_id` is a random v4 UUID minted client-side on first open and stored
in `localStorage`. No email, no name, no device fingerprint. The learner's name
is captured at onboarding and never leaves the device.

That means one learner on two devices is two people in the data. It is the
correct trade for a product with no accounts, and it is the first thing that
changes when accounts ship — at which point `posthog.identify()` is called with
the account id and the DuckDB queries switch from `distinct_id` to `person_id`.
The HogQL versions in [`../sql/hogql`](../sql/hogql) are already written against
`person_id` for that reason.

## 3. Feature flags

The experiment in this teardown uses a client-side deterministic hash
(`assignVariant()` in `src/lib/analytics.ts`) so that assignment is stable per
learner and reproducible without a PostHog project. It emits
`$feature_flag_called` with `$feature_flag` and `$feature_flag_response`, which
is PostHog's own convention, so exposure is joinable either way.

On a real project, replace the body of `assignVariant()` with
`posthog.getFeatureFlag(flag)` and keep the event. Nothing downstream changes —
the queries read the event, not the mechanism.

## 4. What to build in PostHog, and what not to

| Build in PostHog | Keep as SQL |
|---|---|
| The activation funnel as a Funnel insight — it is the thing people will look at daily, and the UI handles date ranges and breakdowns better than a query. | The drop-off-by-attempt-number analysis. It needs a window function over each learner's answer history; it is not a funnel. |
| Retention as a Retention insight. | Cohort retention joined to onboarding properties, and the censoring logic. |
| The experiment in the Experiments product, which computes significance itself. | The power analysis. PostHog will tell you whether a result is significant; it will not tell you that the test could never have been. That gap is where the wrong decision gets made. |

## 5. Before trusting the first week of real data

1. **Open the in-app Event Inspector and watch a full session.** Double-fired
   events are the failure mode that quietly inflates a funnel for a month, and
   they are obvious in a live stream and invisible in a dashboard.
2. **Check `mains_answer_abandoned` is arriving.** It fires on `beforeunload`,
   which is the least reliable browser event there is. If the abandonment count
   is implausibly low, the answer-writing leak will look smaller than it is —
   and that is the single most important number in this teardown.
3. **Reconcile one day of PostHog counts against the DuckDB queries** run over
   a PostHog export. If they disagree, the definitions have drifted, and the
   time to find that out is before someone makes a decision on one of them.
