# Contributing to DLink-R15-OpenWRT

Thank you for helping bring clean upstream OpenWrt support to the `dlink,r15-a1` and Realtek `RTL8198D`/`rtl960x` platforms!

## Rules for Contributors

1. **Zero Proprietary Blobs or Unit Secrets:**
   - Never commit OEM kernel modules (`.ko`), firmware binaries (`.bin`, `.tar`, `.tgz`), `config_hs.xml`, `Config0`/`Config1`/`ODM` dumps, unit MAC addresses, unit calibration hex strings, private SSH keys, credentials, absolute local filesystem paths, or files copied from D-Link's vendor GPL archive (link to D-Link's portal instead).
2. **Evidence Over Claims:**
   - Mark tested vs untested behavior explicitly as **VERIFIED** or **UNVERIFIED**. Attach sanitized test evidence when promoting a feature in [docs/STATUS.md](docs/STATUS.md).
3. **Patch Quality & Upstream Track:**
   - All kernel/driver patches under `openwrt-overlay/patches/` must include `SPDX-License-Identifier` / `Signed-off-by` lines, pass Linux `scripts/checkpatch.pl`, and introduce zero `sparse C=2 CF="-D__CHECK_ENDIAN__"` endian warnings on big-endian MIPS32 (`-mbig-endian`).
   - All shell scripts must pass `shellcheck`.
   - Separate upstreamable work into clean series: OpenWrt target/board (`dlink,r15-a1`), `linux-wireless` (`rtw89` NVMEM overlay + BE debug fixes), and standalone `mac80211` `RTL8192FE` driver work (`openwrt-overlay/rtl8192fe/` and `openwrt-overlay/package/kernel/rtl8192fe/`).
4. **Help Wanted Areas:**
   - Check [docs/STATUS.md](docs/STATUS.md) and [docs/NETWORK-ROLES.md](docs/NETWORK-ROLES.md) for untested wired Gigabit/PPPoE roles, Gate `G8` stability soaking, and `RTL8192FE` TX-ACK/upstream cleanup tasks.

For fork-based AI-assisted PRs, test artifacts, and evidence requirements, see the [community release workflow](docs/COMMUNITY-RELEASE.md).
