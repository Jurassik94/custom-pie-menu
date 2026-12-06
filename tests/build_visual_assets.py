"""Build arrow controls without third-party libraries; run with standard Python."""
import math
import struct
import zlib
from pathlib import Path

folder = Path(__file__).resolve().parents[1] / 'custom_pie_menu' / 'assets'
directions = {'E': 0, 'NE': 45, 'N': 90, 'NW': 135,
              'W': 180, 'SW': 225, 'S': 270, 'SE': 315}


def chunk(kind, data):
    return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))


def in_polygon(x, y, points):
    inside = False
    for a, b in zip(points, points[1:] + points[:1]):
        if (a[1] > y) != (b[1] > y) and x < (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]) + a[0]:
            inside = not inside
    return inside


for name, degrees in directions.items():
    angle = math.radians(degrees)
    points = [(-8, -2), (1, -2), (1, -6), (8, 0), (1, 6), (1, 2), (-8, 2)]
    points = [(12 + x * math.cos(angle) - y * math.sin(angle),
               12 - x * math.sin(angle) - y * math.cos(angle)) for x, y in points]
    raw = bytearray()
    for y in range(24):
        raw.append(0)
        for x in range(24):
            coverage = sum(in_polygon(x + (sx + 0.5) / 4, y + (sy + 0.5) / 4, points)
                           for sx in range(4) for sy in range(4))
            raw.extend((235, 235, 235, round(255 * coverage / 16)))
    png = (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 24, 24, 8, 6, 0, 0, 0))
           + chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b''))
    (folder / ('arrow_' + name + '.png')).write_bytes(png)
print('Built eight direction icons')
