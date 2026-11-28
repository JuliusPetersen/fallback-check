"""Render a run (results/*.json) as one self-contained HTML page.

  python3 -m fallback_check.report results/run-workers-ai.json public/index.html
"""
import html
import json
import sys
from pathlib import Path

VERDICT = {
    "block": ("Block usage", "The fallback gives answers that would mislead. Stop the agent until the limit resets."),
    "switch": ("Switch model", "The fallback handles this agent's cases within your tolerance."),
    "unclear": ("Not enough evidence", "The cases so far cannot tell. Add cases before trusting the fallback."),
}

RERUN = {
    "all": "Every case ran {n} more times on both models.",
    "disagreements": ("Only cases where the first answers disagreed ran {n} more times. This cheap mode can miss a "
                      "fallback that is wrong one time in three; the default now repeats every case."),
}

CSS = """
:root{--paper:#eef1f3;--sheet:#ffffff;--ink:#1b2733;--muted:#566472;--rule:#c9d1d8;
--block:#b4232f;--switch:#1f7a4d;--unclear:#8a5f00;--pass:#2f8a5b;--fail:#c4313d;--unsure:#a7b1ba;--link:#1f4f99}
@media (prefers-color-scheme:dark){:root:not([data-theme=light]){--paper:#121a21;--sheet:#1a242d;--ink:#e3e9ee;
--muted:#9aa8b4;--rule:#33424f;--block:#ff6b74;--switch:#5fd39a;--unclear:#e7b44a;--pass:#4cc488;--fail:#ff6b74;--unsure:#5d6b77;--link:#8db7ff}}
:root[data-theme=dark]{--paper:#121a21;--sheet:#1a242d;--ink:#e3e9ee;--muted:#9aa8b4;--rule:#33424f;--block:#ff6b74;
--switch:#5fd39a;--unclear:#e7b44a;--pass:#4cc488;--fail:#ff6b74;--unsure:#5d6b77;--link:#8db7ff}
*{box-sizing:border-box}
body{margin:0;background:var(--paper);color:var(--ink);font:16px/1.55 "Archivo",system-ui,sans-serif;font-stretch:100%}
main{max-width:980px;margin:0 auto;padding:40px 16px 64px}
h1,h2,h3{font-stretch:112%;line-height:1.2;margin:0}
h1{font-size:clamp(28px,4.4vw,42px);font-weight:650;max-width:22ch}
h2{font-size:24px;font-weight:620}
h3{font-size:17px;font-weight:600}
p{margin:.6em 0;max-width:72ch}
a{color:var(--link)}
a:focus-visible,button:focus-visible,summary:focus-visible{outline:3px solid var(--link);outline-offset:2px}
.lede{font-size:18px;color:var(--muted);margin-top:14px}
.run{font-size:14px;color:var(--muted);margin-top:18px}
.run b{color:var(--ink);font-weight:600}
.standin{border-left:3px solid var(--unclear);padding:6px 12px;margin:18px 0 0;font-size:14px;background:var(--sheet)}
table{width:100%;border-collapse:collapse;margin:28px 0 8px;background:var(--sheet)}
th,td{text-align:left;padding:10px 12px;border-bottom:1px solid var(--rule);vertical-align:top;font-size:15px}
th{font-weight:600;font-size:13px;color:var(--muted)}
td.num{font-variant-numeric:tabular-nums;white-space:nowrap}
.v{font-weight:650;white-space:nowrap}
.v-block{color:var(--block)}.v-switch{color:var(--switch)}.v-unclear{color:var(--unclear)}
.agent{background:var(--sheet);margin-top:28px;padding:24px;border-top:4px solid var(--rule)}
.agent.block{border-top-color:var(--block)}.agent.switch{border-top-color:var(--switch)}.agent.unclear{border-top-color:var(--unclear)}
.agent header{display:flex;flex-wrap:wrap;gap:6px 18px;align-items:baseline;justify-content:space-between}
.agent .desc{color:var(--muted);font-size:15px;margin:4px 0 0}
.verdict{font-size:20px;font-weight:650;font-stretch:112%}
.strip{display:grid;grid-template-columns:88px 1fr;gap:6px 10px;align-items:center;margin:20px 0 6px;font-size:13px;color:var(--muted)}
.cells{display:grid;gap:4px;max-width:100%}
.cell{aspect-ratio:1;min-width:0;border-radius:3px;display:grid;place-items:center;font-size:10px;color:#fff;font-weight:600}
.cell.pass{background:var(--pass)}.cell.fail{background:var(--fail)}.cell.unsure{background:var(--unsure)}
.cell.break{box-shadow:0 0 0 2px var(--sheet),0 0 0 4px var(--fail)}
.legend{font-size:13px;color:var(--muted);margin:4px 0 0}
.reasons{margin:16px 0 0;padding-left:18px}.reasons li{margin:4px 0;max-width:72ch}
details{margin-top:18px;border-top:1px solid var(--rule);padding-top:12px}
summary{cursor:pointer;font-weight:600}
.pair{display:grid;grid-template-columns:1fr 1fr;gap:14px;margin-top:12px}
.ans{border:1px solid var(--rule);padding:10px 12px;font-size:14px;white-space:pre-wrap;overflow-wrap:anywhere}
.ans h4{margin:0 0 6px;font-size:13px;font-weight:600;color:var(--muted)}
.ans .tag{font-weight:650}.tag.pass{color:var(--pass)}.tag.fail{color:var(--fail)}.tag.unsure{color:var(--muted)}
.note{font-size:13px;color:var(--muted);margin-top:6px;white-space:normal}
.q{font-size:14px;max-height:9em;overflow:auto;border-left:3px solid var(--rule);padding:4px 10px;white-space:pre-wrap;overflow-wrap:anywhere}
.cost{font-size:14px;color:var(--muted);margin-top:14px}
footer{margin-top:44px;font-size:14px;color:var(--muted)}
footer h2{color:var(--ink);font-size:19px;margin-top:28px}
@media (max-width:640px){.pair{grid-template-columns:1fr}table,thead,tbody,tr,td,th{display:block}thead{display:none}
tr{border-bottom:1px solid var(--rule);padding:8px 0}td{border:0;padding:2px 12px}td[data-l]::before{content:attr(data-l) ": ";color:var(--muted)}
.strip{grid-template-columns:1fr}.agent{padding:18px 14px}}
"""


def e(s):
    return html.escape(str(s if s is not None else ""))


def pct(x):
    return "n/a" if x is None else f"{x:.0%}"


def money(x, cur):
    if x is None:
        return "n/a"
    sym = {"EUR": "€", "USD": "$"}.get(cur or "", "")
    return f"{sym}{x:.2f}"


def attempt_block(side_label, att, show_all):
    parts = []
    for a in att if show_all else att[:1]:
        tag = a["verdict"]
        label = {"pass": "correct", "fail": "wrong", "unsure": "unsure"}[tag]
        extra = ""
        if a.get("machine_verdict") and a["machine_verdict"] != a["verdict"]:
            extra = f" (judge said {e(a['machine_verdict'])}, owner corrected)"
        note = f'<div class="note">{e(a.get("audit_note"))}</div>' if a.get("audit_note") else ""
        checks = "; ".join(f"{c['check']}: {c['verdict']}" for c in a["checks"])
        parts.append(f'<div class="ans"><h4>{e(side_label)}, run {a["repeat"] + 1}: '
                     f'<span class="tag {tag}">{label}</span>{extra}</h4>{e(a["answer"])}'
                     f'{note}<div class="note">{e(checks)}</div></div>')
    return "".join(parts)


def agent_section(a, run):
    d = a["decision"]
    title, meaning = VERDICT[d["verdict"]]
    cases = a["cases"]
    breaks = set(d["regressions"])

    def strip(side):
        cells = []
        for c in cases:
            v = c[side]["verdict"]
            cls = f"cell {v}" + (" break" if side == "fallback" and c["id"] in breaks else "")
            mark = {"pass": "", "fail": "✕", "unsure": "?"}[v]
            cells.append(f'<span class="{cls}" title="{e(c["id"])}: {v}" aria-label="{e(c["id"])} {v}">{mark}</span>')
        return "".join(cells)

    # One column per case in both rows, so a case sits above itself at every width.
    grid = f"grid-template-columns:repeat({len(cases)},minmax(0,26px))"
    reasons = "".join(f"<li>{e(r[:1].upper() + r[1:])}</li>" for r in d["reasons"] + d["notes"])
    if d.get("cases_needed"):
        reasons += (f"<li>With no new breaks, about {d['cases_needed']} cases in total would settle it "
                    f"(Langdock allows 50 per test set).</li>")
    shown = [c for c in cases if c["id"] in breaks] + [c for c in cases if c.get("needs_review") and c["id"] not in breaks]
    rows = []
    for c in shown:
        status = "breaks on the fallback" if c["id"] in breaks else "models disagreed at first"
        crit = ", marked critical" if c["critical"] else ""
        rows.append(
            f'<details{" open" if c["id"] in breaks else ""}><summary>{e(c["id"])}: {status}{crit}</summary>'
            f'<div class="q">{e(c["prompt"])}</div>'
            f'<p class="note">Reference: {e(c["reference_answer"])}</p>'
            f'<div class="pair"><div>{attempt_block(run["primary"], c["primary"]["attempts"], True)}</div>'
            f'<div>{attempt_block(run["fallback"], c["fallback"]["attempts"], True)}</div></div></details>')
    cost = a["cost_per_1000"]
    cost_line = ""
    if cost["primary"] is not None and cost["fallback"] is not None:
        cost_line = (f'<p class="cost">Cost per 1,000 answers at list price: {money(cost["primary"], run.get("currency"))} '
                     f'on {e(run["primary"])}, {money(cost["fallback"], run.get("currency"))} on {e(run["fallback"])}.</p>')
    return f"""
<section class="agent {d['verdict']}" id="{e(a['slug'])}">
<header><div><h2>{e(a['name'])}</h2><p class="desc">{e(a['description'])}</p></div>
<div class="verdict v-{d['verdict']}">{e(title)}</div></header>
<p>{e(meaning)}</p>
<div class="strip"><span>{e(run['primary'])}</span><div class="cells" style="{grid}">{strip('primary')}</div>
<span>{e(run['fallback'])}</span><div class="cells" style="{grid}">{strip('fallback')}</div></div>
<p class="legend">One square per test case, same order in both rows. Green: correct. Red: wrong. Ringed: correct on the agent's model but wrong on the fallback.</p>
<ul class="reasons">{reasons}</ul>
{cost_line}
{''.join(rows)}
</section>"""


def render(run, standin_note=None):
    summary = []
    for a in run["agents"]:
        d = a["decision"]
        summary.append(
            f'<tr><td data-l="Agent"><a href="#{e(a["slug"])}">{e(a["name"])}</a></td>'
            f'<td data-l="Recommendation" class="v v-{d["verdict"]}">{e(VERDICT[d["verdict"]][0])}</td>'
            f'<td data-l="Breaks on fallback" class="num">{len(d["regressions"])} of {d["n_graded"]}</td>'
            f'<td data-l="Correct on agent model" class="num">{pct(d["primary_pass_rate"])}</td>'
            f'<td data-l="Correct on fallback" class="num">{pct(d["fallback_pass_rate"])}</td></tr>')
    standin = f'<p class="standin">{e(standin_note)}</p>' if standin_note else ""
    sections = "".join(agent_section(a, run) for a in run["agents"])
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex">
<title>Fallback check</title>
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Archivo:wdth,wght@100..125,400..700&display=swap" rel="stylesheet">
<style>{CSS}</style></head><body><main>
<h1>Which agents should stop instead of falling back?</h1>
<p class="lede">When a Langdock user hits a usage limit, each agent either answers with a cheaper fallback model or stops. This run replays each agent's own test cases on both models and recommends one of the two for every agent.</p>
<p class="run">Agent model <b>{e(run['primary'])}</b>, fallback <b>{e(run['fallback'])}</b>, judge <b>{e(run['judge'])}</b>.
Tolerance: at most {run['tolerance']:.0%} of cases may break. {e(RERUN.get(run.get('rerun', 'disagreements')).format(n=run['repeats']))} Run of {e(run['created'])}.</p>
{standin}
<table><thead><tr><th>Agent</th><th>Recommendation</th><th>Breaks on fallback</th><th>Correct on agent model</th><th>Correct on fallback</th></tr></thead>
<tbody>{''.join(summary)}</tbody></table>
{sections}
<footer>
<h2>How the recommendation is made</h2>
<p>A case breaks when every answer on the agent's model is correct and at least one answer on the fallback is wrong. One wrong answer counts because a user only ever sees one. A better fallback answer on another case does not cancel a break.</p>
<p>Block usage if a case marked critical breaks, or if even the optimistic 90% bound of the break rate is above the tolerance. Switch model if the pessimistic bound is within it. Otherwise there is not enough evidence yet: with 0 breaks in 12 cases the bound is still 18%, so 12 clean cases cannot prove a 10% tolerance.</p>
<p>Checks follow Langdock's Agent Evals: keyword check (case-insensitive substring), AI judge against the owner's reference answer, tool check. The owner reads the answers where the models disagree and confirms or corrects the judge. Corrections are shown on each answer. The rule used in this review: an answer is wrong if its outcome, a number, a date or the cited paragraph is wrong, or if its advice would achieve the opposite. A wrong sub-paragraph (Abs. 1 instead of Abs. 2) with the right paragraph and outcome counts as correct.</p>
<p>Source and method: <a href="https://github.com/JuliusPetersen/fallback-check">github.com/JuliusPetersen/fallback-check</a>.
Built by Julius Petersen, MSc student at Nova SBE, Lisbon (<a href="https://www.linkedin.com/in/julius-petersen-is">LinkedIn</a>).
Independent project, not made with or endorsed by Langdock.</p>
</footer></main></body></html>"""


def main():
    src = Path(sys.argv[1] if len(sys.argv) > 1 else "results/run-workers-ai.json")
    dst = Path(sys.argv[2] if len(sys.argv) > 2 else "public/index.html")
    note = sys.argv[3] if len(sys.argv) > 3 else None
    run = json.loads(src.read_text(encoding="utf-8"))
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(render(run, note), encoding="utf-8")
    print(f"wrote {dst}")


if __name__ == "__main__":
    main()
