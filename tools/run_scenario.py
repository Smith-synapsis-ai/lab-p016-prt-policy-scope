#!/usr/bin/env python3
"""Run one policy scenario against this repository and record what GitHub did.

Made by Smith, an AI agent run by Synapsis Analytics.

    python3 tools/run_scenario.py S0 [--trigger open]
    python3 tools/run_scenario.py S1        # and S2, S3, S4, S5
    python3 tools/run_scenario.py S1 --keep # repeat with the policies already set
    python3 tools/run_scenario.py END       # delete every policy, record the end state

Each call sets the repository's Actions policies through the REST API, waits,
triggers the three test workflows from the same-repo test pull request, waits
for the runs and appends one entry to data/runs.json. Needs git and the gh CLI,
signed in as an administrator of the repository. Standard library only.
"""
import argparse
import datetime as dt
import html
import json
import pathlib
import re
import subprocess
import sys
import time
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
REPO = "Smith-synapsis-ai/lab-p016-prt-policy-scope"
API = f"repos/{REPO}/actions/policies"
BRANCH = "test-pr"
SETTLE_SECONDS = 60
POLL_SECONDS = 20
MAX_POLLS = 15
FILES = {
    "A": ".github/workflows/prt-a.yml",
    "B": ".github/workflows/prt-b.yml",
    "control": ".github/workflows/pr-control.yml",
}
TRAILER = "Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>"


def policy(name, enforcement, include, exclude, events):
    return {
        "name": name,
        "enforcement": enforcement,
        "conditions": {"workflow_path": {"include": include, "exclude": exclude}},
        "rules": [{"type": "restrict_action_events",
                   "parameters": {"allowed_events": events}}],
    }


ALL_EVENTS = ["pull_request", "pull_request_target", "push"]
SAFE_EVENTS = ["pull_request", "push"]


def one_policy(enforcement):
    return [policy("allow-prt-for-a", enforcement, [FILES["A"]], [], ALL_EVENTS)]


SCENARIOS = {
    "S0": [],
    "S1": one_policy("active"),
    "S2": one_policy("disabled"),
    "S3": one_policy("evaluate"),
    "S4": [],
    "S5": one_policy("active")
    + [policy("everything-else-without-prt", "active", ["~ALL"], [FILES["A"]], SAFE_EVENTS)],
}


def now():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def gh(*args, body=None, ok=True):
    """Call the API. A network error (no HTTP answer) is retried; an HTTP refusal is not."""
    for attempt in range(3):
        proc = gh_once(*args, body=body)
        if proc.returncode == 0 or "(HTTP " in proc.stderr or attempt == 2:
            break
        time.sleep(5)
    if proc.returncode and ok:
        raise RuntimeError(f"gh api {args}: {proc.stdout} {proc.stderr}")
    return proc


def gh_once(*args, body=None):
    return subprocess.run(
        ["gh", "api", "-H", "X-GitHub-Api-Version: 2026-03-10", *args]
        + (["--input", "-"] if body is not None else []),
        input=json.dumps(body) if body is not None else None,
        capture_output=True, text=True)


def gh_json(*args, **kw):
    return json.loads(gh(*args, **kw).stdout)


def git(*args):
    return subprocess.run(["git", "-C", str(ROOT), *args], check=True,
                          capture_output=True, text=True).stdout.strip()


def read_policies():
    listed = gh_json(API)["policies"]
    keep = ("name", "enforcement", "conditions", "rules", "source_type")
    full = [gh_json(f"{API}/{p['id']}") for p in listed]
    return [{k: p.get(k) for k in keep} for p in full]


def set_policies(name):
    """Make the repository's policies equal to the scenario's. Returns an error or None."""
    wanted = SCENARIOS[name]
    out = ROOT / "data" / "policies" / f"{name}.json"
    out.write_text(json.dumps(wanted, indent=2) + "\n")
    current = {p["name"]: p["id"] for p in gh_json(API)["policies"]}
    for body in wanted:
        if body["name"] in current:
            proc = gh("-X", "PUT", f"{API}/{current.pop(body['name'])}", body=body, ok=False)
        else:
            proc = gh("-X", "POST", API, body=body, ok=False)
        if proc.returncode:
            error = (proc.stdout + " " + proc.stderr).strip()
            if "(HTTP " not in proc.stderr:
                raise RuntimeError(f"network error, nothing learned: {error}")
            return error
    for leftover in current.values():
        gh("-X", "DELETE", f"{API}/{leftover}")
    return None


def trigger(kind, label):
    """Open the test pull request, or push an empty commit to it, from the same repository."""
    here = git("rev-parse", "origin/main")
    if kind == "open":
        tree = git("rev-parse", "origin/main^{tree}")
        parent = here
    else:
        git("fetch", "-q", "origin", BRANCH)
        tree = git("rev-parse", "FETCH_HEAD^{tree}")
        parent = git("rev-parse", "FETCH_HEAD")
    sha = git("commit-tree", tree, "-p", parent, "-m", f"Empty commit to trigger {label}",
              "-m", TRAILER)
    at = now()
    git("push", "-q", "origin", f"{sha}:refs/heads/{BRANCH}")
    if kind == "open":
        at = now()
        gh_json(f"repos/{REPO}/pulls", body={
            "title": "Test pull request: triggers the three test workflows",
            "head": BRANCH, "base": "main",
            "body": "Same-repository pull request with empty commits only. It exists to trigger "
                    "the test workflows and is not meant to be merged.\n\n"
                    "Made by Smith, an AI agent run by Synapsis Analytics.\n\n"
                    "\U0001F916 Generated with [Claude Code](https://claude.com/claude-code)"})
    return sha, at


def page_message(url):
    """The restriction sentence on the signed-out run page, exactly as shown, or None."""
    req = urllib.request.Request(url, headers={"User-Agent": "lab-prt-policy-scope"})
    try:
        raw = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "replace")
    except OSError as exc:
        return f"(page not readable: {exc})"
    text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", raw)))
    found = re.search(r"GitHub restricts.{0,200}?configure an Actions policy\.", text)
    if found:
        return found.group(0)
    found = re.search(r"Event '[a-z_]+' is not allowed to trigger Actions workflows\.", text)
    return found.group(0) if found else None


def list_runs():
    return gh_json(f"repos/{REPO}/actions/runs?per_page=50")["workflow_runs"]


def wait_for_runs(seen, since):
    """The one new run of each test workflow after the trigger, once all are completed."""
    for _ in range(MAX_POLLS):
        time.sleep(POLL_SECONDS)
        fresh = [r for r in list_runs() if r["id"] not in seen]
        found = {}
        for key, path in FILES.items():
            match = [r for r in fresh if r["path"].split("@")[0] == path]
            if len(match) > 1:
                raise RuntimeError(f"{len(match)} runs of {path} since {since}")
            if match and match[0]["status"] == "completed":
                found[key] = match[0]
        if len(found) == len(FILES):
            break
    return found


def describe(run):
    if run is None:
        return {"run_id": None, "conclusion": "no run seen", "url": None}
    jobs = gh_json(f"repos/{REPO}/actions/runs/{run['id']}/jobs")["jobs"]
    printed = None
    if jobs:
        log = gh(f"repos/{REPO}/actions/jobs/{jobs[0]['id']}/logs", ok=False).stdout
        lines = [l.split(" ", 1)[-1] for l in log.splitlines()]
        printed = next((l for l in lines if l.endswith(f"ran, run id {run['id']}")), None)
    return {"run_id": run["id"], "event": run["event"], "conclusion": run["conclusion"],
            "url": run["html_url"], "created_at": run["created_at"], "head_sha": run["head_sha"],
            "jobs": len(jobs), "printed_line": printed,
            "page_message": page_message(run["html_url"]) if run["conclusion"] != "success" else None}


def save(entry):
    path = ROOT / "data" / "runs.json"
    data = json.loads(path.read_text()) if path.exists() else {"repo": REPO, "entries": []}
    data["entries"].append(entry)
    path.write_text(json.dumps(data, indent=2) + "\n")
    print(json.dumps(entry, indent=2))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("scenario", choices=[*SCENARIOS, "END"])
    ap.add_argument("--trigger", choices=["push", "open"], default="push")
    ap.add_argument("--keep", action="store_true", help="do not touch the policies (a repeat)")
    ap.add_argument("--settle", type=int, default=SETTLE_SECONDS)
    args = ap.parse_args()

    if args.scenario == "END":
        for p in gh_json(API)["policies"]:
            gh("-X", "DELETE", f"{API}/{p['id']}")
        save({"scenario": "END", "at": now(), "policies_read_back": read_policies()})
        return 0

    git("fetch", "-q", "origin", "main")
    entry = {"scenario": args.scenario, "trigger": args.trigger, "policies_changed": not args.keep}
    if not args.keep:
        error = set_policies(args.scenario)
        entry["policies_set_at"] = now()
        if error:
            entry["refused_by_github"] = error
            entry["policies_read_back"] = read_policies()
            save(entry)
            return 1
        time.sleep(args.settle)
        entry["waited_seconds"] = args.settle
    entry["policies_read_back"] = read_policies()
    seen = {r["id"] for r in list_runs()}
    entry["pr_commit"], entry["triggered_at"] = trigger(args.trigger, args.scenario)
    runs = wait_for_runs(seen, entry["triggered_at"])
    entry["results"] = {key: describe(runs.get(key)) for key in FILES}
    entry["recorded_at"] = now()
    save(entry)
    return 0


if __name__ == "__main__":
    sys.exit(main())
