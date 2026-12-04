#!/usr/bin/env python3
"""Test production RTL8192FE startup ordering against mock hardware."""
import os
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1] / "openwrt-overlay/rtl8192fe"
main = (ROOT / "main.c").read_text()
dma = (ROOT / "dma.c").read_text()
fw = (ROOT / "fw.c").read_text()
boot = main[main.index("static int rtl92fe_arm_runtime("):main.index("static void rtl92fe_stop(")]

# Guard the source contracts not exercised by the mock.
assert "pci_resource_len(pdev, 2) < FW_START_ADDR_92F + FW_PAGE_SIZE" in main
assert dma.count("RTL92FE_RXTAG_INVALID << 16") == 2
rx = dma[dma.index("static int rtl92fe_rx_process("):]
assert rx.index("READ_ONCE(rxq->bd[cur].dword0)") < rx.index("dma_rmb();")
assert fw.index("rtl92fe_poll8(priv, REG_8051FW_CTRL, BIT_FWDL_CHK_RPT") < fw.index("FW SRAM readback failed")

stub = r"""
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#define REG_SYS_FUNC_EN 2
#define REG_HIMR0 0xb0
#define IRQF_SHARED 1
#define DRV_NAME "test"
#define lockdep_assert_held(p) ((void)(p))
#define spin_lock_irqsave(p, f) ((void)(p), (f) = 0)
#define spin_unlock_irqrestore(p, f) ((void)(p), (void)(f))
#define mutex_lock(p) ((void)(p))
#define mutex_unlock(p) ((void)(p))
#define WRITE_ONCE(a, b) ((a) = (b))
#define pci_err(...) ((void)0)
#define pci_info(...) ((void)0)
#define msecs_to_jiffies(ms) (ms)

enum event { EN, REQUEST, MMIO, SYNC, FREE, DISABLE, QUIESCE, POWEROFF, FENCE, FREE_TX, THERM };

struct pci_dev { int irq; bool offline; };
struct rtl92fe_priv {
    struct pci_dev *pdev;
    bool running, hw_started, irq_masked, cal_loaded;
    unsigned himr0, irq_epoch, cur_channel;
    int conf_mutex, himr_lock, napi, therm_work, rx_recovery;
};
struct ieee80211_hw { struct rtl92fe_priv *priv; };
static enum event events[64];
static unsigned count;
static bool initial_fence, final_fence, lost_bar, lost_at_mask, reject_irq;
static const char *cal_name = "mock", *fw_name = "mock";
static int clk_mhz = 25;
static void record(enum event e) { assert(count < 64); events[count++] = e; }
static bool pci_channel_offline(struct pci_dev *pdev) { return pdev->offline; }
static int rtl92fe_load_cal(struct rtl92fe_priv *p, const char *n) { (void)p; (void)n; return 0; }
static bool rtl92fe_dma_fenced(struct rtl92fe_priv *p) {
    (void)p; record(FENCE); return count == 1 ? initial_fence : final_fence;
}
static int rtl92fe_reset_dirty_hw(struct rtl92fe_priv *p) { (void)p; return 0; }
static int rtl92fe_init_pon(struct rtl92fe_priv *p, int c) { (void)p; (void)c; return 0; }
static int rtl92fe_load_fw(struct rtl92fe_priv *p, const char *n) { (void)p; (void)n; return 0; }
static void clear_bit(int nr, int *p) { (void)nr; *p = 0; }
static int rtl92fe_mac_dma_init(struct rtl92fe_priv *p) { p->irq_masked = true; return 0; }
static void pci_set_master(struct pci_dev *p) { (void)p; }
static int rtl92fe_phy_init(struct rtl92fe_priv *p, unsigned c) { (void)p; (void)c; return 0; }
static bool rtl92fe_io_active(struct rtl92fe_priv *p) { return p->running && !p->pdev->offline; }
static uint16_t rtl_r16(struct rtl92fe_priv *p, int reg) {
    (void)p; assert(reg == REG_SYS_FUNC_EN); return lost_bar ? UINT16_MAX : 0x1234;
}
static uint32_t rtl_r32(struct rtl92fe_priv *p, int reg) {
    assert(reg == REG_HIMR0); return lost_at_mask ? UINT32_MAX : p->himr0;
}
static void rtl_w32(struct rtl92fe_priv *p, int reg, uint32_t data) {
    assert(reg == REG_HIMR0 && data == p->himr0 && p->running && !p->irq_masked); record(MMIO);
}
static void napi_enable(int *p) { (void)p; record(EN); }
static void napi_disable(int *p) { (void)p; record(DISABLE); }
static int rtl92fe_irq_handler(int irq, void *arg) { (void)irq; (void)arg; return 0; }
static int request_irq(int irq, int (*fn)(int, void *), int flags, const char *name, void *arg) {
    struct rtl92fe_priv *p = arg;
    (void)irq; (void)fn; (void)flags; (void)name;
    assert(p->irq_masked && !p->running);
    record(REQUEST); return reject_irq ? -EBUSY : 0;
}
static void free_irq(int irq, void *arg) { (void)irq; (void)arg; record(FREE); }
static void rtl92fe_sync_submitters(struct rtl92fe_priv *p) { assert(!p->running); record(SYNC); }
static void rtl92fe_dma_quiesce(struct rtl92fe_priv *p) { assert(!p->running); record(QUIESCE); }
static int rtl92fe_power_off(struct rtl92fe_priv *p) { (void)p; record(POWEROFF); return 0; }
static void rtl92fe_dma_free_tx_skbs(struct rtl92fe_priv *p) { (void)p; record(FREE_TX); }
static void rtl92fe_thermal_reset(struct rtl92fe_priv *p) { (void)p; }
static void rtl92fe_thermal_track(struct rtl92fe_priv *p) { (void)p; }
static void schedule_delayed_work(int *p, int ms) { (void)p; (void)ms; record(THERM); }
"""
cases = r"""
#define expect(...) do {     enum event want[]={__VA_ARGS__};     assert(count==sizeof(want)/sizeof(*want));     for (unsigned i=0;i<count;++i) assert(events[i]==want[i]); } while (0)
int main(void) {
    struct pci_dev pci = {.irq = 7};
    struct rtl92fe_priv p = {.pdev = &pci, .cal_loaded = true, .himr0 = 0x55};
    struct ieee80211_hw hw = {.priv = &p};
    initial_fence = final_fence = true;
    assert(rtl92fe_start(&hw)==0);
    assert(p.running && p.hw_started && !p.irq_masked);
    expect(FENCE, EN, REQUEST, MMIO, THERM);
    p.running=p.hw_started=false; count=0; reject_irq=true;
    assert(rtl92fe_start(&hw)==-EBUSY && !p.running && !p.hw_started);
    expect(FENCE, EN, REQUEST, DISABLE, QUIESCE, POWEROFF, FENCE, FREE_TX);
    count=0; reject_irq=false; lost_bar=true;
    assert(rtl92fe_start(&hw)==-EIO && !p.running && !p.hw_started);
    expect(FENCE, EN, REQUEST, SYNC, FREE, DISABLE, QUIESCE, POWEROFF, FENCE, FREE_TX);
    count=0; lost_bar=false; lost_at_mask=true; final_fence=false;
    assert(rtl92fe_start(&hw)==-EIO && !p.running && !p.hw_started && p.irq_masked);
    expect(FENCE, EN, REQUEST, MMIO, SYNC, FREE, DISABLE, QUIESCE, POWEROFF, FENCE);
    puts("RTL8192FE startup fixtures passed: IRQ order, BAR failures and DMA fence.");
}
"""
with tempfile.TemporaryDirectory(prefix="rtl8192fe-startup-") as tmp:
    out = Path(tmp)
    source = out / "startup.c"
    binary = out / "startup"
    source.write_text(stub + boot + cases)
    subprocess.run([os.environ.get("CC", "cc"), "-std=c11", "-Wall", "-Wextra", "-Werror",
                    str(source), "-o", str(binary)], check=True)
    subprocess.run([str(binary)], check=True)
