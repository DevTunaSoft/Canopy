"""Numeric verification of CDX-MODERN-REAL-CAPTURE-1220 PNG artifacts.

Pure stdlib: PNG signature, IHDR geometry, chunk CRCs, IDAT deflate,
unfilter, pixel statistics, SHA-256. No image library, no trust in filenames.
"""
import hashlib
import json
import os
import struct
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
CAP = os.path.join(HERE, "captures")

FILES = [
    "window-interactive-1024x686.png",
    "desktop-interactive-1024x768.png",
    "desktop-interactive-swbackend-1024x768.png",
    "PRIOR-SYNTHETIC-1200x750.png",
]


def paeth(a, b, c):
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def decode(path):
    data = open(path, "rb").read()
    sig_ok = data[:8] == b"\x89PNG\r\n\x1a\n"
    assert sig_ok, "bad PNG signature"
    pos = 8
    idat = bytearray()
    chunks = []
    ihdr = None
    while pos < len(data):
        (length,) = struct.unpack(">I", data[pos:pos + 4])
        ctype = data[pos + 4:pos + 8]
        payload = data[pos + 8:pos + 8 + length]
        (crc,) = struct.unpack(">I", data[pos + 8 + length:pos + 12 + length])
        crc_ok = zlib.crc32(ctype + payload) & 0xFFFFFFFF == crc
        chunks.append((ctype.decode("ascii"), length, crc_ok))
        if ctype == b"IHDR":
            w, h, depth, color, comp, filt, inter = struct.unpack(">IIBBBBB", payload)
            ihdr = dict(width=w, height=h, bit_depth=depth, color_type=color,
                        compression=comp, filter=filt, interlace=inter)
        elif ctype == b"IDAT":
            idat.extend(payload)
        pos += 12 + length
        if ctype == b"IEND":
            break
    assert ihdr is not None and ihdr["bit_depth"] == 8 and ihdr["interlace"] == 0
    channels = {0: 1, 2: 3, 4: 2, 6: 4}[ihdr["color_type"]]
    w, h = ihdr["width"], ihdr["height"]
    stride = w * channels
    raw = zlib.decompress(bytes(idat))
    out = bytearray()
    prev = bytearray(stride)
    off = 0
    for _ in range(h):
        ft = raw[off]
        off += 1
        line = bytearray(raw[off:off + stride])
        off += stride
        for x in range(stride):
            a = line[x - channels] if x >= channels else 0
            b = prev[x]
            c = prev[x - channels] if x >= channels else 0
            if ft == 1:
                line[x] = (line[x] + a) & 0xFF
            elif ft == 2:
                line[x] = (line[x] + b) & 0xFF
            elif ft == 3:
                line[x] = (line[x] + ((a + b) // 2)) & 0xFF
            elif ft == 4:
                line[x] = (line[x] + paeth(a, b, c)) & 0xFF
            elif ft != 0:
                raise ValueError("bad filter %d" % ft)
        out.extend(line)
        prev = line
    samples = list(out)
    uniq = len(set(tuple(samples[i:i + channels])
                   for i in range(0, len(samples), channels)))
    mean = sum(samples) / len(samples)
    var = sum((v - mean) ** 2 for v in samples) / len(samples)
    return dict(
        path=os.path.relpath(path, HERE).replace("\\", "/"),
        sha256=hashlib.sha256(data).hexdigest(),
        bytes=len(data),
        png_signature_ok=sig_ok,
        ihdr=ihdr,
        chunks=chunks,
        all_chunk_crc_ok=all(c[2] for c in chunks),
        channels=channels,
        decoded_samples=len(samples),
        unique_colors=uniq,
        sample_mean=round(mean, 6),
        sample_stddev=round(var ** 0.5, 6),
        sample_min=min(samples),
        sample_max=max(samples),
        verdict="NON_BLANK" if uniq > 8 else "BLANK_OR_NEARLY_BLANK",
    )


if __name__ == "__main__":
    result = dict(task_id="CDX-MODERN-REAL-CAPTURE-1220",
                  verified_by="verify_png.py (stdlib PNG decode + SHA-256)",
                  artifacts=[decode(os.path.join(CAP, f)) for f in FILES])
    with open(os.path.join(HERE, "verification.json"), "w", encoding="utf-8") as fh:
        json.dump(result, fh, indent=2)
    for a in result["artifacts"]:
        print("%-46s %s %dx%d colors=%d stddev=%.5f %s sha=%s" % (
            a["path"], a["verdict"], a["ihdr"]["width"], a["ihdr"]["height"],
            a["unique_colors"], a["sample_stddev"], "crc_ok=" + str(a["all_chunk_crc_ok"]),
            a["sha256"]))
