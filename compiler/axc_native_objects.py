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
            reloc = any(s[1] in (4, 9) and s[7] == index and s[5] for s in sections)
            matches.append(NativeSymbol(name, target, index, value, length,
                                        region(soff+value, length), max(1, align), reloc))
    if len(matches) != 1:
        fail("missing or ambiguous function symbol: " + name)
    return matches[0]
