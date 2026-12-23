#!/usr/bin/env python3
"""Does the REST API give the reason for a blocked run? Writes data/api-reason-check.json.

Made by Smith, an AI agent run by Synapsis Analytics. The repository objects inside a run
record are left out: they hold this repository's own description, which mentions policies.
"""
import json

from run_scenario import REPO, ROOT, gh_json, now

WORDS = ("restricts", "actions policy", "not allowed", "by default")


def main():
    data = json.loads((ROOT / "data/runs.json").read_text())
    out = []
    for entry in data["entries"]:
        for run in entry.get("results", {}).values():
            if run["conclusion"] == "success":
                continue
            record = gh_json(f"repos/{REPO}/actions/runs/{run['run_id']}")
            suite = record["check_suite_id"]
            checks = gh_json(f"repos/{REPO}/check-suites/{suite}/check-runs")["total_count"]
            text = json.dumps({k: v for k, v in record.items()
                               if k not in ("repository", "head_repository")}).lower()
            out.append({"run_id": run["run_id"], "conclusion": record["conclusion"],
                        "check_runs": checks,
                        "reason_in_run_record": any(w in text for w in WORDS)})
    (ROOT / "data/api-reason-check.json").write_text(json.dumps({
        "checked_at": now(),
        "what": "GET actions/runs/{id} (without the repository objects) and "
                "check-suites/{id}/check-runs for every blocked run",
        "words_searched": WORDS, "runs": out}, indent=2) + "\n")
    print(len(out), {(o["conclusion"], o["check_runs"], o["reason_in_run_record"]) for o in out})


if __name__ == "__main__":
    main()
