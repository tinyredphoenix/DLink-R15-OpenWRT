// SPDX-License-Identifier: GPL-2.0
/*
 * Track B feasibility spike for RTL8192FE (10ec:818c) on D-Link R15 A1.
 * Implements:
 *   step=1 (B1): PCI bind, chip ID/version readout, cold/warm reset checks
 *   step=2 (B2): InitPON8192FE power-on sequence with MMIO trace logging
 *   step=3 (B3): 8051 SRAM firmware download (0x4000 window) & RAM-ready verify
 *   step=4 (B4): MAC/LLT init, TXBD/RXBD rings, InitHCIDMAReg88XX, INTx IRQ
 *   step=5 (B5): RFE3 MAC/BB/RF tables, 2T2R RX, India channel, monitor RX
 *   step=6 (B6): RFE3 calibration binary, XCAP, TX path/TXAGC+ETSI LMT, LCK
 *   step=7 (B7): BCNQ TXDESC/TXBD + AP beacon transmission (CH 1..13 IN)
 */

#include <linux/module.h>
#include <linux/of.h>
#include <linux/unaligned.h>
#include <linux/pci.h>
#include <linux/dma-mapping.h>
#include <linux/delay.h>
#include <linux/firmware.h>
#include <linux/interrupt.h>
#include <linux/workqueue.h>
#include <linux/ieee80211.h>
#include <linux/etherdevice.h>
#include <linux/crc32.h>
#include <linux/io.h>
#include <linux/slab.h>

#include "r15_8192fe_tables.h"

#define DRV_NAME "r15_8192fe_spike"

/* Core SYS / Power / Firmware registers from vendor HalComReg.h & Hal8192FPwrSeqCmd.h */
#define REG_SYS_ISO_CTRL	0x0000
#define REG_SYS_FUNC_EN		0x0002
#define  BIT_FEN_BBRSTB		BIT(0)
#define  BIT_FEN_BB_GLB_RSTN	BIT(1)
#define  BIT_FEN_CPUEN		BIT(10)
#define  BIT_FEN_BB_ACTIVE	BIT(13)
#define REG_SYS_PW_CTRL		0x0004
#define REG_RSV_CTRL		0x001c
#define REG_RF_CTRL		0x001f
#define REG_AFE_CTRL1		0x0024
#define REG_EFUSE_CTRL		0x0030
#define REG_EFUSE_TEST		0x0034
#define REG_LDO_SWR_CTRL	0x007c
#define REG_8051FW_CTRL		0x0080
#define  BIT_MCUFWDL_EN		BIT(0)
#define  BIT_MCUFWDL_RDY	BIT(1)
#define  BIT_FWDL_CHK_RPT	BIT(2)
#define  BIT_WINTINI_RDY	BIT(6)
#define  BIT_MCUFW_RAM_SEL	BIT(7)
#define REG_AFE_CTRL5		0x0094
#define  REF_SEL_SHIFT		25
#define  REF_SEL_MASK		(0xfu << REF_SEL_SHIFT)
#define REG_HIMR0		0x00b0
#define  BIT_ROK_MSK		BIT(0)
#define  BIT_RDU_MSK		BIT(1)
#define  BIT_TXBCN0OK_MSK	BIT(25)
#define  BIT_TXBCN0ERR_MSK	BIT(26)
#define REG_HISR0		0x00b4
#define REG_HIMR1		0x00b8
#define REG_HISR1		0x00bc
#define REG_EFUSE_ACCESS	0x00cf
#define  EFUSE_ACCESS_ON_8192E	0x69
#define  EFUSE_ACCESS_OFF_8192E	0x00
#define REG_SYS_CFG1		0x00f0
#define REG_SYS_CFG2		0x00fc

/* MAC / LLT / TRXDMA registers (HalComReg.h + HalComBit.h + HalCfg.h) */
#define REG_CR			0x0100
#define  CR_TRX_ENABLE_BITS	0x00ffu
#define  CR_MSR_AP_MASK		(0x3u << 16)
#define  CR_MSR_AP_VAL		(0x3u << 16)
#define REG_TXDMA_PQ_MAP	0x010c
#define REG_TRXFF_BNDY		0x0114
#define REG_RQPN_CTRL_HLPQ	0x0200
#define REG_DWBCN0_CTRL		0x0208
#define REG_RQPN_NPQ		0x0214
#define REG_AUTO_LLT		0x0224
#define REG_DWBCN1_CTRL		0x0228

/* PCIe BD / DMA registers */
#define REG_PCIE_CTRL		0x0300
#define  BIT_RXTAG_MODE		BIT(15)
#define  BIT_STOP_BCNQ		BIT(14)
#define  PCIE_MAX_TXDMA_SHIFT	24
#define  PCIE_MAX_RXDMA_SHIFT	28
#define REG_INT_MIG		0x0304
#define REG_BCNQ_TXBD_DESA	0x0308
#define REG_MGQ_TXBD_DESA	0x0310
#define REG_VOQ_TXBD_DESA	0x0318
#define REG_VIQ_TXBD_DESA	0x0320
#define REG_BEQ_TXBD_DESA	0x0328
#define REG_BKQ_TXBD_DESA	0x0330
#define REG_RXQ_RXBD_DESA	0x0338
#define REG_HI0Q_TXBD_DESA	0x0340
#define REG_MGQ_TXBD_NUM	0x0380
#define REG_RX_RXBD_NUM		0x0382
#define REG_VOQ_TXBD_NUM	0x0384
#define REG_VIQ_TXBD_NUM	0x0386
#define REG_BEQ_TXBD_NUM	0x0388
#define REG_BKQ_TXBD_NUM	0x038a
#define REG_HI0Q_TXBD_NUM	0x038c
#define REG_VOQ_TXBD_IDX	0x03a0
#define REG_VIQ_TXBD_IDX	0x03a4
#define REG_BEQ_TXBD_IDX	0x03a8
#define REG_BKQ_TXBD_IDX	0x03ac
#define REG_MGQ_TXBD_IDX	0x03b0
#define REG_RXQ_RXBD_IDX	0x03b4
#define REG_HI0Q_TXBD_IDX	0x03b8
#define REG_PCIE_CTRL2		0x03db
#define  BIT_DIS_RXDMA_PRE	BIT(6)
#define  BIT_DIS_TXDMA_PRE	BIT(7)
#define REG_PCIE_MULTI_TAG	0x03fc

/* MAC protocol / WMAC registers */
#define REG_FWHW_TXQ_CTRL	0x0420
#define REG_BCNQ_BDNY		0x0424
#define REG_MGQ_BDNY		0x0425
#define REG_SPEC_SIFS		0x0428
#define REG_RETRY_LIMIT		0x042a
#define REG_RRSR		0x0440
#define REG_BCNQ1_BDNY		0x0457
#define REG_BCNTCFG		0x0510
#define REG_SIFS		0x0514
#define REG_SLOT		0x051b
#define REG_TXPAUSE		0x0522
#define REG_TBTT_PROHIBIT	0x0540
#define REG_BCN_CTRL		0x0550
#define  BIT_EN_TXBCN_RPT	BIT(2)
#define  BIT_EN_BCN_FUNCTION	BIT(3)
#define  BIT_DIS_TSF_UDT	BIT(4)
#define  BIT_DIS_RX_BSSID_FIT	BIT(6)
#define REG_DUAL_TSF_RST	0x0553
#define REG_MBSSID_BCN_SPACE	0x0554
#define REG_DRVERLYINT		0x0558
#define REG_BCNDMATIM		0x0559
#define REG_ATIMWND		0x055a
#define REG_BCN_MAX_ERR		0x055d
#define REG_TCR			0x0604
#define REG_RCR			0x0608
#define  RCR_MONITOR_VAL	(BIT(31) | BIT(30) | BIT(29) | BIT(28) | \
				 BIT(14) | BIT(13) | BIT(11) | BIT(8) | \
				 BIT(3) | BIT(2) | BIT(1) | BIT(0))
#define REG_RX_DRVINFO_SZ	0x060f
#define REG_MACID		0x0610
#define REG_BSSID		0x0618
#define REG_EIFS		0x0642
#define REG_SECCFG		0x0680

/* BB TXAGC N-series registers (HalComPhyReg.h / Hal88XXPhyCfg.c) */
#define REG_BB_TXAGC_B_RATE18_06_N	0x0830
#define REG_BB_TXAGC_B_RATE54_24_N	0x0834
#define REG_BB_TXAGC_B_CCK5_1_N		0x0838
#define REG_BB_TXAGC_B_MCS03_MCS00_N	0x083c
#define REG_BB_TXAGC_B_MCS07_MCS04_N	0x0848
#define REG_BB_TXAGC_B_MCS11_MCS08_N	0x084c
#define REG_BB_TXAGC_B_MCS15_MCS12_N	0x0868
#define REG_BB_TXAGC_A_CCK11_2_B_CCK11_N 0x086c
#define REG_BB_TXAGC_A_RATE18_06_N	0x0e00
#define REG_BB_TXAGC_A_RATE54_24_N	0x0e04
#define REG_BB_TXAGC_A_CCK1_N		0x0e08
#define REG_BB_TXAGC_A_MCS03_MCS00_N	0x0e10
#define REG_BB_TXAGC_A_MCS07_MCS04_N	0x0e14
#define REG_BB_TXAGC_A_MCS11_MCS08_N	0x0e18
#define REG_BB_TXAGC_A_MCS15_MCS12_N	0x0e1c

#define FW_START_ADDR_92F	0x4000
static bool enable_lab;
module_param(enable_lab, bool, 0400);
MODULE_PARM_DESC(enable_lab, "Allow manual R15-A1 bench-only radio exploration");

#define FW_PAGE_SIZE		0x1000
#define FW_HDR_SIZE		32

/* B4/B5 ring parameters matching HalCfg.h (4-segment 32-bit TXBD, 32-bit RXBD) */
#define R15_RXBD_NUM		64
#define R15_TXBD_NUM		16
#define R15_TXBD_SEGS		4
#define R15_TX_QUEUE_CNT	7
#define R15_RX_BUF_SIZE		4096
#define R15_RXTAG_MASK		0x1fffu
#define R15_MAX_RX_PER_WORK	128

static int step = 3;
module_param(step, int, 0644);
MODULE_PARM_DESC(step, "Spike step: 1=B1, 2=B2 InitPON, 3=B3 FW, 4=B4 DMA/IRQ, 5=B5 RX, 6=B6 Cal/TXAGC/LCK, 7=B7 Beacon");

static int clk_mhz = 25;
module_param(clk_mhz, int, 0644);
MODULE_PARM_DESC(clk_mhz, "XTAL clock MHz (25 on R15, or 40)");

static bool trace_mmio = true;
module_param(trace_mmio, bool, 0644);
MODULE_PARM_DESC(trace_mmio, "Log MMIO writes during InitPON8192FE");

static bool test_warm_reset = true;
module_param(test_warm_reset, bool, 0644);
MODULE_PARM_DESC(test_warm_reset, "Test warm reset + re-init in B1/B2");

static char *fw_name = "rtlwifi/rtl8192fufw.bin";
module_param(fw_name, charp, 0644);
MODULE_PARM_DESC(fw_name, "Firmware path under /lib/firmware");

static char *cal_name = "rtlwifi/r15-8192fe-cal.bin";
module_param(cal_name, charp, 0644);
MODULE_PARM_DESC(cal_name, "User calibration binary under /lib/firmware (from config_hs.xml)");

static int channel = 6;
module_param(channel, int, 0644);
MODULE_PARM_DESC(channel, "2.4 GHz channel for B5/B6/B7 (India regdomain: 1..13)");

static char *ssid = "R15-2G-BEACON-TEST";
module_param(ssid, charp, 0644);
MODULE_PARM_DESC(ssid, "SSID for B7 beacon transmission test");

static int bcn_interval = 100;
module_param(bcn_interval, int, 0644);
MODULE_PARM_DESC(bcn_interval, "Beacon interval in TU for B7 (default: 100)");

static int log_frames = 12;
module_param(log_frames, int, 0644);
MODULE_PARM_DESC(log_frames, "Max individual RX frames to log in dmesg");

static bool dump_efuse;
module_param(dump_efuse, bool, 0644);
MODULE_PARM_DESC(dump_efuse, "Read and log physical 512B hardware eFuse after InitPON");

#define R15_CAL_MAGIC		"R15C"
#define R15_CAL_VERSION		1
#define R15_CAL_LEN		124

struct r15_92fe_cal_blob {
	u8 magic[4];
	__le16 version;
	__le16 rfe_type;
	__le16 flags;
	__le16 total_len;
	u8 ther;
	u8 xcap;
	u8 kfree_en;
	u8 pa_type;
	u8 tssi_en;
	u8 tx2path;
	u8 regd_etsi;
	u8 rsvd;
	u8 cck_a[14];
	u8 cck_b[14];
	u8 ht40_1s_a[14];
	u8 ht40_1s_b[14];
	u8 diff_ht40_2s[14];
	u8 diff_ht20[14];
	u8 diff_ofdm[14];
	__le16 rsvd2;
	__le32 crc32;
} __packed;

struct rtl92fe_fw_hdr {
	__le16 signature;
	u8 category;
	u8 function;
	__le16 version;
	u8 subversion;
	u8 rsvd1;
	u8 month;
	u8 day;
	u8 hour;
	u8 minute;
	__le16 ramcodesize;
	__le16 rsvd2;
	__le32 svnidx;
	__le32 rsvd3;
	__le32 rsvd4;
	__le32 rsvd5;
} __packed;

struct r15_rxbd {
	__le32 dword0;
	__le32 dword1;
} __packed;

struct r15_txbd_seg {
	__le32 dword0;
	__le32 dword1;
} __packed;

struct r15_txbd_desc {
	struct r15_txbd_seg seg[R15_TXBD_SEGS];
} __packed;

struct spike_dev {
	struct pci_dev *pdev;
	void __iomem *bar2;

	/* B4 DMA rings */
	struct r15_rxbd *rxbd;
	dma_addr_t rxbd_dma;
	void *rx_buf[R15_RXBD_NUM];
	dma_addr_t rx_buf_dma[R15_RXBD_NUM];
	u16 rx_cur;
	u16 rx_tag;

	struct r15_txbd_desc *txbd[R15_TX_QUEUE_CNT];
	dma_addr_t txbd_dma[R15_TX_QUEUE_CNT];
	bool txbd_allocated;
	bool rxbd_allocated;

	/* B4/B5 IRQ + deferred RX */
	bool irq_registered;
	bool shutting_down;
	bool rx_fault;
	struct work_struct rx_work;
	u64 irq_cnt;
	u64 rx_rok_cnt;
	u64 rx_rdu_cnt;
	u64 rx_frames;
	u64 rx_crc_err;
	u64 rx_mgmt;
	u64 rx_ctrl;
	u64 rx_data;
	u64 rx_beacons;
	u64 rx_tag_mismatch;
	u32 logged_frames;

	/* B6 calibration */
	bool has_cal;
	struct r15_92fe_cal_blob cal;

	/* B7 beacon TX */
	bool bcn_enabled;
	void *bcn_txdesc;
	dma_addr_t bcn_txdesc_dma;
	void *bcn_buf;
	dma_addr_t bcn_buf_dma;
	u16 bcn_len;
	u64 tx_bcn_ok;
	u64 tx_bcn_err;
};

static inline void tr_w8(struct spike_dev *sd, u32 reg, u8 val, const char *tag)
{
	if (trace_mmio)
		dev_info(&sd->pdev->dev, "MMIO W8  0x%04x <= 0x%02x (%s)\n", reg, val, tag);
	writeb(val, sd->bar2 + reg);
}

static inline void tr_w16(struct spike_dev *sd, u32 reg, u16 val, const char *tag)
{
	if (trace_mmio)
		dev_info(&sd->pdev->dev, "MMIO W16 0x%04x <= 0x%04x (%s)\n", reg, val, tag);
	writew(val, sd->bar2 + reg);
}

static inline void tr_w32(struct spike_dev *sd, u32 reg, u32 val, const char *tag)
{
	if (trace_mmio)
		dev_info(&sd->pdev->dev, "MMIO W32 0x%04x <= 0x%08x (%s)\n", reg, val, tag);
	writel(val, sd->bar2 + reg);
}

static inline void tr_rmw8(struct spike_dev *sd, u32 reg, u8 mask, u8 val, const char *tag)
{
	u8 v = readb(sd->bar2 + reg);
	u8 nv = (v & ~mask) | (val & mask);

	if (trace_mmio)
		dev_info(&sd->pdev->dev, "MMIO RMW8 0x%04x: 0x%02x -> 0x%02x (%s)\n",
			 reg, v, nv, tag);
	writeb(nv, sd->bar2 + reg);
}

static int poll8(struct spike_dev *sd, u32 reg, u8 mask, u8 target, int max_loops)
{
	int t;
	u8 v = 0;

	for (t = 0; t < max_loops; t++) {
		v = readb(sd->bar2 + reg);
		if ((v & mask) == target) {
			if (trace_mmio)
				dev_info(&sd->pdev->dev, "MMIO POLL8 0x%04x & 0x%02x == 0x%02x OK (%d iters, val=0x%02x)\n",
					 reg, mask, target, t, v);
			return 0;
		}
		udelay(50);
	}
	dev_err(&sd->pdev->dev, "MMIO POLL8 0x%04x & 0x%02x == 0x%02x TIMEOUT (last=0x%02x)\n",
		reg, mask, target, v);
	return -ETIMEDOUT;
}

static void dump_chip_info(struct spike_dev *sd, const char *when)
{
	u32 cfg1 = readl(sd->bar2 + REG_SYS_CFG1);
	u32 cfg2 = readl(sd->bar2 + REG_SYS_CFG2);
	u16 func = readw(sd->bar2 + REG_SYS_FUNC_EN);
	u32 pw = readl(sd->bar2 + REG_SYS_PW_CTRL);
	u32 afe5 = readl(sd->bar2 + REG_AFE_CTRL5);
	u32 fwctl = readl(sd->bar2 + REG_8051FW_CTRL);

	dev_info(&sd->pdev->dev,
		 "B1[%s]: SYS_CFG1=0x%08x (cut=0x%x %s %s vendor=%s test=%d) SYS_CFG2=0x%08x\n",
		 when, cfg1, (cfg1 >> 12) & 0xf,
		 (cfg1 & BIT(27)) ? "2T2R" : "1T1R",
		 (cfg1 & BIT(24)) ? "LDO" : "SWR",
		 (cfg1 & BIT(19)) ? "TSMC" : "UMC",
		 !!(cfg1 & BIT(23)), cfg2);
	dev_info(&sd->pdev->dev,
		 "B1[%s]: FUNC_EN=0x%04x PW_CTRL=0x%08x AFE_CTRL5=0x%08x (ref_sel=%u) FW_CTRL=0x%08x\n",
		 when, func, pw, afe5, (afe5 & REF_SEL_MASK) >> REF_SEL_SHIFT, fwctl);
}

/* Vendor 8192cd_hw.c: ReadEFuseByte (EFUSE_CTRL 0x0030, REG_EFUSE_ACCESS 0x00cf=0x69) */
static int read_efuse_byte_92fe(struct spike_dev *sd, u16 offset, u8 *out)
{
	u32 val32;
	u8 b2;
	int retry;

	writeb((u8)(offset & 0xffu), sd->bar2 + REG_EFUSE_CTRL + 1);
	b2 = readb(sd->bar2 + REG_EFUSE_CTRL + 2);
	writeb(((offset >> 8) & 0x03u) | (b2 & 0xfcu), sd->bar2 + REG_EFUSE_CTRL + 2);
	writeb(0x72, sd->bar2 + REG_EFUSE_CTRL + 3);

	for (retry = 0; retry < 10000; retry++) {
		val32 = readl(sd->bar2 + REG_EFUSE_CTRL);
		if (val32 & BIT(31))
			break;
		udelay(5);
	}
	if (retry >= 10000)
		return -ETIMEDOUT;

	udelay(50);
	*out = (u8)(readl(sd->bar2 + REG_EFUSE_CTRL) & 0xffu);
	return 0;
}

static void dump_hw_efuse_92fe(struct spike_dev *sd)
{
	u8 buf[512];
	u16 addr;
	u16 iso;
	u16 func;
	u16 clkr;
	int non_ff = 0;

	/* Mirror efuse_PowerSwitch(priv, FALSE, TRUE) for 8192F */
	writeb(EFUSE_ACCESS_ON_8192E, sd->bar2 + REG_EFUSE_ACCESS);
	iso = readw(sd->bar2 + REG_SYS_ISO_CTRL);
	if (!(iso & BIT(11)))
		writew(iso | BIT(11), sd->bar2 + REG_SYS_ISO_CTRL);
	func = readw(sd->bar2 + REG_SYS_FUNC_EN);
	if (!(func & BIT(12)))
		writew(func | BIT(12), sd->bar2 + REG_SYS_FUNC_EN);
	clkr = readw(sd->bar2 + 0x0008);
	if ((clkr & (BIT(5) | BIT(1))) != (BIT(5) | BIT(1)))
		writew(clkr | BIT(5) | BIT(1), sd->bar2 + 0x0008);

	memset(buf, 0xff, sizeof(buf));
	for (addr = 0; addr < sizeof(buf); addr++) {
		if (read_efuse_byte_92fe(sd, addr, &buf[addr]) < 0) {
			dev_err(&sd->pdev->dev, "B6: efuse read timeout at 0x%03x\n", addr);
			break;
		}
		if (buf[addr] != 0xff)
			non_ff++;
	}

	writeb(EFUSE_ACCESS_OFF_8192E, sd->bar2 + REG_EFUSE_ACCESS);

	dev_info(&sd->pdev->dev,
		 "B6: physical eFuse 512B scanned (read=%u non_0xff=%d)\n",
		 addr, non_ff);
	for (addr = 0; addr < sizeof(buf); addr += 16) {
		int j;
		bool all_ff = true;

		for (j = 0; j < 16; j++) {
			if (buf[addr + j] != 0xff) {
				all_ff = false;
				break;
			}
		}
		if (!all_ff)
			dev_info(&sd->pdev->dev, "B6 EFUSE %03x: %16ph\n", addr, &buf[addr]);
	}
}

/* Vendor RTL8192F_TRANS_ACT_TO_CARDEMU + CARDEMU_TO_PDN (PCIe subset) */
static int power_off_to_pdn(struct spike_dev *sd)
{
	tr_w8(sd, 0x001f, 0x00, "ACT2EMU_rf_s1_off");
	tr_rmw8(sd, 0x0049, BIT(1), 0x00, "ACT2EMU_gpio_rising");
	tr_rmw8(sd, 0x0006, BIT(0), BIT(0), "ACT2EMU_wlon_rst");
	tr_rmw8(sd, 0x0005, BIT(1), BIT(1), "ACT2EMU_hw_turn_off");
	if (poll8(sd, 0x0005, BIT(1), 0, 2000))
		return -ETIMEDOUT;
	tr_rmw8(sd, 0x0006, BIT(0), 0x00, "PDN_wlon_off");
	tr_rmw8(sd, 0x0005, BIT(7), BIT(7), "PDN_hwpdn_en");
	return 0;
}

/* Exact vendor InitPON8192FE + rtl8192F_card_enable_flow (PWR_INTF_PCI_MSK) */
static int init_pon_8192fe(struct spike_dev *sd)
{
	u32 v32;
	u16 w;
	int round, rc;

	tr_w8(sd, REG_RSV_CTRL, 0x00, "InitPON_rsv_ctrl");

	v32 = readl(sd->bar2 + REG_AFE_CTRL5) & ~REF_SEL_MASK;
	v32 |= ((clk_mhz == 25) ? 1u : 0u) << REF_SEL_SHIFT;
	tr_w32(sd, REG_AFE_CTRL5, v32, clk_mhz == 25 ? "InitPON_afe5_25M" : "InitPON_afe5_40M");

	/* CARDDIS_TO_CARDEMU (PCIe) */
	tr_rmw8(sd, 0x0005, BIT(3) | BIT(7), 0x00, "DIS2EMU_clr_sus_pdn");
	tr_rmw8(sd, 0x0005, BIT(3) | BIT(4), 0x00, "DIS2EMU_clr_wlsus");
	tr_w8(sd, 0x0301, 0x00, "DIS2EMU_pcie_dma_start");

	/* CARDEMU_TO_ACT (PCIe) */
	tr_rmw8(sd, 0x0005, BIT(4) | BIT(3) | BIT(2), 0x00, "EMU2ACT_clr_lps_sus");
	tr_rmw8(sd, 0x0075, BIT(0), BIT(0), "EMU2ACT_0x75_b0_set");
	rc = poll8(sd, 0x0006, BIT(1), BIT(1), 2000);
	if (rc)
		return rc;
	tr_rmw8(sd, 0x0075, BIT(0), 0x00, "EMU2ACT_0x75_b0_clr");
	tr_rmw8(sd, 0x0006, BIT(0), BIT(0), "EMU2ACT_wlon_rst");
	rc = poll8(sd, 0x0005, BIT(1) | BIT(0), 0x00, 2000);
	if (rc)
		return rc;
	tr_rmw8(sd, 0x0005, BIT(7), 0x00, "EMU2ACT_clr_hwpdn");
	tr_rmw8(sd, 0x0005, BIT(4) | BIT(3), 0x00, "EMU2ACT_clr_sus");
	tr_rmw8(sd, 0x007f, BIT(7), BIT(7), "EMU2ACT_ldo_max");
	tr_rmw8(sd, 0x0005, BIT(0), BIT(0), "EMU2ACT_mac_en");
	rc = poll8(sd, 0x0005, BIT(0), 0x00, 2000);
	if (rc)
		return rc;
	tr_rmw8(sd, 0x0010, BIT(6), BIT(6), "EMU2ACT_wl_xtal");
	tr_rmw8(sd, 0x0049, BIT(1), BIT(1), "EMU2ACT_gpio_fall");
	tr_rmw8(sd, 0x0063, BIT(1), 0x00, "EMU2ACT_gpio9_data");
	tr_rmw8(sd, 0x0062, BIT(1), 0x00, "EMU2ACT_gpio9_in");
	tr_rmw8(sd, 0x0058, BIT(0), BIT(0), "EMU2ACT_hsisr_en");
	tr_rmw8(sd, 0x0068, BIT(3), 0x00, "EMU2ACT_rf_hw_en");
	tr_rmw8(sd, 0x001c, BIT(7), BIT(7), "EMU2ACT_lock_dis");
	tr_rmw8(sd, 0x0069, BIT(6), BIT(6), "EMU2ACT_gpio9_pull");
	tr_w8(sd, 0x001f, 0x00, "EMU2ACT_rf_s1_rst");
	tr_w8(sd, 0x007b, 0x00, "EMU2ACT_rf_s0_rst");
	tr_w8(sd, 0x001f, 0x07, "EMU2ACT_rf_s1_en");
	tr_w8(sd, 0x007b, 0x07, "EMU2ACT_rf_s0_en");
	tr_rmw8(sd, 0x0097, BIT(5), BIT(5), "EMU2ACT_afe_0x97");
	tr_w8(sd, 0x00dc, 0xc4, "EMU2ACT_afe_0xdc");
	tr_rmw8(sd, 0x001c, BIT(7), 0x00, "EMU2ACT_lock_en");

	/* Post-pwrseq InitPON8192FE */
	tr_rmw8(sd, REG_AFE_CTRL1, BIT(0), BIT(0), "InitPON_afe1_b0");
	w = (readw(sd->bar2 + REG_SYS_PW_CTRL) & 0xe7ff) | 0x0800;
	tr_w16(sd, REG_SYS_PW_CTRL, w, "InitPON_pw_0800");
	for (round = 0; round < 10000; round++) {
		if (readl(sd->bar2 + REG_SYS_PW_CTRL) & 0x00020000)
			break;
		udelay(10);
	}
	if (round >= 10000)
		dev_warn(&sd->pdev->dev, "InitPON_pw_0x20000 poll exceeded 10000\n");

	w = readw(sd->bar2 + REG_SYS_PW_CTRL) & 0x7fff;
	tr_w16(sd, REG_SYS_PW_CTRL, w, "InitPON_pw_clr_7fff");
	w = readw(sd->bar2 + REG_SYS_PW_CTRL) & 0xe7ff;
	tr_w16(sd, REG_SYS_PW_CTRL, w, "InitPON_pw_clr_e7ff");
	msleep(1);

	tr_rmw8(sd, 0x0005, BIT(0), BIT(0), "InitPON_auto_mac_en");
	rc = poll8(sd, 0x0005, BIT(0), 0x00, 1000);
	if (rc)
		return rc;

	tr_rmw8(sd, REG_RSV_CTRL + 1, BIT(0), 0x00, "InitPON_rsv1_clr_b0");
	w = readw(sd->bar2 + REG_SYS_FUNC_EN) & ~BIT_FEN_CPUEN;
	tr_w16(sd, REG_SYS_FUNC_EN, w, "InitPON_clr_cpu_en");
	udelay(2);

	v32 = readl(sd->bar2 + REG_SYS_CFG1);
	tr_w8(sd, REG_LDO_SWR_CTRL, (v32 & BIT(24)) ? 0xc3 : 0x83, "InitPON_ldo_swr");

	return 0;
}

static int load_fw_8192fe(struct spike_dev *sd)
{
	const struct firmware *fw = NULL;
	const struct rtl92fe_fw_hdr *hdr;
	const u8 *payload;
	size_t payload_len;
	u32 addr, i, verify_err = 0;
	u8 page, tmp;
	int rc, wait;

	rc = request_firmware(&fw, fw_name, &sd->pdev->dev);
	if (rc) {
		dev_err(&sd->pdev->dev, "B3: request_firmware(%s) failed: %d\n",
			fw_name, rc);
		return rc;
	}

	if (fw->size <= FW_HDR_SIZE) {
		dev_err(&sd->pdev->dev, "B3: firmware too small (%zu bytes)\n", fw->size);
		release_firmware(fw);
		return -EINVAL;
	}

	hdr = (const struct rtl92fe_fw_hdr *)fw->data;
	dev_info(&sd->pdev->dev,
		 "B3: loaded %s (%zu B): sig=0x%04x cat=0x%02x func=0x%02x ver=%u.%u date=%02u/%02u %02u:%02u\n",
		 fw_name, fw->size, le16_to_cpu(hdr->signature), hdr->category,
		 hdr->function, le16_to_cpu(hdr->version), hdr->subversion,
		 hdr->month, hdr->day, hdr->hour, hdr->minute);

	if ((le16_to_cpu(hdr->signature) & 0xfff0) != 0x92f0) {
		dev_err(&sd->pdev->dev, "B3: unexpected FW signature 0x%04x\n",
			le16_to_cpu(hdr->signature));
		release_firmware(fw);
		return -EINVAL;
	}

	payload = fw->data + FW_HDR_SIZE;
	payload_len = le16_to_cpu(hdr->ramcodesize);
	if (!payload_len || payload_len > 8 * FW_PAGE_SIZE ||
	    fw->size != FW_HDR_SIZE + payload_len) {
		release_firmware(fw);
		return -EINVAL;
	}
	if (readl(sd->bar2 + REG_8051FW_CTRL) == ~0u) {
		release_firmware(fw);
		return -EIO;
	}

	/* DownloadFWInit88XX (8192FE path: 0x0081=0x01, 0x4000 window) */
	writeb(0x00, sd->bar2 + REG_8051FW_CTRL);
	writeb(0x01, sd->bar2 + REG_8051FW_CTRL + 1);
	writeb(readb(sd->bar2 + REG_SYS_FUNC_EN + 1) | BIT(2),
	       sd->bar2 + REG_SYS_FUNC_EN + 1);
	msleep(1);
	writeb(readb(sd->bar2 + REG_8051FW_CTRL) | BIT_MCUFWDL_EN,
	       sd->bar2 + REG_8051FW_CTRL);
	msleep(1);
	writel(readl(sd->bar2 + REG_8051FW_CTRL) & 0xfff0ffffu,
	       sd->bar2 + REG_8051FW_CTRL);
	msleep(1);

	/* WriteToFWSRAM88XX at 0x4000 */
	page = 0;
	addr = FW_START_ADDR_92F;
	writeb(page, sd->bar2 + REG_8051FW_CTRL + 2);
	for (i = 0; i < payload_len; ) {
		if (i + 4 <= payload_len) {
			u32 word = get_unaligned_le32(payload + i);

			writel(word, sd->bar2 + addr);
			addr += 4;
			i += 4;
			if (addr == FW_START_ADDR_92F + FW_PAGE_SIZE && i < payload_len) {
				page++;
				addr = FW_START_ADDR_92F;
				writeb(page, sd->bar2 + REG_8051FW_CTRL + 2);
			}
		} else {
			writeb(payload[i], sd->bar2 + addr);
			addr++;
			i++;
		}
	}

	for (wait = 0; wait < 100; wait++) {
		tmp = readb(sd->bar2 + REG_8051FW_CTRL);
		if (tmp == 0xff || (tmp & BIT_FWDL_CHK_RPT))
			break;
		udelay(50);
	}
	dev_info(&sd->pdev->dev,
		 "B3: after SRAM write (%zu B, %u pages): 0x80=0x%02x (CHK_RPT=%d) 0x80..83=0x%08x\n",
		 payload_len, page + 1, tmp, !!(tmp & BIT_FWDL_CHK_RPT),
		 readl(sd->bar2 + REG_8051FW_CTRL));

	/* Readback verification across 0x4000 window */
	writeb(readb(sd->bar2 + REG_8051FW_CTRL + 2) & ~0x07,
	       sd->bar2 + REG_8051FW_CTRL + 2);
	msleep(1);
	page = 0;
	addr = FW_START_ADDR_92F;
	for (i = 0; i + 4 <= payload_len; i += 4) {
		u32 expected = get_unaligned_le32(payload + i);
		u32 got = readl(sd->bar2 + addr);

		if (got != expected) {
			if (verify_err < 4)
				dev_err(&sd->pdev->dev,
					"B3: SRAM verify mismatch off=0x%zx addr=0x%x exp=0x%08x got=0x%08x\n",
					(size_t)i, addr, expected, got);
			verify_err++;
		}
		addr += 4;
		if (addr == FW_START_ADDR_92F + FW_PAGE_SIZE && i + 4 < payload_len) {
			page++;
			addr = FW_START_ADDR_92F;
			writeb(page, sd->bar2 + REG_8051FW_CTRL + 2);
		}
	}
	for (; i < payload_len; i++, addr++)
		if (readb(sd->bar2 + addr) != payload[i])
			verify_err++;
	dev_info(&sd->pdev->dev, "B3: SRAM readback verify errors=%u\n", verify_err);

	if (tmp == 0xff || !(tmp & BIT_FWDL_CHK_RPT) || verify_err) {
		release_firmware(fw);
		return -EIO;
	}

	/* Clear download enable, set MCUFWDL_RDY, reset 8051 to boot RAM code */
	tmp &= ~(BIT_MCUFWDL_EN | BIT_WINTINI_RDY);
	tmp |= BIT_MCUFWDL_RDY;
	writeb(tmp, sd->bar2 + REG_8051FW_CTRL);
	msleep(1);
	writeb(0x01, sd->bar2 + REG_8051FW_CTRL + 1);

	writeb(readb(sd->bar2 + REG_RSV_CTRL + 1) & ~BIT(0),
	       sd->bar2 + REG_RSV_CTRL + 1);
	writeb(readb(sd->bar2 + REG_SYS_FUNC_EN + 1) & ~BIT(2),
	       sd->bar2 + REG_SYS_FUNC_EN + 1);
	msleep(1);
	writeb(readb(sd->bar2 + REG_RSV_CTRL + 1) | BIT(0),
	       sd->bar2 + REG_RSV_CTRL + 1);
	writeb(readb(sd->bar2 + REG_SYS_FUNC_EN + 1) | BIT(2),
	       sd->bar2 + REG_SYS_FUNC_EN + 1);

	for (wait = 0; wait < 200; wait++) {
		tmp = readb(sd->bar2 + REG_8051FW_CTRL);
		if (tmp == 0xff || (tmp & BIT_WINTINI_RDY))
			break;
		msleep(5);
	}

	dev_info(&sd->pdev->dev,
		 "B3: 8051 boot wait=%d ms, FW_CTRL=0x%08x (WINTINI_RDY=%d)\n",
		 wait * 5, readl(sd->bar2 + REG_8051FW_CTRL), !!(tmp & BIT_WINTINI_RDY));

	release_firmware(fw);
	if (tmp == 0xff)
		return -EIO;
	return (tmp & BIT_WINTINI_RDY) ? 0 : -ETIMEDOUT;
}

static void free_dma_rings(struct spike_dev *sd)
{
	int i;

	if (sd->bcn_buf) {
		dma_free_coherent(&sd->pdev->dev, 256, sd->bcn_buf, sd->bcn_buf_dma);
		sd->bcn_buf = NULL;
	}
	if (sd->bcn_txdesc) {
		dma_free_coherent(&sd->pdev->dev, 64, sd->bcn_txdesc, sd->bcn_txdesc_dma);
		sd->bcn_txdesc = NULL;
	}

	for (i = 0; i < R15_RXBD_NUM; i++) {
		if (sd->rx_buf[i]) {
			dma_unmap_single(&sd->pdev->dev, sd->rx_buf_dma[i],
					 R15_RX_BUF_SIZE, DMA_FROM_DEVICE);
			kfree(sd->rx_buf[i]);
			sd->rx_buf[i] = NULL;
		}
	}
	if (sd->rxbd) {
		dma_free_coherent(&sd->pdev->dev,
				  R15_RXBD_NUM * sizeof(struct r15_rxbd),
				  sd->rxbd, sd->rxbd_dma);
		sd->rxbd = NULL;
	}
	sd->rxbd_allocated = false;

	for (i = 0; i < R15_TX_QUEUE_CNT; i++) {
		if (sd->txbd[i]) {
			dma_free_coherent(&sd->pdev->dev,
					  R15_TXBD_NUM * sizeof(struct r15_txbd_desc),
					  sd->txbd[i], sd->txbd_dma[i]);
			sd->txbd[i] = NULL;
		}
	}
	sd->txbd_allocated = false;
}

static int alloc_dma_rings(struct spike_dev *sd)
{
	int i;

	for (i = 0; i < R15_TX_QUEUE_CNT; i++) {
		sd->txbd[i] = dma_alloc_coherent(&sd->pdev->dev,
						 R15_TXBD_NUM * sizeof(struct r15_txbd_desc),
						 &sd->txbd_dma[i], GFP_KERNEL);
		if (!sd->txbd[i]) {
			free_dma_rings(sd);
			return -ENOMEM;
		}
	}
	sd->txbd_allocated = true;

	sd->rxbd = dma_alloc_coherent(&sd->pdev->dev,
				      R15_RXBD_NUM * sizeof(struct r15_rxbd),
				      &sd->rxbd_dma, GFP_KERNEL);
	if (!sd->rxbd) {
		free_dma_rings(sd);
		return -ENOMEM;
	}
	sd->rxbd_allocated = true;

	for (i = 0; i < R15_RXBD_NUM; i++) {
		sd->rx_buf[i] = kmalloc(R15_RX_BUF_SIZE, GFP_KERNEL);
		if (!sd->rx_buf[i]) {
			free_dma_rings(sd);
			return -ENOMEM;
		}
		sd->rx_buf_dma[i] = dma_map_single(&sd->pdev->dev, sd->rx_buf[i],
						   R15_RX_BUF_SIZE, DMA_FROM_DEVICE);
		if (dma_mapping_error(&sd->pdev->dev, sd->rx_buf_dma[i])) {
			kfree(sd->rx_buf[i]);
			sd->rx_buf[i] = NULL;
			free_dma_rings(sd);
			return -ENOMEM;
		}
		/* Match Hal88XXRxDesc.c UpdateRXBDInfo88XX(..., bInit=true): 0xFFFF initial RXTAG */
		sd->rxbd[i].dword0 = cpu_to_le32((R15_RX_BUF_SIZE & 0x3fffu) | (0xffffu << 16));
		sd->rxbd[i].dword1 = cpu_to_le32((u32)sd->rx_buf_dma[i]);
	}
	sd->rx_cur = 0;
	sd->rx_tag = 0;
	wmb();

	dev_info(&sd->pdev->dev,
		 "B4: allocated %d TXBD rings (%d*32B) and RXBD ring (%d*8B @ 0x%08x)\n",
		 R15_TX_QUEUE_CNT, R15_TXBD_NUM, R15_RXBD_NUM, (u32)sd->rxbd_dma);
	return 0;
}

static int init_llt_table_8192fe(struct spike_dev *sd)
{
	/* Match HalCfg.h: HPQ=0x0e, NPQ=0x29, LPQ=0x20, EPQ=0x04, PUBQ=0x9a -> LLT=0xf6 */
	const u8 llt_cnt = 0xf6;
	const u8 bcn_offset = 5;
	int i;

	writeb(0x29, sd->bar2 + REG_RQPN_NPQ);
	writeb(0x04, sd->bar2 + REG_RQPN_NPQ + 2);
	writel(BIT(31) | (0x9au << 16) | (0x20u << 8) | 0x0eu,
	       sd->bar2 + REG_RQPN_CTRL_HLPQ);

	writeb(llt_cnt, sd->bar2 + REG_BCNQ_BDNY);
	writeb(llt_cnt, sd->bar2 + REG_MGQ_BDNY);
	writeb(llt_cnt, sd->bar2 + REG_DWBCN0_CTRL + 1);
	writeb(llt_cnt + bcn_offset, sd->bar2 + REG_BCNQ1_BDNY);
	writeb(llt_cnt + bcn_offset, sd->bar2 + REG_DWBCN1_CTRL + 1);

	writel(readl(sd->bar2 + REG_AUTO_LLT) | BIT(16), sd->bar2 + REG_AUTO_LLT);
	for (i = 0; i < 1000; i++) {
		if (!(readl(sd->bar2 + REG_AUTO_LLT) & BIT(16))) {
			dev_info(&sd->pdev->dev, "B4: Auto-LLT init ok (%d polls)\n", i + 1);
			return 0;
		}
		udelay(10);
	}

	dev_err(&sd->pdev->dev, "B4: Auto-LLT polling timed out (0x0224=0x%08x)\n",
		readl(sd->bar2 + REG_AUTO_LLT));
	return -ETIMEDOUT;
}

static int init_mac_8192fe(struct spike_dev *sd)
{
	u32 pq_map;
	int rc;

	writel(readl(sd->bar2 + REG_CR) | CR_TRX_ENABLE_BITS, sd->bar2 + REG_CR);

	rc = init_llt_table_8192fe(sd);
	if (rc)
		return rc;

	/* Clear pending interrupts, set interrupt coalescing (6 pkts or 2*128us), single-tag */
	writel(0xffffffffu, sd->bar2 + REG_HISR0);
	writel(0xffffffffu, sd->bar2 + REG_HISR1);
	writel(0x00160000u, sd->bar2 + REG_INT_MIG);
	writeb(readb(sd->bar2 + REG_PCIE_MULTI_TAG) & ~BIT(6),
	       sd->bar2 + REG_PCIE_MULTI_TAG);

	/* RXFF boundary 0x3e7f (16000 - 1; top 384B reserved for C2H) */
	writel((readl(sd->bar2 + REG_TRXFF_BNDY) & 0x0000ffffu) | (0x3e7fu << 16),
	       sd->bar2 + REG_TRXFF_BNDY);

	/* TRXDMA Queue Map _V1 from HalCfg.h + halmac_bit2.h */
	pq_map = (2u << 4) | (1u << 7) | (2u << 10) | (1u << 13) |
		 (0u << 16) | (3u << 19) | BIT(0);
	writel(pq_map, sd->bar2 + REG_TXDMA_PQ_MAP);

	/* Network type = MSR_AP (0x03), slot=9us, drvinfo=32B, clear sec unused-key bits */
	writel((readl(sd->bar2 + REG_CR) & ~CR_MSR_AP_MASK) | CR_MSR_AP_VAL,
	       sd->bar2 + REG_CR);
	writeb(0x09, sd->bar2 + REG_SLOT);
	writeb(0x04, sd->bar2 + REG_RX_DRVINFO_SZ);
	writew(readw(sd->bar2 + REG_SECCFG) & ~(BIT(1) | BIT(0)),
	       sd->bar2 + REG_SECCFG);
	writel(readl(sd->bar2 + REG_TCR) | BIT(15) | BIT(14) | BIT(13) |
	       BIT(12) | BIT(9) | BIT(5) | BIT(4), sd->bar2 + REG_TCR);

	writew(0xffffu, sd->bar2 + REG_RRSR);
	writeb(0xffu, sd->bar2 + REG_RRSR + 2);
	writew(0x100au, sd->bar2 + REG_SPEC_SIFS);
	writel(0x100a100au, sd->bar2 + REG_SIFS);
	writew(0x0040u, sd->bar2 + REG_EIFS);
	writew(0x3030u, sd->bar2 + REG_RETRY_LIMIT);
	writel(RCR_MONITOR_VAL, sd->bar2 + REG_RCR);

	dev_info(&sd->pdev->dev,
		 "B4: InitMAC88XX ok CR=0x%08x TRXFF=0x%08x PQ_MAP=0x%08x\n",
		 readl(sd->bar2 + REG_CR), readl(sd->bar2 + REG_TRXFF_BNDY),
		 readl(sd->bar2 + REG_TXDMA_PQ_MAP));
	return 0;
}

static void init_hci_dma_8192fe(struct spike_dev *sd)
{
	static const u16 tx_desa_regs[R15_TX_QUEUE_CNT] = {
		REG_BCNQ_TXBD_DESA, REG_MGQ_TXBD_DESA, REG_VOQ_TXBD_DESA,
		REG_VIQ_TXBD_DESA, REG_BEQ_TXBD_DESA, REG_BKQ_TXBD_DESA,
		REG_HI0Q_TXBD_DESA,
	};
	static const u16 tx_num_regs[R15_TX_QUEUE_CNT - 1] = {
		REG_MGQ_TXBD_NUM, REG_VOQ_TXBD_NUM, REG_VIQ_TXBD_NUM,
		REG_BEQ_TXBD_NUM, REG_BKQ_TXBD_NUM, REG_HI0Q_TXBD_NUM,
	};
	static const u16 tx_idx_regs[R15_TX_QUEUE_CNT - 1] = {
		REG_MGQ_TXBD_IDX, REG_VOQ_TXBD_IDX, REG_VIQ_TXBD_IDX,
		REG_BEQ_TXBD_IDX, REG_BKQ_TXBD_IDX, REG_HI0Q_TXBD_IDX,
	};
	u32 pcie_ctrl;
	u16 rxbd_num;
	int i;

	/* Reset PCIe TRXDMA pointers (BIT20), configure RXTAG (BIT15), burst=7, stop BCNQ */
	pcie_ctrl = readl(sd->bar2 + REG_PCIE_CTRL);
	writel(pcie_ctrl | BIT(20), sd->bar2 + REG_PCIE_CTRL);
	udelay(10);
	pcie_ctrl &= ~((0x7u << PCIE_MAX_RXDMA_SHIFT) | (0x7u << PCIE_MAX_TXDMA_SHIFT) | BIT(20));
	pcie_ctrl |= BIT_RXTAG_MODE | (0x7u << PCIE_MAX_RXDMA_SHIFT) |
		     (0x7u << PCIE_MAX_TXDMA_SHIFT) | BIT_STOP_BCNQ;
	writel(pcie_ctrl, sd->bar2 + REG_PCIE_CTRL);

	writeb(readb(sd->bar2 + REG_PCIE_CTRL2) | BIT_DIS_RXDMA_PRE | BIT_DIS_TXDMA_PRE,
	       sd->bar2 + REG_PCIE_CTRL2);

	/* Program TXBD DESA (all 7 queues), NUM (4-seg mode=1), IDX=0 */
	for (i = 0; i < R15_TX_QUEUE_CNT; i++) {
		writel((u32)sd->txbd_dma[i], sd->bar2 + tx_desa_regs[i]);
		writel(0, sd->bar2 + tx_desa_regs[i] + 4);
	}
	for (i = 0; i < R15_TX_QUEUE_CNT - 1; i++) {
		writew((1u << 12) | R15_TXBD_NUM, sd->bar2 + tx_num_regs[i]);
		writel(0, sd->bar2 + tx_idx_regs[i]);
	}

	/* Program RXBD DESA, sync IDX to current HW pointer if non-zero, BCNQ mode=1, 64 BDs */
	writel((u32)sd->rxbd_dma, sd->bar2 + REG_RXQ_RXBD_DESA);
	writel(0, sd->bar2 + REG_RXQ_RXBD_DESA + 4);
	writel(0, sd->bar2 + REG_RXQ_RXBD_IDX);

	rxbd_num = (1u << 13) | R15_RXBD_NUM;
	writew(rxbd_num, sd->bar2 + REG_RX_RXBD_NUM);

	sd->rx_cur = readw(sd->bar2 + REG_RXQ_RXBD_IDX + 2) & 0xfffu;
	if (sd->rx_cur >= R15_RXBD_NUM)
		sd->rx_cur = 0;
	writew(sd->rx_cur, sd->bar2 + REG_RXQ_RXBD_IDX);

	/* Unpause TX/RX queues (bits [13:0]); leave BIT14 BIT_STOP_BCNQ set */
	pcie_ctrl = readl(sd->bar2 + REG_PCIE_CTRL);
	pcie_ctrl &= ~0x3fffu;
	writel(pcie_ctrl, sd->bar2 + REG_PCIE_CTRL);

	dev_info(&sd->pdev->dev,
		 "B4: InitHCIDMAReg ok PCIE_CTRL=0x%08x RX_DESA=0x%08x RX_NUM=0x%04x RX_IDX=0x%08x\n",
		 readl(sd->bar2 + REG_PCIE_CTRL),
		 readl(sd->bar2 + REG_RXQ_RXBD_DESA),
		 readw(sd->bar2 + REG_RX_RXBD_NUM),
		 readl(sd->bar2 + REG_RXQ_RXBD_IDX));
}

static void bb_set_reg(struct spike_dev *sd, u32 reg, u32 mask, u32 val)
{
	u32 orig, shift;

	if (mask == 0xffffffffu) {
		writel(val, sd->bar2 + reg);
		return;
	}
	orig = readl(sd->bar2 + reg);
	shift = __ffs(mask);
	orig = (orig & ~mask) | ((val << shift) & mask);
	writel(orig, sd->bar2 + reg);
}

static u32 bb_get_reg(struct spike_dev *sd, u32 reg, u32 mask)
{
	u32 val = readl(sd->bar2 + reg);

	if (mask == 0xffffffffu)
		return val;
	return (val & mask) >> __ffs(mask);
}

static u32 rf_read_reg(struct spike_dev *sd, int path, u32 reg_addr)
{
	u32 base = (path == 0) ? 0x2800u : 0x2c00u;

	return readl(sd->bar2 + base + ((reg_addr & 0xffu) << 2)) & 0x000fffffu;
}

static void rf_write_reg(struct spike_dev *sd, int path, u32 reg_addr, u32 mask, u32 data)
{
	u32 pi_reg = (path == 0) ? 0x0840u : 0x0844u;
	u32 orig, shift;

	mask &= 0x000fffffu;
	if (mask != 0x000fffffu) {
		orig = rf_read_reg(sd, path, reg_addr);
		shift = __ffs(mask);
		data = (orig & ~mask) | ((data << shift) & mask);
	}
	writel(((reg_addr & 0xffu) << 20) | (data & 0x000fffffu), sd->bar2 + pi_reg);
	udelay(1);
}

static u32 himr0_mask(struct spike_dev *sd)
{
	u32 m = BIT_ROK_MSK | BIT_RDU_MSK;

	if (sd->bcn_enabled)
		m |= BIT_TXBCN0OK_MSK | BIT_TXBCN0ERR_MSK;
	return m;
}

static inline u8 pwr_range_check(int v)
{
	if (v > 0x3f)
		return 0x3f;
	if (v < 0)
		return 0;
	return (u8)v;
}

static inline int count_sign_offset(int val, u8 oft)
{
	return (oft & 0x08) ? (val - (0x10 - oft)) : (val + oft);
}

static u32 clamp_txagc_dword(u32 dw, u8 max_idx)
{
	int i;
	u32 out = 0;

	for (i = 0; i < 4; i++) {
		u8 b = (u8)((dw >> (i * 8)) & 0xffu);

		if (b > max_idx)
			b = max_idx;
		out |= ((u32)b << (i * 8));
	}
	return out;
}

static int load_cal_blob_8192fe(struct spike_dev *sd)
{
	const struct firmware *fw = NULL;
	const struct r15_92fe_cal_blob *cal;
	u32 crc_calc, crc_stored;
	int i, rc;

	if (!cal_name || !cal_name[0]) {
		dev_err(&sd->pdev->dev, "B6: cal_name is empty\n");
		return -EINVAL;
	}

	rc = request_firmware(&fw, cal_name, &sd->pdev->dev);
	if (rc) {
		dev_err(&sd->pdev->dev, "B6: request_firmware(%s) failed: %d\n", cal_name, rc);
		return rc;
	}

	if (fw->size != R15_CAL_LEN) {
		dev_err(&sd->pdev->dev, "B6: %s bad size %zu (expected %u)\n",
			cal_name, fw->size, R15_CAL_LEN);
		rc = -EINVAL;
		goto out_rel;
	}

	cal = (const struct r15_92fe_cal_blob *)fw->data;
	if (memcmp(cal->magic, R15_CAL_MAGIC, 4) != 0 ||
	    le16_to_cpu(cal->version) != R15_CAL_VERSION ||
	    le16_to_cpu(cal->total_len) != R15_CAL_LEN) {
		dev_err(&sd->pdev->dev, "B6: %s invalid header\n", cal_name);
		rc = -EINVAL;
		goto out_rel;
	}

	crc_calc = crc32_le(~0u, fw->data, R15_CAL_LEN - 4) ^ ~0u;
	crc_stored = le32_to_cpu(cal->crc32);
	if (crc_calc != crc_stored) {
		dev_err(&sd->pdev->dev, "B6: %s CRC32 mismatch calc=0x%08x stored=0x%08x\n",
			cal_name, crc_calc, crc_stored);
		rc = -EINVAL;
		goto out_rel;
	}

	if (le16_to_cpu(cal->rfe_type) != 3 || !cal->regd_etsi ||
	    cal->ther < 7 || cal->ther > 50 || cal->xcap < 1 || cal->xcap >= 0x3f) {
		dev_err(&sd->pdev->dev, "B6: %s out-of-range fields (rfe=%u etsi=%u ther=%u xcap=%u)\n",
			cal_name, le16_to_cpu(cal->rfe_type), cal->regd_etsi,
			cal->ther, cal->xcap);
		rc = -EINVAL;
		goto out_rel;
	}

	for (i = 0; i < 14; i++) {
		if (cal->cck_a[i] > 0x3f || cal->cck_b[i] > 0x3f ||
		    cal->ht40_1s_a[i] > 0x3f || cal->ht40_1s_b[i] > 0x3f) {
			dev_err(&sd->pdev->dev, "B6: %s invalid power index at ch%d\n",
				cal_name, i + 1);
			rc = -EINVAL;
			goto out_rel;
		}
	}

	memcpy(&sd->cal, cal, sizeof(sd->cal));
	sd->has_cal = true;
	rc = 0;
	dev_info(&sd->pdev->dev,
		 "B6: loaded %s (RFE=%u ther=%u xcap=%u tx2path=%u crc=0x%08x)\n",
		 cal_name, le16_to_cpu(sd->cal.rfe_type), sd->cal.ther,
		 sd->cal.xcap, sd->cal.tx2path, crc_calc);

out_rel:
	release_firmware(fw);
	return rc;
}

static void program_xcap_8192fe(struct spike_dev *sd, u8 target_xcap)
{
	int org = (int)((readl(sd->bar2 + REG_AFE_CTRL1) >> 25) & 0x3fu);
	int cur;

	/* Mirror 8192cd_hw.c:17883 smooth XCAP ramp on 0x24[30:25] & 0x28[6:1] */
	if (org > target_xcap) {
		for (cur = org; cur >= target_xcap; cur--) {
			bb_set_reg(sd, 0x0024, 0x7e000000u, (u32)cur & 0x3fu);
			bb_set_reg(sd, 0x0028, 0x0000007eu, (u32)cur & 0x3fu);
		}
	} else {
		for (cur = org; cur <= target_xcap; cur++) {
			bb_set_reg(sd, 0x0024, 0x7e000000u, (u32)cur & 0x3fu);
			bb_set_reg(sd, 0x0028, 0x0000007eu, (u32)cur & 0x3fu);
		}
	}
	dev_info(&sd->pdev->dev,
		 "B6: XCAP ramp %d -> %u (0x0024=0x%08x 0x0028=0x%08x)\n",
		 org, target_xcap, readl(sd->bar2 + 0x0024), readl(sd->bar2 + 0x0028));
}

static void program_tx_path_and_agc_etsi(struct spike_dev *sd, u8 ch)
{
	/*
	 * Derived from PHY_REG_PG_8192F_type3.txt + set_target_power() +
	 * TXPWR_LMT_92FE_type3.txt (ETSI/IN 20MHz ch1..13) + Hal88XXPhyCfg.c.
	 */
	const int ch_idx = ch - 1;
	const u8 tgpwr_cck = 44;   /* PG 22 dBm * 2 */
	const u8 tgpwr_ofdm = 38;  /* PG 54M 19 dBm * 2 */
	const u8 tgpwr_ht1s = 36;  /* PG MCS7 18 dBm * 2 */
	const u8 tgpwr_ht2s = 36;  /* PG MCS15 18 dBm * 2 */
	const int ofdm_offs[8] = { 6, 6, 6, 6, 0, 2, 4, 6 }; /* 18..6M, 54..24M */
	const int ht_offs[8]   = { 6, 6, 6, 6, 0, 2, 4, 6 }; /* MCS3..0, MCS7..4 */
	u8 cck_a = sd->cal.cck_a[ch_idx];
	u8 cck_b = sd->cal.cck_b[ch_idx];
	u8 ht40_a = sd->cal.ht40_1s_a[ch_idx];
	u8 ht40_b = sd->cal.ht40_1s_b[ch_idx];
	u8 diff_ofdm = sd->cal.diff_ofdm[ch_idx];
	u8 diff_ht20 = sd->cal.diff_ht20[ch_idx];
	u8 diff_2s = sd->cal.diff_ht40_2s[ch_idx];
	u8 tx2 = sd->cal.tx2path ? 1 : 0;
	int base_a, base_b;
	int lmt_cck = 26 - (tx2 ? 6 : 0);   /* ETSI 20M CCK 13 dBm */
	int lmt_ofdm = 30 - (tx2 ? 6 : 0);  /* ETSI 20M OFDM 15 dBm */
	int lmt_ht1s = 30 - (tx2 ? 6 : 0);  /* ETSI 20M HT1S 15 dBm */
	int lmt_ht2s = 30;                  /* ETSI 20M HT2S 15 dBm */
	u8 max_cck_a, max_cck_b, max_ofdm_a, max_ofdm_b;
	u8 max_ht1_a, max_ht1_b, max_ht2_a, max_ht2_b;
	u32 dw, reg_a, reg_b;

	/* config_phydm_trx_mode_8192f(BB_PATH_AB, BB_PATH_AB, BB_PATH_AB) + MAC clk */
	writeb(0x50, sd->bar2 + 0x055c);
	writeb(0x50, sd->bar2 + 0x0638);
	bb_set_reg(sd, 0x0800, BIT(13) | BIT(12), 0x2u);
	bb_set_reg(sd, 0x0824, 0x0000000eu, 0x2u);
	bb_set_reg(sd, 0x082c, 0x0000000eu, 0x2u);
	bb_set_reg(sd, 0x0804, 0x0000000fu, 0x3u);
	bb_set_reg(sd, 0x080c, BIT(31), 0x0u);
	bb_set_reg(sd, 0x0a04, 0xf0000000u, 0xcu);
	bb_set_reg(sd, 0x090c, 0xffffffffu, 0x83321333u);

	/* CCK TXAGC (PHYSetCCKTxPower88XX_N) */
	bb_set_reg(sd, REG_BB_TXAGC_A_CCK1_N, 0x0000ff00u, pwr_range_check(cck_a));
	dw = ((u32)pwr_range_check(cck_b) << 16) |
	     ((u32)pwr_range_check(cck_b) << 8) |
	     pwr_range_check(cck_b);
	bb_set_reg(sd, REG_BB_TXAGC_B_CCK5_1_N, 0xffffff00u, dw);
	dw = ((u32)pwr_range_check(cck_a) << 24) |
	     ((u32)pwr_range_check(cck_a) << 16) |
	     ((u32)pwr_range_check(cck_a) << 8) |
	     pwr_range_check(cck_b);
	writel(dw, sd->bar2 + REG_BB_TXAGC_A_CCK11_2_B_CCK11_N);

	/* OFDM Path A & B (PHYSetOFDMTxPower88XX_N) */
	base_a = count_sign_offset(ht40_a, diff_ofdm & 0x0fu);
	dw = ((u32)pwr_range_check(base_a + ofdm_offs[0]) << 24) |
	     ((u32)pwr_range_check(base_a + ofdm_offs[1]) << 16) |
	     ((u32)pwr_range_check(base_a + ofdm_offs[2]) << 8) |
	     pwr_range_check(base_a + ofdm_offs[3]);
	writel(dw, sd->bar2 + REG_BB_TXAGC_A_RATE18_06_N);
	dw = ((u32)pwr_range_check(base_a + ofdm_offs[4]) << 24) |
	     ((u32)pwr_range_check(base_a + ofdm_offs[5]) << 16) |
	     ((u32)pwr_range_check(base_a + ofdm_offs[6]) << 8) |
	     pwr_range_check(base_a + ofdm_offs[7]);
	writel(dw, sd->bar2 + REG_BB_TXAGC_A_RATE54_24_N);

	base_b = count_sign_offset(ht40_b, (diff_ofdm & 0xf0u) >> 4);
	dw = ((u32)pwr_range_check(base_b + ofdm_offs[0]) << 24) |
	     ((u32)pwr_range_check(base_b + ofdm_offs[1]) << 16) |
	     ((u32)pwr_range_check(base_b + ofdm_offs[2]) << 8) |
	     pwr_range_check(base_b + ofdm_offs[3]);
	writel(dw, sd->bar2 + REG_BB_TXAGC_B_RATE18_06_N);
	dw = ((u32)pwr_range_check(base_b + ofdm_offs[4]) << 24) |
	     ((u32)pwr_range_check(base_b + ofdm_offs[5]) << 16) |
	     ((u32)pwr_range_check(base_b + ofdm_offs[6]) << 8) |
	     pwr_range_check(base_b + ofdm_offs[7]);
	writel(dw, sd->bar2 + REG_BB_TXAGC_B_RATE54_24_N);

	/* HT BW20 1S & 2S Path A */
	base_a = count_sign_offset(ht40_a, diff_ht20 & 0x0fu);
	dw = ((u32)pwr_range_check(base_a + ht_offs[0]) << 24) |
	     ((u32)pwr_range_check(base_a + ht_offs[1]) << 16) |
	     ((u32)pwr_range_check(base_a + ht_offs[2]) << 8) |
	     pwr_range_check(base_a + ht_offs[3]);
	writel(dw, sd->bar2 + REG_BB_TXAGC_A_MCS03_MCS00_N);
	dw = ((u32)pwr_range_check(base_a + ht_offs[4]) << 24) |
	     ((u32)pwr_range_check(base_a + ht_offs[5]) << 16) |
	     ((u32)pwr_range_check(base_a + ht_offs[6]) << 8) |
	     pwr_range_check(base_a + ht_offs[7]);
	writel(dw, sd->bar2 + REG_BB_TXAGC_A_MCS07_MCS04_N);

	base_a = count_sign_offset(base_a, diff_2s & 0x0fu);
	dw = ((u32)pwr_range_check(base_a + ht_offs[0]) << 24) |
	     ((u32)pwr_range_check(base_a + ht_offs[1]) << 16) |
	     ((u32)pwr_range_check(base_a + ht_offs[2]) << 8) |
	     pwr_range_check(base_a + ht_offs[3]);
	writel(dw, sd->bar2 + REG_BB_TXAGC_A_MCS11_MCS08_N);
	dw = ((u32)pwr_range_check(base_a + ht_offs[4]) << 24) |
	     ((u32)pwr_range_check(base_a + ht_offs[5]) << 16) |
	     ((u32)pwr_range_check(base_a + ht_offs[6]) << 8) |
	     pwr_range_check(base_a + ht_offs[7]);
	writel(dw, sd->bar2 + REG_BB_TXAGC_A_MCS15_MCS12_N);

	/* HT BW20 1S & 2S Path B */
	base_b = count_sign_offset(ht40_b, (diff_ht20 & 0xf0u) >> 4);
	dw = ((u32)pwr_range_check(base_b + ht_offs[0]) << 24) |
	     ((u32)pwr_range_check(base_b + ht_offs[1]) << 16) |
	     ((u32)pwr_range_check(base_b + ht_offs[2]) << 8) |
	     pwr_range_check(base_b + ht_offs[3]);
	writel(dw, sd->bar2 + REG_BB_TXAGC_B_MCS03_MCS00_N);
	dw = ((u32)pwr_range_check(base_b + ht_offs[4]) << 24) |
	     ((u32)pwr_range_check(base_b + ht_offs[5]) << 16) |
	     ((u32)pwr_range_check(base_b + ht_offs[6]) << 8) |
	     pwr_range_check(base_b + ht_offs[7]);
	writel(dw, sd->bar2 + REG_BB_TXAGC_B_MCS07_MCS04_N);

	base_b = count_sign_offset(base_b, (diff_2s & 0xf0u) >> 4);
	dw = ((u32)pwr_range_check(base_b + ht_offs[0]) << 24) |
	     ((u32)pwr_range_check(base_b + ht_offs[1]) << 16) |
	     ((u32)pwr_range_check(base_b + ht_offs[2]) << 8) |
	     pwr_range_check(base_b + ht_offs[3]);
	writel(dw, sd->bar2 + REG_BB_TXAGC_B_MCS11_MCS08_N);
	dw = ((u32)pwr_range_check(base_b + ht_offs[4]) << 24) |
	     ((u32)pwr_range_check(base_b + ht_offs[5]) << 16) |
	     ((u32)pwr_range_check(base_b + ht_offs[6]) << 8) |
	     pwr_range_check(base_b + ht_offs[7]);
	writel(dw, sd->bar2 + REG_BB_TXAGC_B_MCS15_MCS12_N);

	/* Clamp against TXPWR_LMT_92FE_type3 ETSI/IN (TxLMT_CCK/OFDM_Jaguar_N) */
	dw = readl(sd->bar2 + REG_BB_TXAGC_A_CCK11_2_B_CCK11_N);
	max_cck_a = (u8)max(0, (int)((dw >> 24) & 0xffu) + (lmt_cck - tgpwr_cck));
	max_cck_b = (u8)max(0, (int)(dw & 0xffu) + (lmt_cck - tgpwr_cck));
	bb_set_reg(sd, REG_BB_TXAGC_A_CCK1_N, 0x0000ff00u,
		   min_t(u8, (u8)bb_get_reg(sd, REG_BB_TXAGC_A_CCK1_N, 0x0000ff00u), max_cck_a));
	writel(clamp_txagc_dword(dw & 0xffffff00u, max_cck_a) |
	       min_t(u8, (u8)(dw & 0xffu), max_cck_b),
	       sd->bar2 + REG_BB_TXAGC_A_CCK11_2_B_CCK11_N);
	reg_b = readl(sd->bar2 + REG_BB_TXAGC_B_CCK5_1_N);
	writel(clamp_txagc_dword(reg_b & 0xffffff00u, max_cck_b) | (reg_b & 0xffu),
	       sd->bar2 + REG_BB_TXAGC_B_CCK5_1_N);

	max_ofdm_a = (u8)max(0, (int)((readl(sd->bar2 + REG_BB_TXAGC_A_RATE54_24_N) >> 24) & 0xffu) + (lmt_ofdm - tgpwr_ofdm));
	max_ofdm_b = (u8)max(0, (int)((readl(sd->bar2 + REG_BB_TXAGC_B_RATE54_24_N) >> 24) & 0xffu) + (lmt_ofdm - tgpwr_ofdm));
	max_ht1_a  = (u8)max(0, (int)((readl(sd->bar2 + REG_BB_TXAGC_A_MCS07_MCS04_N) >> 24) & 0xffu) + (lmt_ht1s - tgpwr_ht1s));
	max_ht1_b  = (u8)max(0, (int)((readl(sd->bar2 + REG_BB_TXAGC_B_MCS07_MCS04_N) >> 24) & 0xffu) + (lmt_ht1s - tgpwr_ht1s));
	max_ht2_a  = (u8)max(0, (int)((readl(sd->bar2 + REG_BB_TXAGC_A_MCS15_MCS12_N) >> 24) & 0xffu) + (lmt_ht2s - tgpwr_ht2s));
	max_ht2_b  = (u8)max(0, (int)((readl(sd->bar2 + REG_BB_TXAGC_B_MCS15_MCS12_N) >> 24) & 0xffu) + (lmt_ht2s - tgpwr_ht2s));

	writel(clamp_txagc_dword(readl(sd->bar2 + REG_BB_TXAGC_A_RATE18_06_N), max_ofdm_a), sd->bar2 + REG_BB_TXAGC_A_RATE18_06_N);
	writel(clamp_txagc_dword(readl(sd->bar2 + REG_BB_TXAGC_A_RATE54_24_N), max_ofdm_a), sd->bar2 + REG_BB_TXAGC_A_RATE54_24_N);
	writel(clamp_txagc_dword(readl(sd->bar2 + REG_BB_TXAGC_B_RATE18_06_N), max_ofdm_b), sd->bar2 + REG_BB_TXAGC_B_RATE18_06_N);
	writel(clamp_txagc_dword(readl(sd->bar2 + REG_BB_TXAGC_B_RATE54_24_N), max_ofdm_b), sd->bar2 + REG_BB_TXAGC_B_RATE54_24_N);

	writel(clamp_txagc_dword(readl(sd->bar2 + REG_BB_TXAGC_A_MCS03_MCS00_N), max_ht1_a), sd->bar2 + REG_BB_TXAGC_A_MCS03_MCS00_N);
	writel(clamp_txagc_dword(readl(sd->bar2 + REG_BB_TXAGC_A_MCS07_MCS04_N), max_ht1_a), sd->bar2 + REG_BB_TXAGC_A_MCS07_MCS04_N);
	writel(clamp_txagc_dword(readl(sd->bar2 + REG_BB_TXAGC_B_MCS03_MCS00_N), max_ht1_b), sd->bar2 + REG_BB_TXAGC_B_MCS03_MCS00_N);
	writel(clamp_txagc_dword(readl(sd->bar2 + REG_BB_TXAGC_B_MCS07_MCS04_N), max_ht1_b), sd->bar2 + REG_BB_TXAGC_B_MCS07_MCS04_N);

	writel(clamp_txagc_dword(readl(sd->bar2 + REG_BB_TXAGC_A_MCS11_MCS08_N), max_ht2_a), sd->bar2 + REG_BB_TXAGC_A_MCS11_MCS08_N);
	writel(clamp_txagc_dword(readl(sd->bar2 + REG_BB_TXAGC_A_MCS15_MCS12_N), max_ht2_a), sd->bar2 + REG_BB_TXAGC_A_MCS15_MCS12_N);
	writel(clamp_txagc_dword(readl(sd->bar2 + REG_BB_TXAGC_B_MCS11_MCS08_N), max_ht2_b), sd->bar2 + REG_BB_TXAGC_B_MCS11_MCS08_N);
	writel(clamp_txagc_dword(readl(sd->bar2 + REG_BB_TXAGC_B_MCS15_MCS12_N), max_ht2_b), sd->bar2 + REG_BB_TXAGC_B_MCS15_MCS12_N);

	reg_a = readl(sd->bar2 + REG_BB_TXAGC_A_CCK11_2_B_CCK11_N);
	dev_info(&sd->pdev->dev,
		 "B6: ETSI-clamped TXAGC ch=%u caps(A/B): CCK=%u/%u OFDM=%u/%u HT1S=%u/%u HT2S=%u/%u\n",
		 ch, max_cck_a, max_cck_b, max_ofdm_a, max_ofdm_b,
		 max_ht1_a, max_ht1_b, max_ht2_a, max_ht2_b);
	dev_info(&sd->pdev->dev,
		 "B6: readback A: 0xe08=0x%08x 0x86c=0x%08x 0xe00=0x%08x 0xe04=0x%08x 0xe10=0x%08x 0xe14=0x%08x 0xe18=0x%08x 0xe1c=0x%08x\n",
		 readl(sd->bar2 + REG_BB_TXAGC_A_CCK1_N), reg_a,
		 readl(sd->bar2 + REG_BB_TXAGC_A_RATE18_06_N),
		 readl(sd->bar2 + REG_BB_TXAGC_A_RATE54_24_N),
		 readl(sd->bar2 + REG_BB_TXAGC_A_MCS03_MCS00_N),
		 readl(sd->bar2 + REG_BB_TXAGC_A_MCS07_MCS04_N),
		 readl(sd->bar2 + REG_BB_TXAGC_A_MCS11_MCS08_N),
		 readl(sd->bar2 + REG_BB_TXAGC_A_MCS15_MCS12_N));
	dev_info(&sd->pdev->dev,
		 "B6: readback B: 0x838=0x%08x 0x830=0x%08x 0x834=0x%08x 0x83c=0x%08x 0x848=0x%08x 0x84c=0x%08x 0x868=0x%08x\n",
		 readl(sd->bar2 + REG_BB_TXAGC_B_CCK5_1_N),
		 readl(sd->bar2 + REG_BB_TXAGC_B_RATE18_06_N),
		 readl(sd->bar2 + REG_BB_TXAGC_B_RATE54_24_N),
		 readl(sd->bar2 + REG_BB_TXAGC_B_MCS03_MCS00_N),
		 readl(sd->bar2 + REG_BB_TXAGC_B_MCS07_MCS04_N),
		 readl(sd->bar2 + REG_BB_TXAGC_B_MCS11_MCS08_N),
		 readl(sd->bar2 + REG_BB_TXAGC_B_MCS15_MCS12_N));
}

static int lck_calibrate_8192fe(struct spike_dev *sd)
{
	/* Mirror halrf_8192f.c _phy_lc_calibrate_8192f */
	u32 reg_ce4, lc_cal;
	u8 tmp_d03;
	int cnt;

	reg_ce4 = bb_get_reg(sd, 0x0ce4, BIT(31) | BIT(30));
	bb_set_reg(sd, 0x0ce4, BIT(31) | BIT(30), 0x0u);

	tmp_d03 = readb(sd->bar2 + 0x0d03);
	if ((tmp_d03 & 0x70u) != 0)
		writeb(tmp_d03 & 0x8fu, sd->bar2 + 0x0d03);
	else
		writeb(0xffu, sd->bar2 + REG_TXPAUSE);

	lc_cal = rf_read_reg(sd, 0, 0x18);
	rf_write_reg(sd, 0, 0x18, 0x000fffffu, lc_cal | 0x08000u);

	for (cnt = 0; cnt < 100; cnt++) {
		if (!((rf_read_reg(sd, 0, 0x18) >> 15) & 0x1u))
			break;
		msleep(10);
	}
	rf_write_reg(sd, 0, 0x18, 0x000fffffu, lc_cal);

	if ((tmp_d03 & 0x70u) != 0)
		writeb(tmp_d03, sd->bar2 + 0x0d03);
	else
		writeb(0x00u, sd->bar2 + REG_TXPAUSE);

	bb_set_reg(sd, 0x0ce4, BIT(31) | BIT(30), reg_ce4);
	bb_set_reg(sd, 0x0800, BIT(25), 0x0u);
	bb_set_reg(sd, 0x0800, BIT(25), 0x1u);

	dev_info(&sd->pdev->dev, "B6: LCK %s (%d polls) RF_A_18=0x%05x\n",
		 cnt < 100 ? "ok" : "TIMEOUT", cnt, rf_read_reg(sd, 0, 0x18));
	return cnt < 100 ? 0 : -ETIMEDOUT;
}

static int start_beacon_tx_8192fe(struct spike_dev *sd, u8 ch)
{
	/* Locally administered B7 probe BSSID */
	static const u8 bssid[6] = { 0x02, 0x15, 0x92, 0xfe, 0x00, 0x01 };
	static const u8 supp_rates[8] = {
		0x82, 0x84, 0x8b, 0x96, 0x0c, 0x12, 0x18, 0x24
	};
	static const u8 ext_rates[4] = { 0x30, 0x48, 0x60, 0x6c };
	struct ieee80211_mgmt *mgmt;
	__le32 *txd;
	u8 *p;
	size_t slen;
	u16 frlen;
	u32 total_len, psb_len, i;

	if (!sd->has_cal)
		return -EINVAL;

	sd->bcn_txdesc = dma_alloc_coherent(&sd->pdev->dev, 64, &sd->bcn_txdesc_dma,
					    GFP_KERNEL);
	sd->bcn_buf = dma_alloc_coherent(&sd->pdev->dev, 256, &sd->bcn_buf_dma,
					 GFP_KERNEL);
	if (!sd->bcn_txdesc || !sd->bcn_buf)
		return -ENOMEM;

	mgmt = (struct ieee80211_mgmt *)sd->bcn_buf;
	memset(mgmt, 0, 256);
	mgmt->frame_control = cpu_to_le16(IEEE80211_FTYPE_MGMT | IEEE80211_STYPE_BEACON);
	eth_broadcast_addr(mgmt->da);
	memcpy(mgmt->sa, bssid, ETH_ALEN);
	memcpy(mgmt->bssid, bssid, ETH_ALEN);
	mgmt->u.beacon.beacon_int = cpu_to_le16((u16)clamp(bcn_interval, 20, 1000));
	/* ESS | Short Preamble */
	mgmt->u.beacon.capab_info = cpu_to_le16(0x0021u);

	p = mgmt->u.beacon.variable;
	slen = ssid ? strnlen(ssid, 32) : 0;
	if (!slen) {
		ssid = "R15-2G-BEACON-TEST";
		slen = strlen(ssid);
	}
	*p++ = WLAN_EID_SSID;
	*p++ = (u8)slen;
	memcpy(p, ssid, slen);
	p += slen;

	*p++ = WLAN_EID_SUPP_RATES;
	*p++ = sizeof(supp_rates);
	memcpy(p, supp_rates, sizeof(supp_rates));
	p += sizeof(supp_rates);

	*p++ = WLAN_EID_DS_PARAMS;
	*p++ = 1;
	*p++ = ch;

	*p++ = WLAN_EID_TIM;
	*p++ = 4;
	*p++ = 0; /* DTIM count */
	*p++ = 1; /* DTIM period */
	*p++ = 0; /* Bitmap control */
	*p++ = 0; /* Partial virtual bitmap */

	*p++ = WLAN_EID_EXT_SUPP_RATES;
	*p++ = sizeof(ext_rates);
	memcpy(p, ext_rates, sizeof(ext_rates));
	p += sizeof(ext_rates);

	frlen = (u16)(p - (u8 *)sd->bcn_buf);
	sd->bcn_len = frlen;

	/* Program MACID + BSSID + AP beacon timing (Hal88XXGen.c + init_beacon) */
	for (i = 0; i < 6; i++) {
		writeb(bssid[i], sd->bar2 + REG_MACID + i);
		writeb(bssid[i], sd->bar2 + REG_BSSID + i);
	}
	writew((u16)clamp(bcn_interval, 20, 1000), sd->bar2 + REG_MBSSID_BCN_SPACE);
	writel(0x00040004u, sd->bar2 + REG_TBTT_PROHIBIT);
	writeb(5, sd->bar2 + REG_DRVERLYINT);
	writeb(1, sd->bar2 + REG_BCNDMATIM);
	writew(0x003cu, sd->bar2 + REG_ATIMWND);
	writeb(0xffu, sd->bar2 + REG_BCN_MAX_ERR);
	writew(0x3213u, sd->bar2 + REG_BCNTCFG);
	writeb(0x00u, sd->bar2 + REG_TXPAUSE);
	writew(readw(sd->bar2 + REG_FWHW_TXQ_CTRL) | BIT(15), sd->bar2 + REG_FWHW_TXQ_CTRL);
	writeb(readb(sd->bar2 + REG_TCR) | BIT(2) | BIT(3), sd->bar2 + REG_TCR);
	writeb(BIT_DIS_TSF_UDT, sd->bar2 + REG_BCN_CTRL);
	writeb(0x03u, sd->bar2 + REG_DUAL_TSF_RST);
	writeb(BIT_EN_BCN_FUNCTION | BIT_EN_TXBCN_RPT | BIT_DIS_RX_BSSID_FIT,
	       sd->bar2 + REG_BCN_CTRL);

	/* Fill 40B TX_DESC_88XX (FillBeaconDesc88XX: BMC=1 OFFSET=40 QSEL=16 DISDATAFB=1 USERATE=1) */
	txd = (__le32 *)sd->bcn_txdesc;
	memset(txd, 0, 40);
	txd[0] = cpu_to_le32((frlen & 0xffffu) | (40u << 16) | BIT(24));
	txd[1] = cpu_to_le32(16u << 8); /* TXDESC_QSEL_BCN = 16 */
	txd[3] = cpu_to_le32(BIT(8) | BIT(10)); /* USERATE | DISDATAFB */
	txd[4] = cpu_to_le32(0x00000000u); /* DATARATE = 0 (1M CCK) */
	/* txd[5] = 0 -> 20 MHz, TXPWR_OFSET=0 */

	/* SigninBeaconTXBD88XX: Seg0 = 40B TXDESC, Seg1 = Beacon frame, PSBLen in 256B pages */
	total_len = 40u + frlen;
	psb_len = DIV_ROUND_UP(total_len, 256u);
	memset(&sd->txbd[0][0], 0, sizeof(sd->txbd[0][0]));
	sd->txbd[0][0].seg[0].dword0 = cpu_to_le32(40u | ((psb_len & 0x7fffu) << 16));
	sd->txbd[0][0].seg[0].dword1 = cpu_to_le32((u32)sd->bcn_txdesc_dma);
	sd->txbd[0][0].seg[1].dword0 = cpu_to_le32(frlen & 0xffffu);
	sd->txbd[0][0].seg[1].dword1 = cpu_to_le32((u32)sd->bcn_buf_dma);
	wmb();

	/* SetBeaconDownload88XX(ENABLE_DOWNLOAD) + enable BCNQ DMA + TXPOLL_BEACON_QUEUE */
	sd->txbd[0][0].seg[0].dword0 |= cpu_to_le32(BIT(31));
	wmb();

	sd->bcn_enabled = true;
	writel(himr0_mask(sd), sd->bar2 + REG_HIMR0);
	writew(readw(sd->bar2 + REG_PCIE_CTRL) & ~BIT_STOP_BCNQ, sd->bar2 + REG_PCIE_CTRL);
	writew(readw(sd->bar2 + REG_RX_RXBD_NUM) | BIT(12), sd->bar2 + REG_RX_RXBD_NUM);

	dev_info(&sd->pdev->dev,
		 "B7: Beacon TX armed ssid=\"%s\" bssid=%pM ch=%u int=%dTU frlen=%u psb=%u BCN_CTRL=0x%02x PCIE_CTRL=0x%08x\n",
		 ssid, bssid, ch, clamp(bcn_interval, 20, 1000), frlen, psb_len,
		 readb(sd->bar2 + REG_BCN_CTRL), readl(sd->bar2 + REG_PCIE_CTRL));
	return 0;
}

static void apply_8192fe_bb_rf_tables(struct spike_dev *sd, u8 ch)
{
	size_t i;
	u32 rf18;

	/* 1. Load MAC_REG array (RFE3/B-cut/PCIe) */
	for (i = 0; i < ARRAY_SIZE(r15_92fe_mac_reg_rfe3); i++)
		writeb(r15_92fe_mac_reg_rfe3[i].val,
		       sd->bar2 + r15_92fe_mac_reg_rfe3[i].reg);

	/* 2. Enable BB + RF blocks (phy_BB88XX_Config_ParaFile) */
	writew(readw(sd->bar2 + REG_SYS_FUNC_EN) | BIT_FEN_BB_ACTIVE |
	       BIT_FEN_BB_GLB_RSTN | BIT_FEN_BBRSTB, sd->bar2 + REG_SYS_FUNC_EN);
	writeb(0x07, sd->bar2 + REG_RF_CTRL);

	for (i = 0; i < ARRAY_SIZE(r15_92fe_phy_reg_rfe3); i++) {
		u16 r = r15_92fe_phy_reg_rfe3[i].reg;
		u32 v = r15_92fe_phy_reg_rfe3[i].val;

		if (r == 0xfe)
			msleep(50);
		else if (r == 0xfd)
			msleep(5);
		else if (r == 0xfc)
			msleep(1);
		else if (r == 0xfb)
			udelay(50);
		else if (r == 0xfa)
			udelay(5);
		else if (r == 0xf9)
			udelay(1);
		else
			writel(v, sd->bar2 + r);
	}

	for (i = 0; i < ARRAY_SIZE(r15_92fe_agc_tab_rfe3); i++)
		writel(r15_92fe_agc_tab_rfe3[i].val,
		       sd->bar2 + r15_92fe_agc_tab_rfe3[i].reg);

	/* 3. Reset RF block (0x7B 0->7) & load RadioA + RadioB */
	writeb(0x00, sd->bar2 + 0x007b);
	msleep(1);
	writeb(0x07, sd->bar2 + 0x007b);

	for (i = 0; i < ARRAY_SIZE(r15_92fe_radioa_rfe3); i++) {
		u16 r = r15_92fe_radioa_rfe3[i].reg;
		u32 v = r15_92fe_radioa_rfe3[i].val;

		if (r == 0xffe)
			msleep(50);
		else if (r == 0xfe)
			udelay(100);
		else
			rf_write_reg(sd, 0, r, 0x000fffffu, v);
	}

	for (i = 0; i < ARRAY_SIZE(r15_92fe_radiob_rfe3); i++) {
		u16 r = r15_92fe_radiob_rfe3[i].reg;
		u32 v = r15_92fe_radiob_rfe3[i].val;

		if (r == 0xffe)
			msleep(50);
		else if (r == 0xfe)
			udelay(100);
		else
			rf_write_reg(sd, 1, r, 0x000fffffu, v);
	}

	/* 4. Configure 2T2R RX path (phydm_config_rx_path_8192f(BB_PATH_AB)) */
	bb_set_reg(sd, 0x0c04, 0xffu, 0x33u);
	bb_set_reg(sd, 0x0d04, 0x0fu, 0x03u);
	bb_set_reg(sd, 0x0d08, BIT(17), 0x0u);
	bb_set_reg(sd, 0x0cd0, 0xffffffffu, 0x593659adu);
	bb_set_reg(sd, 0x0a04, BIT(27) | BIT(26), 0x0u);
	bb_set_reg(sd, 0x0a04, BIT(25) | BIT(24), 0x1u);
	bb_set_reg(sd, 0x0a74, BIT(8), 0x1u);
	bb_set_reg(sd, 0x0a2c, BIT(18) | BIT(17), 0x1u);
	bb_set_reg(sd, 0x0a2c, BIT(22) | BIT(21), 0x1u);
	bb_set_reg(sd, 0x090c, 0xffffffffu, 0x83321333u);
	/* Ensure OFDM/CCK blocks are enabled (ODM_POST_SETTING) */
	bb_set_reg(sd, 0x0800, BIT(25) | BIT(24), 0x3u);

	/* 5. Tune 2.4 GHz channel + 20 MHz BW (config_phydm_switch_channel_bw_8192f) */
	rf18 = rf_read_reg(sd, 0, 0x18);
	rf18 = (rf18 & ~(BIT(18) | BIT(17) | 0xffu)) | ch;
	if (ch == 13) {
		writel(0xf8fe0001u, sd->bar2 + 0x0a20);
		writel(0x64b80c1cu, sd->bar2 + 0x0a24);
		bb_set_reg(sd, 0x0a28, 0xffffu, 0x8810u);
		writel(0x01235667u, sd->bar2 + 0x0aac);
	} else {
		writel(0xe82c0001u, sd->bar2 + 0x0a20);
		writel(0x64b80c1cu, sd->bar2 + 0x0a24);
		bb_set_reg(sd, 0x0a28, 0xffffu, 0x8810u);
		writel(0x01235667u, sd->bar2 + 0x0aac);
	}
	rf_write_reg(sd, 0, 0x18, 0x000fffffu, rf18);
	rf_write_reg(sd, 1, 0x18, 0x000fffffu, rf18);

	/* BW = CHANNEL_WIDTH_20 */
	bb_set_reg(sd, 0x0800, BIT(0), 0x0u);
	bb_set_reg(sd, 0x0900, BIT(0), 0x0u);
	bb_set_reg(sd, 0x0c00, BIT(31) | BIT(30), 0x0u);
	bb_set_reg(sd, 0x0d2c, BIT(28), 0x0u);
	bb_set_reg(sd, 0x0800, BIT(10) | BIT(9) | BIT(8), 0x4u);
	bb_set_reg(sd, 0x0ca4, BIT(27) | BIT(26), 0x2u);
	bb_set_reg(sd, 0x0e24, BIT(21) | BIT(20), 0x2u);
	bb_set_reg(sd, 0x0c10, BIT(29) | BIT(28), 0x2u);
	bb_set_reg(sd, 0x0948, BIT(8), 0x1u);
	bb_set_reg(sd, 0x0948, 0xffu, 0xa3u);
	rf18 |= BIT(11) | BIT(10);
	rf_write_reg(sd, 0, 0x18, 0x000fffffu, rf18);
	rf_write_reg(sd, 1, 0x18, 0x000fffffu, rf18);

	/* 6. Restore monitor RCR after MAC_REG overwrote 0x608..0x60c */
	writeb(0x04, sd->bar2 + REG_RX_DRVINFO_SZ);
	writel(RCR_MONITOR_VAL, sd->bar2 + REG_RCR);

	dev_info(&sd->pdev->dev,
		 "B5: BB/RF/RFE3 init complete ch=%u RF_A_18=0x%05x RF_B_18=0x%05x 0x800=0x%08x 0xc50=0x%08x RCR=0x%08x\n",
		 ch, rf_read_reg(sd, 0, 0x18), rf_read_reg(sd, 1, 0x18),
		 bb_get_reg(sd, 0x0800, 0xffffffffu),
		 bb_get_reg(sd, 0x0c50, 0xffffffffu),
		 readl(sd->bar2 + REG_RCR));
}

static void log_rx_frame(struct spike_dev *sd, const u8 *frame, u16 pkt_len,
			 u8 rx_rate, u8 crc32, u8 physt, const u8 *phy_info)
{
	const struct ieee80211_hdr *hdr;
	u16 fc, type, subtype;
	char ssid[33] = "";
	s8 rssi = 0;

	if (pkt_len < 10)
		return;

	if (physt && phy_info) {
		u8 page = phy_info[0] & 0x0fu;

		if (page == 0 || page == 1)
			rssi = (s8)(phy_info[1] & 0x7fu) - 110;
	}

	hdr = (const struct ieee80211_hdr *)frame;
	fc = le16_to_cpu(hdr->frame_control);
	type = (fc & IEEE80211_FCTL_FTYPE) >> 2;
	subtype = (fc & IEEE80211_FCTL_STYPE) >> 4;

	if (type == 0)
		sd->rx_mgmt++;
	else if (type == 1)
		sd->rx_ctrl++;
	else if (type == 2)
		sd->rx_data++;

	if (type == 0 && subtype == 8 && pkt_len >= 36) {
		sd->rx_beacons++;
		/* Fixed beacon header is 24B MAC + 12B fixed params = 36B */
		if (pkt_len > 38 && frame[36] == WLAN_EID_SSID) {
			u8 slen = frame[37];

			if (slen > 32)
				slen = 32;
			if (38 + slen <= pkt_len) {
				memcpy(ssid, &frame[38], slen);
				ssid[slen] = '\0';
			}
		}
	}

	if (sd->logged_frames < (u32)log_frames && (type != 1 || crc32 == 0)) {
		sd->logged_frames++;
		if (sd->logged_frames <= 4 && physt && phy_info)
			dev_info(&sd->pdev->dev,
				 "B5 PHYSTS #%u: rate=0x%02x bytes=%02x %02x %02x %02x %02x %02x %02x %02x\n",
				 sd->logged_frames, rx_rate, phy_info[0], phy_info[1],
				 phy_info[2], phy_info[3], phy_info[4], phy_info[5],
				 phy_info[6], phy_info[7]);
		if (pkt_len >= 24) {
			dev_info(&sd->pdev->dev,
				 "B5 RX #%u: len=%u type=%u/%u crc=%u rate=0x%02x sa=%pM bssid=%pM ssid=\"%s\" rssi=%d\n",
				 sd->logged_frames, pkt_len, type, subtype, crc32,
				 rx_rate, hdr->addr2, hdr->addr3, ssid, rssi);
		} else {
			dev_info(&sd->pdev->dev,
				 "B5 RX #%u: len=%u type=%u/%u crc=%u rate=0x%02x ra=%pM\n",
				 sd->logged_frames, pkt_len, type, subtype, crc32,
				 rx_rate, hdr->addr1);
		}
	}
}

static int process_rx_ring(struct spike_dev *sd)
{
	u16 hw_idx;
	int processed = 0;

	hw_idx = readw(sd->bar2 + REG_RXQ_RXBD_IDX + 2) & 0xfffu;
	if (hw_idx >= R15_RXBD_NUM)
		return -EIO;
	while (sd->rx_cur != hw_idx && processed < R15_MAX_RX_PER_WORK) {
		u16 cur = sd->rx_cur;
		u32 dw0 = 0;
		u16 tag;
		int poll;

		for (poll = 0; poll < 100; poll++) {
			dw0 = le32_to_cpu(READ_ONCE(sd->rxbd[cur].dword0));
			tag = (dw0 >> 16) & R15_RXTAG_MASK;
			if (tag == sd->rx_tag)
				break;
			udelay(1);
		}

		if (poll >= 100) {
			sd->rx_tag_mismatch++;
			return -EIO;
		}
		dma_rmb();
		sd->rx_tag = (sd->rx_tag + 1) & R15_RXTAG_MASK;

		dma_sync_single_for_cpu(&sd->pdev->dev, sd->rx_buf_dma[cur],
					R15_RX_BUF_SIZE, DMA_FROM_DEVICE);

		if ((dw0 & BIT(15)) && (dw0 & BIT(14))) {
			const __le32 *rxd = (const __le32 *)sd->rx_buf[cur];
			u32 d0 = le32_to_cpu(rxd[0]);
			u32 d3 = le32_to_cpu(rxd[3]);
			u16 pkt_len = d0 & 0x3fffu;
			u8 crc32 = !!(d0 & BIT(14));
			u16 drv_info_sz = ((d0 >> 16) & 0xfu) * 8;
			u16 shift = (d0 >> 24) & 0x3u;
			u8 physt = !!(d0 & BIT(26));
			u8 rx_rate = d3 & 0x7fu;
			u32 hdr_off = 24u + drv_info_sz + shift;

			if (pkt_len > 0 && hdr_off + pkt_len <= R15_RX_BUF_SIZE) {
				sd->rx_frames++;
				if (crc32)
					sd->rx_crc_err++;
				if (step >= 5 && pkt_len >= 10 && (!physt || drv_info_sz >= 8))
					log_rx_frame(sd,
						     (const u8 *)sd->rx_buf[cur] + hdr_off,
						     pkt_len, rx_rate, crc32, physt,
						     (const u8 *)sd->rx_buf[cur] + 24);
			}
		}

		dma_sync_single_for_device(&sd->pdev->dev, sd->rx_buf_dma[cur],
					   R15_RX_BUF_SIZE, DMA_FROM_DEVICE);
		/* Reset RXBUFSIZE while preserving completed RXTAG (UpdateRXBDInfo88XX bInit=false) */
		sd->rxbd[cur].dword0 = cpu_to_le32((R15_RX_BUF_SIZE & 0x3fffu) | (dw0 & 0xffff0000u));
		dma_wmb();

		sd->rx_cur = (cur + 1) % R15_RXBD_NUM;
		writew(sd->rx_cur & 0xfffu, sd->bar2 + REG_RXQ_RXBD_IDX);
		processed++;
		if (sd->rx_cur == hw_idx) {
			hw_idx = readw(sd->bar2 + REG_RXQ_RXBD_IDX + 2) & 0xfffu;
			if (hw_idx >= R15_RXBD_NUM)
				return -EIO;
		}
	}
	return 0;
}

static void spike_rx_work(struct work_struct *work)
{
	struct spike_dev *sd = container_of(work, struct spike_dev, rx_work);

	if (READ_ONCE(sd->shutting_down) || READ_ONCE(sd->rx_fault))
		return;
	if (process_rx_ring(sd)) {
		WRITE_ONCE(sd->rx_fault, true);
		writel(0, sd->bar2 + REG_HIMR0);
		(void)readl(sd->bar2 + REG_HIMR0);
		dev_err(&sd->pdev->dev, "unsafe RX index/tag; queue left masked for teardown\n");
		return;
	}
	if (!READ_ONCE(sd->shutting_down))
		writel(himr0_mask(sd), sd->bar2 + REG_HIMR0);
}

static irqreturn_t spike_irq_handler(int irq, void *dev_id)
{
	struct spike_dev *sd = dev_id;
	u32 hisr0;
	u32 mask;

	if (READ_ONCE(sd->shutting_down) || READ_ONCE(sd->rx_fault))
		return IRQ_NONE;

	hisr0 = readl(sd->bar2 + REG_HISR0);
	if (!hisr0 || hisr0 == 0xffffffffu)
		return IRQ_NONE;

	mask = himr0_mask(sd);
	if (!(hisr0 & mask))
		return IRQ_NONE;

	sd->irq_cnt++;
	if (hisr0 & BIT_ROK_MSK)
		sd->rx_rok_cnt++;
	if (hisr0 & BIT_RDU_MSK)
		sd->rx_rdu_cnt++;
	if (hisr0 & BIT_TXBCN0OK_MSK)
		sd->tx_bcn_ok++;
	if (hisr0 & BIT_TXBCN0ERR_MSK)
		sd->tx_bcn_err++;

	if (hisr0 & (BIT_ROK_MSK | BIT_RDU_MSK)) {
		writel(0, sd->bar2 + REG_HIMR0);
		writel(hisr0 & mask, sd->bar2 + REG_HISR0);
		schedule_work(&sd->rx_work);
	} else {
		writel(hisr0 & mask, sd->bar2 + REG_HISR0);
	}
	return IRQ_HANDLED;
}

static void cleanup_spike_hw(struct spike_dev *sd)
{
	u16 command;
	bool accessible = !pci_channel_offline(sd->pdev) &&
			  readl(sd->bar2 + REG_PCIE_CTRL) != ~0u;

	WRITE_ONCE(sd->shutting_down, true);
	if (accessible) {
		if (sd->bcn_enabled)
			writeb(0x00, sd->bar2 + REG_BCN_CTRL);
		writel(0, sd->bar2 + REG_HIMR0);
		writel(0, sd->bar2 + REG_HIMR1);
		writel(readl(sd->bar2 + REG_PCIE_CTRL) | 0x7fffu, sd->bar2 + REG_PCIE_CTRL);
		(void)readl(sd->bar2 + REG_PCIE_CTRL);
	}
	sd->bcn_enabled = false;

	if (sd->irq_registered) {
		free_irq(sd->pdev->irq, sd);
		sd->irq_registered = false;
	}
	cancel_work_sync(&sd->rx_work);
	if (accessible) {
		/* A previously running worker may have published the old mask. */
		writel(0, sd->bar2 + REG_HIMR0);
		(void)readl(sd->bar2 + REG_HIMR0);
	}
	pci_clear_master(sd->pdev);
	if (!pci_read_config_word(sd->pdev, PCI_COMMAND, &command) &&
	    command != 0xffff && !(command & PCI_COMMAND_MASTER) &&
	    pci_wait_for_pending_transaction(sd->pdev)) {
		free_dma_rings(sd);
	} else {
		dev_err(&sd->pdev->dev, "DMA stop unconfirmed; retaining lab rings and mappings\n");
	}

	if (!accessible)
		return;
	writeb(0x00, sd->bar2 + REG_8051FW_CTRL);
	writew(readw(sd->bar2 + REG_SYS_FUNC_EN) & ~BIT_FEN_CPUEN,
	       sd->bar2 + REG_SYS_FUNC_EN);
	power_off_to_pdn(sd);
}

static bool spike_allowed(struct pci_dev *pdev)
{
	struct device_node *expected, *host;
	bool match;

	if (!enable_lab || !of_machine_is_compatible("dlink,r15-a1"))
		return false;
	expected = of_find_node_by_path("r15-wifi2g");
	host = of_get_parent(expected);
	match = host && expected == pci_device_to_OF_node(pdev) &&
		host == pci_bus_to_OF_node(pdev->bus) && pci_is_root_bus(pdev->bus) &&
		pdev->devfn == PCI_DEVFN(1, 0) && of_device_is_available(expected) &&
		of_device_is_compatible(expected, "pci10ec,818c");
	of_node_put(host);
	of_node_put(expected);
	return match;
}

static int spike_probe(struct pci_dev *pdev, const struct pci_device_id *id)
{
	struct spike_dev *sd;
	int rc;

	if (!spike_allowed(pdev))
		return -ENODEV;
	if (!(pci_resource_flags(pdev, 2) & IORESOURCE_MEM) ||
	    pci_resource_len(pdev, 2) < FW_START_ADDR_92F + FW_PAGE_SIZE)
		return -EINVAL;
	if (step < 1 || step > 7 || (step >= 4 && (!fw_name || !fw_name[0])))
		return -EINVAL;
	if (channel < 1 || channel > 13) {
		dev_err(&pdev->dev, "Invalid channel=%d for IN regdomain (allowed: 1..13)\n",
			channel);
		return -EINVAL;
	}

	dev_info(&pdev->dev, "B1: probing %04x:%04x irq=%d step=%d clk=%d ch=%d\n",
		 pdev->vendor, pdev->device, pdev->irq, step, clk_mhz, channel);

	rc = pci_enable_device(pdev);
	if (rc)
		return rc;
	pci_clear_master(pdev);

	rc = dma_set_mask_and_coherent(&pdev->dev, DMA_BIT_MASK(32));
	if (rc)
		goto err_disable;

	sd = devm_kzalloc(&pdev->dev, sizeof(*sd), GFP_KERNEL);
	if (!sd) {
		rc = -ENOMEM;
		goto err_disable;
	}
	sd->pdev = pdev;
	INIT_WORK(&sd->rx_work, spike_rx_work);
	pci_set_drvdata(pdev, sd);

	sd->bar2 = pci_iomap(pdev, 2, 0);
	if (!sd->bar2) {
		rc = -ENOMEM;
		goto err_disable;
	}

	dump_chip_info(sd, "pre-InitPON");

	if (step >= 2) {
		rc = init_pon_8192fe(sd);
		if (rc) {
			dev_err(&pdev->dev, "B2: InitPON8192FE failed: %d\n", rc);
			goto err_cleanup;
		}
		dump_chip_info(sd, "post-InitPON");
		if (dump_efuse)
			dump_hw_efuse_92fe(sd);
	}

	if (test_warm_reset && step >= 2) {
		rc = power_off_to_pdn(sd);
		dev_info(&pdev->dev, "B1: warm power_off_to_pdn rc=%d PW_CTRL=0x%08x\n",
			 rc, readl(sd->bar2 + REG_SYS_PW_CTRL));
		rc = init_pon_8192fe(sd);
		dev_info(&pdev->dev, "B1: re-InitPON after warm reset rc=%d PW_CTRL=0x%08x\n",
			 rc, readl(sd->bar2 + REG_SYS_PW_CTRL));
		if (rc)
			goto err_cleanup;
	}

	if (step >= 3 && fw_name && fw_name[0]) {
		rc = load_fw_8192fe(sd);
		if (rc) {
			dev_err(&pdev->dev, "B3: firmware download failed: %d\n", rc);
			goto err_cleanup;
		}
		dev_info(&pdev->dev, "B3: SUCCESS loading %s!\n", fw_name);
	}

	if (step >= 4) {
		rc = init_mac_8192fe(sd);
		if (rc)
			goto err_cleanup;
		rc = alloc_dma_rings(sd);
		if (rc)
			goto err_cleanup;
		pci_set_master(pdev);
		init_hci_dma_8192fe(sd);

		rc = request_irq(pdev->irq, spike_irq_handler, IRQF_SHARED, DRV_NAME, sd);
		if (rc) {
			dev_err(&pdev->dev, "B4: request_irq(%d) failed: %d\n",
				pdev->irq, rc);
			goto err_cleanup;
		}
		sd->irq_registered = true;
		writel(BIT_ROK_MSK | BIT_RDU_MSK, sd->bar2 + REG_HIMR0);
		dev_info(&sd->pdev->dev, "B4: INTx IRQ %d armed (HIMR0=0x%08x)\n",
			 pdev->irq, readl(sd->bar2 + REG_HIMR0));
	}

	if (step >= 5)
		apply_8192fe_bb_rf_tables(sd, (u8)channel);

	if (step >= 6) {
		rc = load_cal_blob_8192fe(sd);
		if (rc)
			goto err_cleanup;
		program_xcap_8192fe(sd, sd->cal.xcap);
		program_tx_path_and_agc_etsi(sd, (u8)channel);
		rc = lck_calibrate_8192fe(sd);
		if (rc)
			goto err_cleanup;
	}

	if (step >= 7) {
		rc = start_beacon_tx_8192fe(sd, (u8)channel);
		if (rc)
			goto err_cleanup;
	}

	return 0;

err_cleanup:
	cleanup_spike_hw(sd);
	pci_iounmap(pdev, sd->bar2);
err_disable:
	pci_set_drvdata(pdev, NULL);
	pci_disable_device(pdev);
	return rc;
}

static void spike_remove(struct pci_dev *pdev)
{
	struct spike_dev *sd = pci_get_drvdata(pdev);

	if (!sd)
		return;
	if (step >= 4)
		dev_info(&pdev->dev,
			 "B4/B5/B7 stats on remove: irq=%llu rok=%llu rdu=%llu frames=%llu crc_err=%llu mgmt=%llu (beacons=%llu) ctrl=%llu data=%llu tag_mismatch=%llu tx_bcn_ok=%llu tx_bcn_err=%llu hw_idx=%u host_idx=%u\n",
			 sd->irq_cnt, sd->rx_rok_cnt, sd->rx_rdu_cnt, sd->rx_frames,
			 sd->rx_crc_err, sd->rx_mgmt, sd->rx_beacons, sd->rx_ctrl,
			 sd->rx_data, sd->rx_tag_mismatch,
			 sd->tx_bcn_ok, sd->tx_bcn_err,
			 readw(sd->bar2 + REG_RXQ_RXBD_IDX + 2) & 0xfffu,
			 sd->rx_cur);
	cleanup_spike_hw(sd);
	pci_iounmap(pdev, sd->bar2);
	pci_disable_device(pdev);
	dev_info(&pdev->dev, "spike_remove complete\n");
}

static const struct pci_device_id spike_ids[] = {
	{ PCI_DEVICE(0x10ec, 0x818c) },
	{ }
};
MODULE_DEVICE_TABLE(pci, spike_ids);

static struct pci_driver spike_driver = {
	.name = DRV_NAME,
	.id_table = spike_ids,
	.probe = spike_probe,
	.remove = spike_remove,
};
module_pci_driver(spike_driver);

MODULE_LICENSE("GPL");
MODULE_AUTHOR("tinyredphoenix");
MODULE_DESCRIPTION("RTL8192FE Track B B1-B7 feasibility spike");
