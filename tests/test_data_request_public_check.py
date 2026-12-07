"""A public draft is checked for request provenance before it is filed (#527).

`sqlreview.sh public-check DRAFT` reads a local issue or comment draft. It reports each line that holds a
generic provenance form (an enquiry or approval number, a link outside the owning libraries, a request file
reference, a ledger id or a confirmer). It also reads the private references of the project it runs in: the
request answers, the git remote, and the confirmers in `.sqlreview/`. It reports a draft line that holds one of
those by its source name, never by its value. The check needs no `.sqlreview/` project.

All private references here are synthetic.
"""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SQLREVIEW = REPO / "skills" / "data-request-setup" / "scripts" / "sqlreview.sh"
FIXTURES = REPO / "tests" / "fixtures" / "public-lift-drafts"

REQUEST = "THHSRDLENQ-99186"
APPROVAL = "THHSAQUIRE-8675309"
SLUG = "zztest-extract-example"
TITLE = "ZZTEST example study"
REQUESTOR = "ZZTEST Requestor"
EMAIL = "jane.smith@example.org"
REMOTE = "https://github.com/example-org/zztest-request-repo.git"
CONFIRMER = "zztest-confirmer"
VALUES = (REQUEST, APPROVAL, SLUG, TITLE, REQUESTOR, EMAIL, "example-org/zztest-request-repo",
          "zztest-request-repo", CONFIRMER, "99186", "THHSRDLENQ-042")
ANSWERS = f"""# Changes here will be overwritten by Copier
_commit: v0.5.11
_src_path: https://github.com/example-org/scaffold.git
request_id: {REQUEST}
approval_number: '{APPROVAL}'
project_slug: {SLUG}
short_title: "{TITLE}"
requestor_name: {REQUESTOR}
requestor_email: {EMAIL}
use_query_builder: 'yes'
framework_ref: v0.10.0
"""


def clean_env():
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "SQLREVIEW_"))}
    env.pop("CLAUDE_PLUGIN_ROOT", None)
    return env


def git(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True, env=clean_env())


class Project:
    def __init__(self, tmp, answers=True, remote=True, review=True, answers_text=None, newline=None):
        self.root = Path(tmp)
        git(self.root, "init", "-q", "-b", "main")
        if remote:
            git(self.root, "remote", "add", "origin", REMOTE)
        if answers:
            (self.root / ".copier-answers.yml").write_bytes((answers_text or ANSWERS).encode())
        if review:
            d = self.root / ".sqlreview" / "reviews" / "sql__v1__x"
            d.mkdir(parents=True)
            (d / "scope.json").write_text(json.dumps({"assumptions": [
                {"id": "A-1", "status": "confirmed", "confirmed_by": CONFIRMER, "confirmed_at": "2026-12-01"}]}))

    def run(self, *args, stdin=None):
        return subprocess.run(["bash", str(SQLREVIEW), "public-check", *args], cwd=self.root, env=clean_env(),
                              capture_output=True, text=True, timeout=30, input=stdin)

    def draft(self, text, name="draft.md"):
        (self.root / name).write_text(text)
        return name


class Base(unittest.TestCase):
    def project(self, **kw):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return Project(tmp.name, **kw)

    def check(self, p, *args, rc=0, stdin=None):
        r = p.run(*args, stdin=stdin)
        self.assertEqual(r.returncode, rc, r.stdout + r.stderr)
        for value in VALUES:
            self.assertNotIn(value.lower(), (r.stdout + r.stderr).lower(), "a private value was echoed")
        return json.loads(r.stdout), r.stderr

    def classes(self, out):
        return {h["class"] for h in out["hits"]}


class PrivateReferences(Base):
    def test_each_private_reference_is_found_by_source_never_by_value(self):
        cases = {
            "request_id": f"Title: {REQUEST} needs a unit",
            "request_number": "Seen first in the 99186 extract.",
            "approval_number": f"Approved under {APPROVAL}.",
            "project_slug": f"Branch {SLUG} has the workaround.",
            "short_title": f"Raised for the {TITLE.lower()}.",
            "requestor_name": f"{REQUESTOR} asked for it.",
            "requestor_email": f"Contact {EMAIL}.",
            "git_remote": "See example-org/zztest-request-repo for the SQL.",
            "git_remote_name": "The zztest-request-repo pipeline hand-builds it.",
            "confirmer": f"Agreed with {CONFIRMER} on Monday.",
        }
        p = self.project()
        for source, text in cases.items():
            with self.subTest(source):
                out, err = self.check(p, p.draft(text), rc=10)
                self.assertIn(source, {h.get("source") for h in out["hits"]})
                self.assertIn("public-check hit:", err)
                self.assertTrue(all(isinstance(h["line"], int) for h in out["hits"]))

    def test_the_sources_read_are_listed_by_name(self):
        out, _ = self.check(self.project(), "--stdin", stdin="A reusable need.\n")
        self.assertEqual(out["status"], "clean")
        self.assertLessEqual({"request_id", "approval_number", "git_remote", "confirmer"}, set(out["sources"]))

    def test_a_private_reference_in_a_url_or_code_span_counts(self):
        p = self.project()
        out, _ = self.check(p, p.draft("Run `zztest-request-repo/sql` first.\n"
                                       "https://example.org/zztest-extract-example/hand-off\n"), rc=10)
        self.assertEqual(sorted(h["line"] for h in out["hits"] if h.get("source")), [1, 2])

    def test_the_owning_library_remote_is_not_a_private_reference(self):
        p = self.project(remote=False)
        git(p.root, "remote", "add", "origin", "https://github.com/nq-rdl/query-builder.git")
        out, _ = self.check(p, p.draft("See https://github.com/nq-rdl/query-builder/issues/1 for query-builder.\n"))
        self.assertEqual(out["hits"], [])

    def test_outside_a_project_it_checks_the_generic_forms_and_says_so(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        d = Path(tmp.name)
        (d / "draft.md").write_text("A reusable need.\n")
        r = subprocess.run(["bash", str(SQLREVIEW), "public-check", "draft.md"], cwd=d, env=clean_env(),
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual(out["sources"], [])
        self.assertIn("no project", r.stderr)


class Findings(Base):
    def hits(self, p, text, rc=10, **kw):
        return self.check(p, p.draft(text), rc=rc, **kw)[0]["hits"]

    def test_a_three_digit_request_number_is_checked_in_digits_mode_only(self):
        p = self.project(answers_text="request_id: THHSRDLENQ-042\nshort_title: ZZT\n", remote=False, review=False)
        out, _ = self.check(p, p.draft("Seen first in the 042 extract.\n"), rc=10)
        self.assertEqual([(h["line"], h.get("source")) for h in out["hits"]], [(1, "request_number")])
        self.assertEqual(self.hits(p, "the 1042 rows\nthe 0420 rows\nZZT in text\n", rc=0), [])

    def test_versioned_request_directories_are_request_files(self):
        p = self.project(answers=False, remote=False, review=False)
        for text in ("sql/v1/a.sql", "sql/v1.2/a.sql", "sql/v2-1/a.sql"):
            with self.subTest(text):
                self.assertEqual({h["class"] for h in self.hits(p, text + "\n")}, {"request-file-reference"})

    def test_generic_classes_ignore_case(self):
        p = self.project(answers=False, remote=False, review=False)
        cases = {
            "enquiry-or-approval-number": "thhsrdlenq-90210",
            "request-file-reference": "Sql/V1/x.sql",
            "ledger-id": "lift-3",
            "non-library-link": "HTTPS://GitHub.com/example-org/x",
        }
        for cls, text in cases.items():
            with self.subTest(text):
                self.assertIn(cls, {h["class"] for h in self.hits(p, text + "\n")})
        for text in ("github.com/example-org/x", "git@github.com:example-org/x.git"):
            with self.subTest(text):
                self.assertEqual({h["class"] for h in self.hits(p, f"See {text} now\n")}, {"non-library-link"})
        for text in ("https://github.com/NQ-RDL/query-builder/issues/1", "github.com/Nq-Rdl/Agent-Extensions/x",
                     "git@github.com:nq-rdl/data-analysis-scaffold.git"):
            with self.subTest(text):
                self.assertEqual(self.hits(p, text + "\n", rc=0), [])

    def test_the_owning_library_remote_is_matched_ignoring_case(self):
        p = self.project(remote=False)
        git(p.root, "remote", "add", "origin", "https://github.com/NQ-RDL/query-builder.git")
        self.assertEqual(self.hits(p, "The query-builder library has it.\n", rc=0), [])

    def test_ssh_and_port_remotes_are_private_references(self):
        for remote in ("git@github.com:example-org/zztest-request-repo.git",
                       "ssh://git@github.com:22/example-org/zztest-request-repo.git"):
            with self.subTest(remote):
                p = self.project(remote=False)
                git(p.root, "remote", "add", "origin", remote)
                srcs = {h.get("source") for h in self.hits(p, "See example-org/zztest-request-repo and zztest-request-repo.\n")}
                self.assertLessEqual({"git_remote", "git_remote_name"}, srcs, srcs)

    def test_a_draft_larger_than_the_argument_limit_is_checked(self):
        p = self.project(answers=False, remote=False, review=False)
        body = "A reusable need for the library, nothing private here.\n" * 5500
        n = body.count("\n")
        self.assertGreater(len(body), 300_000)
        out, _ = self.check(p, p.draft(body + "Leak THHSRDLENQ-90210 here\n"), rc=10)
        self.assertEqual([(h["line"], h["class"]) for h in out["hits"]], [(n + 1, "enquiry-or-approval-number")])

    def test_the_answers_reader_handles_crlf_comments_and_escapes(self):
        text = ('request_id: "THHSRDLENQ-99186"\r\napproval_number: THHSAQUIRE-8675309  # approved\r\n'
                'project_slug: "zztest-\\"quoted\\""\r\nshort_title: \'ZZTEST it\'\'s\' # c\r\n'
                '  requestor_name: Indented Person\r\n')
        p = self.project(answers_text=text, remote=False, review=False)
        got = {h.get("source") for h in self.hits(p, f"{REQUEST} {APPROVAL}\n")}
        self.assertLessEqual({"request_id", "approval_number"}, got, got)
        got = {h.get("source") for h in self.hits(p, 'zztest-"quoted" and ZZTEST it\'s\n')}
        self.assertLessEqual({"project_slug", "short_title"}, got, got)
        self.assertEqual(self.hits(p, "Indented Person\n", rc=0), [])


class GenericForms(Base):
    def test_the_leaky_fixtures_are_flagged_in_every_generic_class(self):
        p = self.project(answers=False, remote=False, review=False)
        out, _ = self.check(p, str(FIXTURES / "issue-leaky.md"), rc=10)
        self.assertEqual(self.classes(out), {"enquiry-or-approval-number", "non-library-link",
                                             "request-file-reference", "ledger-id", "confirmer"})
        self.assertIn(1, {h["line"] for h in out["hits"]}, "the title line is checked")

    def test_the_anonymous_fixtures_are_clean_in_a_project(self):
        p = self.project()
        for name in ("issue-anonymous.md", "comment-anonymous.md"):
            with self.subTest(name):
                out, _ = self.check(p, str(FIXTURES / name))
                self.assertEqual(out["hits"], [])
                self.assertEqual(out["status"], "clean")

    def test_a_draft_under_data_is_refused(self):
        p = self.project()
        (p.root / "data").mkdir()
        p.draft("x\n", "data/draft.md")
        r = p.run("data/draft.md")
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertEqual(r.stdout, "")


class ReviewFindings(Base):
    """Findings from the review of the first implementation (#527)."""

    def classes_of(self, p, text, rc):
        return {h["class"] for h in self.check(p, p.draft(text), rc=rc)[0]["hits"]}

    def test_the_owning_library_exemption_ends_at_the_repo_name(self):
        p = self.project(answers=False, remote=False, review=False)
        for text in ("https://github.com/nq-rdl/query-builder-requests/issues/4",
                     "github.com/nq-rdl/agent-extensions-fork", "github.com/nq-rdl/query-builder_x",
                     "github.com/nq-rdl/query-builder.extra"):
            with self.subTest(text):
                self.assertEqual(self.classes_of(p, f"See {text} now\n", 10), {"non-library-link"})
        for text in ("https://github.com/nq-rdl/query-builder/issues/1", "https://github.com/nq-rdl/query-builder.git",
                     "github.com/nq-rdl/query-builder#readme", "(github.com/nq-rdl/query-builder)",
                     "github.com/nq-rdl/query-builder?tab=x", "github.com/nq-rdl/query-builder."):
            with self.subTest(text):
                self.assertEqual(self.classes_of(p, f"See {text}\n", 0), set())

    def test_a_fork_remote_does_not_register_the_library_name(self):
        p = self.project(answers=False, remote=False, review=False)
        git(p.root, "remote", "add", "origin", "https://github.com/example-org/query-builder.git")
        self.assertEqual(self.check(p, p.draft("query-builder emits cohorts.\n"))[0]["hits"], [])
        out, _ = self.check(p, p.draft("See example-org/query-builder for it.\n"), rc=10)
        self.assertIn("git_remote", {h.get("source") for h in out["hits"]})

    def test_role_words_are_not_confirmers(self):
        for role in ("engineer", "Data Analyst", "data-engineer", "reviewer", "operator", "DE", "da", "requester",
                     "house-default", "1234"):
            with self.subTest(role):
                p = self.project(answers=False, remote=False, review=False)
                d = p.root / ".sqlreview" / "reviews" / "x"
                d.mkdir(parents=True)
                (d / "review.json").write_text(json.dumps({"assumptions": [{"id": "A-1", "confirmed_by": role}]}))
                self.assertEqual(self.check(p, p.draft(f"the {role} must confirm\n"))[0]["hits"], [])
        p = self.project(answers=False, remote=False)
        self.check(p, p.draft(f"agreed with {CONFIRMER}\n"), rc=10)

    def test_a_bom_does_not_hide_the_first_answers_key(self):
        p = self.project(answers_text="request_id: THHSRDLENQ-90210\n", remote=False, review=False)
        (p.root / ".copier-answers.yml").write_bytes(b"\xef\xbb\xbfrequest_id: THHSRDLENQ-90210\n")
        out, _ = self.check(p, p.draft("Seen in the 90210 extract.\n"), rc=10)
        self.assertIn("request_number", {h.get("source") for h in out["hits"]})

    def test_answer_values_match_whole_words(self):
        p = self.project(answers_text="project_slug: cohort\n", remote=False, review=False)
        self.assertEqual(self.check(p, p.draft("Two cohorts were drafted.\n"))[0]["hits"], [])
        out, _ = self.check(p, p.draft("the cohort repo\n"), rc=10)
        self.assertEqual([h.get("source") for h in out["hits"]], ["project_slug"])

    def test_confirmed_by_needs_a_handle_like_token(self):
        p = self.project(answers=False, remote=False, review=False)
        self.assertEqual(self.classes_of(p, "It was confirmed by running the reproduction.\n", 0), set())
        for text in ("Confirmed by jane.smith", "confirmed by @jsmith", "confirmed by j_smith",
                     "confirmed by jsmith2", "confirmed by jane@example.org"):
            with self.subTest(text):
                self.assertEqual(self.classes_of(p, text + " today\n", 10), {"confirmer"})

    def test_a_symlinked_draft_into_data_is_refused(self):
        p = self.project()
        (p.root / "data").mkdir()
        (p.root / "data" / "x.md").write_text("x\n")
        (p.root / "mid.md").symlink_to("data/x.md")
        (p.root / "draft.md").symlink_to("mid.md")
        for name in ("draft.md", "mid.md"):
            with self.subTest(name):
                r = p.run(name)
                self.assertEqual(r.returncode, 2, r.stderr)
                self.assertEqual(r.stdout, "")

    def test_a_symlink_from_outside_the_project_into_data_is_refused(self):
        p = self.project()
        (p.root / "data").mkdir()
        (p.root / "data" / "x.md").write_text("x\n")
        other = tempfile.TemporaryDirectory()
        self.addCleanup(other.cleanup)
        link = Path(other.name) / "rel.md"
        link.symlink_to(os.path.relpath(p.root / "data" / "x.md", other.name))
        r = p.run(str(link))
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertEqual(r.stdout, "")


TREES = (("skills", "data-request-"), ("plugins/data-request/skills", ""),
         ("dist/codex/plugins/data-request/skills", ""))
GUIDANCE = {
    "lift/references/evidence.rst": ("sqlreview.sh\" public-check", "class and source name", "never prints the value"),
    "lift/SKILL.md": ("sqlreview.sh\" public-check",),
    "setup/references/recurring-decisions.rst": ("sqlreview.sh\" public-check", "whatever the visibility"),
}


class SecondReview(Base):
    """Findings from the second review of the public check (#527)."""

    def classes_of(self, p, text, rc):
        return {h["class"] for h in self.check(p, p.draft(text), rc=rc)[0]["hits"]}

    def test_a_value_followed_by_an_underscore_or_hyphen_is_found(self):
        p = self.project(remote=False, review=False)
        for text in (f"see {SLUG}_extract.csv", f"see {SLUG}-v2", f"see {SLUG}_"):
            with self.subTest(text):
                self.assertEqual(self.classes_of(p, text + "\n", 10), {"private-reference"})
        self.assertEqual(self.classes_of(p, f"see {SLUG}x and {SLUG}2\n", 0), set())
        self.assertEqual(self.classes_of(p, "see 1990210 and 1099186\n", 0), set())

    def test_confirmed_by_allows_a_colon_and_extra_blanks(self):
        p = self.project(answers=False, remote=False, review=False)
        for text in ("confirmed by: @jsmith", "confirmed  by @jsmith", "Confirmed \t by:  @jsmith"):
            with self.subTest(text):
                self.assertEqual(self.classes_of(p, text + " today\n", 10), {"confirmer"})

    def test_github_subdomains_and_credentials_are_links(self):
        p = self.project(answers=False, remote=False, review=False)
        for text in ("https://www.github.com/acme-org/x", "https://api.github.com/repos/acme-org/x",
                     "https://tok@github.com/acme-org/x", "https://user:pw@github.com/acme-org/x",
                     "https://user:pw@www.github.com/acme-org/x", "https://api.github.com/repos/nq-rdl/other"):
            with self.subTest(text):
                self.assertEqual(self.classes_of(p, f"See {text} now\n", 10), {"non-library-link"})
        for text in ("https://www.github.com/nq-rdl/query-builder/issues/1",
                     "https://api.github.com/repos/nq-rdl/query-builder/issues",
                     "https://tok@github.com/nq-rdl/agent-extensions.git"):
            with self.subTest(text):
                self.assertEqual(self.classes_of(p, f"See {text}\n", 0), set())

    def test_a_library_link_with_dotdot_or_at_is_not_exempt(self):
        p = self.project(answers=False, remote=False, review=False)
        for text in ("github.com/nq-rdl/query-builder/../../acme/x", "github.com/nq-rdl/query-builder@x/../../acme/y",
                     "https://github.com/nq-rdl/query-builder/tree/../../acme/x",
                     "github.com/nq-rdl/query-builder@v1/..", "github.com/nq-rdl/query-builder@"):
            with self.subTest(text):
                self.assertEqual(self.classes_of(p, f"See {text} now\n", 10), {"non-library-link"})

    def test_answers_keys_may_be_quoted_or_spaced(self):
        for old in ('"project_slug":', "'project_slug':", "project_slug :", '"project_slug" :'):
            with self.subTest(old):
                p = self.project(answers_text=ANSWERS.replace("project_slug:", old), remote=False, review=False)
                out, _ = self.check(p, p.draft(f"see {SLUG} here\n"), rc=10)
                self.assertIn("project_slug", {h.get("source") for h in out["hits"]})

    def test_a_double_quoted_backslash_is_unescaped(self):
        answers = ANSWERS.replace(f"project_slug: {SLUG}", 'project_slug: "zz\\\\slug"')
        p = self.project(answers_text=answers, remote=False, review=False)
        out, _ = self.check(p, p.draft("see zz\\slug here\n"), rc=10)
        self.assertIn("project_slug", {h.get("source") for h in out["hits"]})


class ThirdReview(Base):
    """Findings from the third review of the public check (#527)."""

    def classes_of(self, p, text, rc):
        return {h["class"] for h in self.check(p, p.draft(text), rc=rc)[0]["hits"]}

    def test_a_pinned_owning_library_link_is_exempt(self):
        p = self.project(answers=False, remote=False, review=False)
        for text in ("pip install git+https://github.com/nq-rdl/query-builder@v1.2.0",
                     "github.com/nq-rdl/query-builder@release/1.2_rc-1)", "github.com/nq-rdl/query-builder@acme",
                     "github.com/nq-rdl/agent-extensions@v1.2.0#egg=x", "github.com/nq-rdl/query-builder@main?a=b"):
            with self.subTest(text):
                self.assertEqual(self.classes_of(p, f"Run {text} now\n", 0), set())

    def test_padded_answer_values_are_read(self):
        for old in (f"requestor_name:   {REQUESTOR}", f"requestor_name:\t{REQUESTOR}   # note",
                    f"requestor_name: \t {REQUESTOR}  "):
            with self.subTest(old):
                text = ANSWERS.replace(f"requestor_name: {REQUESTOR}", old)
                p = self.project(answers_text=text, remote=False, review=False)
                out, _ = self.check(p, p.draft(f"see {REQUESTOR} here\n"), rc=10)
                self.assertIn("requestor_name", {h.get("source") for h in out["hits"]})
        p = self.project(answers_text=ANSWERS.replace(f"project_slug: {SLUG}", f"project_slug:\t{SLUG}"),
                         remote=False, review=False)
        out, _ = self.check(p, p.draft(f"see {SLUG} here\n"), rc=10)
        self.assertIn("project_slug", {h.get("source") for h in out["hits"]})

    def test_a_comment_only_value_is_empty(self):
        for old in ("project_slug: # fill in later", "project_slug:   # fill in later", "project_slug:\t# fill in later"):
            with self.subTest(old):
                text = ANSWERS.replace(f"project_slug: {SLUG}", old)
                p = self.project(answers_text=text, remote=False, review=False)
                out, _ = self.check(p, p.draft("# fill in later\n"), rc=0)
                self.assertNotIn("project_slug", {h.get("source") for h in out["hits"]})


class Guidance(unittest.TestCase):
    def test_publication_guidance_runs_the_check(self):
        for tree, prefix in TREES:
            for rel, phrases in GUIDANCE.items():
                text = " ".join((REPO / tree / (prefix + rel)).read_text().split())
                for phrase in phrases:
                    with self.subTest(tree=tree, file=rel, phrase=phrase):
                        self.assertIn(phrase, text)

    def test_the_help_documents_the_command(self):
        r = subprocess.run(["bash", str(SQLREVIEW), "--help"], capture_output=True, text=True, env=clean_env())
        self.assertIn("public-check DRAFT", r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
