"""Check the single-scene header written by app/evfileio.cpp at d91bdf40."""

import struct
import sys
from pathlib import Path

# eWriteStream uses native little-endian fields without padding on x86_64.
# Checkpoint, count, current frame, clip, width, height, fps, min, max.
HEADER = struct.Struct("<qii?iidii")


def check(path):
    with path.open("rb") as stream:
        data = stream.read(HEADER.size)
    if len(data) != HEADER.size:
        raise ValueError(f"short scene header in {path}")
    checkpoint, count, _, _, *description = HEADER.unpack(data)
    if (checkpoint, count) != (0, 1) or description != [1280, 720, 30, 0, 59]:
        raise ValueError(f"unexpected scene header in {path}: {HEADER.unpack(data)}")
    print(f"{path.name} 1280x720 30fps frames=0-59")


if __name__ == "__main__":
    for name in sys.argv[1:]:
        check(Path(name))
