"""Format and size of a PNG, JPEG or WebP picture, read from its header. No image library needed."""
from __future__ import annotations

import struct

MIME = {'png': 'image/png', 'jpeg': 'image/jpeg', 'webp': 'image/webp'}
EXT = {'png': '.png', 'jpeg': '.jpg', 'webp': '.webp'}


def image_info(data: bytes):
    """Return (format, width, height). Raises ValueError for anything that is not a whole picture header."""
    if not isinstance(data, (bytes, bytearray)) or len(data) < 32:
        raise ValueError('The picture is empty or cut short.')
    if data[:8] == b'\x89PNG\r\n\x1a\n' and data[12:16] == b'IHDR':
        w, h = struct.unpack('>II', data[16:24])
        return 'png', w, h
    if data[:3] == b'\xff\xd8\xff':
        return ('jpeg',) + _jpeg_size(data)
    if data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        return ('webp',) + _webp_size(data)
    raise ValueError('Only PNG, JPEG or WebP pictures are accepted.')


def _jpeg_size(data):
    i = 2
    while i + 9 < len(data):
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        length = struct.unpack('>H', data[i + 2:i + 4])[0]
        if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            h, w = struct.unpack('>HH', data[i + 5:i + 9])
            return w, h
        i += 2 + length
    raise ValueError('The JPEG picture has no size header.')


def _webp_size(data):
    chunk = data[12:16]
    if chunk == b'VP8 ' and len(data) >= 30:
        w, h = struct.unpack('<HH', data[26:30])
        return w & 0x3FFF, h & 0x3FFF
    if chunk == b'VP8L' and len(data) >= 25:
        b = data[21:25]
        w = 1 + (((b[1] & 0x3F) << 8) | b[0])
        h = 1 + (((b[3] & 0x0F) << 10) | (b[2] << 2) | ((b[1] & 0xC0) >> 6))
        return w, h
    if chunk == b'VP8X' and len(data) >= 30:
        w = 1 + int.from_bytes(data[24:27], 'little')
        h = 1 + int.from_bytes(data[27:30], 'little')
        return w, h
    raise ValueError('The WebP picture has no size header.')
