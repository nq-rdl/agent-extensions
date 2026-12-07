"""Version-aware run guidance: the extract runtime that a child actually selects (#541).

`release.sh runtime [REF]` reads one commit of a child and reports, without guessing:

* the layout: `packaged` (the rdl-extract runtime, scaffold v0.5.2 and later), `legacy` (the runner is
  `scripts/run_extract.py` in the child itself) or `unknown`;
* the template revision (`_commit`), `runtime_ref`, `framework_ref`, their manifest pins and the
  commits that `pixi.lock` records for them;
* the execution command, the implementation it runs and where to read that implementation;
* each run guarantee for the runtime actually selected. A new template with an older runtime does not
  gain the newer runtime's guarantees, such as the recorded-SQL binding;
* missing metadata, which it reports (exit 10) and never fills with the newest behaviour.

All fixtures are synthetic. The runner strips GIT_* and SQLREVIEW_* variables.
"""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SCRIPTS = REPO / "skills" / "data-request-setup" / "scripts"
RELEASE = SCRIPTS / "release.sh"
SCAFFOLD = "https://github.com/example-org/scaffold.git"
QB = "https://github.com/example-org/query-builder.git"
RT_COMMIT = "a" * 40
QB_COMMIT = "b" * 40
GUARANTEES = ("internal_extract_marker", "supplied_cohort_load", "supplied_step_handoff",
              "supplied_kinds", "recorded_sql_binding")


def clean_env():
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "SQLREVIEW_"))}
    env.pop("CLAUDE_PLUGIN_ROOT", None)
    return env


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True,
                          env=clean_env()).stdout.strip()


def answers(template="v0.5.11", runtime="v0.5.11", framework="v0.10.0"):
    lines = ["# Changes here will be overwritten by Copier; DO NOT EDIT"]
    if template is not None:
        lines.append(f"_commit: {template}")
    lines.append(f"_src_path: {SCAFFOLD}")
    if framework is not None:
        lines.append(f"framework_ref: {framework}")
    lines.append("project_slug: sample_cohort")
    if runtime is not None:
        lines.append(f"runtime_ref: {runtime}")
    return "\n".join(lines) + "\n"


def packaged_pyproject(runtime="v0.5.11", framework="v0.10.0"):
    return f"""[project]
name = "sample-cohort"

[tool.pixi.tasks]
test = {{ cmd = "python -m unittest", description = "tests" }}

[tool.pixi.feature.framework.pypi-dependencies]
query-builder = {{ git = "{QB}", rev = "{framework}", extras = ["harness"] }}

[tool.pixi.feature.extract.pypi-dependencies]
rdl-extract = {{ git = "{SCAFFOLD}", rev = "{runtime}", subdirectory = "packages/rdl-extract" }}

[tool.pixi.feature.extract.tasks]
extract = {{ cmd = "python -m rdl_extract", default-environment = "extract", description = "runner" }}

[tool.pixi.environments]
extract = ["extract"]
framework = ["extract", "framework"]
"""


def legacy_pyproject(framework="v0.5.0"):
    return f"""[project]
name = "sample-cohort"

[tool.pixi.tasks]
extract = {{ cmd = "python scripts/run_extract.py", description = "Batch SQL extract runner" }}

[tool.pixi.feature.framework.pypi-dependencies]
query-builder = {{ git = "{QB}", rev = "{framework}", extras = ["harness"] }}
"""


def lock_v6(runtime="v0.5.11", framework="v0.10.0"):
    out = ["version: 6", "environments:", "  default:", "    channels: []", "packages:"]
    if runtime is not None:
        out += [f"- pypi: git+{SCAFFOLD}?subdirectory=packages%2Frdl-extract&rev={runtime}#{RT_COMMIT}",
                "  name: rdl-extract", "  version: 0.5.11", "  requires_dist:", "  - polars"]
    if framework is not None:
        out += [f"- pypi: git+{QB}?rev={framework}#{QB_COMMIT}", "  name: query-builder", "  version: 0.10.0"]
    out += ["- conda: https://conda.anaconda.org/conda-forge/noarch/tzdata-2024a-h0c530f3_0.conda", "  name: tzdata"]
    return "\n".join(out) + "\n"


def lock_v5(framework="v0.5.0"):
    return f"""version: 5
packages:
- kind: pypi
  name: query-builder
  version: 0.5.0
  url: git+{QB}?rev={framework}#{QB_COMMIT}
  requires_dist:
  - pypika
- kind: conda
  name: tzdata
  url: https://conda.anaconda.org/conda-forge/noarch/tzdata-2024a-h0c530f3_0.conda
"""


SHIM = '"""Path and import shim (spec 017). The extract runner is the pinned rdl-extract runtime."""\n' \
       "from rdl_extract.runner import main  # noqa: F401\n"
LEGACY_RUNNER = '"""Batch SQL extract runner."""\nimport re\n\ndef main():\n    return 0\n'
COMPAT = json.dumps({"interface_level": 1, "consumes_runtime": True, "supported_templates": [],
                     "supported_runtimes": ["v0.5.5", "v0.5.6", "v0.5.8", "v0.5.9", "v0.5.10"],
                     "replaced_files": ["scripts/run_extract.py"]}, indent=2) + "\n"


class Child:
    def __init__(self, tmp, files):
        self.root = Path(tmp)
        git(self.root, "init", "-q", "-b", "main")
        git(self.root, "config", "user.email", "t@example.org")
        git(self.root, "config", "user.name", "t")
        self.write({"README.md": "# sample cohort\n", **files})
        self.commit("render")

    def write(self, files):
        for rel, text in files.items():
            p = self.root / rel
            if text is None:
                p.unlink()
                continue
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)

    def commit(self, msg):
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", msg)
        return git(self.root, "rev-parse", "HEAD")

    def runtime(self, *args):
        return subprocess.run(["bash", str(RELEASE), "runtime", *args], cwd=self.root, env=clean_env(),
                              capture_output=True, text=True, timeout=60)


def packaged_files(template="v0.5.11", runtime="v0.5.11", framework="v0.10.0"):
    return {".copier-answers.yml": answers(template, runtime, framework),
            "pyproject.toml": packaged_pyproject(runtime, framework),
            "pixi.lock": lock_v6(runtime, framework),
            "scripts/run_extract.py": SHIM,
            "scripts/scaffold_compat.json": COMPAT}


def legacy_files(template="v0.5.1", framework="v0.5.0", lock=None):
    return {".copier-answers.yml": answers(template, None, framework),
            "pyproject.toml": legacy_pyproject(framework),
            "pixi.lock": lock if lock is not None else lock_v5(framework),
            "scripts/run_extract.py": LEGACY_RUNNER}


class Base(unittest.TestCase):
    def child(self, files):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return Child(tmp.name, files)

    def report(self, child, *args, rc=0):
        r = child.runtime(*args)
        self.assertEqual(r.returncode, rc, r.stdout + r.stderr)
        return json.loads(r.stdout), r.stderr

    def states(self, out):
        return {name: out["guarantees"][name]["state"] for name in GUARANTEES}


class Packaged(Base):
    def test_reports_the_selected_runtime_template_and_framework(self):
        c = self.child(packaged_files())
        out, err = self.report(c)
        self.assertEqual(out["layout"], "packaged")
        self.assertEqual(out["status"], "complete")
        self.assertEqual(out["commit"], git(c.root, "rev-parse", "HEAD"))
        self.assertEqual(out["template"]["version"], "v0.5.11")
        self.assertEqual(out["template"]["source"], SCAFFOLD)
        self.assertEqual(out["runtime"]["ref"], "v0.5.11")
        self.assertEqual(out["runtime"]["pin"]["rev"], "v0.5.11")
        self.assertEqual(out["runtime"]["lock"]["commit"], RT_COMMIT)
        self.assertEqual(out["runtime"]["lock"]["subdirectory"], "packages/rdl-extract")
        self.assertEqual(out["runtime"]["version"], "v0.5.11")
        self.assertEqual(out["framework"]["ref"], "v0.10.0")
        self.assertEqual(out["framework"]["lock"]["commit"], QB_COMMIT)
        self.assertEqual(out["framework"]["version"], "v0.10.0")
        self.assertEqual(out["missing"], [])
        self.assertEqual(out["problems"], [])
        self.assertEqual(err, "")

    def test_names_the_command_the_implementation_and_its_source(self):
        out, _ = self.report(self.child(packaged_files()))
        ex = out["execution"]
        self.assertEqual(ex["task"], "python -m rdl_extract")
        self.assertEqual(ex["implementation"], "rdl_extract")
        self.assertEqual(ex["shim"], "scripts/run_extract.py")
        self.assertIn("pixi run extract --", ex["command"])
        self.assertIn("pixi run --environment framework extract --", ex["framework_command"])
        src = out["source"]
        self.assertEqual(src["repository"], SCAFFOLD)
        self.assertEqual(src["subdirectory"], "packages/rdl-extract")
        self.assertEqual(src["commit"], RT_COMMIT)
        self.assertEqual(src["compat"], "packages/rdl-extract/src/rdl_extract/compat.json")
        self.assertEqual(out["template"]["compat"]["supported_runtimes"][-1], "v0.5.10")

    def test_newest_runtime_has_every_guarantee(self):
        out, _ = self.report(self.child(packaged_files()))
        self.assertEqual(set(self.states(out).values()), {"yes"})
        self.assertIs(out["template_newer_than_runtime"], False)

    def test_template_newer_than_runtime_keeps_the_older_runtime_guarantees(self):
        out, _ = self.report(self.child(packaged_files(template="v0.5.11", runtime="v0.5.10")))
        self.assertEqual(out["status"], "complete")
        self.assertIs(out["template_newer_than_runtime"], True)
        self.assertEqual(out["runtime"]["version"], "v0.5.10")
        s = self.states(out)
        self.assertEqual(s["recorded_sql_binding"], "no")
        self.assertEqual(s["supplied_kinds"], "no")
        self.assertEqual(s["supplied_step_handoff"], "yes")
        self.assertEqual(s["internal_extract_marker"], "yes")
        self.assertIn("v0.5.11", out["guarantees"]["recorded_sql_binding"]["needs"])

    def test_an_old_framework_withholds_supplied_kinds(self):
        out, _ = self.report(self.child(packaged_files(framework="v0.9.0")))
        s = self.states(out)
        self.assertEqual(s["supplied_kinds"], "no")
        self.assertEqual(s["supplied_cohort_load"], "yes")
        self.assertEqual(s["recorded_sql_binding"], "yes")
        self.assertIn("v0.10.0", out["guarantees"]["supplied_kinds"]["needs"])

    def test_a_runtime_the_template_does_not_list_is_a_problem(self):
        out, err = self.report(self.child(packaged_files(runtime="v0.5.3")), rc=10)
        self.assertEqual(out["status"], "incomplete")
        self.assertTrue(any("v0.5.3" in p and "compat" in p for p in out["problems"]), out["problems"])
        self.assertIn("runtime note:", err)

    def test_a_runtime_at_a_commit_has_unknown_guarantees(self):
        commit = "c" * 40
        out, _ = self.report(self.child(packaged_files(runtime=commit)), rc=0)
        self.assertIsNone(out["runtime"]["version"])
        self.assertEqual(set(self.states(out).values()), {"unknown"})
        self.assertIn("commit", out["guarantees"]["recorded_sql_binding"]["why"])

    def test_pins_that_disagree_are_a_problem_and_nothing_is_assumed(self):
        files = packaged_files()
        files["pyproject.toml"] = packaged_pyproject(runtime="v0.5.10")
        out, err = self.report(self.child(files), rc=10)
        self.assertTrue(any("runtime" in p and "disagree" in p for p in out["problems"]), out["problems"])
        self.assertIsNone(out["runtime"]["version"])
        self.assertEqual(self.states(out)["recorded_sql_binding"], "unknown")
        self.assertIn("pin-check", err)

    def literal_pins(self, files):
        files["pyproject.toml"] = files["pyproject.toml"].replace('"', "'")
        return files

    def test_a_literal_string_pin_that_differs_disagrees(self):
        files = packaged_files()
        files["pyproject.toml"] = packaged_pyproject(runtime="v0.5.1")
        out, _ = self.report(self.child(self.literal_pins(files)), rc=10)
        self.assertTrue(any("runtime" in p and "disagree" in p for p in out["problems"]), out["problems"])
        self.assertIsNone(out["runtime"]["version"])
        self.assertEqual(set(self.states(out).values()), {"unknown"})

    def test_a_literal_string_pin_that_matches_agrees(self):
        out, _ = self.report(self.child(self.literal_pins(packaged_files())))
        self.assertEqual(out["runtime"]["version"], "v0.5.11")
        self.assertEqual(set(self.states(out).values()), {"yes"})

    def test_a_git_pin_with_no_revision_withholds_the_guarantees(self):
        files = packaged_files()
        files["pyproject.toml"] = files["pyproject.toml"].replace('rev = "v0.5.11", ', "")
        out, _ = self.report(self.child(files), rc=10)
        self.assertTrue(any("runtime" in p and "revision" in p for p in out["problems"]), out["problems"])
        self.assertIsNone(out["runtime"]["version"])
        self.assertEqual(set(self.states(out).values()), {"unknown"})

    def test_a_lock_entry_with_no_revision_withholds_the_guarantees(self):
        files = packaged_files()
        files["pixi.lock"] = files["pixi.lock"].replace("&rev=v0.5.11", "")
        out, _ = self.report(self.child(files), rc=10)
        self.assertTrue(any("runtime" in p and "revision" in p for p in out["problems"]), out["problems"])
        self.assertIsNone(out["runtime"]["version"])
        self.assertEqual(set(self.states(out).values()), {"unknown"})

    def test_a_framework_lock_entry_with_no_revision_withholds_the_framework_guarantees(self):
        files = packaged_files()
        files["pixi.lock"] = files["pixi.lock"].replace("?rev=v0.10.0", "")
        out, _ = self.report(self.child(files), rc=10)
        self.assertTrue(any("framework" in p and "revision" in p for p in out["problems"]), out["problems"])
        self.assertIsNone(out["framework"]["version"])
        self.assertEqual(self.states(out)["supplied_kinds"], "unknown")

    def test_two_different_pins_at_the_same_rev_disagree(self):
        files = packaged_files()
        files["pixi.toml"] = (
            '[feature.extract.pypi-dependencies]\n'
            'rdl-extract = { git = "https://github.com/example-org/other.git", rev = "v0.5.11", '
            'subdirectory = "packages/rdl-extract" }\n')
        out, err = self.report(self.child(files), rc=10)
        self.assertTrue(any("pins disagree" in p for p in out["problems"]), out["problems"])
        self.assertTrue(any("other.git" in p and "scaffold.git" in p for p in out["problems"]), out["problems"])
        self.assertIsNone(out["runtime"]["version"])
        self.assertEqual(self.states(out)["recorded_sql_binding"], "unknown")

    def test_a_tag_lock_entry_that_differs_from_the_pin_disagrees(self):
        files = packaged_files()
        files["pixi.lock"] = lock_v6().replace("&rev=v0.5.11#", "&tag=v0.5.10#")
        out, _ = self.report(self.child(files), rc=10)
        self.assertTrue(any("runtime pins disagree" in p for p in out["problems"]), out["problems"])
        self.assertIsNone(out["runtime"]["version"])

    def assertSourcesDisagree(self, files, word):
        out, _ = self.report(self.child(files), rc=10)
        self.assertEqual(out["status"], "incomplete")
        self.assertTrue(any("pins disagree" in p and "the sources differ" in p and word in p
                            for p in out["problems"]), out["problems"])
        self.assertIsNone(out[word]["version"])
        states = self.states(out)
        # A framework disagreement withholds only the guarantees that need a framework version.
        needing = GUARANTEES if word == "runtime" else GUARANTEES[1:4]
        self.assertEqual({states[name] for name in needing}, {"unknown"})

    def test_a_lock_entry_from_another_repository_disagrees_at_the_same_rev(self):
        files = packaged_files()
        files["pixi.lock"] = lock_v6().replace(f"git+{SCAFFOLD}?", "git+https://github.com/example-org/other.git?")
        self.assertSourcesDisagree(files, "runtime")

    def test_a_lock_entry_with_another_subdirectory_disagrees_at_the_same_rev(self):
        files = packaged_files()
        files["pixi.lock"] = lock_v6().replace("packages%2Frdl-extract", "packages%2Fother")
        self.assertSourcesDisagree(files, "runtime")

    def test_a_manifest_pin_with_another_subdirectory_disagrees_at_the_same_rev(self):
        files = packaged_files()
        files["pyproject.toml"] = packaged_pyproject().replace('subdirectory = "packages/rdl-extract"',
                                                               'subdirectory = "packages/other"')
        self.assertSourcesDisagree(files, "runtime")

    def test_a_framework_lock_entry_from_another_repository_disagrees(self):
        files = packaged_files()
        files["pixi.lock"] = lock_v6().replace(f"git+{QB}?", "git+https://github.com/example-org/other.git?")
        self.assertSourcesDisagree(files, "framework")

    def test_a_dot_git_suffix_or_case_difference_alone_still_agrees(self):
        files = packaged_files()
        files["pixi.lock"] = lock_v6().replace(f"git+{SCAFFOLD}?", "git+https://GitHub.com/example-org/scaffold/?")
        files["pyproject.toml"] = packaged_pyproject().replace(f'git = "{QB}"', f'git = "{QB[:-4]}"')
        out, _ = self.report(self.child(files))
        self.assertEqual(out["status"], "complete")
        self.assertEqual(out["runtime"]["version"], "v0.5.11")
        self.assertEqual(out["framework"]["version"], "v0.10.0")
        self.assertEqual(set(self.states(out).values()), {"yes"})

    def test_a_missing_subdirectory_on_both_sides_is_equal(self):
        files = packaged_files()
        files["pixi.lock"] = lock_v6().replace("subdirectory=packages%2Frdl-extract&", "")
        files["pyproject.toml"] = packaged_pyproject().replace(', subdirectory = "packages/rdl-extract"', "")
        out, _ = self.report(self.child(files))
        self.assertEqual(out["status"], "complete")

    def test_a_task_that_only_mentions_the_module_is_the_wrong_task(self):
        for cmd in ("python scripts/other.py --label rdl_extract", "python -m rdl_extract_other",
                    "echo rdl_extract", "python -m other rdl_extract"):
            files = packaged_files()
            files["pyproject.toml"] = files["pyproject.toml"].replace('cmd = "python -m rdl_extract"', f'cmd = "{cmd}"')
            with self.subTest(cmd=cmd):
                out, _ = self.report(self.child(files), rc=10)
                self.assertTrue(any("not the rdl_extract module" in p for p in out["problems"]), out["problems"])
                self.assertAllUnknown(out, "extract task")

    def test_each_real_rdl_extract_invocation_is_accepted(self):
        for cmd in ("python -m rdl_extract", "python3 -m rdl_extract --help", "  python  -m   rdl_extract",
                    "rdl-extract run", "rdl_extract"):
            files = packaged_files()
            files["pyproject.toml"] = files["pyproject.toml"].replace('cmd = "python -m rdl_extract"', f'cmd = "{cmd}"')
            with self.subTest(cmd=cmd):
                out, _ = self.report(self.child(files))
                self.assertEqual(out["status"], "complete")
                self.assertEqual(out["execution"]["implementation"], "rdl_extract")

    def test_reads_the_extract_task_from_a_table(self):
        files = packaged_files()
        files["pyproject.toml"] = files["pyproject.toml"].replace(
            'extract = { cmd = "python -m rdl_extract", default-environment = "extract", description = "runner" }',
            '\n[tool.pixi.feature.extract.tasks.extract]\ncmd = "python -m rdl_extract"\ndescription = "runner"')
        out, _ = self.report(self.child(files))
        self.assertEqual(out["execution"]["task"], "python -m rdl_extract")
        self.assertEqual(out["status"], "complete")

    def test_an_extract_task_that_is_not_a_string_is_a_problem(self):
        for task in ('\n[tool.pixi.tasks.extract]\ncmd = ["python", "-m", "rdl_extract"]\n',
                     '\n[tool.pixi.tasks]\nextract = { cmd = ["python", "-m", "rdl_extract"] }\n'):
            files = packaged_files()
            files["pyproject.toml"] = files["pyproject.toml"].replace(
                'extract = { cmd = "python -m rdl_extract", default-environment = "extract", description = "runner" }',
                "") + task
            with self.subTest(task=task):
                out, _ = self.report(self.child(files), rc=10)
                self.assertTrue(any("extract task is in a form this check cannot read" in p
                                    for p in out["problems"]), out["problems"])

    def assertAllUnknown(self, out, why):
        self.assertEqual(set(self.states(out).values()), {"unknown"})
        for name in GUARANTEES:
            self.assertIn(why, out["guarantees"][name]["why"])

    def test_a_task_that_does_not_run_the_module_leaves_every_guarantee_unknown(self):
        files = packaged_files()
        files["pyproject.toml"] = files["pyproject.toml"].replace(
            'cmd = "python -m rdl_extract"', 'cmd = "python scripts/other.py"')
        out, _ = self.report(self.child(files), rc=10)
        self.assertEqual(out["status"], "incomplete")
        self.assertTrue(any("not the rdl_extract module" in p for p in out["problems"]), out["problems"])
        self.assertAllUnknown(out, "extract task")

    def test_an_unreadable_task_leaves_every_guarantee_unknown(self):
        files = packaged_files()
        files["pyproject.toml"] = files["pyproject.toml"].replace(
            'extract = { cmd = "python -m rdl_extract", default-environment = "extract", description = "runner" }',
            'extract = { cmd = ["python", "-m", "rdl_extract"] }')
        out, _ = self.report(self.child(files), rc=10)
        self.assertAllUnknown(out, "extract task")

    def test_a_runtime_missing_from_the_compat_file_leaves_every_guarantee_unknown(self):
        out, _ = self.report(self.child(packaged_files(runtime="v0.5.3")), rc=10)
        self.assertEqual(out["status"], "incomplete")
        self.assertAllUnknown(out, "scaffold_compat.json")

    def test_more_than_one_extract_task_is_unknown(self):
        files = packaged_files()
        files["pyproject.toml"] = files["pyproject.toml"].replace(
            "[tool.pixi.tasks]\n", '[tool.pixi.tasks]\nextract = "python -m foo"\n', 1)
        out, _ = self.report(self.child(files), rc=10)
        self.assertTrue(any("more than one extract task is defined, so the selected one is unknown" in p
                            for p in out["problems"]), out["problems"])
        self.assertIsNone(out["execution"]["task"])
        self.assertNotIn("extract_task", out["missing"])
        self.assertAllUnknown(out, "more than one extract task")

    def test_a_header_with_a_trailing_comment_is_read(self):
        files = packaged_files()
        files["pyproject.toml"] = files["pyproject.toml"].replace(
            "[tool.pixi.feature.extract.tasks]\n", "[tool.pixi.feature.extract.tasks]  # runner tasks\n", 1)
        out, _ = self.report(self.child(files))
        self.assertEqual(out["execution"]["task"], "python -m rdl_extract")

    def test_a_packaged_child_with_no_extract_task_leaves_every_guarantee_unknown(self):
        files = packaged_files()
        files["pyproject.toml"] = files["pyproject.toml"].replace(
            'extract = { cmd = "python -m rdl_extract", default-environment = "extract", description = "runner" }', "")
        out, _ = self.report(self.child(files), rc=10)
        self.assertEqual(out["layout"], "packaged")
        self.assertIn("extract_task", out["missing"])
        self.assertAllUnknown(out, "no extract task")

    def test_identical_extract_tasks_count_as_one(self):
        files = packaged_files()
        files["pyproject.toml"] = files["pyproject.toml"].replace(
            "[tool.pixi.tasks]\n", '[tool.pixi.tasks]\nextract = "python -m rdl_extract"\n', 1)
        out, _ = self.report(self.child(files))
        self.assertEqual(out["execution"]["task"], "python -m rdl_extract")
        self.assertEqual(out["status"], "complete")

    def test_reads_the_committed_ref_not_the_work_tree(self):
        c = self.child(packaged_files(runtime="v0.5.10"))
        old = git(c.root, "rev-parse", "HEAD")
        c.write(packaged_files())
        c.commit("runtime bump")
        c.write({".copier-answers.yml": answers(runtime="v0.5.9")})
        out, _ = self.report(c)
        self.assertEqual(out["runtime"]["ref"], "v0.5.11")
        out, _ = self.report(c, old)
        self.assertEqual(out["runtime"]["ref"], "v0.5.10")
        self.assertEqual(out["commit"], old)

    def test_needs_no_sqlreview_directory(self):
        c = self.child(packaged_files())
        self.assertFalse((c.root / ".sqlreview").exists())
        self.report(c)


class Legacy(Base):
    def test_reports_the_child_runner_as_the_implementation(self):
        c = self.child(legacy_files())
        out, _ = self.report(c)
        self.assertEqual(out["layout"], "legacy")
        self.assertEqual(out["status"], "complete")
        self.assertEqual(out["execution"]["task"], "python scripts/run_extract.py")
        self.assertEqual(out["execution"]["implementation"], "scripts/run_extract.py")
        self.assertIsNone(out["execution"]["shim"])
        self.assertIsNone(out["execution"]["framework_command"])
        self.assertEqual(out["source"], {"path": "scripts/run_extract.py", "commit": git(c.root, "rev-parse", "HEAD")})
        self.assertIsNone(out["runtime"]["ref"])
        self.assertEqual(out["framework"]["lock"]["commit"], QB_COMMIT)
        self.assertEqual(out["framework"]["version"], "v0.5.0")

    def test_a_legacy_runner_has_no_packaged_guarantee(self):
        out, _ = self.report(self.child(legacy_files()))
        self.assertEqual(set(self.states(out).values()), {"no"})
        self.assertIsNone(out["template_newer_than_runtime"])

    def test_reads_a_version_6_lock_too(self):
        out, _ = self.report(self.child(legacy_files(lock=lock_v6(runtime=None, framework="v0.5.0"))))
        self.assertEqual(out["framework"]["lock"]["rev"], "v0.5.0")

    def test_a_legacy_layout_at_a_packaged_template_version_is_a_problem(self):
        out, _ = self.report(self.child(legacy_files(template="v0.5.11")), rc=10)
        self.assertTrue(any("v0.5.11" in p for p in out["problems"]), out["problems"])
        self.assertEqual(set(self.states(out).values()), {"unknown"})

    def test_a_legacy_template_that_is_not_a_release_tag_is_a_problem(self):
        out, err = self.report(self.child(legacy_files(template="v0.5.1-3-gabc1234")), rc=10)
        self.assertEqual(out["status"], "incomplete")
        self.assertTrue(any("not a release tag" in p for p in out["problems"]), out["problems"])
        self.assertEqual(set(self.states(out).values()), {"unknown"})


class Missing(Base):
    def test_no_answers_file_is_reported_not_guessed(self):
        files = packaged_files()
        files[".copier-answers.yml"] = None
        c = self.child({k: v for k, v in files.items() if v is not None})
        out, err = self.report(c, rc=10)
        self.assertEqual(out["status"], "incomplete")
        for key in ("template_version", "runtime_ref", "framework_ref"):
            self.assertIn(key, out["missing"])
        self.assertIsNone(out["template"]["version"])
        self.assertIsNone(out["template_newer_than_runtime"])
        self.assertIn("runtime note: missing template_version", err)

    def test_no_lock_leaves_the_installed_runtime_unknown(self):
        files = packaged_files()
        del files["pixi.lock"]
        out, _ = self.report(self.child(files), rc=10)
        self.assertIn("runtime_lock", out["missing"])
        self.assertIn("framework_lock", out["missing"])
        self.assertIsNone(out["source"]["commit"])
        self.assertEqual(set(self.states(out).values()), {"unknown"})
        for name in GUARANTEES:
            self.assertIn("pin or lock is missing", out["guarantees"][name]["why"])

    def test_a_missing_framework_lock_leaves_the_framework_guarantees_unknown(self):
        files = packaged_files()
        files["pixi.lock"] = lock_v6(framework=None)
        out, _ = self.report(self.child(files), rc=10)
        s = self.states(out)
        self.assertEqual(s["supplied_cohort_load"], "unknown")
        self.assertEqual(s["supplied_kinds"], "unknown")
        self.assertEqual(s["recorded_sql_binding"], "yes")
        self.assertEqual(s["internal_extract_marker"], "yes")

    def test_no_runner_at_all_is_an_unknown_layout(self):
        out, err = self.report(self.child({"pyproject.toml": "[project]\nname = \"x\"\n"}), rc=10)
        self.assertEqual(out["layout"], "unknown")
        self.assertIn("extract_task", out["missing"])
        self.assertEqual(set(self.states(out).values()), {"unknown"})
        self.assertIsNone(out["execution"]["command"])

    def test_an_unknown_ref_is_an_error(self):
        r = self.child(packaged_files()).runtime("no-such-ref")
        self.assertEqual(r.returncode, 2, r.stderr)

    def test_outside_a_git_repository_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = subprocess.run(["bash", str(RELEASE), "runtime"], cwd=tmp, env=clean_env(), capture_output=True,
                               text=True, timeout=60)
        self.assertEqual(r.returncode, 2, r.stderr)

    def test_help_documents_the_command(self):
        r = subprocess.run(["bash", str(RELEASE), "--help"], capture_output=True, text=True, env=clean_env())
        self.assertIn("runtime [REF]", r.stdout)
        self.assertIn("recorded_sql_binding", r.stdout)


TREES = (("skills", "data-request-"), ("plugins/data-request/skills", ""),
         ("dist/codex/plugins/data-request/skills", ""))
# The guidance that tells an engineer or operator how a run happens, and what each must name (#541).
GUIDANCE = {
    "guardrails/references/operator-handover.rst": (
        "release.sh\" runtime <head commit>", "Check the selected runtime first", "template.version",
        "execution.framework_command", "guarantees.recorded_sql_binding.state", "Do not fill a gap with the newest behaviour",
        "pixi run pin-check", "compat.json"),
    "guardrails/references/release.rst": ("guarantees.internal_extract_marker.state", "v0.5.1 and", "``unknown``: do not use"),
    "guardrails/SKILL.md": ("release.sh\" runtime", "`guarantees.internal_extract_marker.state` is `yes`"),
    "guardrails/references/delivery.rst": ("release.sh runtime", "packages/rdl-extract/src/rdl_extract/runner.py",
                                           "only a shim"),
    "guardrails/references/library.rst": ("release.sh runtime",),
    "setup/references/scaffold-render.rst": ("release.sh runtime", "layout: packaged", "runtime.version"),
    "draft/SKILL.md": ("guarantees.recorded_sql_binding.state` is `yes`", "do not tell the operator that the run is bound"),
    "triage/references/handoff.rst": ("release.sh\" runtime \"<run commit>\"", "guarantees.recorded_sql_binding.state`` is ``yes``"),
    "release/SKILL.md": ("release.sh\" runtime \"<run commit>\"", "name each missing fact"),
}
# Obsolete runner statements that the packaged runtime replaced.
OBSOLETE = ("PR #247, open and unreleased", "Every released runner (scaffold v0.5.0 and earlier)",
            "blob/main/template/scripts/run_extract.py", "Check the scaffold version first",
            "released scaffold runners (v0.5.0 and earlier)")


class Guidance(unittest.TestCase):
    def read(self, tree, prefix, rel):
        return (REPO / tree / (prefix + rel)).read_text()

    def test_run_guidance_reads_the_selected_runtime(self):
        for tree, prefix in TREES:
            for rel, phrases in GUIDANCE.items():
                text = " ".join(self.read(tree, prefix, rel).split())
                for phrase in phrases:
                    with self.subTest(tree=tree, file=rel, phrase=phrase):
                        self.assertIn(phrase, text)

    def test_obsolete_runner_statements_are_gone(self):
        for tree, prefix in TREES:
            for path in (REPO / tree).rglob("*"):
                if not path.is_file() or path.suffix not in (".md", ".rst"):
                    continue
                if prefix and not path.relative_to(REPO / tree).parts[0].startswith(prefix):
                    continue
                text = " ".join(path.read_text().split())
                for phrase in OBSOLETE:
                    with self.subTest(path=str(path.relative_to(REPO)), phrase=phrase):
                        self.assertNotIn(phrase, text)


if __name__ == "__main__":
    unittest.main()
