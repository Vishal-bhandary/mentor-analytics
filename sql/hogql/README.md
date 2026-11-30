# HogQL queries

The DuckDB queries in [`../duckdb`](../duckdb) are the ones that run in CI
against the committed event stream, and they are the source of every number in
the teardown. These are their equivalents for a real PostHog project.

**Status: written, not executed.** They are built against documented HogQL
semantics — `events` with `event`, `timestamp`, `distinct_id`, `person_id` and
`properties.<name>`; person fields reachable as `person.properties.<name>`;
ClickHouse aggregates such as `countIf` and `uniqIf`; `dateDiff(unit, a, b)` —
but this repository has no PostHog project to run them against, so they have
not been validated end to end. Run each one in the PostHog SQL editor and check
the row counts against the DuckDB equivalents before relying on it.

Saying this plainly rather than presenting untested SQL as finished is the
point. Two things in particular are worth re-checking in your own project:

1. **Every query on `events` needs a time filter in its `WHERE` clause.** A
   time condition inside a `countIf(...)` does not count, and PostHog will
   either reject or scan far more than you intended.
2. **`person_id` vs `distinct_id`.** These queries key on `person_id`, which
   is what survives a learner being identified across devices. The DuckDB
   versions key on `distinct_id` because the synthetic stream has no identity
   resolution. On a real project that difference changes the numbers.
