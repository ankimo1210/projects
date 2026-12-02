"""Share identical filled paths and give their references page-local names."""

import hashlib
import re
import zlib
from collections import Counter

import pikepdf as pdf

PAGE_MATRIX = b"0.750000 0.000000 0.000000 -0.750000"
FILL = re.compile(rb"(?m)^q\n([-0-9. ]+ cm)\n([-0-9. ]+ (?:rg|g))\n([^qQ/]+?\nf\*?)\nQ(?=\n|$)")
COORDINATE = re.compile(rb"-?[\d.]+")
PATH_LINE = re.compile(rb"(?:[-0-9. ]+ [mlc]|h|f\*?)")
DECIMAL = re.compile(rb"(?<![0-9.])-?[0-9]+\.[0-9]+")
UNSAFE = re.compile(rb"[()<>%]|(?<!\S)(?:BI|ID|EI)(?!\S)")
LOCAL_DO = re.compile(rb"/hf[0-9a-f]+(?=\s+Do\b)")
LETTERS = b"abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"


def trim_decimal(match):
    value = match[0].rstrip(b"0").rstrip(b".")
    return b"0" if value in (b"", b"-0") else value


def identifier(path):
    return hashlib.blake2b(path, digest_size=16).digest()


def outlined_pages(document):
    for form in document.objects:
        if not isinstance(form, pdf.Stream) or form.get("/Subtype") != pdf.Name.Form:
            continue
        if form.get("/Length", 0) < 12000:
            continue
        data = form.read_bytes()
        if PAGE_MATRIX in data[:250] and not UNSAFE.search(data):
            yield form


def outline_stream(document, path):
    # Each Bezier curve stays within its control points; this box cannot clip
    # the accepted fills. Strokes, strings and arbitrary operators are excluded.
    if not all(PATH_LINE.fullmatch(line) for line in path.splitlines()):
        return None
    if any(abs(float(n)) >= 500 for n in COORDINATE.findall(path)):
        return None
    obj = document.make_stream(DECIMAL.sub(trim_decimal, path) + b"\n")
    obj.Type = pdf.Name.XObject
    obj.Subtype = pdf.Name.Form
    obj.BBox = pdf.Array([-1024, -1024, 1024, 1024])
    obj.Resources = pdf.Dictionary()
    return obj


def share_outlines(document):
    forms = list(outlined_pages(document))
    counts = Counter()
    for form in forms:
        counts.update(identifier(m[3]) for m in FILL.finditer(form.read_bytes()))

    outlines = {}
    for form in forms:
        used = {}

        def replace_fill(match, used=used):
            path = match[3]
            key = identifier(path)
            if counts[key] < 5:
                return match[0]
            if key not in outlines:
                obj = outline_stream(document, path)
                if obj is None:
                    return match[0]
                outlines[key] = (f"/hf{len(outlines):x}", obj)
            name, obj = outlines[key]
            used[name] = obj
            return b"q\n" + match[1] + b"\n" + match[2] + b"\n" + name.encode() + b" Do\nQ"

        data = FILL.sub(replace_fill, form.read_bytes())
        data = b"".join(
            DECIMAL.sub(trim_decimal, line)
            if line[:1] in b"-.0123456789" and b"/" not in line
            else line
            for line in data.splitlines(keepends=True)
        )
        if used:
            resources = pdf.Dictionary(form.get("/Resources", pdf.Dictionary()))
            xobjects = pdf.Dictionary(resources.get("/XObject", pdf.Dictionary()))
            for name, obj in used.items():
                if name in xobjects:
                    raise ValueError(f"Outline name already in use: {name}")
                xobjects[name] = obj
            resources.XObject = xobjects
            form.Resources = resources
        form.write(zlib.compress(data, 9), filter=pdf.Name.FlateDecode)
    document.remove_unreferenced_resources()
    return len(forms), len(outlines)


def resource_name(index):
    value = bytes([LETTERS[index % len(LETTERS)]])
    while index >= len(LETTERS):
        index = index // len(LETTERS) - 1
        value = bytes([LETTERS[index % len(LETTERS)]]) + value
    return b"/" + value


def shorten_outline_names(document):
    count = 0
    for form in list(document.objects):
        if not isinstance(form, pdf.Stream) or form.get("/Subtype") != pdf.Name.Form:
            continue
        resources = form.get("/Resources")
        xobjects = resources.get("/XObject") if isinstance(resources, pdf.Dictionary) else None
        if not isinstance(xobjects, pdf.Dictionary):
            continue
        names = {str(k).encode() for k in xobjects.keys()}
        outlines = {k for k in names if re.fullmatch(rb"/hf[0-9a-f]+", k)}
        if not outlines:
            continue
        data = form.read_bytes()
        counts = Counter(m[0] for m in LOCAL_DO.finditer(data))
        if set(counts) != outlines or UNSAFE.search(data):
            raise ValueError("Cannot safely shorten this form's outline references.")
        other = names - outlines
        mapping = {}
        index = 0
        for key, _ in counts.most_common():
            while resource_name(index) in other:
                index += 1
            mapping[key] = resource_name(index)
            index += 1
        new_objects = pdf.Dictionary({key.decode(): xobjects[key.decode()] for key in other})
        for old, new in mapping.items():
            new_objects[new.decode()] = xobjects[old.decode()]
        res = pdf.Dictionary(resources)
        res.XObject = document.make_indirect(new_objects)
        form.Resources = res
        data = LOCAL_DO.sub(lambda m, mapping=mapping: mapping[m[0]], data)
        form.write(zlib.compress(data, 7), filter=pdf.Name.FlateDecode)
        count += 1
    return count
