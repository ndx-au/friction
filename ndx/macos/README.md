# Native macOS arm64 qualification

Use an Apple Silicon Mac with an active graphical login, Apple command line tools, Git and /usr/bin/python3. The selected Skia dylib requires macOS 15 or later. The upstream SDK bundles Qt 5.15.19, FFmpeg 4.2.11-friction, QScintilla, Skia, CMake 3.26.3 and Ninja 1.11.1. [build.sh](build.sh) pins the arm64 1.0.0r7 archive by SHA-256 and relocates the FFmpeg pkg-config metadata in each temporary copy. No MacPorts or global package changes are required.

## Repeat the baseline

Run from a full checkout of the fork with the [four pinned submodules](pins) initialized. To verify the original editor with a later test harness, set SOURCE to the absolute path of a separate checkout of d91bdf40dda07b56979011ea22b84fdf8a2b7053. Otherwise the scripts use the fork checkout containing them. Each build exports committed objects only. Local edits do not enter the test.

```sh
set -e
export SOURCE="$HOME/code/friction"
export JOBS=4
work=$(mktemp -d "$HOME/ndx-friction.XXXXXXXX")
ndx/macos/build.sh --check
ndx/macos/test-pins.sh
ndx/macos/build.sh "$work/clean-a"
export SDK_ARCHIVE="$work/clean-a/sdk.tar.xz"
ndx/macos/build.sh "$work/clean-b"
cat "$work"/clean-*/binary.sha256
grep NDX_ROUNDTRIP_OK "$work"/clean-*/profile-*/run-0.log
```

Use absolute build paths with letters, digits, dots, underscores, slashes and hyphens. A new build refuses existing output directories. To reuse a previously downloaded SDK, set SDK_ARCHIVE to its absolute path. Every use checks the digest before extraction. The pin test makes a disposable clone, substitutes a different documentation commit and requires rejection before restoring the pin and checking again.

## Evidence and limits

Each run records inputs.txt, linkage.txt, binary.sha256, Friction.app and a fresh profile with a native document and run logs. Expect two matching version strings, arm64 executables and verified local signatures. Compare binary hashes separately. Inspect load commands, build paths and signatures with otool and codesign before attributing differences.

The [qualification hook](../shared/install_probe.py) instruments only the exported main.cpp. It starts the real editor on Cocoa, skips the first-run wizard and keeps its window off screen. It creates a disposable scene, saves through MainWindow, clears the document and reopens the native file. The check requires 1280×720 at 30 fps over frames 0–59. A repeat in the same directory must exit with code 21 and preserve the original bytes. Run `/usr/bin/python3 ndx/macos/verify.py "$work/clean-a"` for a fresh profile.

For an uninstrumented local bundle, set QUALIFY=0 before building. This disables the hook and automated launch. The ad hoc signature only supports local testing. Distribution, live IPC and human acceptance require their own qualification.
