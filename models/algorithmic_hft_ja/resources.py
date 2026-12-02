"""Consolidate identical indirect resources reachable from page resources."""

import hashlib
import zlib

import pikepdf as pdf

PROTECTED_KEYS = {
    "/StructParent",
    "/StructParents",
    "/Parent",
    "/Pg",
    "/OC",
    "/MCID",
    "/Ref",
    "/Properties",
    "/Metadata",
    "/PieceInfo",
    "/LastModified",
    "/NameTree",
}
PROTECTED_TYPES = {
    "/Catalog",
    "/Page",
    "/Pages",
    "/StructElem",
    "/OCG",
    "/OCMD",
    "/Annot",
    "/Action",
}


def digest(data):
    return hashlib.sha256(data).digest()


def frame(data):
    return len(data).to_bytes(4, "big") + data


def canonical_resources(document):
    known = {}
    active = set()
    first = {}
    merged = set()

    def walk(obj):
        key = obj.objgen if isinstance(obj, pdf.Object) and obj.is_indirect else None
        if key is not None:
            if key in known:
                return known[key]
            if key in active:
                return obj, digest(b"reference" + str(key).encode())
        is_stream = isinstance(obj, pdf.Stream)
        is_array = isinstance(obj, pdf.Array)
        if not (is_stream or is_array or isinstance(obj, pdf.Dictionary)):
            value = obj.unparse() if isinstance(obj, pdf.Object) else pdf.Array([obj]).unparse()
            return obj, digest(b"v" + frame(value))
        node = obj.stream_dict if is_stream else obj
        if not is_array and (
            any(k in node for k in PROTECTED_KEYS) or str(node.get("/Type", "")) in PROTECTED_TYPES
        ):
            return obj, digest(b"ignored" + frame(str(key).encode()) + frame(node.unparse()))
        if key is not None:
            active.add(key)
        hasher = hashlib.sha256(b"s" if is_stream else b"a" if is_array else b"d")
        keys = (
            range(len(node))
            if is_array
            else sorted(str(k) for k in node.keys() if not (is_stream and k == "/Length"))
        )
        for field in keys:
            child = node[field]
            replacement, signature = walk(child)
            if (
                isinstance(child, pdf.Object)
                and child.is_indirect
                and replacement.objgen != child.objgen
            ):
                node[field] = replacement
            if not is_array:
                hasher.update(frame(field.encode()))
            hasher.update(signature)
        if is_stream:
            raw = obj.read_raw_bytes()
            if node.get("/Filter") == pdf.Name.FlateDecode:
                raw = zlib.decompress(raw)
            hasher.update(digest(raw))
        signature = hasher.digest()
        preferred = obj
        if key is not None:
            active.remove(key)
            preferred = first.setdefault(signature, obj)
            known[key] = preferred, signature
            if preferred.objgen != key:
                merged.add(key)
        return preferred, signature

    for page in document.pages:
        resources = page.obj.get("/Resources")
        if resources is not None:
            replacement, _ = walk(resources)
            if resources.is_indirect and resources.objgen != replacement.objgen:
                page.obj.Resources = replacement
    return len(merged)
