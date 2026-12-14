"""Exercise the v1 render cancellation boundary and detect pre-edit substitution."""

import base64
import hashlib
import sys
from pathlib import Path

from check import binding, check_pixels, editor


def frame(client, page):
    reply = client.call("preview", frame=30, **binding(page))
    data = reply["Artifact"]
    assert binding(data) == binding(page) and data["frame"] == 30
    assert data["width"] == 1280 and data["height"] == 720
    return base64.b64decode(data["png"], validate=True)


def controls(client):
    # v1 exposes no interrupt message. It must never acknowledge cancellation
    # merely because a client stopped waiting.
    assert "cancel" not in client.call("hello")["Capabilities"]
    before = client.inspect()
    declined = client.call("cancel", operation_id="unsupported", **binding(before))
    assert declined["Error"] == "unsupported" and "Receipt" not in declined
    assert before == client.inspect()
    print("PASS unsupported cancellation is explicit and leaves the scene unchanged")
    old = frame(client, before)
    check_pixels(old, 100)
    reply = client.call("animate", **binding(before), operation_id="animate",
                        handle=before["objects"][0]["handle"],
                        keys=[dict(frame=0, x=100), dict(frame=30, x=500)])
    after = client.inspect()
    assert binding(reply["Receipt"]) == binding(after)
    assert client.call("preview", frame=30, **binding(before))["Error"] == "stale"
    check_pixels(frame(client, after), 500)
    try:
        check_pixels(old, 500)
    except AssertionError:
        print("PASS stale preview request rejected and substituted image failed pixel comparison")
    else:
        raise AssertionError("pre-edit image accepted as post-edit")


if __name__ == "__main__":
    binary = Path(sys.argv[1]).resolve(strict=True)
    print("binary sha256", hashlib.sha256(binary.read_bytes()).hexdigest())
    with editor(binary) as probe:
        controls(probe)
