#!/usr/bin/env python3
"""Compile rtl92fe_record_c2h_meta verbatim against host buffer fixtures."""
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

dma = (Path(__file__).resolve().parents[1] / "openwrt-overlay/rtl8192fe/dma.c").read_text()
fn = re.search(r"^static void rtl92fe_record_c2h_meta\(.*?^}", dma, re.M | re.S)[0]

stubs = r"""
#include <assert.h>
#include <stdint.h>
#include <string.h>
typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
#define WRITE_ONCE(x, v) ((x) = (v))
#define min_t(t, a, b) ((t)(a) < (t)(b) ? (t)(a) : (t)(b))
struct rtl92fe_priv {
    u8 last_c2h_id;
    u8 last_c2h_seq;
    u16 last_c2h_len;
    u8 last_c2h_hdr[8];
};
"""

checks = r"""
int main(void)
{
    struct rtl92fe_priv p = { 0 };
    u8 buf[32];

    for (size_t i = 0; i < sizeof(buf); i++)
        buf[i] = (u8)(0xa0 + i);

    /* Normal 12-byte C2H starting at offset 24: copies first 8 bytes. */
    rtl92fe_record_c2h_meta(&p, buf, sizeof(buf), 24, 12);
    assert(p.last_c2h_id == 0xb8);
    assert(p.last_c2h_seq == 0xb9);
    assert(p.last_c2h_len == 12);
    assert(p.last_c2h_hdr[7] == 0xbf);

    /* Short 1-byte C2H: zeros trailing bytes and clears seq. */
    rtl92fe_record_c2h_meta(&p, buf, sizeof(buf), 4, 1);
    assert(p.last_c2h_id == 0xa4);
    assert(p.last_c2h_seq == 0);
    assert(p.last_c2h_len == 1);
    assert(p.last_c2h_hdr[1] == 0 && p.last_c2h_hdr[7] == 0);

    /* Out-of-bounds, NULL, and zero-length inputs are ignored safely. */
    rtl92fe_record_c2h_meta(&p, NULL, sizeof(buf), 0, 8);
    rtl92fe_record_c2h_meta(&p, buf, sizeof(buf), 32, 8);
    rtl92fe_record_c2h_meta(&p, buf, sizeof(buf), 40, 8);
    rtl92fe_record_c2h_meta(&p, buf, sizeof(buf), 0, 0);
    assert(p.last_c2h_id == 0xa4 && p.last_c2h_len == 1);

    /* Clamps copy to available bytes when pkt_len exceeds buffer tail. */
    rtl92fe_record_c2h_meta(&p, buf, sizeof(buf), 29, 20);
    assert(p.last_c2h_id == 0xbd && p.last_c2h_seq == 0xbe && p.last_c2h_len == 20);
    assert(p.last_c2h_hdr[2] == 0xbf && p.last_c2h_hdr[3] == 0);
    return 0;
}
"""

with TemporaryDirectory() as work:
    src, elf = Path(work) / "test.c", Path(work) / "test"
    src.write_text(f"{stubs}\n{fn}\n{checks}")
    subprocess.run([os.getenv("CC", "cc"), "-std=c11", "-Wall", "-Wextra", "-Werror",
                    src, "-o", elf], check=True)
    subprocess.run([elf], check=True)
print("PASS: rtl92fe_record_c2h_meta clamps bounds, clears tail, and ignores invalid inputs")
