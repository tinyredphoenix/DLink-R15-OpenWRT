# SPDX-License-Identifier: GPL-2.0-only
"""Parse the exact appended FDT from a decoded R15 uImage."""
import struct

def get_cstr(buf: bytes, off: int) -> str:
    end = buf.find(b"\x00", off)
    if end < 0:
        raise ValueError("unterminated string in FDT")
    return buf[off:end].decode("utf-8", errors="replace")

def parse_fdt(cand: bytes) -> dict[tuple[str, str], bytes]:
    if len(cand) < 40:
        raise ValueError("short FDT")
    fdt_magic, totalsize, off_struct, off_strings, off_rsv, version, _last_comp, _boot_cpu, sz_strings, sz_struct = \
        struct.unpack(">IIIIIIIIII", cand[:40])
    if fdt_magic != 0xD00DFEED or totalsize < 40 or totalsize > len(cand) or version < 17:
        raise ValueError(f"invalid FDT header total={totalsize} ver={version}")
    if (off_rsv < 40 or off_rsv % 8 or off_struct % 4 or off_struct < off_rsv + 16
        or off_struct + sz_struct > off_strings or off_strings + sz_strings > totalsize):
        raise ValueError("bad FDT section bounds or overlap")
    if not any(struct.unpack_from(">QQ", cand, off) == (0, 0)
               for off in range(off_rsv, off_struct - 15, 16)):
        raise ValueError("unterminated FDT reservation block")
    sb = cand[off_struct:off_struct + sz_struct]
    strs = cand[off_strings:off_strings + sz_strings]
    pos = 0
    stack: list[str] = []
    props: dict[tuple[str, str], bytes] = {}
    nodes: set[str] = set()
    seen_end = False
    roots = 0
    while pos + 4 <= len(sb):
        tok, = struct.unpack(">I", sb[pos:pos + 4])
        pos += 4
        if tok == 1:
            name_end = sb.find(b"\x00", pos)
            if name_end < 0:
                raise ValueError("unterminated FDT node name")
            nname = sb[pos:name_end].decode("utf-8", errors="replace")
            pos = (name_end + 4) & ~3
            if not stack:
                if nname != "":
                    raise ValueError(f"top-level FDT node must be root, got {nname!r}")
                roots += 1
                if roots > 1:
                    raise ValueError("multiple root nodes in FDT")
                stack.append("/")
            else:
                if not nname or "/" in nname:
                    raise ValueError("invalid FDT child name")
                stack.append("/" + nname if stack[-1] == "/" else stack[-1] + "/" + nname)
            if stack[-1] in nodes:
                raise ValueError("duplicate FDT node")
            nodes.add(stack[-1])
        elif tok == 2:
            if not stack:
                raise ValueError("unmatched FDT_END_NODE")
            stack.pop()
        elif tok == 3:
            if pos + 8 > len(sb) or not stack:
                raise ValueError("invalid FDT_PROP")
            plen, nameoff = struct.unpack(">II", sb[pos:pos + 8])
            pos += 8
            if pos + plen > len(sb):
                raise ValueError("FDT_PROP length overflow")
            pname = get_cstr(strs, nameoff)
            key = (stack[-1], pname)
            if not pname or key in props:
                raise ValueError("empty or duplicate FDT property")
            props[key] = sb[pos:pos + plen]
            pos = (pos + plen + 3) & ~3
        elif tok == 4:
            continue
        elif tok == 9:
            seen_end = True
            if any(b != 0 for b in sb[pos:]):
                raise ValueError("trailing tokens after FDT_END")
            break
        else:
            raise ValueError(f"unknown FDT token {tok}")
    if not seen_end or stack or roots != 1:
        raise ValueError("malformed FDT tree termination")
    return props

# Locate the appended DTB ending cleanly at the end of decompressed vmlinux (<=64B zero pad)
def appended_fdt(decomp: bytes):
    props = None
    dtb_off = -1
    search_pos = max(0, len(decomp) - 512 * 1024)
    while True:
        cand_off = decomp.find(b"\xd0\x0d\xfe\xed", search_pos)
        if cand_off < 0:
            break
        search_pos = cand_off + 4
        if cand_off + 40 > len(decomp):
            continue
        tot = struct.unpack(">I", decomp[cand_off + 4:cand_off + 8])[0]
        if tot < 40 or cand_off + tot > len(decomp):
            continue
        trail = decomp[cand_off + tot:]
        if len(trail) > 64 or any(b != 0 for b in trail):
            continue
        try:
            props = parse_fdt(decomp[cand_off:cand_off + tot])
            dtb_off = cand_off
            break
        except ValueError:
            continue

    if props is None:
        raise ValueError("valid appended DTB not found at end of decompressed kernel")
    return props, dtb_off
