# Linux native qualification

These scripts build the editor on a Linux x86_64 host without modifying installed applications. The first qualification target is upstream `d91bdf40dda07b56979011ea22b84fdf8a2b7053`. The runner accepts a clean fork checkout with the same four submodule pins. Change [pins](pins) only as part of a reviewed upstream update.

## Inputs

The native host is Ubuntu 26.04.1 x86_64 with Clang 21.1.8, Git, Bash, curl, xz, GNU tar, pkg-config, file, OpenGL/EGL and X11 development headers, and Python 3. The GUI check uses xdotool, xauth, Xvfb, xvfb-run and software OpenGL. These must be on the user's PATH. No Docker daemon or root access is needed.

The [upstream Linux SDK](https://github.com/friction2d/friction-sdk/releases/download/v1.0.0/friction-sdk-1.0.0r15-linux-x86_64.tar.xz) version 1.0.0r15 has SHA-256 `139613a2a9edf7a3945eb8e1611cfc282197910f947c03f86dfd4afe87a22c64`. It supplies patched Qt 5.15.19, FFmpeg 4.2.11-friction, Skia 1.0.5, QScintilla, libunwind, CMake 3.26.3 and Ninja 1.11.1. The build verifies the archive before unpacking and relocates its pkg-config paths under the output directory. Set NDX_SDK_ARCHIVE to the absolute path of a previously downloaded archive to avoid downloading it twice.

## Reproduce

Run from the fork containing these scripts. To test the upstream baseline, use a second, fully populated checkout for SRC. Keep outputs outside the source tree.

```bash
SRC=$HOME/code/friction
git -C "$SRC" submodule update --init --depth 1
work=$(mktemp -d)
for run in a b; do
    ndx/linux/build "$SRC" "$work/$run"
    ndx/linux/roundtrip "$work/$run" "$work/report-$run"
done
diff -u "$work/a/manifest.txt" "$work/b/manifest.txt"
diff -u "$work/report-a/version.txt" "$work/report-b/version.txt"
diff -u "$work/a/binaries.sha256" "$work/b/binaries.sha256"
```

JOBS defaults to four. C++ compilation uses -O0 with release definitions for turnaround. This is a qualification build. Retain manifests and architecture reports with both executable and shared library hashes. Investigate differences before promotion, including embedded source paths and linker build IDs. The editor depends on the matching unpacked SDK. To launch manually, set LD_LIBRARY_PATH to `$work/a/stage/lib:$work/a/friction/lib`, QT_PLUGIN_PATH to `$work/a/friction/plugins` and run `$work/a/stage/bin/friction`.

The GUI check launches a separate Xvfb display and fresh profile. It creates a 1280×720 scene at 30 fps spanning 0–59 through New and Save. Two new editor processes reopen the preceding document by path and use Save As. The checker verifies all three saved headers against the pinned native format in `src/app/evfileio.cpp` and `src/core/canvas.cpp`. This exercises the ordinary GUI paths with synthetic keystrokes. It does not establish physical display performance or IPC support.

## Controls

In a disposable checkout switch the docs submodule to a different commit. Run `ndx/linux/build "$SRC" "$work/negative" --check`. Require a nonzero exit and a submodule mismatch. Restore with `git -C "$SRC" submodule update --init --depth 1 docs` and rerun the same check successfully. Use a fresh report directory for every run. Changing the saved width in a disposable file or substituting a different scene must make `python3 ndx/linux/scene_check.py FILE` fail.
