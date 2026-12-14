"""Run a separate IPC client against an instrumented native editor in a fresh profile."""

import base64
import hashlib
import json
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
import tempfile
import time
import uuid
import zlib
from contextlib import contextmanager

if not __debug__:
    raise RuntimeError("Validation requires Python assertions")


def check_pixels(png, x):
    """Compare every opaque pixel with an independently constructed red/blue scene."""
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    assert png[16:29] == struct.pack(">IIBBBBB", 1280, 720, 8, 6, 0, 0, 0)
    compressed = bytearray()
    offset = 8
    while offset < len(png):
        n = int.from_bytes(png[offset:offset+4], 'big')
        chunk = png[offset+4:offset+8+n]
        if chunk.startswith(b'IDAT'):
            compressed.extend(chunk[4:])
        assert zlib.crc32(chunk) == int.from_bytes(png[offset+8+n:offset+12+n], 'big')
        offset += 12+n
    raw = zlib.decompress(compressed)
    assert len(raw) == 720*5121
    previous = bytearray(5120)
    for y in range(720):
        start = y*5121
        mode = raw[start]
        row = bytearray(raw[start+1:start+5121])
        assert mode <= 4
        if mode == 2:
            row = bytearray((a+b) & 255 for a, b in zip(previous, row))
        elif mode:
            for k in range(len(row)):
                left = row[k-4] if k >= 4 else 0
                if mode == 1:
                    prediction = left
                elif mode == 3:
                    prediction = (left + previous[k])//2
                else:
                    above = previous[k]
                    diag = previous[k-4] if k >= 4 else 0
                    p = left + above - diag
                    prediction = min((left, above, diag), key=lambda v: abs(p-v))
                row[k] = (row[k]+prediction) & 255
        expected = bytearray(b"\xff"*5120)
        if 160 <= y < 220:
            expected[x*4:(x+80)*4] = b"\xff\x00\x00\xff"*80
        if 400 <= y < 460:
            expected[800*4:880*4] = b"\x00\x00\xff\xff"*80
        assert row == expected, (y, x, row[:8], row[x*4:x*4+8])
        previous = row


class Client:
    def __init__(self, root, instance):
        self.root = root
        self.target = dict(instance=instance, document="active", scene="active")

    def call(self, action="inspect", *, version=1, actor="probe", drop=False, **fields):
        kind = {"inspect": "Read", "preview": "Render"}.get(action, "Write")
        request_id = uuid.uuid4().hex
        request = {"Version": version, "ID": request_id, "Actor": actor, "Action": action,
                   kind: {**self.target, **fields}}
        with socket.socket(socket.AF_UNIX) as stream:
            stream.settimeout(12)
            stream.connect(str(self.root/"editor.sock"))
            stream.sendall(json.dumps(request).encode()+b"\n")
            with stream.makefile("rb") as reader:
                if drop:
                    # One byte confirms editor processing. Discard the receipt.
                    assert reader.read(1)
                    return
                reply = json.loads(reader.readline(4*1024*1024))
        assert reply["Version"] == 1
        if reply["ID"]:
            assert reply["ID"] == request_id
        return reply

    def inspect(self, **fields):
        reply = self.call(**fields)
        assert "Page" in reply, reply
        return reply["Page"]

    def event(self, name):
        old = self.inspect()
        (self.root/name).touch()
        for _ in range(100):
            time.sleep(.05)
            page = self.call().get("Page", {})
            if page and binding(page) != binding(old):
                return page
        raise AssertionError(name)


@contextmanager
def editor(binary, instance="one", large=False):
    with tempfile.TemporaryDirectory(prefix="fx-", dir="/tmp") as folder:
        root = Path(folder)
        env = dict(os.environ, HOME=folder, XDG_CONFIG_HOME=folder+"/config",
                   XDG_DATA_HOME=folder+"/data", XDG_CACHE_HOME=folder+"/cache",
                   FRICTION_SOCKET=folder+"/editor.sock", FRICTION_INSTANCE=instance,
                   FRICTION_EDITS="1", FRICTION_COPIES=folder)
        if large:
            env["NDX_LARGE_FIXTURE"] = "1"
        start = time.monotonic()
        client = Client(root, instance)
        with subprocess.Popen([binary, "--bridge-probe"], cwd=folder, env=env) as process:
            try:
                for _ in range(600):
                    if process.poll() is not None:
                        raise AssertionError(("startup exit", process.returncode))
                    if (root/"source.friction").exists() and (root/"editor.sock").exists():
                        if client.call().get("Page", {}).get("scene_name") == "Unsaved-729":
                            break
                    time.sleep(.05)
                else:
                    raise TimeoutError("fixture did not become ready")
                print(instance, "launch to fixture inspect (s)", round(time.monotonic()-start, 3))
                yield client
            finally:
                (root/"finish").touch()
                try:
                    code = process.wait(timeout=60)
                except subprocess.TimeoutExpired:
                    process.kill()
                    raise
                if sys.exc_info()[0] is None:
                    assert code == 0, ("exit", code)


def binding(page):
    return dict(epoch=page["epoch"], revision=page["revision"])


def run(client):
    call = client.call
    assert call("hello", version=2)["Error"] == "unsupported"
    assert call(actor="x"*17000)["Error"] == "invalid"
    assert call(instance="absent")["Error"] == "missing"
    start = time.monotonic()
    old = client.inspect()
    print("metadata (s)", time.monotonic()-start)
    assert [old[k] for k in ("width", "height", "fps", "start", "end")] == [1280,720,30,0,59]
    target, sibling, background = old["objects"]
    assert target["selected"] and target["supported"] and not sibling["selected"]
    assert target["name"] == sibling["name"] == "Badge"
    assert target["handle"] != sibling["handle"] and not background["supported"]
    source = client.root/"source.friction"
    original = hashlib.sha256(source.read_bytes()).hexdigest()
    keys = [dict(frame=0, x=100), dict(frame=30, x=500)]
    handle = target["handle"]
    change = dict(**binding(old), keys=keys, operation_id="a")
    assert call("animate", handle=sibling["handle"], **change)["Error"] == "stale"
    assert call("animate", handle=handle, **{**change,"keys":keys[:1]})["Error"] == "invalid"
    assert client.inspect() == old
    start = time.monotonic()
    call("animate", handle=handle, drop=True, **change)
    print("edit to first response byte (s)", time.monotonic()-start)
    receipt = call("receipt", epoch=old["epoch"], operation_id="a")["Receipt"]
    assert call("animate", handle=handle, **change)["Receipt"] == receipt
    assert call("animate", handle=sibling["handle"], **change)["Error"] == "conflict"
    assert call("receipt", epoch=old["epoch"], operation_id="a", actor="other")["Error"] == "forbidden"
    edited = client.inspect(frame=15)
    assert edited["revision"] == receipt["revision"]
    assert edited["objects"][0]["x"] == 300 and edited["objects"][0]["keys"] == keys
    assert edited["objects"][1:] == [sibling, background]
    assert call("preview", **binding(old), frame=15)["Error"] == "stale"
    for frame, x in [(0,100),(15,300),(30,500)]:
        start = time.monotonic()
        data = call("preview", **binding(edited), frame=frame)["Artifact"]
        print("render", frame, "to decoded response (s)", time.monotonic()-start)
        assert binding(data) == binding(edited) and data["frame"] == frame
        check_pixels(base64.b64decode(data["png"], validate=True), x)
    assert call("undo", **binding(edited), operation_id="u")["Receipt"]
    undone = client.inspect()
    assert undone["objects"] == old["objects"]
    assert call("redo", **binding(undone), operation_id="r")["Receipt"]
    redone = client.inspect(frame=15)
    assert redone["objects"] == edited["objects"]
    moved = client.event("move")
    assert moved["objects"][0]["y"] == 200
    keys[1]["frame"] = 45
    update = dict(handle=handle, keys=keys, operation_id="retime")
    assert call("animate", **binding(redone), **update)["Error"] == "stale"
    assert client.inspect() == moved
    assert call("animate", **binding(moved), **update)["Receipt"]
    final = client.inspect()
    assert final["objects"][0]["keys"] == keys and final["objects"][0]["y"] == 200
    occupied = client.root/"occupied.friction"
    occupied.write_bytes(b"sentinel")
    for name in ["source.friction", "occupied.friction"]:
        assert call("save_copy", **binding(final), destination=name, operation_id="save")["Error"] == "conflict"
    assert occupied.read_bytes() == b"sentinel"
    assert call("save_copy", **binding(final), destination="copy.friction", operation_id="save")["Receipt"]
    assert hashlib.sha256(source.read_bytes()).hexdigest() == original
    page = final
    for _ in range(2):
        before = page
        page = client.event("reopen")
        assert page["epoch"] != before["epoch"]
        assert call("animate", **binding(before), **update)["Error"] == "stale"
        assert call("animate", **binding(page), **update)["Error"] == "stale"
        # The native loader uniquifies duplicate names. Compare ordered channels and protection.
        assert len(page["objects"]) == len(final["objects"])
        for obj, prev in zip(page["objects"], final["objects"]):
            for k in ("x","y","keys","type","supported"):
                assert obj[k] == prev[k], (obj, prev)
        assert page["objects"][0]["name"] in ("Badge", "Badge 0")
        assert [o["name"] for o in page["objects"][1:]] == ["Badge", "Background"]
    print("PASS native edit, history, stale controls, pixel bounds, retime, save and reload")


def pages(client):
    initial = client.inspect()
    page = initial
    handles = set()
    counts = []
    while True:
        objects = page["objects"]
        counts.append(len(objects))
        handles.update(obj["handle"] for obj in objects)
        if not page.get("cursor"):
            break
        page = client.inspect(**binding(initial), cursor=page["cursor"])
    assert counts == [50,50,1] and len(handles) == 101
    client.event("move")
    assert client.call(**binding(initial), cursor=initial["cursor"])["Error"] == "stale"
    print("PASS 101 handles, stale cursor")


if __name__ == "__main__":
    binary = Path(sys.argv[1]).resolve(strict=True)
    print("binary sha256", hashlib.sha256(binary.read_bytes()).hexdigest())
    with editor(binary) as first:
        hello = first.call("hello")
        run(first)
        with editor(binary, "two", large=True) as second:
            other = second.call("hello")
            assert hello["Instance"] != other["Instance"]
            assert hello["Generation"] != other["Generation"]
            pages(second)
    with editor(binary) as restarted:
        assert restarted.call("hello")["Generation"] != hello["Generation"]
    print("PASS instance separation and restart")
