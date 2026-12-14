"""Run a native Cocoa roundtrip without touching a designer's profile."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile


def verify(root):
    if Path("/dev/console").stat().st_uid != os.getuid():
        raise RuntimeError("Log in to the macOS desktop as the build user first")
    revision = (root / "inputs.txt").read_text().splitlines()[0]
    executable = root / "Friction.app/Contents/MacOS/friction"
    profile = Path(tempfile.mkdtemp(prefix="profile-", dir=root))
    env = dict(HOME=str(profile), CFFIXED_USER_HOME=str(profile),
               PATH="/usr/bin:/bin:/usr/sbin:/sbin", TMPDIR=str(profile) + "/",
               QT_QPA_PLATFORM="cocoa")

    def run(code):
        result = subprocess.run([executable, "--ndx-roundtrip"], env=env, cwd=profile,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, timeout=60)
        (profile / f"run-{code}.log").write_text(result.stdout)
        print(result.stdout)
        if result.returncode != code:
            raise RuntimeError(f"Expected exit {code}, got {result.returncode}")
        return result.stdout.splitlines()

    lines = run(0)
    expected = f"NDX_ROUNDTRIP_OK 1.1.0-ndx-{revision[:8]} cocoa 1280x720 30fps frames=0-59"
    if expected not in lines:
        raise RuntimeError(f"Missing {expected!r}")
    scene = profile / "ndx-roundtrip.friction"
    original = scene.read_bytes()
    run(21)
    if not original or scene.read_bytes() != original:
        raise RuntimeError("Expected a non-empty, unchanged native project")
    print("Verified native save/reopen and refusal to overwrite", scene)


if __name__ == "__main__":
    verify(Path(sys.argv[1]).resolve())
