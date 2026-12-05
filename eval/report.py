"""Turn every result in eval/results/*.jsonl into a report with numbers you can show.

    python eval/report.py                      -> eval/results/report.md and report.html
    python eval/report.py --run claude-code-20261205-1530   (only some runs; repeatable)

Also accepts old benchmark files:  python eval/report.py --extra backend/bench-claude.jsonl
"""

import argparse
import html
import json
import math
import statistics
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import evalkit  # noqa: E402

AGENTS = {"claude-code": "Claude Code", "codex": "Codex", "antigravity": "Antigravity"}
LEVELS = ("easy", "medium", "hard")
ENOUGH = 16           # trials per side before a verdict counts as more than an early signal


def label(system):
    kind, _, who = system.partition(":")
    if kind == "standalone":
        return f"{AGENTS.get(who, who)} alone"
    if kind == "manual":
        return f"AI-Hub Manual · {AGENTS.get(who, who)}"
    if kind == "brain":
        return f"AI-Hub Brain · {AGENTS.get(who, who)}"
    if kind == "brainfree":
        return f"AI-Hub Brain + free models · {AGENTS.get(who, who)}"
    return f"{who} (by hand)"


def wilson(k, n, z=1.96):
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return max(0.0, centre - half), min(1.0, centre + half)


def left_out_reason(row):
    """Why a trial says nothing about quality or cost (None when it counts)."""
    if row.get("invalid_reason"):
        return row["invalid_reason"]
    if row.get("timed_out_after_work"):
        return "the agent hung after finishing the work, so the run hit the time limit"
    note = evalkit.usage_limit_note(row)
    if note:
        return f"the agent ran out of usage during the trial ({note})"
    return None


def left_out_note(excluded):
    """One sentence per reason, with the trials it affected."""
    by_reason = defaultdict(list)
    for r in excluded:
        by_reason[left_out_reason(r)].append(f"{r['task']} / {label(r['system'])}")
    parts = []
    for reason, items in by_reason.items():
        shown = "; ".join(items[:4]) + (f"; and {len(items) - 4} more" if len(items) > 4 else "")
        parts.append(f"{len(items)} because {reason} ({shown})")
    return (f"{len(excluded)} trial(s) left out, so they do not count for or against anyone: "
            + " | ".join(parts) + ". Run them again.")


def normalise(row, tasks):
    """Rows from run_eval.py / grade.py already have everything; old benchmark rows get filled in."""
    if "summary" in row or "task" not in row:
        return None
    row.setdefault("source", "auto")
    free = row.get("free_models") or {}
    kind = "brainfree" if row.get("mode") == "brain" and free.get("enabled") else row.get("mode")
    row["system"] = f"{kind}:{row.get('agent')}" if row.get("source", "auto") == "auto" else row["system"]
    t = tasks.get(row["task"], {})
    row.setdefault("difficulty", t.get("difficulty", "easy"))
    if "score" not in row:
        crit = row.get("criteria") or []
        row["score"] = sum(crit) / len(crit) if crit else 0.0
    row.setdefault("minutes", (row.get("seconds") or 0) / 60)
    row.setdefault("needed_you", row.get("state") in ("waiting", "asking", "stopped"))
    return row


def stats(rows):
    n = len(rows)
    wins = sum(bool(r.get("success")) for r in rows)
    costs = [(r.get("totals") or {}).get("cost_usd") for r in rows]
    tokens = [((r.get("totals") or {}).get("input_tokens") or 0) + ((r.get("totals") or {}).get("output_tokens") or 0)
              if (r.get("totals") or {}).get("input_tokens") is not None else None for r in rows]
    cost_known = n > 0 and all(c is not None for c in costs)
    tokens_known = n > 0 and all(t is not None for t in tokens)
    return {
        "n": n, "wins": wins, "rate": wins / n if n else 0.0, "ci": wilson(wins, n),
        "score": statistics.mean(r["score"] for r in rows) if n else 0.0,
        "broke_tests": sum(r.get("smoke") is False for r in rows) / n if n else 0.0,
        "out_of_scope": sum(bool(r.get("unrelated")) for r in rows) / n if n else 0.0,
        "no_changes": sum(bool(r.get("no_changes")) for r in rows) / n if n else 0.0,
        "minutes": statistics.median(r["minutes"] for r in rows) if n else 0.0,
        "usd": sum(costs) if cost_known else None,
        "usd_per_win": (sum(costs) / wins) if cost_known and wins else None,
        "tokens_per_win": (sum(tokens) / wins) if tokens_known and wins else None,
        "calls": statistics.mean(len(r.get("calls") or []) for r in rows) if n else 0.0,
        "needed_you": sum(bool(r.get("needed_you")) for r in rows) / n if n else 0.0,
        "fixes": statistics.mean(r.get("fixes", 0) for r in rows) if n else 0.0,
        "free_ok": sum((r.get("free_models") or {}).get("ok", 0) for r in rows),
        "free_failed": sum((r.get("free_models") or {}).get("failed", 0) for r in rows),
    }


def pct(x):
    return f"{x * 100:.0f}%"


def free_cell(s):
    if not (s["free_ok"] or s["free_failed"]):
        return "–"
    return f"{s['free_ok']} ok / {s['free_failed']} failed"


def money(x):
    return "n/a" if x is None else f"${x:.4f}"


def verdicts(groups):
    """Compare Brain against the same agent used alone, for every agent with data for both."""
    out = []
    for agent, variant in ((a, v) for a in AGENTS for v in ("brain", "brainfree")):
        brain, alone = groups.get(f"{variant}:{agent}"), groups.get(f"standalone:{agent}")
        if not brain or not alone:
            continue
        name = "Brain + free models" if variant == "brainfree" else "Brain"
        b, a = stats(brain), stats(alone)
        early = min(b["n"], a["n"]) < ENOUGH
        hard_b = stats([r for r in brain if r["difficulty"] == "hard"])
        hard_a = stats([r for r in alone if r["difficulty"] == "hard"])
        items = []

        def add(aim, status, detail):
            items.append({"aim": aim, "status": status, "detail": detail})

        if variant == "brainfree":
            add("Free models really did the small jobs (planning, triage)",
                "met" if b["free_ok"] > 0 and b["free_failed"] <= b["free_ok"] else "not met",
                f"{b['free_ok']} answered by free models, {b['free_failed']} failed and fell back to your agent, "
                f"over {b['n']} trials")
        add("Gets tasks done at least as often as the agent alone",
            "met" if b["rate"] >= a["rate"] else "not met",
            f"Brain {pct(b['rate'])} ({b['wins']}/{b['n']}) vs alone {pct(a['rate'])} ({a['wins']}/{a['n']}); "
            f"average check score {pct(b['score'])} vs {pct(a['score'])}")
        if hard_b["n"] and hard_a["n"]:
            better = hard_b["rate"] > hard_a["rate"] or (hard_b["rate"] == hard_a["rate"] and hard_b["score"] > hard_a["score"])
            same = hard_b["rate"] == hard_a["rate"] and hard_b["score"] == hard_a["score"]
            add("Does better on hard, multi-part tasks (its reason to exist)",
                "met" if better else "tie" if same else "not met",
                f"hard tasks: Brain {pct(hard_b['rate'])} / score {pct(hard_b['score'])} vs alone "
                f"{pct(hard_a['rate'])} / score {pct(hard_a['score'])}")
        if b["usd_per_win"] is not None and a["usd_per_win"] is not None:
            ratio = b["usd_per_win"] / a["usd_per_win"]
            add("Costs less per finished task", "met" if ratio <= 1 else "close" if ratio <= 1.15 else "not met",
                f"{money(b['usd_per_win'])} vs {money(a['usd_per_win'])} per success ({ratio:.2f}x)")
        elif b["tokens_per_win"] is not None and a["tokens_per_win"] is not None:
            ratio = b["tokens_per_win"] / a["tokens_per_win"]
            add("Uses fewer tokens per finished task", "met" if ratio <= 1 else "close" if ratio <= 1.15 else "not met",
                f"{b['tokens_per_win']:,.0f} vs {a['tokens_per_win']:,.0f} tokens per success ({ratio:.2f}x)")
        else:
            add("Costs less per finished task", "no data", f"{AGENTS[agent]} does not report cost or tokens")
        add("Works hands-off and safely (beginner friendly)",
            "met" if b["needed_you"] <= 0.10 and b["broke_tests"] <= 0.10 and b["out_of_scope"] <= 0.10 else "not met",
            f"needed you {pct(b['needed_you'])}, broke existing tests {pct(b['broke_tests'])}, "
            f"touched unrelated files {pct(b['out_of_scope'])}")
        ratio = b["minutes"] / a["minutes"] if a["minutes"] else 0
        add("Not much slower (median time)", "met" if ratio <= 1.5 else "not met",
            f"{b['minutes']:.1f} vs {a['minutes']:.1f} min ({ratio:.1f}x)")
        out.append({"agent": AGENTS[agent], "title": f"{name} vs {AGENTS[agent]} alone", "early": early,
                    "n": (b["n"], a["n"]), "items": items})
    return out


def build(rows, tasks):
    groups = defaultdict(list)
    for r in rows:
        groups[r["system"]].append(r)
    order = sorted(groups, key=lambda s: ({"brainfree": 0, "brain": 1, "manual": 2, "standalone": 3}.get(s.split(":")[0], 3), s))
    table = [(label(s), stats(groups[s])) for s in order]
    by_level = {s: {lv: stats([r for r in groups[s] if r["difficulty"] == lv]) for lv in LEVELS} for s in order}
    by_task = {s: {t: stats([r for r in groups[s] if r["task"] == t]) for t in tasks} for s in order}
    return groups, order, table, by_level, by_task, verdicts(groups)


def markdown(rows, tasks, built, excluded=()):
    groups, order, table, by_level, by_task, verdict = built
    lines = [f"# AI-Hub evaluation report", "",
             f"{len(rows)} trials on {len(tasks)} shopkit tasks · made {datetime.now():%d %b %Y %H:%M}", ""]
    if excluded:
        lines += [f"> **{left_out_note(excluded)}**", ""]
    lines += ["## Did AI-Hub's Brain meet its aim?", ""]
    if not verdict:
        lines += ["Run Brain and standalone for the same agent to get verdicts "
                  "(`run_eval.py --agent claude-code --mode brain --mode standalone`).", ""]
    for v in verdict:
        lines.append(f"### {v['title']} ({v['n'][0]} vs {v['n'][1]} trials)"
                     + (" — early signal, run more trials" if v["early"] else ""))
        lines.append("")
        lines += ["| Aim | Result | Numbers |", "|---|---|---|"]
        for it in v["items"]:
            mark = {"met": "✅ met", "not met": "❌ not met", "tie": "➖ tie", "close": "🟡 close", "no data": "— no data"}
            lines.append(f"| {it['aim']} | {mark[it['status']]} | {it['detail']} |")
        lines.append("")
    lines += ["## Overall", "",
              "| System | Trials | Fully solved (95% range) | Check score | Median min | Cost / success | Tokens / success | Agent calls | Free-model answers | Needed you | Broke tests | Off-scope edits |",
              "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for name, s in table:
        tokens = "n/a" if s["tokens_per_win"] is None else f"{s['tokens_per_win']:,.0f}"
        lines.append(f"| {name} | {s['n']} | {pct(s['rate'])} ({pct(s['ci'][0])}–{pct(s['ci'][1])}) | {pct(s['score'])} | "
                     f"{s['minutes']:.1f} | {money(s['usd_per_win'])} | {tokens} | {s['calls']:.1f} | "
                     f"{free_cell(s)} | "
                     f"{pct(s['needed_you'])} | {pct(s['broke_tests'])} | {pct(s['out_of_scope'])} |")
    lines += ["", "## Fully solved by difficulty", "", "| System | " + " | ".join(LEVELS) + " |",
              "|---|" + "---|" * len(LEVELS)]
    for s in order:
        cells = [f"{pct(by_level[s][lv]['rate'])} ({by_level[s][lv]['n']})" if by_level[s][lv]["n"] else "—" for lv in LEVELS]
        lines.append(f"| {label(s)} | " + " | ".join(cells) + " |")
    lines += ["", "## Check score by task", "", "| Task | Difficulty | " + " | ".join(label(s) for s in order) + " |",
              "|---|---|" + "---|" * len(order)]
    for t, info in tasks.items():
        cells = [f"{pct(by_task[s][t]['score'])}" if by_task[s][t]["n"] else "—" for s in order]
        lines.append(f"| {t} | {info['difficulty']} | " + " | ".join(cells) + " |")
    lines += ["", "## Average cost per task (USD, trials that reported a cost)", "",
              "| Task | Difficulty | " + " | ".join(label(s) for s in order) + " |", "|---|---|" + "---|" * len(order)]
    for t, info in tasks.items():
        cells = []
        for s_ in order:
            costs = [(r.get("totals") or {}).get("cost_usd") for r in groups[s_] if r["task"] == t]
            costs = [c for c in costs if c is not None]
            cells.append(f"${statistics.mean(costs):.3f} ({len(costs)})" if costs else "—")
        lines.append(f"| {t} | {info['difficulty']} | " + " | ".join(cells) + " |")
    manual = [s for s in order if s.startswith("tool:")]
    if manual:
        lines += ["", "## Done by hand in other tools", "", "| Tool | Trials | Fully solved | Avg fixes you made | Your median minutes |",
                  "|---|---|---|---|---|"]
        for s in manual:
            st = stats(groups[s])
            lines.append(f"| {label(s)} | {st['n']} | {pct(st['rate'])} | {st['fixes']:.1f} | {st['minutes']:.1f} |")
    lines += ["", "## How to read this", "",
              "- **Fully solved**: every hidden check passes, the project's own tests still pass, and no file outside the task was changed.",
              "- **Check score**: share of hidden checks passed (partial credit). 60 checks across 8 tasks.",
              "- **95% range**: with few trials, rates are uncertain; overlapping ranges mean the difference may be luck.",
              "- **Cost / success**: everything spent (failed trials too) divided by solved tasks. Only shown when every trial reported a cost.",
              "- **Needed you**: the run stopped to ask a question or waited on a blocked step (for by-hand tools: you had to fix something).",
              ""]
    return "\n".join(lines)


def html_report(md_text, built, excluded=()):
    groups, order, table, by_level, by_task, verdict = built
    esc = html.escape
    colour = {"brain": "#7c6cf0", "manual": "#3aa889", "standalone": "#d98b2b", "tool": "#d0508f"}

    def bars(metric, fmt, title, higher_better=True):
        vals = [(name, s[metric]) for (name, s) in table if s[metric] is not None]
        if not vals:
            return ""
        top = max(v for _, v in vals) or 1
        rows = "".join(
            f'<div class="bar"><span class="who">{esc(name)}</span><span class="track">'
            f'<span class="fill" style="width:{max(2, 100 * v / top):.1f}%;background:{colour.get(order[i].split(":")[0], "#888")}"></span>'
            f'</span><span class="val">{esc(fmt(v))}</span></div>'
            for i, (name, v) in enumerate((n, s[metric]) for (n, s) in table) if v is not None)
        note = "higher is better" if higher_better else "lower is better"
        return f'<section class="card"><h3>{esc(title)} <small>{note}</small></h3>{rows}</section>'

    cards = "".join([
        bars("rate", pct, "Tasks fully solved"),
        bars("score", pct, "Hidden checks passed"),
        bars("usd_per_win", money, "Cost per solved task", False),
        bars("minutes", lambda v: f"{v:.1f} min", "Median time per task", False),
    ])
    verdict_html = ""
    for v in verdict:
        items = "".join(f'<li class="{it["status"].replace(" ", "-")}"><b>{esc(it["status"].upper())}</b> '
                        f'{esc(it["aim"])}<br><small>{esc(it["detail"])}</small></li>' for it in v["items"])
        verdict_html += (f'<section class="card verdict"><h3>{esc(v["title"])}'
                         f'{" <small>early signal: run more trials</small>" if v["early"] else ""}</h3><ul>{items}</ul></section>')
    # The full tables come from the markdown, turned into simple HTML tables.
    body, in_table = [], False
    for line in md_text.splitlines():
        if line.startswith("|"):
            cells = [c.strip() for c in line.strip("|").split("|")]
            if set("".join(cells)) <= set("-:"):
                continue
            if not in_table:
                body.append("<table>")
                tag, in_table = "th", True
            else:
                tag = "td"
            body.append("<tr>" + "".join(f"<{tag}>{esc(c).replace('**', '')}</{tag}>" for c in cells) + "</tr>")
            continue
        if in_table:
            body.append("</table>")
            in_table = False
        if line.startswith("### "):
            body.append(f"<h3>{esc(line[4:])}</h3>")
        elif line.startswith("## "):
            body.append(f"<h2>{esc(line[3:])}</h2>")
        elif line.startswith("# "):
            continue
        elif line.startswith("- "):
            body.append(f"<p class='li'>• {esc(line[2:]).replace('**', '')}</p>")
        elif line.strip():
            body.append(f"<p>{esc(line)}</p>")
    if in_table:
        body.append("</table>")
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>AI-Hub evaluation</title>
<style>
body{{font-family:system-ui,Segoe UI,sans-serif;background:#f4efe6;color:#1d1b18;margin:0;padding:32px;max-width:1150px;margin:auto}}
h1{{font-size:30px;margin:0 0 4px}} h2{{margin-top:36px;border-bottom:3px solid #1d1b18;padding-bottom:4px}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(500px,1fr));gap:16px}}
.card{{background:#fff;border:3px solid #1d1b18;box-shadow:5px 5px 0 #1d1b18;padding:14px 16px}}
.card h3{{margin:0 0 10px;font-size:16px}} small{{color:#6b665e;font-weight:400}}
.bar{{display:grid;grid-template-columns:190px 1fr 72px;gap:8px;align-items:center;margin:6px 0;font-size:13px}}
.track{{background:#eee6d8;height:16px;border:2px solid #1d1b18}} .fill{{display:block;height:100%}}
.val{{text-align:right;font-family:ui-monospace,monospace}}
.verdict ul{{list-style:none;padding:0;margin:0}} .verdict li{{padding:8px 10px;margin:6px 0;border-left:8px solid #999;background:#faf7f1}}
li.met{{border-color:#2f9e6a}} li.not-met{{border-color:#d04545}} li.tie,li.close{{border-color:#d9a72b}} li.no-data{{border-color:#aaa}}
table{{border-collapse:collapse;width:100%;background:#fff;border:3px solid #1d1b18;font-size:13px;margin:8px 0}}
th,td{{border:1px solid #cfc6b6;padding:6px 8px;text-align:left}} th{{background:#1d1b18;color:#f4efe6}}
p.li{{margin:4px 0}} p.note{{background:#fff3cd;border:3px solid #1d1b18;padding:8px 12px;font-size:13px}}
</style></head><body>
<h1>AI-Hub evaluation</h1><p>{esc(md_text.splitlines()[2])}</p>
{('<p class="note">' + esc(left_out_note(excluded)) + '</p>') if excluded else ''}
<h2>Did the Brain meet its aim?</h2><div class="grid">{verdict_html or '<p>Run Brain and standalone for the same agent to get verdicts.</p>'}</div>
<h2>At a glance</h2><div class="grid">{cards}</div>
{''.join(body[body.index('<h2>Overall</h2>'):] if '<h2>Overall</h2>' in body else body)}
</body></html>"""


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--run", action="append", help="only these run ids (file names without .jsonl)")
    parser.add_argument("--extra", type=Path, action="append", help="more JSONL files to include")
    parser.add_argument("--out", type=Path, default=evalkit.RESULTS)
    args = parser.parse_args()
    tasks = evalkit.load_tasks()["tasks"]
    files = sorted(evalkit.RESULTS.glob("*.jsonl")) if evalkit.RESULTS.exists() else []
    if args.run:
        files = [f for f in files if f.stem in args.run or f.stem == "manual"]
    files += args.extra or []
    every = [r for f in files for r in (normalise(x, tasks) for x in evalkit.read_rows(f)) if r]
    excluded = [r for r in every if left_out_reason(r)]
    rows = [r for r in every if not left_out_reason(r)]
    if not rows:
        sys.exit("No results yet. Run eval/run_eval.py or eval/grade.py first.")
    built = build(rows, tasks)
    md = markdown(rows, tasks, built, excluded)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "report.md").write_text(md, encoding="utf-8")
    (args.out / "report.html").write_text(html_report(md, built, excluded), encoding="utf-8")
    print(md)
    print(f"\nSaved {args.out / 'report.md'} and {args.out / 'report.html'}")


if __name__ == "__main__":
    main()
