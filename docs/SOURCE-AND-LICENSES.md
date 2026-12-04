# Source and licenses

The live tree contains project source, including the native RTL8192FE
driver and board integration by **tinyredphoenix**. It is imported from
the bench source revision `d1e907d9ef8213233bb7e900c9b62bd7f730b13b`
of the previous public repository. This new repository does not import the
old Git history, device session logs, backups, or calibration data.

The archived `precheckv36` images were built from a different, pinned source
revision. Use their [source snapshots](../releases/r15-a1/precheckv36/source/README.md),
build descriptions, configs, and checksums in the same release directory.
These snapshots and the [build guide](GENERIC-RELEASE.md) identify upstream
OpenWrt, Linux, backports, feeds, and package inputs. They are not a complete
offline mirror of all upstream source downloads. Before enabling automated
publishing, satisfy the corresponding-source and license obligations for
the contents of each image; see the [release guide](COMMUNITY-RELEASE.md).

Original project files use their SPDX notices. Upstream components and
redistributable firmware retain their own notices and licenses. D-Link
GPL materials are references available from [official D-Link support](https://support.dlink.com/ProductInfo.aspx?m=R15)
and the [official GPL portal](https://tsd.dlink.com.tw/); this project does not
republish the complete vendor archive, OEM flash images, or factory data.
