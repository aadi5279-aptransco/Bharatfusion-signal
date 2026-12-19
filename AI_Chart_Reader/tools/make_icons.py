"""Draw the extension icons (dark tile, two green and one red candle) as PNG files with plain Python."""
import struct
import sys
import zlib
from pathlib import Path

BG = (11, 15, 20, 255)
GREEN = (34, 197, 94, 255)
RED = (239, 68, 68, 255)
WICK = (148, 163, 184, 255)
CLEAR = (0, 0, 0, 0)

# Candles on a 16-unit grid: (x, body top, body bottom, wick top, wick bottom, colour)
CANDLES = [(3, 8, 12, 6, 14, GREEN), (7, 5, 10, 3, 12, RED), (11, 3, 8, 1, 10, GREEN)]


def pixel(x, y, n):
    u = 16 / n
    gx, gy = (x + 0.5) * u, (y + 0.5) * u
    r = 3.2
    cx = min(max(gx, r), 16 - r)
    cy = min(max(gy, r), 16 - r)
    if (gx - cx) ** 2 + (gy - cy) ** 2 > r * r:
        return CLEAR
    for x0, top, bottom, wtop, wbottom, colour in CANDLES:
        if x0 <= gx < x0 + 2.4 and top <= gy < bottom:
            return colour
        if x0 + 0.9 <= gx < x0 + 1.5 and wtop <= gy < wbottom:
            return WICK
    return BG


def png(n):
    rows = b''.join(b'\x00' + b''.join(bytes(pixel(x, y, n)) for x in range(n)) for y in range(n))
    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data) & 0xFFFFFFFF)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', n, n, 8, 6, 0, 0, 0)) +
            chunk(b'IDAT', zlib.compress(rows, 9)) + chunk(b'IEND', b''))


def main(folder):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    for n in (16, 32, 48, 128):
        (folder / f'icon{n}.png').write_bytes(png(n))


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent / 'extension' / 'icons')
