"""The picture on the device screen, as the device sends it over USB."""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass

from .const import SCREEN_HEIGHT, SCREEN_WIDTH

# The picture arrives as a stream of 16-bit words. A token word holds a kind
# in its low four bits and a pixel count in the rest; RGB565 pixels follow.
_TOKEN_KIND_MASK = 0xF
_TOKEN_COUNT_SHIFT = 4
_KIND_PIXELS = 0  # followed by that many different pixels
_KIND_RUN = 1  # followed by one pixel, repeated that many times

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_PNG_TRUECOLOR_8_BIT = struct.pack(">BBBBB", 8, 2, 0, 0, 0)
_PNG_ROW_UNFILTERED = b"\0"


@dataclass(frozen=True)
class ScreenImage:
    """One screen picture: rows of RGB565 pixels, top row first."""

    pixels: tuple[int, ...]

    @classmethod
    def from_stream(cls, stream: bytes) -> ScreenImage:
        """Unpack the run-length encoded stream the device sends."""
        if len(stream) % 2:
            raise ValueError(f"odd screen data length {len(stream)}")
        words = struct.unpack(f"<{len(stream) // 2}H", stream)

        pixels: list[int] = []
        position = 0
        while position < len(words):
            token = words[position]
            count = token >> _TOKEN_COUNT_SHIFT
            kind = token & _TOKEN_KIND_MASK
            position += 1
            if kind == _KIND_RUN:
                pixels.extend(words[position : position + 1] * count)
                position += 1
            elif kind == _KIND_PIXELS:
                pixels.extend(words[position : position + count])
                position += count
            else:
                raise ValueError(f"unknown screen token {token:#06x}")

        if len(pixels) != SCREEN_WIDTH * SCREEN_HEIGHT:
            raise ValueError(f"screen data holds {len(pixels)} pixels")
        return cls(tuple(pixels))

    def to_png(self, scale: int = 1) -> bytes:
        """Encode the picture as a PNG, every pixel drawn ``scale`` times as large."""
        rows = bytearray()
        for top in range(0, len(self.pixels), SCREEN_WIDTH):
            row = bytearray(_PNG_ROW_UNFILTERED)
            for pixel in self.pixels[top : top + SCREEN_WIDTH]:
                row += _rgb565_to_rgb888(pixel) * scale
            rows += row * scale

        header = struct.pack(">II", SCREEN_WIDTH * scale, SCREEN_HEIGHT * scale)
        return (
            _PNG_SIGNATURE
            + _png_chunk(b"IHDR", header + _PNG_TRUECOLOR_8_BIT)
            + _png_chunk(b"IDAT", zlib.compress(bytes(rows)))
            + _png_chunk(b"IEND", b"")
        )


def _rgb565_to_rgb888(pixel: int) -> bytes:
    red, green, blue = pixel >> 11, (pixel >> 5) & 0x3F, pixel & 0x1F
    return bytes((red * 255 // 31, green * 255 // 63, blue * 255 // 31))


def _png_chunk(kind: bytes, data: bytes) -> bytes:
    checksum = zlib.crc32(kind + data)
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", checksum)
