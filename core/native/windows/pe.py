"""Transitional PE32+ image packer for direct AXIOM machine code.

No assembler, linker, generated C or runtime dependency in the emitted image.
This bootstrap module must eventually migrate to AXIOM with the emitter.
Only leaf smoke stubs are supported by the initial milestone; non-leaf
application code needs Windows unwind metadata before production integration.
"""
import struct

MACHINES = {"x64": 0x8664, "arm64": 0xAA64}
FILE_ALIGN = 512
SECTION_ALIGN = 4096
IMAGE_BASE = 0x140000000


def align(n, a):
    return (n + a - 1) & -a


def pack(fmt, *values):
    return struct.pack("<" + fmt, *values)


def image(target, code, *, entry=0, imports=(), data=b"", bss=0):
    """Build deterministic PE bytes and return (bytes, section RVAs, IAT RVAs).

    imports: sequence of (DLL ASCII name, tuple of symbol ASCII names).
    code must be position independent; IAT/data RVAs are deterministic for
    fixed section lengths. Emit placeholder code then rebuild with fixups.
    No absolute VA fixups or unwind directory are supported at this stage.
    """
    machine = MACHINES[target]
    if not isinstance(code, bytes) or not code or not 0 <= entry < len(code):
        raise ValueError("invalid code or entry")
    if target == "arm64" and (len(code) % 4 or entry % 4):
        raise ValueError("unaligned ARM64 instructions")
    if not isinstance(data, bytes) or not 0 <= bss <= 64 * 1024 * 1024:
        raise ValueError("invalid data/bss")
    groups = []
    seen = set()
    for dll, names in imports:
        names = tuple(names)
        if not names or dll.lower() in seen:
            raise ValueError("empty or duplicate import group")
        seen.add(dll.lower())
        for s in (dll,) + names:
            if not s or not s.isascii() or "\0" in s:
                raise ValueError("invalid import name")
        if len(set(names)) != len(names):
            raise ValueError("duplicate import symbol")
        groups.append((dll, names))
    text_rva = SECTION_ALIGN
    data_rva = align(text_rva + len(code), SECTION_ALIGN)
    idata_rva = align(data_rva + max(1, len(data) + bss), SECTION_ALIGN)
    # Import descriptors, lookup tables, one contiguous IAT, then strings.
    blob = bytearray(20 * (len(groups) + 1))
    ilts = []
    for _, names in groups:
        while len(blob) % 8:
            blob.append(0)
        ilts.append(len(blob))
        blob.extend(bytes(8 * (len(names) + 1)))
    iat_start = align(len(blob), 8)
    blob.extend(bytes(iat_start - len(blob)))
    iats = []
    for _, names in groups:
        iats.append(len(blob))
        blob.extend(bytes(8 * (len(names) + 1)))
    iat_size = len(blob) - iat_start
    addresses = {}
    for g, (dll, names) in enumerate(groups):
        dll_off = len(blob)
        blob.extend(dll.encode("ascii") + b"\0")
        for j, name in enumerate(names):
            if len(blob) % 2:
                blob.append(0)
            hint = len(blob)
            blob.extend(b"\0\0" + name.encode("ascii") + b"\0")
            for table in (ilts[g], iats[g]):
                struct.pack_into("<Q", blob, table + 8*j, idata_rva + hint)
            addresses[(dll, name)] = idata_rva + iats[g] + 8*j
        struct.pack_into("<IIIII", blob, 20*g, idata_rva + ilts[g], 0, 0,
                         idata_rva + dll_off, idata_rva + iats[g])
    # A relocation directory with one ABSOLUTE padding entry pair. There are
    # no absolute addresses in supported code, so rebasing needs no patches.
    reloc_rva = align(idata_rva + max(1, len(blob)), SECTION_ALIGN)
    reloc = pack("IIHH", text_rva, 12, 0, 0)
    sections = [
        (b".text", text_rva, len(code), code, 0x60000020),
        (b".data", data_rva, max(1, len(data)+bss), data, 0xC0000040),
        (b".idata", idata_rva, len(blob), bytes(blob), 0xC0000040),
        (b".reloc", reloc_rva, len(reloc), reloc, 0x42000040),
    ]
    peoff = 0x80
    optsize = 240
    headers = align(peoff + 4 + 20 + optsize + 40*len(sections), FILE_ALIGN)
    size_image = align(reloc_rva + len(reloc), SECTION_ALIGN)
    if size_image >= 0x80000000:
        raise ValueError("image too large")
    dos = bytearray(peoff)
    dos[:2] = b"MZ"
    struct.pack_into("<I", dos, 0x3c, peoff)
    out = dos + b"PE\0\0" + pack("HHIIIHH", machine, len(sections), 0, 0, 0,
                                   optsize, 0x0022)
    raw_sizes = [align(len(s[3]), FILE_ALIGN) for s in sections]
    opt = bytearray(optsize)
    struct.pack_into("<HBBIIIIIQII", opt, 0, 0x20b, 0, 0, raw_sizes[0],
                     sum(raw_sizes[1:]), bss, text_rva+entry, text_rva,
                     IMAGE_BASE, SECTION_ALIGN, FILE_ALIGN)
    struct.pack_into("<HHHHHHIIIIHH", opt, 40, 6, 0, 0, 0, 6, 0,
                     0, size_image, headers, 0, 2, 0x8160)
    struct.pack_into("<QQQQII", opt, 72, 0x100000, 0x1000,
                     0x100000, 0x1000, 0, 16)
    def directory(i, rva, size):
        struct.pack_into("<II", opt, 112 + 8*i, rva, size)
    if groups:
        directory(1, idata_rva, 20*(len(groups)+1))
        directory(12, idata_rva+iat_start, iat_size)
    directory(5, reloc_rva, len(reloc))
    out.extend(opt)
    offset = headers
    for (name, rva, vsize, payload, flags), raw in zip(sections, raw_sizes):
        out.extend(pack("8sIIIIIIHHI", name, vsize, rva, raw,
                        offset if raw else 0, 0, 0, 0, 0, flags))
        offset += raw
    out.extend(bytes(headers-len(out)))
    for s, raw in zip(sections, raw_sizes):
        out.extend(s[3])
        out.extend(bytes(raw-len(s[3])))
    return bytes(out), {s[0].decode(): s[1] for s in sections}, addresses


def smoke(target):
    """Leaf entry returns 0; imports exercise the loader tables, not calls."""
    code = bytes.fromhex("31c0c3" if target == "x64" else "00008052c0035fd6")
    return image(target, code, imports=(("kernel32.dll", ("ExitProcess",)),),
                 bss=4096)[0]
