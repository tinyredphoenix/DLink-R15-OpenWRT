#!/usr/bin/env python3
"""Compile the real GMAC doorbell, progress and DMA limit helpers from patch 0001."""
import os
from pathlib import Path
import re
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
patch, = (root / "openwrt-overlay/g6-draft").glob("0001-*.patch")
lines = patch.read_text().splitlines()
post = "\n".join(line[1:] for line in lines if line.startswith(("+", " ")) and not line.startswith("+++"))
names = ("rtl960x_gmac_tx_kick", "rtl960x_gmac_tx_progress", "rtl960x_gmac_set_dma_limit")
helpers = [re.search(r"^static [^\n]*" + name + r"\(.*?^}", post, re.M | re.S)[0] for name in names]
const = re.search(r"^#define RTL960X_TX_KICK_MAX_TRIES .*$", post, re.M)[0]
stubs = r"""
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#define DESC_LEN_MASK 0xfff
#define FIELD_MAX(m) (m)
#define GMAC_IO_CMD 1
#define IO_CMD_TX_POLL 32
#define MAX_SKB_FRAGS 17
#define TX_TIMER_DELAY 10
#define lockdep_assert_held(x) ((void)(x))
#define netdev_warn(...) ((void)0)
#define netdev_err(...) ((void)0)
struct timer { bool armed; };
struct parms { unsigned int max; };
struct device { struct parms *dma_parms; };
struct net_device { bool stopped; struct { unsigned int tx_fifo_errors; } stats; };
struct rtl960x_gmac {
    bool tx_stopping;
    unsigned tx_kick_tries, tx_head, tx_tail;
    int tx_lock;
    void *map32;
    struct net_device *dev;
    struct timer tx_timer;
};
static unsigned long jiffies;
static int failure, writes;
static bool drain, setter_ignored;
static int regmap_write_bits(void *map,int reg,int mask,int val) {
    (void)map; assert(reg==GMAC_IO_CMD && mask==IO_CMD_TX_POLL && val==mask);
    writes++; return failure;
}
static bool net_ratelimit(void) { return true; }
static void netif_stop_queue(struct net_device *d) { d->stopped=true; }
static bool netif_queue_stopped(struct net_device *d) { return d->stopped; }
static void netif_wake_queue(struct net_device *d) { d->stopped=false; }
static int rtl960x_gmac_tx_free_slots(struct rtl960x_gmac *p) { (void)p; return 60; }
static void rtl960x_gmac_tx_reclaim(struct rtl960x_gmac *p) { if (drain) p->tx_tail=p->tx_head; }
static void mod_timer(struct timer *t,unsigned long at) { assert(at>jiffies); t->armed=true; }
static void timer_delete(struct timer *t) { t->armed=false; }
static unsigned dma_get_max_seg_size(struct device *d) { return d->dma_parms->max; }
static void dma_set_max_seg_size(struct device *d,unsigned limit) { if (!setter_ignored) d->dma_parms->max=limit; }
"""
test = r"""
int main(void) {
    struct net_device dev={0};
    struct rtl960x_gmac p={.dev=&dev,.tx_head=1};
    struct parms parms={.max=9000};
    struct device d={0};
    assert(rtl960x_gmac_set_dma_limit(&d)==-ENODEV);
    d.dma_parms=&parms;
    setter_ignored=true;
    assert(rtl960x_gmac_set_dma_limit(&d)==-EINVAL);
    setter_ignored=false;
    assert(!rtl960x_gmac_set_dma_limit(&d) && parms.max==0xfff);
    failure=-EIO;
    assert(rtl960x_gmac_tx_kick(&p)==-EIO);
    assert(writes==1 && p.tx_kick_tries==1 && dev.stopped && p.tx_tail==0);
    failure=0;
    rtl960x_gmac_tx_progress(&p);
    assert(writes==2 && !p.tx_kick_tries && !dev.stopped && p.tx_timer.armed);
    failure=-EIO;
    assert(rtl960x_gmac_tx_kick(&p)==-EIO);
    for (int i=0;i<10;i++) rtl960x_gmac_tx_progress(&p);
    assert(writes==2+RTL960X_TX_KICK_MAX_TRIES && !p.tx_timer.armed && dev.stopped);
    assert(dev.stats.tx_fifo_errors==1+RTL960X_TX_KICK_MAX_TRIES && p.tx_tail==0);
    p.tx_stopping=true;
    assert(rtl960x_gmac_tx_kick(&p)==-EBUSY);
    drain=true;
    rtl960x_gmac_tx_progress(&p);
    assert(p.tx_tail==0 && dev.stopped);
    p.tx_stopping=false;
    rtl960x_gmac_tx_progress(&p);
    assert(p.tx_tail==p.tx_head && !p.tx_kick_tries && !dev.stopped);
    return 0;
}
"""
with tempfile.TemporaryDirectory() as path:
    c, exe = Path(path)/"test.c", Path(path)/"test"
    c.write_text("\n".join((stubs, const, *helpers, test)))
    subprocess.run([os.environ.get("CC","cc"),"-std=c11","-Wall","-Wextra","-Werror",
                   c,"-o",exe],check=True)
    subprocess.run([exe],check=True)
print("GMAC fixtures passed: DMA cap readback, bounded doorbell failures and stop fencing.")
