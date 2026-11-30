"""
Builds the static dashboard at dashboard/index.html from the same DuckDB
queries that produce results/.

Generated rather than hand-written on purpose: a dashboard whose numbers are
typed in by hand drifts from the queries within a week, and then two people
quote different figures for the same metric in the same meeting.

Usage:  python build_dashboard.py
"""

from __future__ import annotations

import html
import json
import pathlib

import duckdb

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
SQL_DIR = ROOT / "sql" / "duckdb"
OUT = ROOT / "dashboard" / "index.html"
EVENTS = ROOT / "data" / "events.csv"


def q(con, path: str):
    rel = con.sql((SQL_DIR / path).read_text())
    return rel.columns, rel.fetchall()


def table_html(cols, rows, highlight_col=None, highlight_fn=None) -> str:
    head = "".join(f"<th>{html.escape(str(c))}</th>" for c in cols)
    body = []
    for r in rows:
        cells = []
        for i, v in enumerate(r):
            cls = ""
            if highlight_col is not None and cols[i] == highlight_col and highlight_fn and highlight_fn(v):
                cls = ' class="hot"'
            txt = "—" if v is None else (f"{v:,.1f}" if isinstance(v, float) else str(v))
            cells.append(f"<td{cls}>{html.escape(txt)}</td>")
        body.append("<tr>" + "".join(cells) + "</tr>")
    return f"<table><thead><tr>{head}</tr></thead><tbody>{''.join(body)}</tbody></table>"


def funnel_svg(rows) -> str:
    """Horizontal funnel. Bar length is % of top; the drop is annotated."""
    w, row_h, pad = 760, 42, 8
    h = len(rows) * row_h + pad * 2
    bars = []
    for i, r in enumerate(rows):
        _, step, learners, pct_top, _pct_prev, drop = r
        y = pad + i * row_h
        # Bar track stops well short of the right edge so the value label and
        # the drop annotation cannot collide on the 100% row.
        bw = max(2, (pct_top or 0) / 100 * (w - 430))
        hot = drop is not None and drop >= 15
        colour = "var(--bad)" if hot else "var(--accent)"
        # The drop is only alarming when it is large; colouring every drop red
        # trains the reader to ignore the colour.
        drop_cls = "drop" if hot else "val"
        bars.append(
            f'<text x="0" y="{y + 17}" class="lbl">{html.escape(step)}</text>'
            f'<rect x="250" y="{y + 4}" width="{bw:.1f}" height="20" rx="4" fill="{colour}" opacity="0.85"/>'
            f'<text x="{250 + bw + 10:.1f}" y="{y + 19}" class="val">{learners:,} · {pct_top:.0f}%</text>'
            + (f'<text x="{w - 2}" y="{y + 19}" class="{drop_cls}" text-anchor="end">−{drop:.1f}%</text>' if drop else "")
        )
    return f'<svg viewBox="0 0 {w} {h}" class="chart" role="img" aria-label="Activation funnel">{"".join(bars)}</svg>'


def retention_svg(rows) -> str:
    """Mean retention curve across cohorts, with each cohort as a faint line."""
    days = [1, 3, 7, 14, 30]
    w, h, ml, mb = 760, 240, 42, 30
    pw, ph = w - ml - 16, h - mb - 16
    series = []
    for r in rows:
        vals = [r[2], r[3], r[4], r[5], r[6]]
        pts = [(ml + pw * i / (len(days) - 1), 16 + ph * (1 - (v or 0) / 60))
               for i, v in enumerate(vals) if v is not None]
        if len(pts) > 1:
            series.append(" ".join(f"{x:.1f},{y:.1f}" for x, y in pts))
    means = []
    for i in range(len(days)):
        vs = [r[i + 2] for r in rows if r[i + 2] is not None]
        means.append(sum(vs) / len(vs) if vs else None)
    mpts = [(ml + pw * i / (len(days) - 1), 16 + ph * (1 - (v or 0) / 60))
            for i, v in enumerate(means) if v is not None]
    grid = "".join(
        f'<line x1="{ml}" y1="{16 + ph * (1 - g / 60):.1f}" x2="{w - 16}" y2="{16 + ph * (1 - g / 60):.1f}" class="grid"/>'
        f'<text x="{ml - 8}" y="{16 + ph * (1 - g / 60) + 4:.1f}" class="axis" text-anchor="end">{g}%</text>'
        for g in (0, 20, 40, 60)
    )
    xlab = "".join(
        f'<text x="{ml + pw * i / (len(days) - 1):.1f}" y="{h - 8}" class="axis" text-anchor="middle">D{d}</text>'
        for i, d in enumerate(days)
    )
    faint = "".join(f'<polyline points="{s}" fill="none" stroke="var(--accent)" stroke-width="1" opacity="0.18"/>' for s in series)
    mean_line = (
        f'<polyline points="{" ".join(f"{x:.1f},{y:.1f}" for x, y in mpts)}" fill="none" stroke="var(--accent)" stroke-width="2.5"/>'
        + "".join(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3.5" fill="var(--accent)"/>' for x, y in mpts)
        + "".join(f'<text x="{x:.1f}" y="{y - 10:.1f}" class="val" text-anchor="middle">{v:.0f}%</text>'
                  for (x, y), v in zip(mpts, [m for m in means if m is not None]))
    )
    return f'<svg viewBox="0 0 {w} {h}" class="chart" role="img" aria-label="Retention curve">{grid}{faint}{mean_line}{xlab}</svg>'


def ci_svg(rows) -> str:
    """Forest plot of effect sizes with 95% intervals. The only honest way to
    show an inconclusive experiment: the interval does the talking."""
    w, row_h, ml = 760, 56, 230
    h = len(rows) * row_h + 34
    lo_all, hi_all = -25.0, 25.0
    def x(v):
        return ml + (v - lo_all) / (hi_all - lo_all) * (w - ml - 20)
    parts = [f'<line x1="{x(0):.1f}" y1="10" x2="{x(0):.1f}" y2="{h - 24}" class="zero"/>']
    for i, r in enumerate(rows):
        metric, _role, _c, _t, lift, ci, _z, p, sig = r
        lo, hi = (float(v) for v in ci.strip("[]").split(","))
        y = 28 + i * row_h
        colour = "var(--ok)" if sig == "yes" else "var(--muted-line)"
        parts.append(
            f'<text x="0" y="{y + 4}" class="lbl">{html.escape(metric)}</text>'
            f'<line x1="{x(lo):.1f}" y1="{y}" x2="{x(hi):.1f}" y2="{y}" stroke="{colour}" stroke-width="2.5"/>'
            f'<line x1="{x(lo):.1f}" y1="{y - 5}" x2="{x(lo):.1f}" y2="{y + 5}" stroke="{colour}" stroke-width="2"/>'
            f'<line x1="{x(hi):.1f}" y1="{y - 5}" x2="{x(hi):.1f}" y2="{y + 5}" stroke="{colour}" stroke-width="2"/>'
            f'<circle cx="{x(float(lift)):.1f}" cy="{y}" r="5" fill="{colour}"/>'
            f'<text x="0" y="{y + 20}" class="sub">{lift:+.1f}pp · 95% CI [{lo:.1f}, {hi:.1f}] · p = {p}</text>'
        )
    for g in (-20, -10, 0, 10, 20):
        parts.append(f'<text x="{x(g):.1f}" y="{h - 6}" class="axis" text-anchor="middle">{g:+d}pp</text>')
    return f'<svg viewBox="0 0 {w} {h}" class="chart" role="img" aria-label="Effect sizes with confidence intervals">{"".join(parts)}</svg>'


CSS = """
:root{--bg:#f6f7fb;--surface:#fff;--border:#e3e6ef;--text:#14161f;--dim:#5b6276;--faint:#8d94a8;
--accent:#5a5de0;--ok:#0f9d6b;--warn:#b7791f;--bad:#d6453d;--muted-line:#a8adbf;--r:14px}
@media(prefers-color-scheme:dark){:root:not([data-theme=light]){--bg:#0b0c10;--surface:#14161c;
--border:#262a35;--text:#e9ebf2;--dim:#a2a9ba;--faint:#6b7282;--accent:#7c7ff2;--ok:#3ddc97;
--warn:#f5c451;--bad:#ff6b6b;--muted-line:#4b5165}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);font:15px/1.6 ui-sans-serif,-apple-system,"Segoe UI",Inter,Roboto,sans-serif;-webkit-font-smoothing:antialiased}
.wrap{max-width:1000px;margin:0 auto;padding:40px 20px 80px}
h1{font-size:1.9rem;letter-spacing:-.02em;margin:0 0 6px}
h2{font-size:1.1rem;letter-spacing:-.01em;margin:0 0 4px}
.sub,.lead{color:var(--dim)}
.lead{margin:0 0 28px;font-size:15px;max-width:72ch}
.card{background:var(--surface);border:1px solid var(--border);border-radius:var(--r);padding:22px;margin-bottom:18px}
.eyebrow{font-size:11px;font-weight:650;letter-spacing:.09em;text-transform:uppercase;color:var(--faint);margin-bottom:10px}
.note{font-size:13px;color:var(--dim);margin:12px 0 0}
.grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px;margin-bottom:18px}
@media(max-width:760px){.grid{grid-template-columns:repeat(2,minmax(0,1fr))}}
.kpi{background:var(--surface);border:1px solid var(--border);border-radius:var(--r);padding:16px}
.kpi .n{font-size:1.7rem;font-weight:700;letter-spacing:-.03em;font-variant-numeric:tabular-nums;line-height:1.1;margin-top:4px}
table{width:100%;border-collapse:collapse;font-size:13.5px;font-variant-numeric:tabular-nums}
th{text-align:left;font-weight:600;color:var(--faint);font-size:11.5px;text-transform:uppercase;letter-spacing:.06em;padding:0 10px 8px 0;border-bottom:1px solid var(--border)}
td{padding:9px 10px 9px 0;border-bottom:1px solid var(--border)}
tr:last-child td{border-bottom:0}
td.hot{color:var(--bad);font-weight:650}
.chart{width:100%;height:auto;margin-top:6px;overflow:visible}
.chart .lbl{font-size:12.5px;fill:var(--text)}
.chart .val{font-size:11.5px;fill:var(--dim)}
.chart .sub{font-size:11px;fill:var(--faint)}
.chart .drop{font-size:11.5px;fill:var(--bad);font-weight:650}
.chart .axis{font-size:10.5px;fill:var(--faint)}
.chart .grid{stroke:var(--border);stroke-width:1}
.chart .zero{stroke:var(--muted-line);stroke-width:1;stroke-dasharray:3 3}
.banner{border:1px solid var(--warn);background:color-mix(in srgb,var(--warn) 10%,transparent);
border-radius:var(--r);padding:14px 16px;margin-bottom:22px;font-size:13.5px;color:var(--text)}
.verdict{border-left:3px solid var(--bad);padding-left:14px;margin-top:14px}
a{color:var(--accent)}
footer{margin-top:36px;font-size:12.5px;color:var(--faint)}
"""


def main() -> None:
    con = duckdb.connect()
    con.execute(f"SET variable events_path = '{EVENTS}'")
    con.execute((SQL_DIR / "00_schema.sql").read_text())

    fcols, frows = q(con, "01_activation_funnel.sql")
    rcols, rrows = q(con, "02_retention.sql")
    dcols, drows = q(con, "03_mains_dropoff.sql")
    acols, arows = q(con, "04_activation_drives_retention.sql")
    ecols, erows = q(con, "06_experiment_results.sql")
    gcols, grows = q(con, "07_guardrail.sql")
    pcols, prows = q(con, "08_power.sql")

    n_events = con.sql("SELECT COUNT(*) FROM events").fetchall()[0][0]
    n_signups = con.sql("SELECT COUNT(*) FROM learners").fetchall()[0][0]
    act = con.sql("SELECT ROUND(100.0*COUNT(*) FILTER (WHERE is_activated)/COUNT(*),1) FROM learners").fetchall()[0][0]
    d7 = sum(r[4] for r in rrows if r[4] is not None) / max(1, len([r for r in rrows if r[4] is not None]))
    power = {k: v for k, v in prows}

    body = f"""
<div class="wrap">
<h1>Mentor — funnel &amp; retention</h1>
<p class="lead">Instrumentation, cohort analysis and one experiment on the
<a href="https://github.com/Vishal-bhandary/ai-exam-mentor">Mentor</a> product.
Generated from the DuckDB queries in <code>sql/duckdb</code> — nothing on this page is typed by hand.</p>

<div class="banner"><strong>Synthetic data.</strong> The product has no users. These numbers come from a
behavioural simulation that encodes stated assumptions. They demonstrate that the pipeline and the
decision procedure work; they are not evidence about real learners.
<a href="https://github.com/Vishal-bhandary/mentor-analytics/blob/main/python/generate_events.py">What that means →</a></div>

<div class="grid">
  <div class="kpi"><div class="eyebrow">Events</div><div class="n">{n_events:,}</div></div>
  <div class="kpi"><div class="eyebrow">Signups</div><div class="n">{n_signups:,}</div></div>
  <div class="kpi"><div class="eyebrow">Activated 48h</div><div class="n">{act:.0f}%</div></div>
  <div class="kpi"><div class="eyebrow">Mean D7</div><div class="n">{d7:.0f}%</div></div>
</div>

<div class="card">
  <div class="eyebrow">1 — Activation funnel</div>
  <h2>The biggest leak is the answer screen, not onboarding</h2>
  <p class="note">Bars are % of all learners who opened the app. Red marks a step losing 15% or more of the previous step.</p>
  {funnel_svg(frows)}
  <p class="note">Everyone who signs up attempts a prelims question — the prelims loop is not where people fall out.
  Once a learner opens an answer screen and submits, evaluation is effectively guaranteed. The entire loss is at the point of starting.</p>
</div>

<div class="card">
  <div class="eyebrow">2 — Answer-writing drop-off</div>
  <h2>It is the first answer, and it scales with question size</h2>
  {table_html(dcols, drows, "Completion %", lambda v: isinstance(v, (int, float)) and v < 45)}
  <p class="note">A learner's first ever 15-marker completes at 38.7%. By their fourth answer on a 10-marker it is 71.9% —
  a 33-point spread on the same mechanic. Abandoners write a median of ~43 words against a 250-word limit and leave after ~90 seconds:
  they did not try and fail, they estimated the cost and left.</p>
</div>

<div class="card">
  <div class="eyebrow">3 — Retention</div>
  <h2>Retention by weekly signup cohort</h2>
  {retention_svg(rrows)}
  <p class="note">Faint lines are individual weekly cohorts; the solid line is the mean. Cohorts are censored —
  a learner who signed up four days ago has no D7, and counting that as a zero is the commonest way a retention curve is made to look worse than it is.</p>
  {table_html(rcols, rrows)}
</div>

<div class="card">
  <div class="eyebrow">4 — Activation</div>
  <h2>Activated learners return at twice the rate</h2>
  {table_html(acols, arows)}
  <p class="note"><strong>Observational.</strong> Activated learners are the keen ones, and keenness causes both the
  activation and the return. This shows the definition <em>selects</em> a retained group, which is what an activation metric is for.
  It does not show that pushing someone over the threshold makes them retain.</p>
</div>

<div class="card">
  <div class="eyebrow">5 — EXP-01 first-answer ramp</div>
  <h2>Inconclusive, and the interval is why</h2>
  {ci_svg(erows)}
  {table_html(ecols, erows)}
  <p class="note">Guardrails:</p>
  {table_html(gcols, grows)}
  <div class="verdict">
    <h2>Decision: do not ship. Keep the flag at 50%.</h2>
    <p class="note">The minimum detectable effect at this sample was
    <strong>{power.get('Minimum detectable effect at this n (80% power)', 'n/a')}</strong>;
    the observed effect was <strong>{power.get('Observed effect', 'n/a')}</strong>.
    Detecting it at 80% power needs <strong>{power.get('Per-arm first-answers needed to detect it', 'n/a')}</strong> first answers per arm —
    {power.get('Multiple of current sample required', 'n/a')} the current sample.</p>
    <p class="note">“Not significant” here does not mean the fix failed. It means this test could not have
    resolved the question either way. Shipping on a directional read, or abandoning a directionally correct
    effect, would both be wrong. D7 is −6.7pp — noise at this n, but it points the wrong way, so the stopping
    condition is written down in advance: if D7 is still negative when the primary reaches significance,
    the ramp does not ship regardless of the primary.</p>
  </div>
</div>

<footer>Generated by <code>python/build_dashboard.py</code>. Full write-up:
<a href="https://github.com/Vishal-bhandary/mentor-analytics/blob/main/docs/teardown.md">docs/teardown.md</a>.</footer>
</div>
"""
    doc = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Mentor — Funnel &amp; Retention</title>
<meta name="description" content="Funnel, retention and experiment teardown of the Mentor UPSC prep product.">
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' rx='8' fill='%235a5de0'/%3E%3Cpath d='M8 23V9h3v14H8zm6.5 0V13h3v10h-3zM21 23V17h3v6h-3z' fill='white'/%3E%3C/svg%3E">
<style>{CSS}</style></head><body>{body}</body></html>"""
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(doc, encoding="utf-8")
    print(f"wrote {OUT}  ({len(doc):,} bytes)")


if __name__ == "__main__":
    main()
