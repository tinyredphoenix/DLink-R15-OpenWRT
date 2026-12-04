ifeq ($(KERNELRELEASE),)
KDIR ?= /build/openwrt/build_dir/target-mips_24kc_musl/linux-realtek_rtl960x/linux-6.18.64
MO ?= /tmp/rtl8192fe-build
ARCH ?= mips
CROSS_COMPILE ?= mips-openwrt-linux-musl-

all:
	mkdir -p $(MO)
	$(MAKE) -C $(KDIR) M=$(CURDIR) MO=$(MO) ARCH=$(ARCH) CROSS_COMPILE=$(CROSS_COMPILE) EXTRA_CFLAGS="-Wall -Werror" modules

clean:
	rm -rf $(MO)
endif
