"""
Image input through Client: the same `images=[...]` call works for every
provider, and the image stays in the history so a follow-up question can
still refer to it.

Without an image argument, a test picture is drawn in memory and passed as
bytes, so the example runs without a file or Pillow. Needs a vision-capable
model (e.g. -m ollama:gemma3:4b).
"""

import argparse
import struct
import zlib

from llm7shi import Client
from llm7shi.utils import parse_model_args


def draw_test_png(size: int = 256) -> bytes:
    """Draw a red circle on a blue background as PNG bytes, using only the stdlib."""
    center, radius = size / 2, size * 0.3
    rows = []
    for y in range(size):
        row = bytearray(b"\0")  # filter type: none
        for x in range(size):
            inside = (x - center) ** 2 + (y - center) ** 2 <= radius ** 2
            row += b"\xe0\x20\x20" if inside else b"\x30\x60\xc0"
        rows.append(bytes(row))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    header = struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)  # 8-bit RGB
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
            + chunk(b"IDAT", zlib.compress(b"".join(rows))) + chunk(b"IEND", b""))


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("image", nargs="?", help="Image file to describe (default: a generated test picture)")
args = parse_model_args(parser=parser)

# a path is read by llm7shi; bytes are passed as-is with their type detected from the content
image = args.image or draw_test_png()

client = Client(model=args.model, include_thoughts=False)

print("--- First turn: the image is attached to this prompt ---")
client("Describe this image in one or two sentences.", images=[image])

print("\n--- Second turn: no image passed, the one in the history is used ---")
client("What colors appear in it? Answer with a short list.")
