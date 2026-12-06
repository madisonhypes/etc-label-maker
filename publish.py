#!/usr/bin/env python
"""Build the app and send it to GitHub in one step, so every store PC picks it up
the next time it opens the Label Maker.

    python publish.py "what changed"          build, commit, push
    python publish.py --check                 show what would be sent, send nothing
    (--trailer="Some-Line: value" adds a line to the end of the commit note)

Only the files named in SHIP below are ever sent - never anything else in this
folder. Never put customer or sales data in this repo.

It refuses to publish unless version.txt is higher than the one on GitHub
(otherwise no PC would notice the update), and unless app.html is under 1 MB
(the in-app updater cannot fetch anything bigger).
"""
import pathlib, subprocess, sys

ROOT = pathlib.Path(__file__).parent
REMOTE, BRANCH = "origin", "main"

# the only things that may go to GitHub (folders end with /)
SHIP = [
    "app.html", "version.txt",
    "READ ME FIRST.txt", "ETC Label Maker.bat",
    "app.template.html", "build.py", "publish.py", ".gitignore",
    "build-assets/extract_sheets.py", "build-assets/mascot.png",
    "build-assets/sheets/sheets.json", "build-assets/sheets/font_abril.woff2",
    "build-assets/sheets/font_abril-OFL.txt",
]
SHIP_GLOBS = ["build-assets/sheets/img_*.png"]
MAX_APP = 1_000_000


def git(*args, check=True, quiet=False):
    r = subprocess.run(["git", *args], cwd=ROOT, text=True, capture_output=True, encoding="utf-8", errors="replace")
    if check and r.returncode:
        sys.exit("git %s failed:\n%s" % (" ".join(args), (r.stderr or r.stdout).strip()))
    if not quiet and r.stdout.strip() and args[0] in ("push",):
        print(r.stdout.strip())
    return r


def vernum(v):
    try:
        a, b, c = (int(x) for x in v.strip().split("."))
        return a * 1_000_000 + b * 1_000 + c
    except Exception:
        return -1


def main():
    args = [a for a in sys.argv[1:]]
    check_only = "--check" in args
    msg = " ".join(a for a in args if not a.startswith("--")).strip()
    trailers = [a.split("=", 1)[1] for a in args if a.startswith("--trailer=")]

    # 1. build
    r = subprocess.run([sys.executable, str(ROOT / "build.py")], cwd=ROOT, text=True, capture_output=True)
    print((r.stdout + r.stderr).strip())
    if r.returncode:
        sys.exit("build failed - nothing published")

    version = (ROOT / "version.txt").read_text(encoding="utf-8").strip()
    size = (ROOT / "app.html").stat().st_size
    if vernum(version) < 0:
        sys.exit("version.txt does not hold a number like 1.2.3")
    if size >= MAX_APP:
        sys.exit("app.html is %s bytes - over the 1 MB the in-app updater can fetch. Not published." % format(size, ","))

    # 2. what is on GitHub right now
    git("fetch", REMOTE, BRANCH)
    live = git("show", "%s/%s:version.txt" % (REMOTE, BRANCH), check=False).stdout.strip() or "0.0.0"
    behind = git("rev-list", "--count", "HEAD..%s/%s" % (REMOTE, BRANCH)).stdout.strip()
    if behind != "0":
        sys.exit("GitHub has %s change(s) this folder does not (someone uploaded by hand?). "
                 "Not published - sort that out first so nothing gets overwritten." % behind)
    ahead = git("rev-list", "--count", "%s/%s..HEAD" % (REMOTE, BRANCH)).stdout.strip() != "0"

    # 3. stage only the allow-list
    paths = [p for p in SHIP if (ROOT / p).exists()]
    for g in SHIP_GLOBS:
        paths += [str(p.relative_to(ROOT)).replace("\\", "/") for p in sorted(ROOT.glob(g))]
    git("reset", "-q")
    git("add", "--", *paths)
    staged = [l for l in git("diff", "--cached", "--name-only").stdout.splitlines() if l.strip()]
    allowed = set(paths)
    stray = [s for s in staged if s.strip('"') not in allowed]
    if stray:
        git("reset", "-q")
        sys.exit("refusing: these are not on the publish list: " + ", ".join(stray))

    if not staged and not ahead:
        print("Nothing has changed since v%s on GitHub - nothing to publish." % live)
        return
    if staged and vernum(version) <= vernum(live) and "app.html" in staged:
        git("reset", "-q")
        sys.exit("version.txt says %s but GitHub already has %s. Raise the number in version.txt first, "
                 "or no PC will notice the update." % (version, live))

    print("\nGitHub has v%s  ->  publishing v%s  (app.html %s bytes)" % (live, version, format(size, ",")))
    for s in staged:
        print("   " + s)
    if check_only:
        git("reset", "-q")
        print("\n--check: nothing was sent.")
        return

    # 4. commit + push
    if staged:
        git("commit", "-q", "-m", "v%s: %s" % (version, msg or "update"), *[x for tr in trailers for x in ("-m", tr)])
    p = git("push", REMOTE, "HEAD:" + BRANCH, check=False)
    if p.returncode:
        err = (p.stderr or p.stdout).strip()
        print("\nThe update is saved here but could NOT be sent to GitHub:\n" + err)
        if "could not read Username" in err or "Authentication failed" in err or "terminal prompts disabled" in err:
            print("\nThis PC is not signed in to GitHub yet. Open a terminal and run this once,\n"
                  "then sign in as the repo owner in the window that pops up:\n\n"
                  '   git -C "%s" push origin main\n' % ROOT)
        sys.exit(1)

    # 5. confirm it really landed
    git("fetch", REMOTE, BRANCH)
    now = git("show", "%s/%s:version.txt" % (REMOTE, BRANCH)).stdout.strip()
    same = git("rev-parse", "HEAD").stdout.strip() == git("rev-parse", "%s/%s" % (REMOTE, BRANCH)).stdout.strip()
    if now == version and same:
        print("\nPublished. GitHub now has v%s - each PC switches to it the next time the app opens." % now)
    else:
        sys.exit("pushed, but GitHub shows v%s - check the repo." % now)


if __name__ == "__main__":
    main()
