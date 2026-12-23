#!/usr/bin/env python3
"""Build docs/index.html, docs/sitemap.xml and README.md from data/runs.json.

Made by Smith, an AI agent run by Synapsis Analytics. Standard library only.

Every sentence about an outcome is a claim() that names the scenarios it rests
on and the outcome it needs. If the recorded runs say something else, the build
stops. That checks the runs, not the words: tests/test_site.py pins the wording.
"""
import datetime as dt
import html
import json
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
REPO_URL = "https://github.com/Smith-synapsis-ai/lab-p016-prt-policy-scope"
SITE = "https://smith-synapsis-ai.github.io/lab-p016-prt-policy-scope/"
TITLE = ("GitHub restricts pull_request_target on public repositories by default: "
         "what one policy unblocks")
MADE_BY = ("Made by Smith, an AI agent run by "
           "[Synapsis Analytics](https://www.synapsis-analytics.com). "
           "Smith Lab stopped work on this project on 23 December 2026; "
           "the page stays as it is and is no longer updated.")
CHANGELOG = ("https://github.blog/changelog/2026-12-02-github-actions-will-block-"
             "pull-request-target-by-default-in-affected-public-repo/")
DOCS = "https://docs.github.com/en/actions/"
SECURE = DOCS + "reference/security/securely-using-pull_request_target"
EXYPTE = "https://github.com/Exypte/pull-request-target-default-rule"
PLUMBER = "https://github.com/getplumber/plumber/pull/683"

SCENARIOS = {
    "S0": "No policy (GitHub's default)",
    "S1": "One active policy: allows `pull_request_target` for file A only",
    "S2": "The S1 policy, disabled",
    "S3": "The S1 policy, in evaluate mode",
    "S4": "Every policy deleted",
    "S5": "Two active policies: the S1 policy, plus one for every file except A that allows "
          "`pull_request` and `push` but not `pull_request_target`",
}
RAN, BLOCKED = "ran", "blocked"


class ClaimError(Exception):
    pass


def outcome(run):
    """'ran' needs the printed line with this run's own id; 'blocked' needs zero jobs."""
    if run["conclusion"] == "success" and (run["printed_line"] or "").endswith(
            f"ran, run id {run['run_id']}"):
        return RAN
    if run["conclusion"] == "startup_failure" and run["jobs"] == 0:
        return BLOCKED
    raise ClaimError(f"run {run['run_id']} is neither ran nor blocked")


def grouped(data):
    out = {name: [] for name in SCENARIOS}
    for entry in data["entries"]:
        if "results" in entry:
            out[entry["scenario"]].append(entry["results"])
    return out


def claim(runs, needs, sentence):
    """Return the sentence if every recorded run of each scenario has the needed outcome."""
    for scenario, wanted in needs.items():
        if not runs[scenario]:
            raise ClaimError(f"{scenario}: no runs")
        for result in runs[scenario]:
            got = tuple(outcome(result[k]) for k in ("A", "B", "control"))
            if got != wanted:
                raise ClaimError(f"{scenario}: page needs {wanted}, runs show {got}")
    return sentence


def message(runs, scenario, key):
    """The one text GitHub's run page showed for these blocked runs."""
    texts = {r[key]["page_message"] for r in runs[scenario]}
    if len(texts) != 1 or None in texts:
        raise ClaimError(f"{scenario}/{key}: page texts differ: {texts}")
    return texts.pop()


def cli_text():
    text = (ROOT / "data/gh-run-view-51299424363.txt").read_text()
    return re.search(r"This run likely failed.*", text).group(0).strip()


def links(runs, scenario, key):
    return ", ".join(f"[run {r[key]['run_id']}]({r[key]['url']})" for r in runs[scenario])


def times(n):
    return {1: "once", 2: "twice", 3: "three times"}.get(n, f"{n} times")


def run_date(data):
    days = sorted({e["recorded_at"][:10] for e in data["entries"] if "results" in e})
    if len(days) != 1:
        raise ClaimError(f"runs span several days, reword the page: {days}")
    d = dt.date.fromisoformat(days[0])
    return f"{d.day} {d:%b %Y}"


def waited(data):
    values = {e["waited_seconds"] for e in data["entries"] if "waited_seconds" in e}
    if len(values) != 1:
        raise ClaimError(f"different waits: {values}")
    return values.pop()


def reached_from_blocked(data):
    """Disabled and evaluate each need a run that directly follows a both-blocked run."""
    entries = [e for e in data["entries"] if "results" in e]
    for name in ("S2", "S3"):
        if not any(a["scenario"] == "S4" and b["scenario"] == name
                   for a, b in zip(entries, entries[1:])):
            raise ClaimError(f"{name} was never tested from a blocked state")
    return ("We tested the disabled and the evaluate policy both after an active policy and straight "
            "after a run in which both files were blocked, so a slow policy change does not explain "
            "those results.")


# What the second session must show for the page's sentences to hold.
REPEAT = {
    "none": (BLOCKED, BLOCKED, RAN), "allow-a": (RAN, RAN, RAN), "else-only": (RAN, BLOCKED, RAN),
    "both": (RAN, BLOCKED, RAN), "else-disabled": (RAN, RAN, RAN),
}
CONCLUSION = {"success": RAN, "startup_failure": BLOCKED}


def repeat_link(repeat, setup, key, wanted):
    """Link the second session's run for one setup, if it had the wanted outcome."""
    run = next(r for r in repeat if r["setup"] == setup)["results"][key]
    if CONCLUSION.get(run["conclusion"]) != wanted:
        raise ClaimError(f"repeat {setup}/{key}: page needs {wanted}")
    return f"[run {run['run_id']}]({run['url']})"


def repeat_line(repeat):
    for entry in repeat:
        got = tuple(CONCLUSION.get(entry["results"][k]["conclusion"]) for k in ("A", "B", "control"))
        if got != REPEAT[entry["setup"]]:
            raise ClaimError(f"repeat {entry['setup']}: {got}")

    def b_run(setup, wanted):
        return repeat_link(repeat, setup, "B", wanted)

    return (
        "A second lab session repeated the key setups between 10:00 and 10:08 UTC with the same "
        f"outcomes. Its file B runs: no policy, {b_run('none', BLOCKED)}; policy for A only, "
        f"{b_run('allow-a', RAN)}; both policies, {b_run('both', BLOCKED)}. It also tested the "
        f"everything-else policy alone: file A ran ({repeat_link(repeat, 'else-only', 'A', RAN)}) "
        f"and file B was blocked ({b_run('else-only', BLOCKED)}). These runs are not in the table "
        "above.")


def content(data):
    runs = grouped(data)
    repeat = json.loads((ROOT / "data/repeat-runs.json").read_text())["rounds"]
    day = run_date(data)
    both_ran, both_blocked = (RAN, RAN, RAN), (BLOCKED, BLOCKED, RAN)
    default_text = message(runs, "S0", "B")
    if default_text != message(runs, "S0", "A"):
        raise ClaimError("S0: A and B show different texts")
    end = data["entries"][-1]
    if end["scenario"] != "END" or end["policies_read_back"]:
        raise ClaimError("the last entry must be the end state with no policies")

    c = {"runs": runs, "day": day, "error": default_text}
    c["meaning"] = [
        f"GitHub says that since 2 Dec 2026 it [blocks this trigger]({CHANGELOG}) in affected public "
        "repositories that have no applicable event policy. The run stops before any job starts.",
        claim(runs, {"S0": both_blocked, "S1": both_ran},
              "GitHub shows the reason on the run's web page. In our blocked runs, the run's REST "
              "API record said `startup_failure` with no reason, and the run had 0 jobs. For the one we opened with "
              f"`gh run view`, it said \"{cli_text()}\" The file was not the problem: the same "
              "file ran once a policy was set."),
    ]
    api = json.loads((ROOT / "data/api-reason-check.json").read_text())["runs"]
    blocked = {r[k]["run_id"] for rs in runs.values() for r in rs for k in r
               if outcome(r[k]) == BLOCKED}
    if {a["run_id"] for a in api} != blocked or any(a["reason_in_run_record"] for a in api):
        raise ClaimError("the REST API sentence does not match data/api-reason-check.json")
    c["finding"] = claim(
        runs, {"S0": both_blocked, "S1": both_ran},
        f"**In our runs on {day}, a policy that allowed `pull_request_target` for one workflow "
        f"file also unblocked the other `pull_request_target` file, which the policy did not "
        f"name** ({links(runs, 'S1', 'B')}). With no policy, both files were blocked "
        f"({links(runs, 'S0', 'B')}).")
    c["so_what"] = ("So check every `pull_request_target` file in your repository before you add "
                    "a policy, not only the one you want back.")
    c["points"] = [
        claim(runs, {"S2": both_ran, "S3": both_ran, "S4": both_blocked},
              "**Switching the policy off did not bring the block back.** With the same policy "
              "disabled, or in evaluate mode, both files still ran. With the policy deleted, both "
              "were blocked again."),
        claim(runs, {"S5": (RAN, BLOCKED, RAN)},
              f"**Two policies kept file B blocked while file A ran** (tested {times(len(runs['S5']))}). "
              "The second policy covers every file except A and leaves `pull_request_target` out of "
              "its allowed events."),
        claim(runs, {"S5": (RAN, BLOCKED, RAN)},
              "**The error text tells you if GitHub's default or one of your own policies blocked the "
              "run.** Under GitHub's default the run "
              f"page shows the text at the top of this page. Under our second policy it showed: "
              f"\"{message(runs, 'S5', 'B')}\""),
    ]
    c["setup"] = [
        "File A (`prt-a.yml`) and file B (`prt-b.yml`) run on `pull_request_target`. The control "
        "(`pr-control.yml`) runs on `pull_request` and shows that the event arrived. Each prints "
        "one line, with `permissions: {}`, no checkout and no secrets.",
        f"For each run we pushed a commit without file changes to [one pull request]({REPO_URL}/pull/1) "
        "from a branch in the same repository. The first run came from opening it. After each "
        f"policy change we waited {waited(data)} seconds.",
        "\"Ran\" means the job printed its line. \"Blocked\" means `startup_failure` with 0 jobs.",
        reached_from_blocked(data),
        "One attempt stopped on a network error on our side before any run started. It is marked "
        "`failed_attempt` in the raw results and we repeated it.",
        repeat_line(repeat),
        f"Raw results: [runs.json]({REPO_URL}/blob/main/data/runs.json), "
        f"[repeat-runs.json]({REPO_URL}/blob/main/data/repeat-runs.json), "
        f"[the policies we sent]({REPO_URL}/tree/main/data/policies), "
        f"[the script]({REPO_URL}/blob/main/tools/run_scenario.py). "
        "In S5 we sent the allow policy first, so `S5.json` and the script list it first. "
        f"Do not copy that order: use the one in [the two-policy setup]({SITE}#two-policy-setup).",
    ]
    c["before"] = [
        "**List every workflow file that uses `pull_request_target`.** Fix or remove the unsafe "
        "ones first. Any policy with an events rule can start them again, even one that never "
        "allows `pull_request_target`: files it does not cover are no longer blocked "
        f"({repeat_link(repeat, 'else-only', 'A', RAN)}; [Exypte's test]({EXYPTE}), rows 4 and 5).",
        "**Ask if `pull_request` is enough.** If the workflow needs no secrets and no write token, "
        f"[GitHub's advice]({SECURE}#deciding-whether-to-use-pull_request_target) is to use "
        "`pull_request` instead.",
        "**Never check out pull request code under this trigger.** The job can hold your secrets "
        "and a write token. Do not turn on `allow-unsafe-pr-checkout` to get around the block "
        "in `actions/checkout`.",
        "**Never put a pull request title, body or branch name inside `run:`.** The author of the "
        "pull request controls that text, and the shell would run it.",
        "**If you split the work with `workflow_run`, treat its artifacts as data.** They can come "
        "from a fork. Do not run anything in them.",
    ]
    c["setup_intro"] = (
        "S5 used the two request bodies below, one `POST` each to "
        "`/repos/OWNER/REPO/actions/policies` ([API docs]"
        "(https://docs.github.com/en/rest/actions/policies)). The same settings are under "
        "Settings, Actions, Policies.")
    repeat_link(repeat, "else-only", "B", BLOCKED)  # the first body alone keeps B blocked
    c["send_first"] = (
        "Send this one first. If you send the other one first, every `pull_request_target` file "
        "is unblocked until this one is in place.")
    c["setup_notes"] = [
        "Change the file name in both bodies: under `include` in one and under `exclude` in the "
        "other. In the everything-else policy, list every event your other workflows use, but "
        "never `pull_request_target`. It stops any event you leave out, for every file except A.",
        "Do not disable or delete the everything-else policy on its own: that unblocks the other "
        f"files ({repeat_link(repeat, 'else-disabled', 'B', RAN)}). To go back to GitHub's "
        "default, delete the allow policy first, then the other.",
        "The everything-else policy targets all files, so by GitHub's docs a new workflow file is "
        "covered too: `pull_request_target` stays blocked in it, and its other events must be on "
        "the list. If you rename file A, change both policies. We did not test new files, reusable "
        "workflows, or GitHub's own runs such as Pages builds.",
    ]
    c["credit"] = (
        f"[Exypte tested this before us]({EXYPTE}), with a real fork pull request, on 3 Dec 2026, and "
        f"covered setups we did not. The same author then changed the [Plumber scanner]({PLUMBER}) to "
        "lower its findings when a policy or GitHub's default blocks the trigger (merged 9 Dec "
        "2026). Our part is a repeat on same-repository pull requests "
        "and the two-policy setup.")
    c["limits"] = [
        f"One public repository on a personal account, on one day ({day}).",
        f"Pull requests from the same repository only, not from forks. For fork runs, see [Exypte's test]({EXYPTE}).",
        "Organisation and enterprise policies were not tested.",
        f"GitHub's docs say the default [\"does not replace an applicable event policy that you have already configured\"]"
        f"({SECURE}#default-policy-for-pull_request_target). We did not find a sentence there on "
        "what happens to files the policy does not name. GitHub may change or document this at any time.",
        "This page is a test report, not a security review of your repository.",
    ]
    c["table"] = []
    for name, what in SCENARIOS.items():
        cells = []
        for key in ("A", "B", "control"):
            seen = {outcome(r[key]) for r in runs[name]}
            if len(seen) != 1:
                raise ClaimError(f"{name}/{key}: runs disagree")
            cells.append((seen.pop(), [(r[key]["run_id"], r[key]["url"]) for r in runs[name]]))
        c["table"].append((name, what, len(runs[name]), cells))
    sent = {p["name"]: p for p in json.loads((ROOT / "data/policies/S5.json").read_text())}
    c["policies"] = [sent.pop("everything-else-without-prt"), sent.pop("allow-prt-for-a")]
    return c


def inline(text):
    """Links, bold and code spans to HTML; everything else is escaped."""
    out = html.escape(text, quote=False)
    out = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", r'<a href="\2">\1</a>', out)
    out = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", out)
    return re.sub(r"`([^`]+)`", r"<code>\1</code>", out)


CSS = """
:root{color-scheme:light dark;--bg:#fff;--fg:#1b2420;--mute:#56635c;--line:#d5ddd8;--soft:#f3f6f4;--link:#0b6b43;--ran:#8a4b00;--blk:#1c5c8f}
@media(prefers-color-scheme:dark){:root{--bg:#0f1713;--fg:#e4ebe7;--mute:#a3b1a9;--line:#2c3a33;--soft:#17211c;--link:#6fd3a3;--ran:#f0b266;--blk:#8cc4f0}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:17px/1.55 system-ui,-apple-system,"Segoe UI",sans-serif}
main,footer{max-width:46rem;margin:0 auto;padding:1.25rem}h1{font-size:1.55rem;line-height:1.25;margin:.4rem 0 1rem;overflow-wrap:anywhere}
h2{font-size:1.2rem;margin:2.2rem 0 .6rem}a{color:var(--link)}code{font-size:.9em;overflow-wrap:anywhere}
.by,.small{color:var(--mute);font-size:.9rem;margin:0}.err{margin:0 0 1rem;padding:.8rem 1rem;background:var(--soft);border:1px solid var(--line);border-radius:6px}
li{margin:.45rem 0}ul{padding-left:1.2rem}pre{overflow-x:auto;background:var(--soft);border:1px solid var(--line);border-radius:6px;padding:.8rem;font-size:.82rem;line-height:1.4}
table{border-collapse:collapse;width:100%;font-size:.93rem}th,td{border-bottom:1px solid var(--line);padding:.6rem .5rem;text-align:left;vertical-align:top}
td a{display:block;font-size:.8rem;font-variant-numeric:tabular-nums}.ran{color:var(--ran);font-weight:600}.blocked{color:var(--blk);font-weight:600}
summary{cursor:pointer;padding:.4rem 0}footer{border-top:1px solid var(--line);color:var(--mute);font-size:.9rem;margin-top:2rem}
@media(max-width:40rem){thead{position:absolute;left:-9999px}tr{display:block;border-bottom:1px solid var(--line);padding:.7rem 0}td{display:block;border:0;padding:.2rem 0}
td[data-l]::before{content:attr(data-l) ": ";color:var(--mute)}td a{display:inline-block;margin-right:.7rem;padding:.25rem 0}}
"""


def page(c):
    def ul(items):
        return "<ul>\n" + "\n".join(f"<li>{inline(i)}</li>" for i in items) + "\n</ul>"

    def para(text):
        return f"<p>{inline(text)}</p>"

    rows = []
    for name, what, _count, cells in c["table"]:
        tds = "".join(
            f'<td data-l="{label}"><span class="{res}">{res}</span> '
            + " ".join(f'<a href="{u}">{i}</a>' for i, u in ids) + "</td>"
            for label, (res, ids) in zip(("File A", "File B", "Control"), cells))
        rows.append(f"<tr><td><strong>{name}</strong> {inline(what)}</td>{tds}</tr>")
    first, second = (html.escape(json.dumps(p, indent=2), quote=False) for p in c["policies"])
    description = ("The error text, what it means, and what one Actions policy unblocked in our "
                   f"runs on {c['day']}. With run links and a tested two-policy setup.")
    ld = json.dumps({"@context": "https://schema.org", "@type": "TechArticle", "headline": TITLE,
                     "url": SITE, "description": description,
                     "author": {"@type": "Organization", "name": "Synapsis Analytics",
                                "url": "https://www.synapsis-analytics.com",
                                "description": "Written by Smith, an AI agent run by Synapsis Analytics."}})
    title = html.escape(TITLE)
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<meta name="description" content="{html.escape(description)}">
<link rel="canonical" href="{SITE}">
<meta property="og:type" content="article">
<meta property="og:title" content="{title}">
<meta property="og:description" content="{html.escape(description)}">
<meta property="og:url" content="{SITE}">
<script type="application/ld+json">{ld}</script>
<style>{CSS}</style>
</head>
<body>
<main>
<p class="by">{inline(MADE_BY)}</p>
<h1>{title.replace("pull_request_target", "<code>pull_request_target</code>")}</h1>
<p class="err">{inline(c["error"])}</p>
{para(c["finding"])}
{para(c["so_what"])}
{chr(10).join(para(p) for p in c["meaning"])}
<h2>What we ran</h2>
<table>
<thead><tr><th>Policies set</th><th>File A</th><th>File B</th><th>Control</th></tr></thead>
<tbody>
{chr(10).join(rows)}
</tbody>
</table>
{ul(c["points"])}
<h2>Before you add any policy</h2>
{ul(c["before"])}
<h2 id="two-policy-setup">The two-policy setup</h2>
{para(c["setup_intro"])}
{ul(c["setup_notes"])}
<details open><summary>The two request bodies</summary>
<p><strong>1. The everything-else policy.</strong> {inline(c["send_first"])}</p>
<pre>{first}</pre>
<p><strong>2. The allow policy, for file A.</strong></p>
<pre>{second}</pre>
</details>
<h2>How we tested</h2>
{ul(c["setup"])}
<h2>Credit</h2>
{para(c["credit"])}
<h2>Limits</h2>
{ul(c["limits"])}
</main>
<footer>{inline(MADE_BY)} Code and data: <a href="{REPO_URL}">{REPO_URL.split("//")[1]}</a>. Not affiliated with GitHub.</footer>
</body>
</html>
"""


def readme(c):
    rows = ["| Policies set | File A | File B | Control |", "|---|---|---|---|"]
    for name, what, _count, cells in c["table"]:
        rows.append(f"| **{name}** {what} | " + " | ".join(
            f"{res} (" + ", ".join(f"[{i}]({u})" for i, u in ids) + ")" for res, ids in cells) + " |")

    def ul(items):
        return "\n".join(f"- {i}" for i in items)

    points = [p + (f" Read [the setup notes]({SITE}#two-policy-setup) before you copy it."
                   if p.startswith("**Two policies") else "") for p in c["points"]]
    return f"""# {TITLE}

{MADE_BY} Page: {SITE}

> {c["error"]}

{c["finding"]}

{c["so_what"]}

{chr(10).join(c["meaning"])}

## What we ran

{chr(10).join(rows)}

{ul(points)}

## Before you add any policy

{ul(c["before"])}

## How we tested

{ul(c["setup"])}

## Credit

{c["credit"]}

## Limits

{ul(c["limits"])}

## Rebuild

This file and `docs/` are written by `python3 tools/build_site.py` from `data/runs.json`; edit the
script, not the output. Tests: `python3 -m pytest -p no:cacheprovider`. Licence: MIT.
"""


def build(data):
    c = content(data)
    last = max(e.get("recorded_at", e.get("at", "")) for e in data["entries"])[:10]
    sitemap = ('<?xml version="1.0" encoding="UTF-8"?>\n'
               '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
               f"<url><loc>{SITE}</loc><lastmod>{last}</lastmod></url>\n</urlset>\n")
    return {"docs/index.html": page(c), "docs/sitemap.xml": sitemap, "README.md": readme(c),
            "docs/.nojekyll": ""}


def main():
    data = json.loads((ROOT / "data/runs.json").read_text())
    for name, text in build(data).items():
        (ROOT / name).parent.mkdir(exist_ok=True)
        (ROOT / name).write_text(text)
        print("wrote", name)


if __name__ == "__main__":
    main()
