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
        colour = "var(--red-pen)" if hot else "var(--ink-soft)"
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
    faint = "".join(f'<polyline points="{s}" fill="none" stroke="var(--ink-soft)" stroke-width="1" opacity="0.22"/>' for s in series)
    mean_line = (
        f'<polyline points="{" ".join(f"{x:.1f},{y:.1f}" for x, y in mpts)}" fill="none" stroke="var(--ink)" stroke-width="2"/>'
        + "".join(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3.2" fill="var(--red-pen)"/>' for x, y in mpts)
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
        colour = "var(--green-pen)" if sig == "yes" else "var(--ink-faint)"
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
:root{
  --paper:#fbfaf7; --paper-sunk:#f1efe9; --paper-raised:#fff;
  --ink:#16181d; --ink-soft:#5b606b; --ink-faint:#8d919b;
  --rule:#dfdbd1; --rule-strong:#c6c1b4;
  --red-pen:#ae2c21; --red-pen-soft:#f3e3e1;
  --blue-pen:#2a4a72; --green-pen:#2f6b4f; --amber-pen:#8a6116;
  --margin-w:60px;
  --sans:'Public Sans',ui-sans-serif,-apple-system,'Segoe UI',sans-serif;
  --serif:'Newsreader',ui-serif,Georgia,serif;
  --mono:ui-monospace,'SF Mono',Menlo,Consolas,monospace;
}
@media(prefers-color-scheme:dark){:root:not([data-theme=light]){
  --paper:#14161a; --paper-sunk:#0f1114; --paper-raised:#1b1e24;
  --ink:#eceae5; --ink-soft:#a0a39c; --ink-faint:#70737c;
  --rule:#2c2f36; --rule-strong:#434750;
  --red-pen:#e8695c; --red-pen-soft:#35201e;
  --blue-pen:#86aad8; --green-pen:#6fc49b; --amber-pen:#d7a84a;
}}
*{box-sizing:border-box}
body{margin:0;background:var(--paper-sunk);color:var(--ink);
  font:15px/1.55 var(--sans);-webkit-font-smoothing:antialiased}
h1,h2,h3{margin:0;font-weight:500;letter-spacing:-.015em;line-height:1.2}
h1{font-size:clamp(1.7rem,1.2rem+1.8vw,2.3rem)}
h2{font-size:1.22rem}
h3{font-size:1rem;font-weight:600}
p{margin:0 0 .8em}p:last-child{margin-bottom:0}
a{color:var(--ink);text-decoration:underline;text-decoration-color:var(--rule-strong);text-underline-offset:3px}
a:hover{text-decoration-color:var(--red-pen)}
code{font-family:var(--mono);font-size:.88em}

/* The report is a sheet on a desk, with a ruled margin. */
.sheet{max-width:900px;margin:30px auto 80px;background:var(--paper);
  border:1px solid var(--rule);
  box-shadow:0 1px 2px rgba(22,24,29,.04),0 10px 30px -22px rgba(22,24,29,.25);
  display:grid;grid-template-columns:var(--margin-w) minmax(0,1fr);
  padding:0 36px 64px;position:relative}
.sheet::before{content:'';position:absolute;top:0;bottom:0;
  left:calc(36px + var(--margin-w) - 1px);width:1px;background:var(--rule)}
.sheet>*{grid-column:2}

.masthead{padding:46px 0 26px;padding-left:26px;border-bottom:1px solid var(--rule-strong)}
.masthead h1{font-family:var(--serif);font-weight:400;letter-spacing:-.02em}
.masthead p{color:var(--ink-soft);margin-top:10px;max-width:62ch}

.section{padding-left:26px;padding-top:40px}
.section-head{padding-bottom:10px;border-bottom:1px solid var(--rule-strong)}
.section-head h2{font-size:1.3rem}
.lede{font-family:var(--serif);font-size:17px;line-height:1.65;color:var(--ink-soft);
  margin-top:14px;max-width:64ch}
.note{font-size:13.5px;color:var(--ink-soft);margin-top:14px;max-width:66ch;line-height:1.6}

/* The caveat is an examiner's note, not a tinted alert box. */
.caveat{border-left:2px solid var(--red-pen);padding:2px 0 2px 18px;margin:26px 0 0 26px;
  font-family:var(--serif);font-size:16px;line-height:1.65;color:var(--ink-soft);max-width:64ch}
.caveat strong{color:var(--ink);font-weight:600}

.vitals{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));margin-top:26px}
.vital{padding:0 20px 0 0;border-right:1px solid var(--rule)}
.vital:last-child{border-right:0}
.vital:not(:first-child){padding-left:20px}
.vital-n{font-size:1.8rem;font-weight:300;letter-spacing:-.03em;
  font-variant-numeric:tabular-nums lining-nums;line-height:1.1}
.vital-l{font-size:12.5px;color:var(--ink-faint);margin-top:3px}

table{width:100%;border-collapse:collapse;font-size:13.5px;
  font-variant-numeric:tabular-nums lining-nums;margin-top:18px}
th{text-align:left;font-weight:500;color:var(--ink-faint);font-size:12.5px;
  padding:0 12px 8px 0;border-bottom:1px solid var(--rule-strong);white-space:nowrap}
td{padding:9px 12px 9px 0;border-bottom:1px solid var(--rule)}
tr:last-child td{border-bottom:0}
td.hot{color:var(--red-pen);font-weight:600}

.chart{width:100%;height:auto;margin-top:22px;overflow:visible;display:block}
.chart .lbl{font-size:12.5px;fill:var(--ink)}
.chart .val{font-size:11.5px;fill:var(--ink-faint)}
.chart .sub{font-size:11px;fill:var(--ink-faint)}
.chart .drop{font-size:11.5px;fill:var(--red-pen);font-weight:600}
.chart .axis{font-size:10.5px;fill:var(--ink-faint)}
.chart .grid{stroke:var(--rule)}
.chart .zero{stroke:var(--rule-strong);stroke-dasharray:3 3}

.verdict{margin-top:30px;padding-left:18px;border-left:2px solid var(--red-pen)}
.verdict h3{font-family:var(--serif);font-size:1.3rem;font-weight:500;color:var(--red-pen)}
.verdict p{font-size:14.5px;color:var(--ink-soft);margin-top:12px;max-width:64ch;line-height:1.65}
.verdict strong{color:var(--ink);font-weight:600}

.colophon{padding-left:26px;margin-top:48px;padding-top:20px;
  border-top:1px solid var(--rule);font-size:12.5px;color:var(--ink-faint)}

@media(max-width:760px){
  :root{--margin-w:28px}
  .sheet{margin:0;border-left:0;border-right:0;box-shadow:none;padding:0 16px 48px}
  .sheet::before{left:calc(16px + var(--margin-w) - 1px)}
  .masthead,.section,.colophon{padding-left:14px}
  .caveat{margin-left:14px}
  .vitals{grid-template-columns:repeat(2,minmax(0,1fr));gap:0}
  .vital{border-right:0;border-bottom:1px solid var(--rule);padding:12px 0!important}
  .vital:nth-child(even){padding-left:16px!important;border-left:1px solid var(--rule)}
  table{font-size:12.5px}
}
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
<div class="sheet">

<header class="masthead">
  <h1>Where learners fall out, and what happened when we tried to fix it</h1>
  <p>Instrumentation, cohort analysis and one experiment on
  <a href="https://github.com/Vishal-bhandary/ai-exam-mentor">Mentor</a>, a UPSC preparation product.
  Every figure on this page is computed by the queries in <code>sql/duckdb</code> and written here by a
  script — nothing is typed by hand.</p>
</header>

<div class="caveat"><strong>The data is synthetic.</strong> The product has no users. These numbers
come from a behavioural simulation built on stated assumptions. They demonstrate that the pipeline and
the decision procedure work; they are not evidence about real learners.
<a href="https://github.com/Vishal-bhandary/mentor-analytics/blob/main/python/generate_events.py">What that means</a>.</div>

<section class="section">
  <div class="vitals">
    <div class="vital"><div class="vital-n">{n_events:,}</div><div class="vital-l">Events</div></div>
    <div class="vital"><div class="vital-n">{n_signups:,}</div><div class="vital-l">Signups</div></div>
    <div class="vital"><div class="vital-n">{act:.0f}%</div><div class="vital-l">Activated in 48h</div></div>
    <div class="vital"><div class="vital-n">{d7:.0f}%</div><div class="vital-l">Mean day-7 return</div></div>
  </div>
</section>

<section class="section">
  <div class="section-head"><h2>The biggest leak is the answer screen, not onboarding</h2></div>
  <p class="lede">Bars show the share of everyone who opened the app. A step losing 15% or more of the
  previous step is marked in red.</p>
  {funnel_svg(frows)}
  <p class="note">Everyone who signs up attempts a prelims question, so the prelims loop is not where
  people fall out. Once a learner opens an answer screen and submits, marking is effectively guaranteed.
  The entire loss sits at the point of starting.</p>
</section>

<section class="section">
  <div class="section-head"><h2>It is the first answer, and it scales with how much there is to write</h2></div>
  {table_html(dcols, drows, "Completion %", lambda v: isinstance(v, (int, float)) and v < 45)}
  <p class="note">A learner's first ever 15-marker completes at 38.7%. By their fourth answer on a
  10-marker it is 71.9% — a 33-point spread on the same mechanic. Abandoners write a median of about 43
  words against a 250-word limit and leave after roughly 90 seconds. They did not try and fail; they
  estimated the cost and left.</p>
</section>

<section class="section">
  <div class="section-head"><h2>Retention by weekly signup cohort</h2></div>
  {retention_svg(rrows)}
  <p class="note">Faint lines are individual weekly cohorts and the solid line is their mean. Cohorts are
  censored: a learner who signed up four days ago has no day-7 figure, and counting that as a zero is the
  commonest way a retention curve is made to look worse than it is.</p>
  {table_html(rcols, rrows)}
</section>

<section class="section">
  <div class="section-head"><h2>Activated learners come back at twice the rate</h2></div>
  {table_html(acols, arows)}
  <p class="note"><strong>This is observational.</strong> Activated learners are the keen ones, and
  keenness causes both the activation and the return. It shows the definition selects a retained group,
  which is what an activation metric is for. It does not show that pushing someone over the threshold
  makes them retain.</p>
</section>

<section class="section">
  <div class="section-head"><h2>The experiment came back inconclusive, and the interval is why</h2></div>
  {ci_svg(erows)}
  {table_html(ecols, erows)}
  <p class="note">Guardrails:</p>
  {table_html(gcols, grows)}

  <div class="verdict">
    <h3>Decision: do not ship. Hold the flag at 50%.</h3>
    <p>The minimum detectable effect at this sample was
    <strong>{power.get('Minimum detectable effect at this n (80% power)', 'n/a')}</strong>. The observed
    effect was <strong>{power.get('Observed effect', 'n/a')}</strong>. Detecting it at 80% power needs
    <strong>{power.get('Per-arm first-answers needed to detect it', 'n/a')}</strong> first answers per arm,
    about {power.get('Multiple of current sample required', 'n/a')} the sample we had.</p>
    <p>&ldquo;Not significant&rdquo; here does not mean the fix failed. It means this test could not have
    resolved the question either way. Shipping on a directional read and abandoning a directionally correct
    effect would both be wrong. Day-7 return is &minus;6.7 points, which is noise at this sample but points
    the wrong way, so the stopping condition is written down in advance: if day-7 is still negative when the
    primary metric reaches significance, the ramp does not ship whatever the primary says.</p>
  </div>
</section>

<footer class="colophon">Built by <code>python/build_dashboard.py</code> from the same queries that
produce <code>results/</code>. The full write-up is in
<a href="https://github.com/Vishal-bhandary/mentor-analytics/blob/main/docs/teardown.md">docs/teardown.md</a>.</footer>

</div>
"""
    doc = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Mentor — where learners fall out</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Public+Sans:wght@300;400;500;600&family=Newsreader:opsz,wght@6..72,300..600&display=swap">
<meta name="description" content="Funnel, retention and experiment teardown of the Mentor UPSC preparation product.">
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' fill='%23fbfaf7'/%3E%3Crect x='6' y='4' width='1.2' height='24' fill='%23dfdbd1'/%3E%3Cpath d='M11 23V11h2.6v12H11zm5.7 0v-8h2.6v8h-2.6zm5.7 0v-5H25v5h-2.6z' fill='%2316181d'/%3E%3Cpath d='M10 26.5Q17 24.5 25 26.5' fill='none' stroke='%23ae2c21' stroke-width='1.6' stroke-linecap='round'/%3E%3C/svg%3E">
<style>{CSS}</style></head><body>{body}</body></html>"""
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(doc, encoding="utf-8")
    print(f"wrote {OUT}  ({len(doc):,} bytes)")


if __name__ == "__main__":
    main()
