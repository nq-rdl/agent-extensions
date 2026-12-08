"""A fake GitHub REST API for the human-rule source check (#570).

`install(tmp, responses)` writes fake `gh` and `curl` commands into a directory and returns the environment
changes that put them first on PATH. The product code calls `gh api <path>` only. The fake `curl` stays so that
a test can prove that the product never calls it. Each response is keyed by the REST path:

- a dict: the JSON answer (HTTP 200);
- 404: `gh` exits 1 with "HTTP 404" on stderr, `curl` writes the code 404;
- "refused": `gh` exits 1 with "HTTP 401" on stderr (a bad token);
- "offline": `gh` exits 1 with a connection error, `curl` fails.

Every call is appended to the log file as one JSON line with its argv and standard input, so a test can
check that no call was made, or that a token was never on the command line. All values are synthetic.
"""

import json
import os
import stat
from pathlib import Path

FAKE = r'''#!/usr/bin/env python3
import json, os, sys
name = os.path.basename(sys.argv[0])
data = json.load(open(os.environ["FAKE_GH_DATA"]))
stdin = "" if sys.stdin.isatty() else sys.stdin.read()
with open(os.environ["FAKE_GH_LOG"], "a") as log:
    log.write(json.dumps({"cmd": name, "argv": sys.argv[1:], "stdin": stdin}) + "\n")
if name == "gh":
    if data.get("__gh") == "unauthenticated":
        sys.stderr.write("To get started with GitHub CLI, please run:  gh auth login\n"); sys.exit(4)
    rest = sys.argv[1:]
    skip = {i + 1 for i, a in enumerate(rest) if a in ("--hostname", "-H")}
    path = [a for i, a in enumerate(rest) if i not in skip and not a.startswith("-") and a != "api"][-1]
    ans = data.get(path, 404)
    if ans == 404:
        sys.stderr.write("gh: Not Found (HTTP 404)\n"); sys.exit(1)
    if ans == "offline":
        sys.stderr.write("error connecting to api.github.com\n"); sys.exit(1)
    if ans == "refused":
        sys.stderr.write("gh: Bad credentials (HTTP 401)\n"); sys.exit(1)
    print(json.dumps(ans)); sys.exit(0)
# curl: -o FILE -w '%{http_code}' ... URL
args = sys.argv[1:]
out = args[args.index("-o") + 1]
url = args[-1]
path = url.split("https://api.github.com/", 1)[1]
ans = data.get(path, 404)
if ans == "offline":
    sys.exit(7)
if ans == 404:
    open(out, "w").write('{"message": "Not Found"}'); sys.stdout.write("404"); sys.exit(0)
open(out, "w").write(json.dumps(ans)); sys.stdout.write("200"); sys.exit(0)
'''


def install(tmp, responses, gh=True, curl=True, hide_real=False):
    """Return env changes. hide_real: build a PATH with no real gh or curl (for the no-tool cases)."""
    tmp = Path(tmp)
    bindir = tmp / "fakebin"
    bindir.mkdir(exist_ok=True)
    for tool, on in (("gh", gh), ("curl", curl)):
        if on:
            p = bindir / tool
            p.write_text(FAKE)
            p.chmod(p.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    data = tmp / "fake-gh.json"
    data.write_text(json.dumps(responses))
    log = tmp / "fake-gh.log"
    log.write_text("")
    path = [str(bindir)]
    if hide_real:
        # A directory of links to every command on PATH except gh and curl.
        shadow = tmp / "shadowbin"
        shadow.mkdir(exist_ok=True)
        for d in os.environ.get("PATH", "").split(os.pathsep):
            if not os.path.isdir(d):
                continue
            for entry in os.listdir(d):
                if entry in ("gh", "curl") or (shadow / entry).exists():
                    continue
                full = os.path.join(d, entry)
                if os.access(full, os.X_OK) and not os.path.isdir(full):
                    (shadow / entry).symlink_to(full)
        path.append(str(shadow))
    else:
        path.append(os.environ.get("PATH", ""))
    return {"PATH": os.pathsep.join(path), "FAKE_GH_DATA": str(data), "FAKE_GH_LOG": str(log),
            "GH_TOKEN": "", "GITHUB_TOKEN": ""}


def calls(env):
    text = Path(env["FAKE_GH_LOG"]).read_text()
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def comment(login, body, issue_url=None, pull_request_url=None, updated_at="2026-01-01T00:00:00Z"):
    """A comment as the REST API returns it. The default edit time comes before every record time the tests use."""
    doc = {"user": {"login": login}, "body": body}
    if updated_at:
        doc["updated_at"] = updated_at
    if issue_url:
        doc["issue_url"] = issue_url
    if pull_request_url:
        doc["pull_request_url"] = pull_request_url
    return doc
