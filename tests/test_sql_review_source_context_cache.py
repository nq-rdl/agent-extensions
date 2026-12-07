"""The committed-source context is probed once for each project root in a run (#563).

sr_source_context asks git for the top directory, the grafts path and the replacement refs. Each source read called
it again, so N reads made 3N probes. The answer is kept for the root it was read for, and a subshell reuses it.
A child process, or a value inherited from the environment, never does. A git shim on PATH counts the probes. The values are synthetic.
"""
import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from collections import Counter
from pathlib import Path

try:
    from test_sql_review_scripts import SQL_V1, Project
except ModuleNotFoundError:
    from tests.test_sql_review_scripts import SQL_V1, Project

SCRIPTS = Path(__file__).resolve().parent.parent / "skills/data-request-setup/scripts"
PROBES = ("rev-parse --show-toplevel", "rev-parse --git-path info/grafts", "for-each-ref --format=%(refname) refs/replace/")


class SourceContextCache(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        tmp = Path(self.tmp.name)
        (tmp / "project").mkdir()
        self.p = Project(str(tmp / "project"))
        self.p.sql("q.sql", SQL_V1)
        self.p.commit("q")
        self.log = tmp / "git.log"
        shim = tmp / "shims"
        shim.mkdir()
        real = shutil.which("git")
        (shim / "git").write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{self.log}"\nexec "{real}" "$@"\n')
        (shim / "git").chmod((shim / "git").stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        self.env = dict(os.environ, PATH=f"{shim}{os.pathsep}{os.environ['PATH']}", SQLREVIEW_ROOT=str(self.p.root))
        self.out = tmp / "out"
        self.out.mkdir()

    def run_script(self, body):
        script = f'SR_SCRIPT_DIR={SCRIPTS}; . "$SR_SCRIPT_DIR/sqlreview-lib.sh"; sr_require_root; {body}'
        r = subprocess.run(["bash", "-c", script], cwd=self.p.root, env=self.env, capture_output=True, text=True,
                           timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r

    def probes(self):
        counts = Counter()
        for line in self.log.read_text().splitlines():
            line = line.split(" ", 2)[2] if line.startswith("-C ") else line
            for probe in PROBES:
                if line.startswith(probe):
                    counts[probe] += 1
        return counts

    def test_n_reads_make_one_set_of_probes(self):
        self.run_script(f'for i in 1 2 3 4 5; do sr_source_show HEAD q.sql "{self.out}/o$i" || exit 1; done')
        self.assertEqual(sorted((self.out / f"o{i}").read_text() for i in range(1, 6)), [SQL_V1] * 5)
        self.assertEqual(self.probes(), Counter({probe: 1 for probe in PROBES}))

    def test_a_subshell_reuses_the_answer(self):
        self.run_script(f'sr_source_context || exit 1; for i in 1 2 3; do (sr_source_show HEAD q.sql "{self.out}/o$i") || exit 1; done')
        self.assertEqual(self.probes(), Counter({probe: 1 for probe in PROBES}))

    def test_a_different_root_is_probed_again(self):
        self.run_script(f'sr_source_context || exit 1; SR_ROOT="$SR_ROOT/sub"; mkdir -p "$SR_ROOT"; sr_source_context || exit 1; '
                        '[ "$SR_SOURCE_PREFIX" = sub ] || exit 3')
        self.assertEqual(self.probes()["rev-parse --show-toplevel"], 2)

    def test_a_failed_probe_for_another_root_does_not_poison_the_cache(self):
        # A is fine, B has no git repository, then A again: A must read its own top and prefix, not B's.
        outside = Path(self.tmp.name) / "plain"
        outside.mkdir()
        self.run_script(f'sr_source_context || exit 1; top="$SR_SOURCE_TOP"; pre="$SR_SOURCE_PREFIX"; root="$SR_ROOT"; '
                        f'SR_ROOT="{outside}"; if sr_source_context 2>/dev/null; then exit 4; fi; '
                        '[ -z "${SR_SOURCE_CTX_ROOT:-}" ] || exit 5; SR_ROOT="$root"; sr_source_context || exit 1; '
                        '[ "$SR_SOURCE_TOP" = "$top" ] && [ "$SR_SOURCE_PREFIX" = "$pre" ] || exit 3')

    def test_the_cache_key_is_not_inherited_by_a_child_process(self):
        self.run_script(f'sr_source_context || exit 1; : > "{self.log}"; '
                        'export SR_SCRIPT_DIR; bash -c \'. "$SR_SCRIPT_DIR/sqlreview-lib.sh"; sr_require_root; sr_source_context\' || exit 1')
        self.assertEqual(self.probes(), Counter({probe: 1 for probe in PROBES}))

    def test_an_inherited_cache_key_is_ignored(self):
        env = dict(self.env, SR_SOURCE_CTX_ROOT=str(self.p.root), SR_SOURCE_TOP="/zztest-not-a-repo")
        r = subprocess.run(["bash", "-c", f'SR_SCRIPT_DIR={SCRIPTS}; . "$SR_SCRIPT_DIR/sqlreview-lib.sh"; sr_require_root; '
                            'sr_source_context || exit 1; [ "$SR_SOURCE_TOP" != /zztest-not-a-repo ] || exit 3'],
                           cwd=self.p.root, env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.probes(), Counter({probe: 1 for probe in PROBES}))


if __name__ == "__main__":
    unittest.main()
