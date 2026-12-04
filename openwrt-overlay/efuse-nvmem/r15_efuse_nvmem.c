// SPDX-License-Identifier: GPL-2.0
#include <linux/firmware.h>
#include <linux/module.h>
#include <linux/nvmem-provider.h>
#include <linux/of.h>
#include <linux/platform_device.h>
#include <linux/string.h>

#define R15_LOGICAL_EFUSE_SIZE 0x600
#define R15_EFUSE_FIRMWARE "rtw89/r15-8852ae-efuse.bin"

struct r15_fw_nvmem {
	const u8 *data;
	size_t size;
};

static int r15_fw_nvmem_read(void *context, unsigned int offset,
			     void *val, size_t bytes)
{
	struct r15_fw_nvmem *priv = context;

	if (offset > priv->size || bytes > priv->size - offset)
		return -EINVAL;

	memcpy(val, priv->data + offset, bytes);
	return 0;
}

static bool r15_efuse_is_allowed_offset(size_t off)
{
	return (off >= 0x222 && off <= 0x22f) ||
	       (off >= 0x24c && off <= 0x259) ||
	       off == 0x2b9 || off == 0x2ca ||
	       off == 0x2d0 || off == 0x2d1;
}

static int r15_fw_nvmem_probe(struct platform_device *pdev)
{
	struct device *dev = &pdev->dev;
	const char *fw_name;
	const struct firmware *fw;
	struct r15_fw_nvmem *priv;
	struct nvmem_config cfg = {};
	struct nvmem_device *nvmem;
	u32 expected_size;
	size_t i;
	int ret;

	if (!of_machine_is_compatible("dlink,r15-a1"))
		return -ENODEV;

	ret = of_property_read_string(dev->of_node, "firmware-name", &fw_name);
	if (ret || strcmp(fw_name, R15_EFUSE_FIRMWARE))
		return dev_err_probe(dev, -EINVAL, "invalid R15 calibration firmware name\n");

	ret = of_property_read_u32(dev->of_node, "expected-size", &expected_size);
	if (ret || expected_size != R15_LOGICAL_EFUSE_SIZE)
		return dev_err_probe(dev, -EINVAL, "invalid R15 logical eFuse size\n");

	ret = firmware_request_nowarn(&fw, fw_name, dev);
	if (ret)
		return dev_err_probe(dev, ret, "failed to load %s\n", fw_name);

	if (fw->size != expected_size) {
		dev_err(dev, "%s size %zu != expected %u\n",
			fw_name, fw->size, expected_size);
		release_firmware(fw);
		return -EINVAL;
	}

	/* Only the R15 scalar and TSSI bytes may replace OTP data. */
	if (fw->data[0x2ca] != 50 || fw->data[0x2b9] == 0xff ||
	    fw->data[0x2d0] == 0xff || fw->data[0x2d1] == 0xff ||
	    !memchr_inv(fw->data + 0x222, 0xff, 14) ||
	    !memchr_inv(fw->data + 0x24c, 0xff, 14)) {
		release_firmware(fw);
		return dev_err_probe(dev, -EINVAL, "invalid R15 A1 calibration map\n");
	}
	for (i = 0; i < fw->size; i++) {
		if (!r15_efuse_is_allowed_offset(i) && fw->data[i] != 0xff) {
			release_firmware(fw);
			return dev_err_probe(dev, -EINVAL,
					     "unexpected non-0xff R15 calibration byte at 0x%zx\n",
					     i);
		}
	}

	priv = devm_kzalloc(dev, sizeof(*priv), GFP_KERNEL);
	if (!priv) {
		release_firmware(fw);
		return -ENOMEM;
	}

	priv->data = devm_kmemdup(dev, fw->data, fw->size, GFP_KERNEL);
	priv->size = fw->size;
	release_firmware(fw);
	if (!priv->data)
		return -ENOMEM;

	cfg.dev = dev;
	cfg.name = "r15-8852ae-efuse";
	cfg.id = NVMEM_DEVID_NONE;
	cfg.type = NVMEM_TYPE_OTP;
	cfg.read_only = true;
	cfg.word_size = 1;
	cfg.stride = 1;
	cfg.size = priv->size;
	cfg.reg_read = r15_fw_nvmem_read;
	cfg.priv = priv;

	nvmem = devm_nvmem_register(dev, &cfg);
	if (IS_ERR(nvmem))
		return PTR_ERR(nvmem);

	dev_info(dev, "registered %zu-byte NVMEM from %s (both TSSI paths present)\n",
		 priv->size, fw_name);
	return 0;
}

static const struct of_device_id r15_fw_nvmem_of_match[] = {
	{ .compatible = "realtek,rtw89-firmware-nvmem" },
	{ }
};
MODULE_DEVICE_TABLE(of, r15_fw_nvmem_of_match);

static struct platform_driver r15_fw_nvmem_driver = {
	.probe = r15_fw_nvmem_probe,
	.driver = {
		.name = "r15-efuse-nvmem",
		.of_match_table = r15_fw_nvmem_of_match,
	},
};
module_platform_driver(r15_fw_nvmem_driver);

MODULE_LICENSE("GPL");
MODULE_AUTHOR("tinyredphoenix");
MODULE_DESCRIPTION("Firmware-backed NVMEM provider for D-Link R15 calibration");
