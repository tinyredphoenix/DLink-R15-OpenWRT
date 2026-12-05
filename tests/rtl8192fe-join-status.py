#!/usr/bin/env python3
"""Compile the exact opt-in join-response filter against host frame fixtures."""
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

dma = (Path(__file__).resolve().parents[1] / "openwrt-overlay/rtl8192fe/dma.c").read_text()
fn = re.search(r"^static bool rtl92fe_bench_assume_join_ack\(.*?^}", dma, re.M | re.S)[0]
stubs = r"""
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>
typedef uint8_t u8;
typedef uint16_t __le16;
#define RTL92FE_Q_MGNT 0
#define IEEE80211_TX_CTL_REQ_TX_STATUS 1
#define IEEE80211_TX_CTL_NO_ACK 2
#define WLAN_AUTH_OPEN 0
#define WLAN_STATUS_SUCCESS 0
#define READ_ONCE(x) (x)
#define le16_to_cpu(x) (x)
#define ieee80211_is_auth(x) ((x) == 0xb0)
#define ieee80211_is_assoc_resp(x) ((x) == 0x10)
#define ieee80211_is_reassoc_resp(x) ((x) == 0x30)
#define IEEE80211_SKB_CB(skb) ieee80211_skb_cb(skb)
static bool bench_mgmt_ack_on_reclaim;
struct ieee80211_tx_info { unsigned int flags; };
struct sk_buff { const void *data; size_t len; struct ieee80211_tx_info info; };
static struct ieee80211_tx_info *ieee80211_skb_cb(struct sk_buff *skb) { return &skb->info; }
struct ieee80211_mgmt {
    __le16 frame_control, duration;
    u8 da[6], sa[6], bssid[6];
    __le16 seq_ctrl;
    union {
        struct { __le16 auth_alg, auth_transaction, status_code; u8 variable[1]; } auth;
        struct { __le16 capab_info, status_code, aid; u8 variable[1]; } assoc_resp;
    } u;
};
static bool is_multicast_ether_addr(const u8 *addr) { return addr[0] & 1; }
"""
checks = r"""
int main(void)
{
    struct ieee80211_mgmt m = { .frame_control = 0xb0 };
    struct sk_buff skb = { &m, 30, { IEEE80211_TX_CTL_REQ_TX_STATUS } };
    m.u.auth.auth_transaction = 2;
    assert(!rtl92fe_bench_assume_join_ack(&skb, 0));
    bench_mgmt_ack_on_reclaim = true;
    assert(rtl92fe_bench_assume_join_ack(&skb, 0));
    assert(!rtl92fe_bench_assume_join_ack(&skb, 1));
    skb.info.flags = 0;
    assert(!rtl92fe_bench_assume_join_ack(&skb, 0));
    skb.info.flags = IEEE80211_TX_CTL_REQ_TX_STATUS | IEEE80211_TX_CTL_NO_ACK;
    assert(!rtl92fe_bench_assume_join_ack(&skb, 0));
    skb.info.flags = IEEE80211_TX_CTL_REQ_TX_STATUS;
    m.da[0] = 1;
    assert(!rtl92fe_bench_assume_join_ack(&skb, 0));
    m.da[0] = 0;
    skb.len = 29;
    assert(!rtl92fe_bench_assume_join_ack(&skb, 0));
    skb.len = 30;
    m.u.auth.auth_transaction = 1;
    assert(!rtl92fe_bench_assume_join_ack(&skb, 0));
    m.u.auth.auth_transaction = 2;
    m.u.auth.auth_alg = 3;
    assert(!rtl92fe_bench_assume_join_ack(&skb, 0));
    m.u.auth.auth_alg = 0;
    m.u.auth.status_code = 1;
    assert(!rtl92fe_bench_assume_join_ack(&skb, 0));
    memset(&m.u, 0, sizeof(m.u));
    m.frame_control = 0x10;
    assert(rtl92fe_bench_assume_join_ack(&skb, 0));
    m.frame_control = 0x30;
    assert(rtl92fe_bench_assume_join_ack(&skb, 0));
    m.u.assoc_resp.status_code = 1;
    assert(!rtl92fe_bench_assume_join_ack(&skb, 0));
    m.frame_control = 0xd0;
    assert(!rtl92fe_bench_assume_join_ack(&skb, 0));
    m.frame_control = 0x08;
    assert(!rtl92fe_bench_assume_join_ack(&skb, 0));
    return 0;
}
"""
with TemporaryDirectory() as work:
    src, elf = Path(work) / "test.c", Path(work) / "test"
    src.write_text(f"{stubs}\n{fn}\n{checks}")
    subprocess.run([os.getenv("CC", "cc"), "-std=c11", "-Wall", "-Wextra", "-Werror",
                    src, "-o", elf], check=True)
    subprocess.run([elf], check=True)
print("PASS: opt-in join status; unstated, short, multicast, rejected, no-ACK and non-join frames excluded")
