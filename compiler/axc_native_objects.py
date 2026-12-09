"""Build-time native object inspection. Never loads or executes an artifact.

Initial profile: little-endian ELF64 relocatable objects, AArch64 and x86-64.
Only defined global function symbols in allocated executable PROGBITS sections
are admitted. Resolution does not imply relocation or ABI compatibility.
"""
import struct
from dataclasses import dataclass
from axc_parse import CompileError

MACHINES = {"arm64": 183, "x86_64": 62}

@dataclass(frozen=True)
class NativeSymbol:
    name: str
    target: str
    section: int
    offset: int
    size: int
    code: bytes
    alignment: int
    has_relocations: bool
    image: bytes
    relocations: tuple

def resolve_function(data, target, name):
    def fail(message):
        raise CompileError("native object: " + message)
    def region(offset, size):
        if offset < 0 or size < 0 or offset > len(data) or size > len(data)-offset:
            fail("truncated file region")
        return data[offset:offset+size]
    def unpack(fmt, offset):
        return struct.unpack(fmt, region(offset, struct.calcsize(fmt)))
    if target not in MACHINES:
        fail("unsupported native target " + target)
    if not name or "\x00" in name:
        fail("invalid symbol name")
    ident = region(0, 16)
    if ident[:7] != b"\x7fELF\x02\x01\x01":
        fail("expected little-endian ELF64")
    kind, machine, version, entry, phoff, shoff, flags, ehsize, phentsize, phnum, shentsize, shnum, shstrndx = unpack("<HHIQQQIHHHHHH", 16)
    if kind != 1 or version != 1 or ehsize != 64 or phnum:
        fail("expected relocatable ELF object")
    if machine != MACHINES[target]:
        fail("target architecture mismatch")
    if shentsize != 64 or not shnum or shoff < 64 or shstrndx == 0xffff:
        fail("unsupported section table")
    region(shoff, shnum*64)
    sections = [unpack("<IIQQQQIIQQ", shoff+i*64) for i in range(shnum)]
    matches = []
    for sec in sections:
        _, stype, _, _, off, size, link, _, _, entsize = sec
        if stype != 2:  # SHT_SYMTAB
            continue
        if entsize != 24 or size % 24 or not 0 < link < shnum:
            fail("invalid symbol table")
        strings = sections[link]
        if strings[1] != 3:
            fail("invalid symbol string table")
        names = region(strings[4], strings[5])
        region(off, size)
        for cursor in range(off, off+size, 24):
            no, info, other, index, value, length = unpack("<IBBHQQ", cursor)
            if no >= len(names):
                fail("invalid symbol name offset")
            end = names.find(b"\0", no)
            if end < 0:
                fail("unterminated symbol name")
            if names[no:end] != name.encode("utf-8"):
                continue
            if index == 0:  # undefined reference is not a definition
                continue
            if info >> 4 != 1 or info & 15 != 2 or other & 3 != 0:
                fail("symbol is not a default-visible global function")
            if not 0 < index < shnum or index >= 0xff00 or not length:
                fail("unsupported function section or size")
            _, skind, sflags, _, soff, ssize, _, _, align, _ = sections[index]
            if skind != 1 or sflags & 6 != 6 or sflags & 1:
                fail("function must be in an allocated non-writable executable section")
            if value > ssize or length > ssize-value:
                fail("function exceeds section")
            if align and align & (align-1):
                fail("invalid section alignment")
            if target == "arm64" and (value % 4 or length % 4 or align < 4):
                fail("unaligned AArch64 function")
            region(soff, ssize)
            relocs = []
            for relsec in sections:
                _, rtype, _, _, roff, rsize, rlink, rtarget, _, rentsize = relsec
                if rtype not in (4, 9) or rtarget != index or not rsize:
                    continue
                # Preserve raw relocation identity for the restricted linker.
                # REL (implicit addends) is not part of this initial profile.
                if rtype != 4 or rentsize != 24 or rsize % 24 or not 0 < rlink < shnum:
                    relocs.append((None, None, None, None, None))
                    continue
                symtab = sections[rlink]
                if symtab[1] != 2 or symtab[9] != 24 or symtab[5] % 24:
                    fail("invalid relocation symbol table")
                region(symtab[4], symtab[5])
                region(roff, rsize)
                for rp in range(roff, roff+rsize, 24):
                    patch, rinfo, addend = unpack("<QQq", rp)
                    ordinal, opcode = rinfo >> 32, rinfo & 0xffffffff
                    if ordinal >= symtab[5]//24:
                        fail("invalid relocation symbol index")
                    _, sinfo, _, sindex, sval, _ = unpack("<IBBHQQ", symtab[4]+ordinal*24)
                    relocs.append((patch, opcode, addend, sindex, sval))
            matches.append(NativeSymbol(name, target, index, value, length,
                                        region(soff+value, length), max(1, align), bool(relocs),
                                        region(soff, ssize), tuple(relocs)))
    if len(matches) != 1:
        fail("missing or ambiguous function symbol: " + name)
    return matches[0]

@dataclass(frozen=True)
class LinkedText:
    target: str
    image: bytes
    entry_offset: int
    alignment: int

def link_text(symbol):
    """Realize same-section PC-relative references in one complete text section.

    No base address is needed for these relocations: S and P move together.
    Reject cross-section references, external symbols, overlaps, unsupported
    instructions and overflows. This is not a general object-file linker.
    """
    def fail(message):
        raise CompileError("native link: " + message)
    code = bytearray(symbol.image)
    used = set()
    for patch, opcode, addend, section, value in symbol.relocations:
        if patch is None:
            fail("unsupported relocation table")
        if section != symbol.section:
            fail("external or cross-section relocation")
        if value > len(code) or patch > len(code)-4:
            fail("relocation outside text section")
        span = set(range(patch, patch+4))
        if span & used:
            fail("overlapping relocations")
        used.update(span)
        displacement = value + addend - patch
        if symbol.target == "x86_64":
            # R_X86_64_PC32 / PLT32: the assembler supplies the -4 addend.
            if opcode not in (2, 4):
                fail("unsupported x86-64 relocation")
            if not -(1<<31) <= displacement < (1<<31):
                fail("x86-64 relocation overflow")
            struct.pack_into("<i", code, patch, displacement)
        elif symbol.target == "arm64":
            # R_AARCH64_JUMP26 / CALL26, with opcode validation.
            if opcode not in (282, 283):
                fail("unsupported AArch64 relocation")
            if patch % 4 or displacement % 4:
                fail("unaligned AArch64 relocation")
            if not -(1<<27) <= displacement < (1<<27):
                fail("AArch64 relocation overflow")
            word, = struct.unpack_from("<I", code, patch)
            expected = 0x94000000 if opcode == 283 else 0x14000000
            if word & 0xfc000000 != expected:
                fail("AArch64 relocation opcode mismatch")
            struct.pack_into("<I", code, patch, expected | ((displacement >> 2) & 0x3ffffff))
        else:
            fail("unsupported target")
    return LinkedText(symbol.target, bytes(code), symbol.offset, symbol.alignment)
