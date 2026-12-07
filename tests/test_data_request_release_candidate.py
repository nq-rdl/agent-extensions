"""The release candidate commit of a new approval (#608).

A write that makes a release record approved must name the release candidate as its commit. The release
skill reads the candidate with git show and never checks it out, so the candidate can be one of these
commits only:

- HEAD;
- the commit of the record's own existing tag;
- the tip of the current branch's upstream;
- the tip of the remote default branch: origin/HEAD, or origin/main when origin/HEAD is not set.

The commit must also be an ancestor of HEAD, or HEAD itself. The tip of any other remote-tracking branch is
refused with a message that names the branch, because a stale feature-branch tip can be an ancestor of HEAD
and would compare the claims with older reviews.

`release.sh candidate` applies this rule. It prints "ok <form>" (exit 0) or one "approved:" line (exit 4).

All fixtures are synthetic.
"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
RELEASE = REPO / "skills/data-request-setup/scripts/release.sh"


def env():
    e = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "SQLREVIEW_"))}
    e.update(GIT_AUTHOR_NAME="example", GIT_AUTHOR_EMAIL="example@example.org",
             GIT_COMMITTER_NAME="example", GIT_COMMITTER_EMAIL="example@example.org",
             GIT_CONFIG_NOSYSTEM="1", HOME=e.get("HOME", "/tmp"))
    return e


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True,
                          env=env()).stdout.strip()


@unittest.skipUnless(shutil.which("jq") and shutil.which("git"), "release.sh needs jq and git")
class Candidate(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.origin = base / "origin.git"
        git(base, "init", "-q", "--bare", "-b", "main", str(self.origin))
        seed = base / "seed"
        git(base, "init", "-q", "-b", "main", str(seed))
        self.commit_file(seed, "README.md", "one\n", "c1")
        git(seed, "remote", "add", "origin", str(self.origin))
        git(seed, "push", "-q", "origin", "main")
        self.root = base / "work"
        git(base, "clone", "-q", str(self.origin), str(self.root))
        (self.root / ".sqlreview").mkdir()
        self.c1 = git(self.root, "rev-parse", "HEAD")

    def commit_file(self, cwd, name, text, msg):
        (Path(cwd) / name).write_text(text)
        git(cwd, "add", name)
        git(cwd, "commit", "-q", "-m", msg)
        return git(cwd, "rev-parse", "HEAD")

    def commit(self, msg):
        return self.commit_file(self.root, f"{msg}.md", msg + "\n", msg)

    def candidate(self, commit, tag="v1.0.0", stdin=True):
        doc = {"status": "approved", "tag": tag, "commit": commit}
        if stdin:
            args, inp = ["candidate", "--stdin"], json.dumps(doc)
        else:
            path = self.root / ".sqlreview/releases" / tag / "release.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(doc))
            args, inp = ["candidate", str(path)], None
        e = env()
        e["SQLREVIEW_ROOT"] = str(self.root)
        return subprocess.run(["bash", str(RELEASE), *args], cwd=self.root, input=inp, text=True,
                              capture_output=True, env=e, timeout=60)

    def assert_ok(self, r, form):
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(r.stdout.strip(), f"ok {form}")

    def assert_refused(self, r, *parts):
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("approved: "), r.stdout)
        for part in parts:
            self.assertIn(part, r.stdout)

    # Accepted forms.

    def test_head_is_accepted(self):
        head = self.commit("c2")
        self.assert_ok(self.candidate(head), "head")
        self.assert_ok(self.candidate(head, stdin=False), "head")

    def test_the_commit_of_the_records_own_tag_is_accepted(self):
        c2 = self.commit("c2")
        git(self.root, "tag", "v1.0.0")
        self.commit("docs")
        self.assert_ok(self.candidate(c2), "tag")

    def test_the_upstream_tip_of_the_current_branch_is_accepted(self):
        git(self.root, "checkout", "-q", "-b", "feature")
        c2 = self.commit("c2")
        git(self.root, "push", "-q", "-u", "origin", "feature")
        self.commit("local")  # HEAD is one commit ahead of origin/feature
        self.assert_ok(self.candidate(c2), "upstream")

    def test_the_remote_default_branch_tip_from_origin_head_is_accepted(self):
        git(self.root, "checkout", "-q", "-b", "feature")
        self.commit("c2")  # no upstream for feature
        self.assertEqual(git(self.root, "symbolic-ref", "refs/remotes/origin/HEAD"), "refs/remotes/origin/main")
        self.assert_ok(self.candidate(self.c1), "default")

    def test_origin_main_is_the_default_when_origin_head_is_not_set(self):
        git(self.root, "symbolic-ref", "--delete", "refs/remotes/origin/HEAD")
        git(self.root, "checkout", "-q", "-b", "feature")
        self.commit("c2")
        self.assert_ok(self.candidate(self.c1), "default")

    def test_origin_head_takes_precedence_over_origin_main(self):
        # The remote default branch is develop. origin/main is then any other remote-tracking tip.
        git(self.root, "checkout", "-q", "-b", "develop")
        dev = self.commit("c2")
        git(self.root, "push", "-q", "origin", "develop")
        git(self.root, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/develop")
        self.commit("c3")
        self.assert_ok(self.candidate(dev), "default")
        self.assert_refused(self.candidate(self.c1), "origin/main")

    def test_head_wins_when_head_is_also_a_remote_tip(self):
        self.assert_ok(self.candidate(self.c1), "head")

    # Refused forms.

    def test_a_stale_feature_branch_tip_that_is_an_ancestor_of_head_is_refused(self):
        git(self.root, "checkout", "-q", "-b", "old-feature")
        stale = self.commit("c2")
        git(self.root, "push", "-q", "origin", "old-feature")
        git(self.root, "checkout", "-q", "main")
        git(self.root, "merge", "-q", "--ff-only", "old-feature")
        self.commit("c3")
        git(self.root, "push", "-q", "origin", "main")  # main is the upstream and the default, at HEAD
        self.commit("c4")  # HEAD ahead of origin/main
        self.assertEqual(subprocess.run(["git", "merge-base", "--is-ancestor", stale, "HEAD"],
                                        cwd=self.root).returncode, 0)
        r = self.candidate(stale)
        self.assert_refused(r, "origin/old-feature", "remote-tracking branch",
                            "upstream of the current branch", "remote default branch")

    def test_an_accepted_form_that_is_not_an_ancestor_of_head_is_refused(self):
        git(self.root, "checkout", "-q", "-b", "feature")
        self.commit("c2")
        git(self.root, "push", "-q", "-u", "origin", "feature")
        git(self.root, "reset", "-q", "--hard", self.c1)  # HEAD behind its upstream
        upstream = git(self.root, "rev-parse", "origin/feature")
        self.assert_refused(self.candidate(upstream), "not an ancestor of HEAD")

    def test_a_tag_commit_that_is_not_an_ancestor_of_head_is_refused(self):
        git(self.root, "checkout", "-q", "-b", "side")
        self.commit("side")
        git(self.root, "tag", "v1.0.0")
        tagged = git(self.root, "rev-parse", "HEAD")
        git(self.root, "checkout", "-q", "main")
        self.commit("c2")
        self.assert_refused(self.candidate(tagged), "not an ancestor of HEAD")

    def test_the_commit_of_another_tag_is_refused(self):
        c2 = self.commit("c2")
        git(self.root, "tag", "v0.9.0")
        self.commit("docs")
        self.assert_refused(self.candidate(c2), "release candidate")

    def test_an_older_commit_that_no_ref_names_is_refused(self):
        c2 = self.commit("c2")
        self.commit("c3")
        git(self.root, "push", "-q", "origin", "main")
        self.commit("c4")
        r = self.candidate(c2)
        self.assert_refused(r, "release candidate", git(self.root, "rev-parse", "HEAD"))
        self.assertNotIn("remote-tracking branch origin", r.stdout)

    def test_a_commit_that_is_not_in_this_clone_is_refused(self):
        self.assert_refused(self.candidate("f" * 40), "not a commit in this clone")

    def test_a_missing_or_malformed_commit_is_refused(self):
        for value in (None, "", "HEAD", "main", "zz" * 20, 7):
            with self.subTest(value=value):
                self.assert_refused(self.candidate(value), "commit")

    def test_a_detached_head_still_accepts_the_default_branch_tip(self):
        c2 = self.commit("c2")
        git(self.root, "checkout", "-q", "--detach", c2)
        self.commit("c3")
        self.assert_ok(self.candidate(self.c1), "default")

    def test_invalid_json_is_refused_without_echo(self):
        e = env()
        e["SQLREVIEW_ROOT"] = str(self.root)
        r = subprocess.run(["bash", str(RELEASE), "candidate", "--stdin"], cwd=self.root,
                           input="{not json ZZTEST-SECRET", text=True, capture_output=True, env=e, timeout=60)
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertNotIn("ZZTEST-SECRET", r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
