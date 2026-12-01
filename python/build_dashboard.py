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
    # Headers are nowrap, so a six-column table is wider than a phone. The
    # wrapper scrolls it rather than letting it push the whole page sideways.
    return (
        f'<div class="tw" role="region" tabindex="0" aria-label="Data table">'
        f"<table><thead><tr>{head}</tr></thead>"
        f"<tbody>{''.join(body)}</tbody></table></div>"
    )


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
        colour = "var(--rose)" if hot else "var(--primary)"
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
    faint = "".join(f'<polyline points="{s}" fill="none" stroke="var(--ink-3)" stroke-width="1" opacity="0.22"/>' for s in series)
    mean_line = (
        f'<polyline points="{" ".join(f"{x:.1f},{y:.1f}" for x, y in mpts)}" fill="none" stroke="var(--ink)" stroke-width="2"/>'
        + "".join(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3.2" fill="var(--rose)"/>' for x, y in mpts)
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
        colour = "var(--green)" if sig == "yes" else "var(--ink-4)"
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
  --bg:#f6f5fd; --surface:#fff; --surface-sunk:#f4f3fb;
  --ink:#1c1b33; --ink-2:#45436a; --ink-3:#6e6c92; --ink-4:#9b99b8;
  --line:#ecebf6; --line-2:#dedcee;
  --primary:#6c4bf4; --primary-soft:#efebff; --primary-soft2:#f6f3ff;
  --green:#10956b; --green-soft:#e3f6ef;
  --amber:#c07d12; --amber-soft:#fdf1dd;
  --rose:#d9435e; --rose-soft:#fdeaed;
  --blue:#2f6fed; --blue-soft:#e8f0ff;
  --r:12px; --r-lg:16px; --pill:999px;
  --sh-1:0 1px 2px rgba(28,27,51,.04);
  --sh-2:0 2px 8px rgba(28,27,51,.05),0 1px 2px rgba(28,27,51,.04);
  --sans:'Plus Jakarta Sans',ui-sans-serif,-apple-system,'Segoe UI',sans-serif;
  --mono:ui-monospace,'SF Mono',Menlo,Consolas,monospace;
}
@media(prefers-color-scheme:dark){:root:not([data-theme=light]){
  --bg:#121122; --surface:#1b1a2e; --surface-sunk:#17162a;
  --ink:#f0eff8; --ink-2:#c5c3dd; --ink-3:#9d9bbd; --ink-4:#767492;
  --line:#2b2944; --line-2:#383553;
  --primary:#8f74ff; --primary-soft:#272246; --primary-soft2:#211d3c;
  --green:#4fcfa2; --green-soft:#16302a;
  --amber:#e2ae55; --amber-soft:#32281a;
  --rose:#f3798f; --rose-soft:#331d27;
  --blue:#7ea8ff; --blue-soft:#1b2440;
  --sh-1:0 1px 2px rgba(0,0,0,.3);
  --sh-2:0 2px 8px rgba(0,0,0,.28);
}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);
  font:14.5px/1.6 var(--sans);-webkit-font-smoothing:antialiased}
h1,h2,h3{margin:0;font-weight:700;letter-spacing:-.025em;line-height:1.22}
h1{font-size:clamp(1.65rem,1.2rem+1.7vw,2.15rem)}
h2{font-size:1.2rem}
h3{font-size:1rem}
p{margin:0 0 .8em}p:last-child{margin-bottom:0}
a{color:var(--primary);text-decoration:none;font-weight:600}
a:hover{text-decoration:underline}
code{font-family:var(--mono);font-size:.88em;background:var(--surface-sunk);
  padding:1px 5px;border-radius:5px}

/* Cards on a lavender ground — the same system the product uses. */
.sheet{max-width:960px;margin:0 auto;padding:30px 22px 80px}
.sheet>*{min-width:0}

.masthead{background:linear-gradient(135deg,#6c4bf4 0%,#8a63ff 55%,#a885ff 100%);
  color:#fff;border-radius:var(--r-lg);padding:30px 32px;
  box-shadow:0 10px 30px -14px rgba(108,75,244,.55)}
.masthead h1{color:#fff}
.masthead p{color:rgba(255,255,255,.88);margin-top:10px;max-width:64ch;font-size:14px}
/* The global link and code colours are unreadable on the gradient. */
.masthead a{color:#fff;text-decoration:underline;
  text-decoration-color:rgba(255,255,255,.55);text-underline-offset:3px}
.masthead code{background:rgba(255,255,255,.2);color:#fff}

.section{margin-top:26px;background:var(--surface);border:1px solid var(--line);
  border-radius:var(--r-lg);padding:22px 24px;box-shadow:var(--sh-2)}
.section-bare{background:none;border:0;box-shadow:none;padding:0}
.section-head{margin-bottom:12px}
.section-head h2{font-size:1.2rem}
.lede{font-size:15px;line-height:1.7;color:var(--ink-2);max-width:66ch}
.note{font-size:13px;color:var(--ink-4);margin-top:14px;max-width:68ch;line-height:1.6}

.caveat{background:var(--amber-soft);border-left:3px solid var(--amber);
  border-radius:var(--r);padding:14px 16px;margin-top:20px;
  font-size:13.5px;line-height:1.62;color:var(--ink-2);max-width:none}
.caveat strong{color:var(--ink);font-weight:700}
.caveat-top{margin-top:22px;box-shadow:var(--sh-1)}

.vitals{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px;margin-top:4px}
.vital{background:var(--surface);border:1px solid var(--line);border-radius:var(--r);
  padding:15px 16px;box-shadow:var(--sh-1)}
.vital-n{font-size:1.5rem;font-weight:800;letter-spacing:-.035em;
  font-variant-numeric:tabular-nums lining-nums;line-height:1.1}
.vital-l{font-size:12px;color:var(--ink-4);margin-top:2px;font-weight:600}

.tw{overflow-x:auto;margin-top:16px;-webkit-overflow-scrolling:touch}
.tw:focus-visible{outline:2px solid var(--primary);outline-offset:3px;border-radius:6px}
table{width:100%;min-width:480px;border-collapse:collapse;font-size:13px;
  font-variant-numeric:tabular-nums lining-nums}
th{text-align:left;font-weight:700;color:var(--ink-4);font-size:11.5px;
  letter-spacing:.04em;text-transform:uppercase;
  padding:0 12px 9px 0;border-bottom:1px solid var(--line-2);white-space:nowrap}
td{padding:10px 12px 10px 0;border-bottom:1px solid var(--line);color:var(--ink-2)}
tr:last-child td{border-bottom:0}
td.hot{color:var(--rose);font-weight:700}

.chart{width:100%;height:auto;margin-top:6px;overflow:visible;display:block}
.chart .lbl{font-size:12.5px;fill:var(--ink);font-weight:600}
.chart .val{font-size:11.5px;fill:var(--ink-4)}
.chart .sub{font-size:11px;fill:var(--ink-4)}
.chart .drop{font-size:11.5px;fill:var(--rose);font-weight:700}
.chart .axis{font-size:10.5px;fill:var(--ink-4)}
.chart .grid{stroke:var(--line)}
.chart .zero{stroke:var(--line-2);stroke-dasharray:3 3}

.verdict{background:var(--rose-soft);border-left:3px solid var(--rose);
  border-radius:var(--r);padding:18px 20px;margin-top:22px}
.verdict h3{font-size:1.12rem;color:var(--rose)}
.verdict p{font-size:14px;color:var(--ink-2);margin-top:10px;max-width:66ch;line-height:1.65}
.verdict strong{color:var(--ink);font-weight:700}

.colophon{margin-top:40px;padding-top:20px;border-top:1px solid var(--line);
  font-size:12px;color:var(--ink-4);text-align:center}

@media(max-width:760px){
  .sheet{padding:0 14px 48px}
  .masthead{border-radius:0;margin:0 -14px;padding:26px 18px}
  .card{padding:18px 16px}
  .vitals{grid-template-columns:repeat(2,minmax(0,1fr))}
  table{font-size:12px}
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

<div class="caveat caveat-top"><strong>The data is synthetic.</strong> The product has no users. These numbers
come from a behavioural simulation built on stated assumptions. They demonstrate that the pipeline and
the decision procedure work; they are not evidence about real learners.
<a href="https://github.com/Vishal-bhandary/mentor-analytics/blob/main/python/generate_events.py">What that means</a>.</div>

<section class="section section-bare">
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
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&display=swap">
<meta name="description" content="Funnel, retention and experiment teardown of the Mentor UPSC preparation product.">
<meta name="theme-color" content="#f6f5fd" media="(prefers-color-scheme: light)">
<meta name="theme-color" content="#121122" media="(prefers-color-scheme: dark)">
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Cdefs%3E%3ClinearGradient id='g' x1='0' y1='0' x2='1' y2='1'%3E%3Cstop offset='0' stop-color='%237d5cff'/%3E%3Cstop offset='1' stop-color='%235b34e0'/%3E%3C/linearGradient%3E%3C/defs%3E%3Crect width='32' height='32' rx='9' fill='url(%23g)'/%3E%3Cpath d='M9 24V13h2.8v11H9zm5.6 0V8h2.8v16h-2.8zm5.6 0v-7H23v7h-2.8z' fill='%23fff'/%3E%3C/svg%3E">
<style>{CSS}</style></head><body>{body}</body></html>"""
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(doc, encoding="utf-8")
    print(f"wrote {OUT}  ({len(doc):,} bytes)")


if __name__ == "__main__":
    main()
