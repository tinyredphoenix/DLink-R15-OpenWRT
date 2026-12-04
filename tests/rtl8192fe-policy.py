#!/usr/bin/env python3
"""Compile verbatim RTL8192FE policy and XCAP helpers with host stubs."""
import os
from pathlib import Path
import re
import subprocess
import tempfile

BASE = Path(__file__).resolve().parents[1] / "openwrt-overlay/rtl8192fe"
main, dma, phy = [(BASE / f).read_text() for f in ("main.c", "dma.c", "phy.c")]


def helper(src, name):
    return re.search(r"^static [^\n]*" + name + r"\(.*?^}", src, re.M | re.S)[0]


code = r"""
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>

typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
#define BIT(n) (1u<<(n))
#define GENMASK(h,l) (((1u<<((h)+1))-1)&~((1u<<(l))-1))
#define RTL92FE_LEGACY_RATES GENMASK(11,0)
#define HW_RATE_1M 0
#define HW_RATE_6M 4
#define ARRAY_SIZE(a) (sizeof(a)/sizeof(*(a)))
#define READ_ONCE(x) (x)
#define WRITE_ONCE(x,v) ((x)=(v))
#define min_t(t,a,b) ((t)(a)<(t)(b)?(t)(a):(t)(b))
#define __ffs(n) __builtin_ctz(n)
#define ilog2(n) (31-__builtin_clz(n))
#define lockdep_assert_held(m) ((void)(m))
#define pci_err(...) ((void)0)
#define REG_SLOT 8
#define REG_AFE_CTRL1 0
#define REG_AFE_CTRL2 4

struct ieee80211_bss_conf { u32 basic_rates; bool enable_beacon, use_short_slot, use_short_preamble, use_cts_prot; };
struct ieee80211_vif { struct ieee80211_bss_conf bss_conf; struct { bool assoc; } cfg; };
struct ieee80211_tx_queue_params { u16 cw_min, cw_max, txop; u8 aifs; };
struct rtl92fe_vif { struct ieee80211_vif *vif; u8 edca_valid; struct ieee80211_tx_queue_params edca[4]; };
struct rtl92fe_priv {
    struct rtl92fe_vif *vifs[2];
    void *pdev;
    int conf_mutex;
    bool running, short_preamble, cts_prot;
    u32 rrsr_rates;
};
static u32 regs[0x520/4];
static bool offline, drop_xcap_b;
static int xcap_writes;
static bool rtl92fe_io_active(struct rtl92fe_priv *p) { return p->running; }
static bool pci_channel_offline(void *dev) { (void)dev; return offline; }
static void rtl_w8(struct rtl92fe_priv *p,u16 r,u8 v) { (void)p; regs[r/4]=v; }
static void rtl_w32(struct rtl92fe_priv *p,u16 r,u32 v) { (void)p; regs[r/4]=v; }
static void rtl92fe_program_rrsr(struct rtl92fe_priv *p) { (void)p; }
static u32 rtl_r32(struct rtl92fe_priv *p,u16 r) { (void)p; return regs[r/4]; }
static void rtl92fe_set_bb_reg(struct rtl92fe_priv *p,u16 r,u32 mask,u32 value) {
    (void)p; xcap_writes++;
    if (r==REG_AFE_CTRL2 && drop_xcap_b) return;
    regs[r/4]=(regs[r/4]&~mask)|((value<<__ffs(mask))&mask);
}
static void usleep_range(int low, int high) { (void)low; (void)high; }
"""
code += helper(dma, "rtl92fe_basic_tx_rate") + "\n"
for name in ("rtl92fe_policy_owner", "rtl92fe_edca_word", "rtl92fe_apply_mac_policy"):
    code += helper(main,name) + "\n"
code += helper(phy,"rtl92fe_program_xcap") + r"""
int main(void)
{
    struct ieee80211_vif ap={0}, sta={0};
    struct rtl92fe_vif p0={.vif=&ap,.edca_valid=1}, p1={.vif=&sta,.edca_valid=1};
    struct rtl92fe_priv p={.vifs={&p0,&p1},.running=true};

    assert(rtl92fe_basic_tx_rate(BIT(8)|BIT(11),false)==8);
    assert(rtl92fe_basic_tx_rate(BIT(2)|BIT(8),true)==8);
    assert(rtl92fe_basic_tx_rate(BIT(2),true)==4);
    assert(rtl92fe_basic_tx_rate(0,false)==0);
    assert(rtl92fe_basic_tx_rate(BIT(2),false)==2);
    assert(rtl92fe_basic_tx_rate(BIT(20),true)==4);

    struct ieee80211_tx_queue_params wide = {.cw_min=65535,.cw_max=65535,.txop=1,.aifs=255};
    assert(rtl92fe_edca_word(&wide,20)==0x1ffff);
    p0.edca[0]=(struct ieee80211_tx_queue_params){.cw_min=15,.cw_max=1023,.txop=16,.aifs=3};
    p1.edca[0]=(struct ieee80211_tx_queue_params){.cw_min=7,.cw_max=15,.txop=1,.aifs=2};
    ap.bss_conf.basic_rates=BIT(4)|BIT(6);
    sta.bss_conf.basic_rates=BIT(1)|BIT(3);
    sta.bss_conf.use_short_slot=true;
    sta.cfg.assoc=true;
    rtl92fe_apply_mac_policy(&p);
    assert(p.rrsr_rates==(BIT(1)|BIT(3)) && regs[REG_SLOT/4]==9);
    assert(regs[0x500/4]==0x1431c);
    ap.bss_conf.enable_beacon=true;
    rtl92fe_apply_mac_policy(&p);
    assert(p.rrsr_rates==(BIT(4)|BIT(6)) && regs[REG_SLOT/4]==20);
    assert(regs[0x500/4]==0x10a446);
    assert(regs[0x504/4]==0x005ea328);
    p.vifs[0]=NULL;
    rtl92fe_apply_mac_policy(&p);
    assert(p.rrsr_rates==(BIT(1)|BIT(3)) && regs[0x500/4]==0x1431c);
    p.vifs[1]=NULL;
    rtl92fe_apply_mac_policy(&p);
    assert(p.rrsr_rates==0 && regs[0x500/4]==0x002fa226);

    regs[0]=UINT32_MAX;
    assert(rtl92fe_program_xcap(&p,20)==-EIO && !xcap_writes);
    regs[0]=21u<<25;
    drop_xcap_b=true;
    assert(rtl92fe_program_xcap(&p,20)==-EIO);
    drop_xcap_b=false;
    assert(rtl92fe_program_xcap(&p,19)==0);
    assert((regs[0]>>25)==19 && (regs[1]>>1)==19);
    offline=true;
    assert(rtl92fe_program_xcap(&p,19)==-EIO);
    return 0;
}
"""

reclaim = dma[dma.index("static void rtl92fe_tx_reclaim_ring("):dma.index("static void rtl92fe_fill_rx_status(")]
assert reclaim.count("IEEE80211_TX_STAT_ACK") == 1
assert "if (rtl92fe_bench_assume_join_ack(skb, qid))" in reclaim
assert "ieee80211_free_txskb" in reclaim and "info->status.rates[0].idx = -1" in reclaim
assert "static bool bench_mgmt_ack_on_reclaim;" in dma
assert "tx_dma_status_requested_cnt" in reclaim
assert "REPORTS_TX_ACK_STATUS" not in main
scan_complete = main[main.index("static void rtl92fe_sw_scan_complete("):main.index("static const struct ieee80211_ops")]
assert scan_complete.index("rtl_rmw8") < scan_complete.index("schedule_work")
assert "READ_ONCE(priv->bcn_enabled)" in scan_complete
beacon = dma[dma.index("void rtl92fe_update_beacon("):dma.index("void rtl92fe_tx(")]
assert beacon.index("READ_ONCE(priv->bcn_bd->ele[0].dword0)") < beacon.index("memcpy(priv->bcn_buf")
assert beacon.index("dma_wmb()") < beacon.index("WRITE_ONCE(priv->bcn_bd->ele[0].dword0")
with tempfile.TemporaryDirectory() as temp:
    source, binary = Path(temp)/"test.c", Path(temp)/"test"
    source.write_text(code)
    subprocess.run([os.environ.get("CC","cc"),"-std=c11","-Wall","-Wextra","-Werror",
                    source,"-o",binary], check=True)
    subprocess.run([binary],check=True)
print("RTL8192FE fixtures passed: basic rates, EDCA owner, XCAP readback, honest reclaim and beacon ownership order.")
