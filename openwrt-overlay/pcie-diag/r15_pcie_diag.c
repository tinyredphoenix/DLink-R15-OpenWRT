// SPDX-License-Identifier: GPL-2.0
#include <linux/module.h>
#include <linux/pci.h>
#include <linux/interrupt.h>
#include <linux/dma-mapping.h>
#include <linux/delay.h>
#include <linux/io.h>
#include <linux/of.h>
#include <linux/slab.h>

#define REG_SYS_FUNC_EN  0x0002
#define REG_SYS_PW_CTRL  0x0004
#define REG_RSV_CTRL     0x001c
#define REG_AFE_CTRL1    0x0024
#define REG_HIMR0        0x00b0
#define REG_HISR0        0x00b4
#define REG_CR           0x0100
#define REG_PCIE_CTRL    0x0300
#define REG_BCN_CTRL     0x0550
#define REG_MBID_NUM     0x0552
#define REG_BCN_INTERVAL 0x0554
#define REG_ATIMWND      0x055a
#define REG_BCN_TCFG     0x0558
#define REG_TSFTR        0x0560

#define IMR0_TEST_BITS   (BIT(20) | BIT(16)) /* BCNDMAINT0 | BCNDERR0 */

static bool enable_lab;
module_param(enable_lab, bool, 0400);
MODULE_PARM_DESC(enable_lab, "Allow manual R15-A1 bench-only diagnostics");

struct diag_dev {
	struct pci_dev *pdev;
	void __iomem *bar2;
	int irq_ok;
	atomic_t irq_cnt;
};

static inline void rmw8(void __iomem *base, u32 reg, u8 mask, u8 val)
{
	u8 v = readb(base + reg);
	v = (v & ~mask) | (val & mask);
	writeb(v, base + reg);
}

static irqreturn_t diag_isr(int irq, void *data)
{
	struct diag_dev *d = data;
	u32 hisr = readl(d->bar2 + REG_HISR0);
	int cnt;

	if (!hisr || hisr == 0xffffffffu || !(hisr & IMR0_TEST_BITS))
		return IRQ_NONE;

	writel(hisr & IMR0_TEST_BITS, d->bar2 + REG_HISR0);
	cnt = atomic_inc_return(&d->irq_cnt);
	if (cnt >= 3) {
		writel(0, d->bar2 + REG_HIMR0);
		(void)readl(d->bar2 + REG_HIMR0);
	}
	return IRQ_HANDLED;
}

static int run_cpu_dma_alias_test(struct pci_dev *pdev)
{
	u32 *buf;
	void __iomem *uncached;
	phys_addr_t phys;
	dma_addr_t dma_handle;
	int i, mismatches_to_dev = 0, mismatches_to_cpu = 0;

	buf = kmalloc(PAGE_SIZE, GFP_KERNEL);
	if (!buf)
		return -ENOMEM;

	for (i = 0; i < PAGE_SIZE / sizeof(u32); i++)
		buf[i] = 0xA55A0000u ^ i;

	phys = virt_to_phys(buf);
	dma_handle = dma_map_single(&pdev->dev, buf, PAGE_SIZE, DMA_BIDIRECTIONAL);
	if (dma_mapping_error(&pdev->dev, dma_handle)) {
		kfree(buf);
		return -EIO;
	}

	if ((u64)dma_handle != (u64)phys) {
		dma_unmap_single(&pdev->dev, dma_handle, PAGE_SIZE, DMA_BIDIRECTIONAL);
		kfree(buf);
		return -EINVAL;
	}

	uncached = ioremap(phys, PAGE_SIZE);
	if (!uncached) {
		dma_unmap_single(&pdev->dev, dma_handle, PAGE_SIZE, DMA_BIDIRECTIONAL);
		kfree(buf);
		return -ENOMEM;
	}

	for (i = 0; i < PAGE_SIZE / sizeof(u32); i++) {
		if (__raw_readl(uncached + i * 4) != (0xA55A0000u ^ i))
			mismatches_to_dev++;
		__raw_writel(0x5CC50000u ^ i, uncached + i * 4);
	}
	wmb();

	dma_unmap_single(&pdev->dev, dma_handle, PAGE_SIZE, DMA_BIDIRECTIONAL);

	for (i = 0; i < PAGE_SIZE / sizeof(u32); i++) {
		if (buf[i] != (0x5CC50000u ^ i))
			mismatches_to_cpu++;
	}

	iounmap(uncached);
	kfree(buf);

	dev_info(&pdev->dev, "streaming DMA L2 test: phys=0x%llx dma=0x%llx to_dev_err=%d to_cpu_err=%d\n",
		 (unsigned long long)phys, (unsigned long long)dma_handle,
		 mismatches_to_dev, mismatches_to_cpu);

	return (mismatches_to_dev || mismatches_to_cpu) ? -EFAULT : 0;
}

static int poll8(void __iomem *addr, u8 mask, u8 target)
{
	int t;
	for (t = 0; t < 2000; t++) {
		if ((readb(addr) & mask) == target)
			return 0;
		udelay(50);
	}
	return -ETIMEDOUT;
}

static int power_on_8192fe(void __iomem *bar2)
{
	int rc, round;
	u16 w;

	writeb(0x00, bar2 + REG_RSV_CTRL);
	rmw8(bar2, 0x0005, BIT(4) | BIT(3) | BIT(2), 0);
	rc = poll8(bar2 + 0x0006, BIT(1), BIT(1));
	if (rc)
		return rc;
	rmw8(bar2, 0x0006, BIT(0), BIT(0));
	rc = poll8(bar2 + 0x0005, BIT(1) | BIT(0), 0);
	if (rc)
		return rc;
	rmw8(bar2, 0x0005, BIT(7) | BIT(4) | BIT(3), 0);
	rmw8(bar2, 0x007f, BIT(7), BIT(7));
	rmw8(bar2, 0x0005, BIT(0), BIT(0));
	rc = poll8(bar2 + 0x0005, BIT(0), 0);
	if (rc)
		return rc;
	rmw8(bar2, 0x0010, BIT(6), BIT(6));
	rmw8(bar2, 0x0068, BIT(3), 0);
	writeb(0x00, bar2 + 0x001f);
	writeb(0x00, bar2 + 0x007b);
	writeb(0x07, bar2 + 0x001f);
	writeb(0x07, bar2 + 0x007b);
	rmw8(bar2, 0x0097, BIT(5), BIT(5));
	writeb(0xc4, bar2 + 0x00dc);
	rmw8(bar2, 0x001c, BIT(7), 0);
	rmw8(bar2, 0x00b1, BIT(7) | BIT(6) | BIT(5), BIT(7) | BIT(6) | BIT(5));

	rmw8(bar2, REG_AFE_CTRL1, BIT(0), BIT(0));
	w = (readw(bar2 + REG_SYS_PW_CTRL) & 0xe7ff) | 0x0800;
	writew(w, bar2 + REG_SYS_PW_CTRL);
	for (round = 0; round < 10000; round++) {
		if (readl(bar2 + REG_SYS_PW_CTRL) & 0x00020000)
			break;
		udelay(10);
	}
	if (!(readl(bar2 + REG_SYS_PW_CTRL) & 0x00020000))
		return -ETIMEDOUT;
	writew(readw(bar2 + REG_SYS_PW_CTRL) & 0x7fff, bar2 + REG_SYS_PW_CTRL);
	writew(readw(bar2 + REG_SYS_PW_CTRL) & 0xe7ff, bar2 + REG_SYS_PW_CTRL);
	msleep(1);

	rmw8(bar2, 0x0005, BIT(0), BIT(0));
	rc = poll8(bar2 + 0x0005, BIT(0), 0);
	if (rc)
		return rc;

	writew(0xfdc0, bar2 + REG_SYS_FUNC_EN);
	writel(0x000300ff, bar2 + REG_CR);
	writew(20, bar2 + REG_BCN_INTERVAL);
	writeb(10, bar2 + REG_BCN_TCFG);
	writeb(1, bar2 + 0x0559);
	writeb(0x5c, bar2 + REG_BCN_CTRL);
	writeb(0x00, bar2 + 0x0522);
	(void)readl(bar2 + REG_CR);
	return 0;
}

static bool diag_allowed(struct pci_dev *pdev)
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

static void diag_stop_irq(struct diag_dev *d)
{
	writel(0, d->bar2 + REG_HIMR0);
	writel(~0u, d->bar2 + REG_HISR0);
	(void)readl(d->bar2 + REG_HIMR0);
	if (d->irq_ok) {
		free_irq(d->pdev->irq, d);
		d->irq_ok = 0;
	}
}

static int diag_probe(struct pci_dev *pdev, const struct pci_device_id *id)
{
	struct diag_dev *d;
	u32 himr, hisr;
	int rc, i;

	if (!diag_allowed(pdev))
		return -ENODEV;
	if (!(pci_resource_flags(pdev, 2) & IORESOURCE_MEM) ||
	    pci_resource_len(pdev, 2) < REG_TSFTR + sizeof(u32))
		return -EINVAL;

	rc = pci_enable_device(pdev);
	if (rc)
		return rc;
	/* The alias check exercises CPU accesses and DMA mapping APIs only.
	 * It never submits a bus-master descriptor to the endpoint.
	 */
	pci_clear_master(pdev);

	rc = dma_set_mask_and_coherent(&pdev->dev, DMA_BIT_MASK(32));
	if (rc)
		goto err_disable;

	rc = run_cpu_dma_alias_test(pdev);
	if (rc)
		goto err_disable;

	d = devm_kzalloc(&pdev->dev, sizeof(*d), GFP_KERNEL);
	if (!d) {
		rc = -ENOMEM;
		goto err_disable;
	}
	d->pdev = pdev;
	pci_set_drvdata(pdev, d);

	d->bar2 = pci_iomap(pdev, 2, 0);
	if (!d->bar2) {
		rc = -ENOMEM;
		goto err_disable;
	}

	rc = power_on_8192fe(d->bar2);
	if (rc)
		goto err_iounmap;

	writel(0, d->bar2 + REG_HIMR0);
	writel(0xffffffff, d->bar2 + REG_HISR0);

	rc = request_irq(pdev->irq, diag_isr, IRQF_SHARED, "r15-diag-818c", d);
	if (rc)
		goto err_iounmap;
	d->irq_ok = 1;

	writel(0xffffffff, d->bar2 + REG_HISR0);
	writel(IMR0_TEST_BITS, d->bar2 + REG_HIMR0);
	(void)readl(d->bar2 + REG_HIMR0);

	for (i = 0; i < 40; i++) {
		if (atomic_read(&d->irq_cnt) >= 3)
			break;
		msleep(10);
	}

	himr = readl(d->bar2 + REG_HIMR0);
	hisr = readl(d->bar2 + REG_HISR0);
	writel(0, d->bar2 + REG_HIMR0);
	writel(0xffffffff, d->bar2 + REG_HISR0);

	dev_info(&pdev->dev,
		 "818c INTx test: irq=%d irq_cnt=%d himr=0x%08x hisr=0x%08x\n",
		 pdev->irq, atomic_read(&d->irq_cnt), himr, hisr);

	if (atomic_read(&d->irq_cnt) >= 3) {
		diag_stop_irq(d);
		return 0;
	}
	rc = -EIO;
err_iounmap:
	diag_stop_irq(d);
	pci_iounmap(pdev, d->bar2);
err_disable:
	pci_set_drvdata(pdev, NULL);
	pci_disable_device(pdev);
	return rc;
}

static void diag_remove(struct pci_dev *pdev)
{
	struct diag_dev *d = pci_get_drvdata(pdev);
	if (!d)
		return;
	diag_stop_irq(d);
	pci_iounmap(pdev, d->bar2);
	pci_set_drvdata(pdev, NULL);
	pci_disable_device(pdev);
	dev_info(&pdev->dev, "diag_remove OK (irq_cnt=%d)\n", atomic_read(&d->irq_cnt));
}

static const struct pci_device_id diag_ids[] = {
	{ PCI_DEVICE(0x10ec, 0x818c) },
	{ }
};
MODULE_DEVICE_TABLE(pci, diag_ids);

static struct pci_driver diag_driver = {
	.name = "r15_pcie_diag",
	.id_table = diag_ids,
	.probe = diag_probe,
	.remove = diag_remove,
};
module_pci_driver(diag_driver);

MODULE_LICENSE("GPL");
MODULE_AUTHOR("tinyredphoenix");
