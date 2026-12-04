#!/usr/bin/env python3
"""Source guards for the excluded laboratory modules; not hardware tests."""
from pathlib import Path
import unittest

REPO = Path(__file__).resolve().parents[1]
OVERLAY = REPO / "openwrt-overlay"
DIAG = (OVERLAY / "pcie-diag/r15_pcie_diag.c").read_text()
SPIKE = (OVERLAY / "rtl8192fe-spike/r15_8192fe_spike.c").read_text()


def part(src, begin, end):
    start = src.index(begin)
    return src[start:src.index(end, start + len(begin))]


class LabSafety(unittest.TestCase):
    def test_no_release_packaging(self):
        build = (OVERLAY / "g6-draft/build-release.sh").read_text()
        allowlist = (OVERLAY / "g6-draft/r15-release.modules").read_text().splitlines()
        for name in ("rtl8192fe-spike", "pcie-diag"):
            self.assertNotIn(name, build)
        self.assertNotIn("r15_pcie_diag.ko", allowlist)
        self.assertNotIn("r15_8192fe_spike.ko", allowlist)

    def test_explicit_exact_board_slot_precedes_pci_enable(self):
        for stem, source in (("diag", DIAG), ("spike", SPIKE)):
            self.assertIn("module_param(enable_lab, bool, 0400)", source)
            allowed = part(source, f"static bool {stem}_allowed", f"static int {stem}_probe")
            for token in ('"dlink,r15-a1"', '"r15-wifi2g"', "PCI_DEVFN(1, 0)"):
                self.assertIn(token, allowed)
            probe = part(source, f"static int {stem}_probe", f"static void {stem}_remove")
            self.assertLess(probe.index(f"{stem}_allowed(pdev)"), probe.index("pci_enable_device"))

    def test_diag_failed_probe_frees_irq_before_unmap(self):
        probe = part(DIAG, "static int diag_probe", "static void diag_remove")
        unwind = probe[probe.index("err_iounmap:"):]
        self.assertLess(unwind.index("diag_stop_irq"), unwind.index("pci_iounmap"))
        stop = part(DIAG, "static void diag_stop_irq", "static int diag_probe")
        self.assertLess(stop.index("REG_HIMR0"), stop.index("free_irq"))

    def test_spike_does_not_free_dma_after_unconfirmed_fence(self):
        stop = part(SPIKE, "static void cleanup_spike_hw", "static bool spike_allowed")
        for early, late in (("free_irq", "cancel_work_sync"),
                            ("cancel_work_sync", "pci_clear_master"),
                            ("pci_wait_for_pending_transaction", "free_dma_rings")):
            self.assertLess(stop.index(early), stop.index(late))
        self.assertIn("retaining lab rings and mappings", stop)

    def test_spike_rejects_stale_descriptors_and_lck_timeout(self):
        rx = part(SPIKE, "static int process_rx_ring", "static void spike_rx_work")
        self.assertIn("sd->rx_tag_mismatch++;\n\t\t\treturn -EIO;", rx)
        self.assertIn("dma_rmb()", rx)
        probe = part(SPIKE, "static int spike_probe", "static void spike_remove")
        self.assertIn("rc = lck_calibrate_8192fe(sd);\n\t\tif (rc)\n\t\t\tgoto err_cleanup;", probe)
        fw = part(SPIKE, "static int load_fw_8192fe", "static void free_dma_rings")
        self.assertIn("le16_to_cpu(hdr->ramcodesize)", fw)
        self.assertIn("for (; i < payload_len; i++, addr++)", fw)


if __name__ == "__main__":
    unittest.main(verbosity=2)
