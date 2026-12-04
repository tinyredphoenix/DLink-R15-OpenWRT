# SPDX-License-Identifier: GPL-2.0-only
include $(TOPDIR)/rules.mk

PKG_NAME:=r15-calibration
PKG_RELEASE:=1
PKG_LICENSE:=GPL-2.0-or-later OR MIT

include $(INCLUDE_DIR)/package.mk

define Package/r15-calibration
  SECTION:=utils
  CATEGORY:=Utilities
  TITLE:=D-Link R15 A1 factory radio calibration
  DEPENDS:=@TARGET_realtek_rtl960x +libexpat
endef

define Package/r15-calibration/description
  Generate R15 A1 radio calibration from the device's read-only OEM
  ubi_Config volume. This package includes no per-unit data.
endef

define Build/Prepare
	$(INSTALL_DIR) $(PKG_BUILD_DIR)
	$(CP) ./src/r15-calibration.c $(PKG_BUILD_DIR)/
endef

define Build/Compile
	$(TARGET_CC) $(TARGET_CPPFLAGS) $(TARGET_CFLAGS) -std=c99 -Wall -Wextra \
		-o $(PKG_BUILD_DIR)/r15-calibration $(PKG_BUILD_DIR)/r15-calibration.c \
		$(TARGET_LDFLAGS) -lexpat
endef

define Package/r15-calibration/install
	$(INSTALL_DIR) $(1)/usr/libexec $(1)/lib/preinit $(1)/etc/uci-defaults
	$(INSTALL_BIN) $(PKG_BUILD_DIR)/r15-calibration $(1)/usr/libexec/
	$(INSTALL_BIN) ./files/r15-provision-calibration $(1)/usr/libexec/
	$(INSTALL_DATA) ./files/85_r15_calibration $(1)/lib/preinit/
	$(INSTALL_DATA) ./files/04_r15-calibration $(1)/etc/uci-defaults/
endef

$(eval $(call BuildPackage,r15-calibration))
