# SPDX-License-Identifier: GPL-2.0-only
include $(TOPDIR)/rules.mk
include $(INCLUDE_DIR)/kernel.mk

PKG_NAME:=r15-efuse-nvmem
PKG_RELEASE:=1
PKG_LICENSE:=GPL-2.0-only

include $(INCLUDE_DIR)/package.mk

define KernelPackage/r15-efuse-nvmem
  SUBMENU:=Other modules
  TITLE:=D-Link R15 firmware-backed NVMEM eFuse provider
  KCONFIG:=CONFIG_NVMEM
  FILES:=$(PKG_BUILD_DIR)/r15_efuse_nvmem.ko
  AUTOLOAD:=$(call AutoProbe,r15_efuse_nvmem)
endef

define KernelPackage/r15-efuse-nvmem/description
 Firmware-backed NVMEM provider exposing user-supplied unit calibration
 blobs (rtw89/r15-8852ae-efuse.bin) via the realtek,rtw89-firmware-nvmem
 Device Tree binding.
endef

define Build/Prepare
	mkdir -p $(PKG_BUILD_DIR)
	if [ -d "$(CURDIR)/src" ]; then \
		$(CP) $(CURDIR)/src/* $(PKG_BUILD_DIR)/; \
	else \
		$(CP) $(CURDIR)/../../../efuse-nvmem/* $(PKG_BUILD_DIR)/; \
	fi
endef

define Build/Compile
	$(KERNEL_MAKE) M="$(PKG_BUILD_DIR)" modules
endef

$(eval $(call KernelPackage,r15-efuse-nvmem))
