"""Re-encode JPEG entropy tables and losslessly compress PDF streams."""

import ctypes
import ctypes.util
import hashlib
import io
import re
import subprocess
import threading
import zlib
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

import pikepdf as pdf
from PIL import Image


def jpeg_candidate(tool, raw):
    def transcode(data, progressive=False):
        args = [tool, "-copy", "all", "-optimize"]
        if progressive:
            args.append("-progressive")
        result = subprocess.run(args, input=data, capture_output=True)
        return result.stdout if result.returncode == 0 else None

    sequential = transcode(raw)
    if not sequential:
        return None
    progressive = transcode(raw, progressive=True)
    candidates = sorted((v for v in (sequential, progressive) if v and len(v) < len(raw)), key=len)
    for candidate in candidates:
        with Image.open(io.BytesIO(raw)) as a, Image.open(io.BytesIO(candidate)) as b:
            same = (
                a.mode == b.mode
                and a.size == b.size
                and a.getbands() == b.getbands()
                and a.quantization == b.quantization
                and a.layer == b.layer
                and a.tobytes() == b.tobytes()
            )
        # A second entropy-only transformation checks the JPEG coefficients and markers.
        if same and transcode(candidate) == sequential:
            return candidate
    return None


def optimize_jpegs(document, tool, jobs):
    streams = []
    unique = {}
    for obj in document.objects:
        if not isinstance(obj, pdf.Stream) or obj.get("/Subtype") != pdf.Name.Image:
            continue
        if obj.get("/Filter") != pdf.Name.DCTDecode:
            continue
        raw = obj.read_raw_bytes()
        key = hashlib.sha256(raw).digest()
        unique.setdefault(key, raw)
        streams.append((obj, key))
    with ThreadPoolExecutor(jobs) as pool:
        optimized = dict(
            zip(
                unique,
                pool.map(lambda raw: jpeg_candidate(tool, raw), unique.values()),
                strict=True,
            )
        )
    changed = 0
    for stream, key in streams:
        data = optimized[key]
        if data is not None:
            stream.write(data, filter=pdf.Name.DCTDecode, decode_parms=stream.get("/DecodeParms"))
            changed += 1
    return changed


UNSAFE = re.compile(rb"[()<>\[\]%]|(?<!\S)(?:BI|ID|EI)(?!\S)")
GEOMETRY = re.compile(
    rb"^[\t ]*((?:[-+.\d]+[\t ]+)+)(cm|m|l|c|v|y|re|rg|RG|g|G|w|j|J|M|i|k|K)[\t ]*$", re.M
)
NUMBER = re.compile(rb"^[+-]?(?:\d+\.?\d*|\.\d+)$")


@lru_cache(65536)
def shorten_number(token):
    if b"." not in token:
        return token
    whole, fraction = token.split(b".")
    fraction = fraction.rstrip(b"0")
    if not fraction:
        return b"0" if whole in (b"", b"-", b"+", b"-0", b"+0") else whole
    if whole == b"0":
        whole = b""
    elif whole == b"-0":
        whole = b"-"
    return whole + b"." + fraction


def compact_operands(match):
    terms = match[1].split()
    if not all(NUMBER.fullmatch(term) for term in terms):
        return match[0]
    return b" ".join([*(shorten_number(t) for t in terms), match[2]])


class Deflater:
    def __init__(self):
        library = ctypes.util.find_library("deflate")
        if library is None:
            raise RuntimeError("libdeflate is required")
        self.lib = ctypes.CDLL(library)
        self.local = threading.local()
        self.allocated = []
        ptr, size = ctypes.c_void_p, ctypes.c_size_t
        for name, args, result in [
            ("libdeflate_alloc_compressor", [ctypes.c_int], ptr),
            ("libdeflate_free_compressor", [ptr], None),
            ("libdeflate_zlib_compress_bound", [ptr, size], size),
            ("libdeflate_zlib_compress", [ptr, ptr, size, ptr, size], size),
        ]:
            func = getattr(self.lib, name)
            func.argtypes = args
            func.restype = result

    def compress(self, raw):
        if not hasattr(self.local, "compressor"):
            pointer = self.lib.libdeflate_alloc_compressor(12)
            if not pointer:
                raise MemoryError("Unable to allocate libdeflate compressor")
            self.local.compressor = pointer
            self.allocated.append(pointer)
        pointer = self.local.compressor
        buffer = ctypes.create_string_buffer(
            self.lib.libdeflate_zlib_compress_bound(pointer, len(raw))
        )
        length = self.lib.libdeflate_zlib_compress(pointer, raw, len(raw), buffer, len(buffer))
        if not length:
            raise RuntimeError("libdeflate failed to compress a stream")
        return buffer.raw[:length]

    def close(self):
        for pointer in self.allocated:
            self.lib.libdeflate_free_compressor(pointer)


def optimize_flate(document, jobs):
    deflater = Deflater()

    def transform(record):
        _, encoded, is_form = record
        raw = zlib.decompress(encoded)
        if is_form and len(raw) > 90 and b"00 " in raw and not UNSAFE.search(raw):
            raw = GEOMETRY.sub(compact_operands, raw)
        alternative = deflater.compress(raw)
        return alternative if len(alternative) < len(encoded) else None

    def apply(pool, batch):
        changed = 0
        for (stream, _, _), new in zip(batch, pool.map(transform, batch), strict=True):
            if new is not None:
                stream.write(
                    new, filter=pdf.Name.FlateDecode, decode_parms=stream.get("/DecodeParms")
                )
                changed += 1
        return changed

    changed = 0
    try:
        with ThreadPoolExecutor(jobs) as pool:
            batch, size = [], 0
            for stream in document.objects:
                if (
                    not isinstance(stream, pdf.Stream)
                    or stream.get("/Filter") != pdf.Name.FlateDecode
                ):
                    continue
                encoded = stream.read_raw_bytes()
                if len(encoded) < 25:
                    continue
                batch.append((stream, encoded, stream.get("/Subtype") == pdf.Name.Form))
                size += len(encoded)
                if size > 2_600_000 or len(batch) >= 500:
                    changed += apply(pool, batch)
                    batch, size = [], 0
            if batch:
                changed += apply(pool, batch)
    finally:
        deflater.close()
    return changed
