"""Рисует studio/web/icon.ico (зелёный квадрат с белой «R») без сторонних библиотек."""
import struct
from pathlib import Path

GLYPH = ["11110", "10001", "10001", "11110", "10100", "10010", "10001"]  # 5x7 «R»


def image(n):
    px = []
    r = n // 5                       # радиус скругления
    cell = n // 10                   # размер пикселя глифа
    gx, gy = (n - 5 * cell) // 2, (n - 7 * cell) // 2
    for y in range(n):
        row = []
        for x in range(n):
            cx, cy = min(x, n - 1 - x), min(y, n - 1 - y)
            inside = not (cx < r and cy < r and (r - cx) ** 2 + (r - cy) ** 2 > r * r)
            gxi, gyi = (x - gx) // cell, (y - gy) // cell
            white = 0 <= gxi < 5 and 0 <= gyi < 7 and x >= gx and y >= gy and GLYPH[gyi][gxi] == "1"
            if not inside:
                row.append((0, 0, 0, 0))
            elif white:
                row.append((255, 255, 255, 255))
            else:
                row.append((0, 160, 70, 255))
        px.append(row)
    # BMP внутри ICO: BGRA снизу вверх + пустая маска
    data = b"".join(bytes((b, g, r_, a)) for row in reversed(px) for (r_, g, b, a) in row)
    mask = b"\x00" * (((n + 31) // 32) * 4 * n)
    hdr = struct.pack("<IiiHHIIiiII", 40, n, n * 2, 1, 32, 0, len(data) + len(mask), 0, 0, 0, 0)
    return hdr + data + mask


sizes = [16, 32, 48, 64, 128]
imgs = [image(n) for n in sizes]
out = struct.pack("<HHH", 0, 1, len(sizes))
off = 6 + 16 * len(sizes)
for n, im in zip(sizes, imgs):
    out += struct.pack("<BBBBHHII", n % 256, n % 256, 0, 0, 1, 32, len(im), off)
    off += len(im)
out += b"".join(imgs)
Path(__file__).resolve().parent.parent.joinpath("studio", "web", "icon.ico").write_bytes(out)
print("ok", len(out))
