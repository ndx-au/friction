"""Exercise an upstream fast-forward and source rollback in a disposable clone."""

import argparse
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASE = "d91bdf40dda07b56979011ea22b84fdf8a2b7053"
OLD = "7da4cd714f8a22b2fef9beeeeb06f689692878fe"
PINS = {
    "docs": "4f83f5ebd8456d3f2b8288a48a456aea0de54a5c",
    "src/app/icons": "3a37690907ee9e662e578f767bcc71eaf4d9d739",
    "src/gperftools": "b97c293c812c7ec3cdeccd50a89769e746c01377",
    "src/skia": "b551a388dfbe112f40b6f4fc710d25255c3969f5",
}


def git(repo, *args):
    return subprocess.check_output(["git", *args], cwd=repo, text=True).strip()


def pins(repo):
    result = {}
    for entry in git(repo, "ls-files", "--stage", "-z").split("\0"):
        if entry.startswith("160000 "):
            meta, path = entry.split("\t", 1)
            result[path] = meta.split()[1]
    return result


class PinMismatch(RuntimeError):
    pass


def check_pins(repo):
    recorded = pins(repo)
    if recorded != PINS:
        raise PinMismatch(f"pin mismatch: {recorded}")
    return recorded


def checkpoint(repo, expected):
    revision = git(repo, "rev-parse", "HEAD")
    tree = git(repo, "rev-parse", "HEAD^{tree}")
    if revision != expected or git(repo, "status", "--porcelain"):
        raise RuntimeError("unexpected revision or dirty checkout")
    print(revision, tree, check_pins(repo))
    return tree


def rehearse():
    # Materialise historical blobs in a partial clone before sharing its objects.
    for revision in (OLD, BASE):
        subprocess.run(["git", "archive", revision], cwd=ROOT, check=True,
                       stdout=subprocess.DEVNULL)
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp) / "candidate"
        git(ROOT, "clone", "--quiet", "--shared", "--no-checkout", str(ROOT), str(repo))
        git(repo, "switch", "--quiet", "-c", "rehearsal", OLD)
        old_tree = checkpoint(repo, OLD)
        git(repo, "merge", "--ff-only", BASE)
        checkpoint(repo, BASE)
        # Deliberately substitute a historical Skia gitlink in the candidate index.
        wrong = "386256b297e93bbe06ee82abdcc701357d9ccd99"
        git(repo, "update-index", "--cacheinfo", f"160000,{wrong},src/skia")
        if pins(repo) != {**PINS, "src/skia": wrong}:
            raise RuntimeError("control was not staged")
        try:
            check_pins(repo)
        except PinMismatch:
            print("BLOCKED substituted Skia pin", wrong)
        else:
            raise RuntimeError("unexpected pin acceptance")
        git(repo, "restore", "--staged", "--source=HEAD", "src/skia")
        checkpoint(repo, BASE)
        git(repo, "switch", "--quiet", "--detach", OLD)
        if checkpoint(repo, OLD) != old_tree:
            raise RuntimeError("rollback tree differs")
        print("Source rollback verified. Promotion requires independent P00 review.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-current", action="store_true",
                        help="compare the candidate index to the reviewed pins")
    if parser.parse_args().check_current:
        print(check_pins(ROOT))
    else:
        rehearse()
