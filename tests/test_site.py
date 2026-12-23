"""The page says what the runs show, and the test workflows stay harmless."""
import copy
import html
import json
import pathlib
import re
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import build_site  # noqa: E402

DATA = json.loads((ROOT / "data/runs.json").read_text())
PAGE = (ROOT / "docs/index.html").read_text()
TEXT = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", PAGE)))
WORKFLOWS = sorted((ROOT / ".github/workflows").glob("*.yml"))

# Written by hand from the runs, not derived from build_site.
EXPECTED = {
    "S0": ("startup_failure", "startup_failure", "success"),
    "S1": ("success", "success", "success"),
    "S2": ("success", "success", "success"),
    "S3": ("success", "success", "success"),
    "S4": ("startup_failure", "startup_failure", "success"),
    "S5": ("success", "startup_failure", "success"),
}


def result_entries(data=DATA):
    return [e for e in data["entries"] if "results" in e]


@pytest.mark.parametrize("name", EXPECTED)
def test_every_recorded_run_has_the_outcome_the_page_states(name):
    found = [e for e in result_entries() if e["scenario"] == name]
    assert found
    for e in found:
        assert tuple(e["results"][k]["conclusion"] for k in ("A", "B", "control")) == EXPECTED[name]
        for run in e["results"].values():
            if run["conclusion"] == "success":
                assert run["printed_line"].endswith(str(run["run_id"]))
            else:
                assert run["jobs"] == 0


def test_s1_and_s5_ran_twice():
    names = [e["scenario"] for e in result_entries()]
    assert names.count("S1") >= 2 and names.count("S5") >= 2


def test_policies_in_force_match_the_scenario():
    for e in result_entries():
        sent = json.loads((ROOT / f"data/policies/{e['scenario']}.json").read_text())
        back = [{k: p[k] for k in ("name", "enforcement", "conditions", "rules")}
                for p in e["policies_read_back"]]
        key = lambda p: p["name"]  # noqa: E731
        assert sorted(back, key=key) == sorted(sent, key=key), e["scenario"]


def test_disabled_and_evaluate_were_reached_from_both_states():
    entries = result_entries()
    for name in ("S2", "S3"):
        before = [a["scenario"] for a, b in zip(entries, entries[1:]) if b["scenario"] == name]
        assert "S4" in before and "S1" in before


def test_every_run_is_linked_on_the_page():
    for e in result_entries():
        for run in e["results"].values():
            assert f'href="{run["url"]}"' in PAGE


def test_table_cells_match_the_data():
    for name, outcomes in EXPECTED.items():
        row = re.search(rf"<tr><td><strong>{name}</strong>.*?</tr>", PAGE, re.S).group(0)
        words = re.findall(r'<span class="(\w+)">(\w+)</span>', row)
        want = ["ran" if o == "success" else "blocked" for o in outcomes]
        assert [w[1] for w in words] == want and [w[0] for w in words] == want


@pytest.mark.parametrize("scenario,key", [
    ("S0", "A"), ("S0", "B"), ("S0", "control"), ("S1", "A"), ("S1", "B"), ("S1", "control"),
    ("S2", "A"), ("S2", "B"), ("S3", "A"), ("S3", "B"), ("S4", "A"), ("S4", "B"),
    ("S5", "A"), ("S5", "B"), ("S5", "control")])
def test_build_stops_when_a_run_says_otherwise(scenario, key):
    data = copy.deepcopy(DATA)
    entry = next(e for e in result_entries(data) if e["scenario"] == scenario)
    run = entry["results"][key]
    if run["conclusion"] == "success":
        run.update(conclusion="startup_failure", jobs=0, printed_line=None, page_message="x")
    else:
        run.update(conclusion="success", jobs=1, page_message=None,
                   printed_line=f"prt ran, run id {run['run_id']}")
    with pytest.raises(build_site.ClaimError):
        build_site.build(data)


def test_quoted_error_texts_are_the_recorded_ones():
    texts = {r["page_message"] for e in result_entries() for r in e["results"].values()
             if r["page_message"]}
    assert len(texts) == 2
    for text in texts:
        assert text.replace("`", "") in TEXT


def test_generated_files_are_current():
    for name, text in build_site.build(DATA).items():
        assert (ROOT / name).read_text() == text, f"run tools/build_site.py ({name})"


def test_end_state_is_the_default():
    assert DATA["entries"][-1]["scenario"] == "END"
    assert DATA["entries"][-1]["policies_read_back"] == []


def test_page_says_who_made_it_and_never_claims_to_be_first():
    for text in (TEXT, (ROOT / "README.md").read_text()):
        assert "Smith, an AI agent run by" in text
        assert "Exypte tested this before us" in text
        assert not re.search(r"\bwe (were|are|found|tested)\b[^.]{0,40}\bfirst\b", text, re.I)


def test_only_known_repositories_are_named():
    allowed = {"Smith-synapsis-ai/lab-p016-prt-policy-scope",
               "Exypte/pull-request-target-default-rule", "getplumber/plumber"}
    for text in (PAGE, (ROOT / "README.md").read_text()):
        assert set(re.findall(r"//github\.com/([\w.-]+/[\w-]+)", text)) <= allowed


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_workflows_are_harmless(path):
    text = path.read_text()
    assert re.search(r"^permissions: \{\}$", text, re.M)
    assert text.count("permissions:") == 1
    assert "timeout-minutes:" in text
    assert not re.search(r"^\s*(- )?uses:", text, re.M)
    assert "secrets." not in text
    assert "${{" not in text  # so no event field can reach a run: line


def test_the_three_test_workflows_use_the_expected_trigger():
    want = {"prt-a.yml": "pull_request_target", "prt-b.yml": "pull_request_target",
            "pr-control.yml": "pull_request"}
    for name, event in want.items():
        text = (ROOT / ".github/workflows" / name).read_text()
        assert re.search(rf"^on:\n  {event}:$", text, re.M)


# Word for word: claim() checks the runs, not the words, so the words are pinned here.
def plain(markdown):
    text = re.sub(r"\[([^\]]+)\]\([^)\s]+\)", r"\1", markdown)
    return re.sub(r"\s+", " ", text.replace("**", "").replace("`", ""))


README = plain((ROOT / "README.md").read_text())
BOTH = [
    # the main finding, the switched-off sentence, the two-policy sentence
    "In our runs on 23 Dec 2026, a policy that allowed pull_request_target for one workflow file "
    "also unblocked the other pull_request_target file, which the policy did not name (run "
    "51299870921, run 51299957860, run 51302944313). With no policy, both files were blocked (run "
    "51299426750, run 51299526018).",
    "Switching the policy off did not bring the block back. With the same policy disabled, or in "
    "evaluate mode, both files still ran. With the policy deleted, both were blocked again.",
    "Two policies kept file B blocked while file A ran (tested twice). The second policy covers "
    "every file except A and leaves pull_request_target out of its allowed events.",
    # safety and credit
    "Any policy with an events rule can start them again, even one that never allows "
    "pull_request_target: files it does not cover are no longer blocked (run 51304700520; Exypte's "
    "test, rows 4 and 5).",
    "GitHub says that since 2 Dec 2026 it blocks this trigger in affected public repositories that "
    "have no applicable event policy.",
    "The error text tells you if GitHub's default or one of your own policies blocked the run.",
    "In our blocked runs, the run's REST API record said startup_failure with no reason, and the "
    "run had 0 jobs.",
    "Do not turn on allow-unsafe-pr-checkout to get around the block in actions/checkout.",
    "The same author then changed the Plumber scanner to lower its findings when a policy or "
    "GitHub's default blocks the trigger (merged 9 Dec 2026).",
    "A second lab session repeated the key setups between 10:00 and 10:08 UTC with the same "
    "outcomes.",
    "It also tested the everything-else policy alone: file A ran (run 51304700520) and file B was "
    "blocked (run 51304703057).",
    "In S5 we sent the allow policy first, so S5.json and the script list it first. Do not copy "
    "that order: use the one in the two-policy setup.",
]
PAGE_ONLY = [
    "Send this one first. If you send the other one first, every pull_request_target file is "
    "unblocked until this one is in place.",
    "Change the file name in both bodies: under include in one and under exclude in the other. In "
    "the everything-else policy, list every event your other workflows use, but never "
    "pull_request_target. It stops any event you leave out, for every file except A.",
    "Do not disable or delete the everything-else policy on its own: that unblocks the other files "
    "(run 51305319500). To go back to GitHub's default, delete the allow policy first, then the "
    "other.",
    "The everything-else policy targets all files, so by GitHub's docs a new workflow file is "
    "covered too: pull_request_target stays blocked in it, and its other events must be on the "
    "list. If you rename file A, change both policies. We did not test new files, reusable "
    "workflows, or GitHub's own runs such as Pages builds.",
]


@pytest.mark.parametrize("sentence", BOTH, ids=lambda s: s[:40])
def test_wording_is_pinned_on_page_and_readme(sentence):
    assert sentence in TEXT and sentence in README


@pytest.mark.parametrize("sentence", PAGE_ONLY, ids=lambda s: s[:40])
def test_setup_wording_is_pinned(sentence):
    assert sentence in TEXT


def test_the_safe_policy_is_shown_first_with_its_warning():
    order = [PAGE.index(x) for x in ("Send this one first.", '"name": "everything-else-without-prt"',
                                     '"name": "allow-prt-for-a"')]
    assert order == sorted(order)
    first = PAGE.split("<pre>")[1].split("</pre>")[0]
    assert "pull_request_target" not in first


def test_readme_points_to_the_setup_notes():
    assert 'id="two-policy-setup"' in PAGE
    assert ("Read [the setup notes](https://smith-synapsis-ai.github.io/lab-p016-prt-policy-scope/"
            "#two-policy-setup) before you copy it.") in (ROOT / "README.md").read_text()


def test_second_session_outcomes():
    want = {"none": "bbr", "allow-a": "rrr", "else-only": "rbr", "both": "rbr", "else-disabled": "rrr"}
    letter = {"startup_failure": "b", "success": "r"}
    rounds = json.loads((ROOT / "data/repeat-runs.json").read_text())["rounds"]
    assert len(rounds) == 7
    for entry in rounds:
        got = "".join(letter[entry["results"][k]["conclusion"]] for k in ("A", "B", "control"))
        assert got == want[entry["setup"]]
