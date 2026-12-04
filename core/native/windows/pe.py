"""Transitional PE32+ image packer for direct AXIOM machine code.

No assembler, linker, generated C or runtime dependency in the emitted image.
This bootstrap module must eventually migrate to AXIOM with the emitter.
Supports caller-supplied relocation and unwind records. The emitter remains
responsible for correct machine code and matching unwind descriptions.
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


def image(target, code, *, entry=0, imports=(), data=b"", bss=0,
          relocations=(), unwind=()):
    """Build deterministic PE bytes and return (bytes, section RVAs, IAT RVAs).

    imports: sequence of (DLL ASCII name, tuple of symbol ASCII names).
    code must be position independent; IAT/data RVAs are deterministic for
    fixed section lengths. Emit placeholder code then rebuild with fixups.
    relocations: (section, byte_offset) pairs for initialized DIR64 values.
    unwind: x64 (begin, end, UNWIND_INFO bytes); ARM64 (begin, packed word).
    Offsets are relative to .text. ARM64 unpacked xdata is not supported yet.
    Supplied metadata must describe the actual prologue/epilogue.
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
    # DIR64 fixups grouped by 4 KiB page. Only initialized bytes may be
    # relocated; the caller must have encoded preferred-base addresses.
    pages = {}
    seen_fixups = set()
    for section, off in relocations:
        if section == ".text":
            base, length = text_rva, len(code)
        elif section == ".data":
            base, length = data_rva, len(data)
        else:
            raise ValueError("invalid relocation section")
        if not isinstance(off, int) or off < 0 or off + 8 > length:
            raise ValueError("relocation outside initialized bytes")
        rva = base + off
        if any(rva + k in seen_fixups for k in range(8)):
            raise ValueError("overlapping relocation")
        seen_fixups.update(rva + k for k in range(8))
        pages.setdefault(rva & ~4095, []).append(0xA000 | (rva & 4095))
    reloc = bytearray()
    for page, entries in sorted(pages.items()):
        entries.sort()
        if len(entries) % 2:
            entries.append(0)
        reloc.extend(pack("II", page, 8 + 2*len(entries)))
        reloc.extend(pack("H"*len(entries), *entries))
    if not reloc:
        reloc.extend(pack("IIHH", text_rva, 12, 0, 0))
    reloc_rva = align(idata_rva + max(1, len(blob)), SECTION_ALIGN)
    pdata_rva = align(reloc_rva + len(reloc), SECTION_ALIGN)
    records = sorted(unwind, key=lambda x: x[0])
    pdata = bytearray()
    xdata = bytearray()
    xdata_rva = align(pdata_rva + len(records)*(12 if target == "x64" else 8),
                      SECTION_ALIGN)
    previous_end = 0
    for record in records:
        if target == "x64":
            begin, end, info = record
            if (not isinstance(info, bytes) or len(info) < 4 or
                    info[0] != 1 or info[1] > end-begin or
                    len(info) != align(4+2*info[2], 4)):
                raise ValueError("expected standalone version-1 UNWIND_INFO")
            info_off = len(xdata)
            xdata.extend(info)
            pdata.extend(pack("III", text_rva+begin, text_rva+end,
                              xdata_rva+info_off))
        else:
            begin, word = record
            if not isinstance(word, int) or not 0 <= word <= 0xffffffff or word & 3 != 1:
                raise ValueError("expected ARM64 packed function record")
            end = begin + 4*((word >> 2) & 0x7ff)
            if begin % 4:
                raise ValueError("unaligned ARM64 unwind function")
            pdata.extend(pack("II", text_rva+begin, word))
        if not previous_end <= begin < end <= len(code):
            raise ValueError("invalid or overlapping unwind function")
        previous_end = end
    sections = [
        (b".text", text_rva, len(code), code, 0x60000020),
        (b".data", data_rva, max(1, len(data)+bss), data, 0xC0000040),
        (b".idata", idata_rva, len(blob), bytes(blob), 0xC0000040),
        (b".reloc", reloc_rva, len(reloc), bytes(reloc), 0x42000040),
    ]
    if pdata:
        sections.append((b".pdata", pdata_rva, len(pdata), bytes(pdata), 0x40000040))
    if xdata:
        sections.append((b".xdata", xdata_rva, len(xdata), bytes(xdata), 0x40000040))
    peoff = 0x80
    optsize = 240
    headers = align(peoff + 4 + 20 + optsize + 40*len(sections), FILE_ALIGN)
    size_image = align(sections[-1][1] + sections[-1][2], SECTION_ALIGN)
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
    if pdata:
        directory(3, pdata_rva, len(pdata))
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
