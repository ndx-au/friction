# Experimental Friction editor IPC

This Unix-only endpoint is disabled by default. Use a disposable document and profile until both native targets and the independent review pass. It runs in the real editor process. The desktop user and processes running as that user share the same trust boundary. Sentinel is responsible for authenticating HTTP callers and authorising individual actions. Do not expose the socket to other users or forward it over a network.

## Start a disposable editor

Use a separate private directory and distinct instance name for each process. Use a short absolute path, especially on macOS. Leave out the last two settings for a read-only session.

```sh
session=$(mktemp -d /tmp/fx.XXXXXX)
mkdir -m 700 "$session/copies"
export FRICTION_SOCKET="$session/editor.sock"
export FRICTION_INSTANCE="test-one"
export FRICTION_EDITS=1
export FRICTION_COPIES="$session/copies"
"$FRICTION_BINARY"
```

The socket parent and approved copy directory must be owned by the current user with no group or other access. A missing or invalid endpoint leaves the bridge unavailable. Only the selected document and scene are exposed. A scene change or file path change rotates the epoch and discards receipts. Reinspect after interruption and never automatically replay an uncertain operation after an epoch change.

## Version 1

Send one UTF-8 JSON object terminated by LF per Unix stream connection. The maximum request is 16 KiB and the reply limit is 4 MiB including LF. The server accepts at most eight active connections and two simultaneous previews. Each connection has a 31 second lifetime. A valid envelope requires a unique string `ID` and integer `Version` equal to 1. A successful reply echoes both. Errors include a string `Error` such as `invalid`, `unsupported`, `missing`, `stale`, `forbidden`, `busy`, `conflict` or `unknown`. The last outcome requires reconciliation for writes. Malformed framing may lack a usable ID.

Discover the editor before each operation. Check the returned `Version`, configured `Instance`, process `Generation` and `Capabilities`. Never proceed on an unsupported version, missing capability or wrong instance. Supply a stable, trusted `Actor` on every operation other than discovery. IDs, actors and instance names are limited to 128 UTF-16 units.

```json
{"Version":1,"ID":"q1","Action":"hello"}
{"Version":1,"ID":"q2","Actor":"designer","Action":"inspect","Read":{"instance":"test-one","document":"active","scene":"active"}}
```

- `inspect` returns `Page` with scene name, timing, dimensions, playhead and ordered graphics. Empty parent means top level. Nested graphics reference parent handles. Type is the native numeric box type. Sound tracks are excluded. Positions are local, frames absolute. Use `Read.frame` for evaluated samples. To continue, return the page's `epoch`, `revision` and `cursor` with the same target and sample frame. The maximum is 50 objects per page, 5,000 objects total, 32 levels of nesting and 1,000 x keys per object.
- Operations below require the latest target, `epoch` and `revision`. Mutations require a new `operation_id` separate from the request ID. The editor validates and applies each command on its GUI thread. Reusing a committed ID with different content fails.
- `animate` supports a single selected, unlocked, top-level rectangle or text object with a simple transform and either zero x keys or an existing two-key linear track starting at zero. It replaces only that track. Check `supported` first. `undo` and `redo` accept the same target and guard fields and operate only on the last uninterrupted bridge edit by this actor.
- `receipt` accepts the target, epoch and operation ID in `Write`. It returns the original committed `Receipt`. Receipts are in memory, bounded to 1,024 per epoch. The bridge refuses additional mutations at capacity. Missing receipts cannot establish whether a prior process committed.
- `preview` uses `Render` with a frame. The native external render queue returns a labelled `Artifact` with a base64 PNG up to 2 MiB. Use full resolution, up to 4,194,304 pixels. Revision changes invalidate outstanding frames. A cancelled native task returns `cancelled`. No IPC cancellation request is defined in v1. Closing a connection or cancelling an HTTP wait does not acknowledge render cancellation.
- `save_copy` writes a new ASCII basename ending in `.friction` only in the approved directory. It stages the native file there and publishes it using a hard link without replacing existing paths. The filesystem must support hard links. The open document keeps its original path. The native loader may uniquify duplicate object names on reopen.

Substitute the values from inspection before sending any request. A write invalidates the old revision.

```json
{"Version":1,"ID":"q3","Actor":"designer","Action":"animate","Write":{"instance":"test-one","document":"active","scene":"active","epoch":"E","revision":1,"operation_id":"move","handle":"E:3","keys":[{"frame":0,"x":100},{"frame":30,"x":500}]}}
{"Version":1,"ID":"q4","Actor":"designer","Action":"receipt","Write":{"instance":"test-one","document":"active","scene":"active","epoch":"E","operation_id":"move"}}
{"Version":1,"ID":"q5","Actor":"designer","Action":"preview","Render":{"instance":"test-one","document":"active","scene":"active","epoch":"E","revision":6,"frame":15}}
{"Version":1,"ID":"q6","Actor":"designer","Action":"save_copy","Write":{"instance":"test-one","document":"active","scene":"active","epoch":"E","revision":6,"operation_id":"save","destination":"copy.friction"}}
```

## Native fixture verification

From a fresh, disposable checkout with pinned submodules and the host SDK configured, run the installer exactly once before compiling the app target. It modifies only the test copy of main.cpp. Do not combine it with other startup probes. Never distribute an instrumented binary.

```sh
python3 ndx/bridge/install_probe.py src/app/main.cpp
cmake --build "$BUILD_DIR" --target friction --parallel 4
python3 ndx/bridge/check.py "$FRICTION_BINARY"
```

On Linux use `xvfb-run -a python3 ndx/bridge/check.py "$FRICTION_BINARY"` for a separate display. On macOS pass the bundle's executable. Use Python 3.9 or later. The check launches multiple native processes, compares every pixel of the three qualification renders and validates the loaded document twice. It also checks oversize and version refusals, duplicate handles, revision-bound pagination, conflicting operation IDs and manual intervention. Timing output covers individual local client calls. The simulated designer gesture invokes the editor's own movement command in the instrumented process. The test does not establish user-driven GUI or production HTTP qualification.

Run `python3 ndx/bridge/frame_controls.py "$FRICTION_BINARY"` on the same instrumented binary to test pre-edit frame substitution and explicit refusal of cancellation requests.
