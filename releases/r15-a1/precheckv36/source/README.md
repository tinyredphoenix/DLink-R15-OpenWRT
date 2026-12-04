# Source snapshots for the verified precheckv36 images

These are actual Git source archives. The OpenWrt and feed archives are complete tracked trees. The overlay archive contains the exact build-related paths from the recorded Git tree; it excludes internal progress notes and non-build files:

| Archive | Contents |
| --- | --- |
| [r15-overlay.tar.gz](r15-overlay.tar.gz) | R15 drivers, calibration extractor and hooks, DTS, image recipes and patches, tests, and build scripts |
| [openwrt.tar.gz](openwrt.tar.gz) | Pinned OpenWrt base source and package recipes |
| [packages.tar.gz](packages.tar.gz) | Pinned OpenWrt packages feed |
| [luci.tar.gz](luci.tar.gz) | Pinned LuCI feed |

[REVISIONS.tsv](REVISIONS.tsv) records archive name, originating Git commit ID and originating Git tree
ID in that order. Each archive includes its Git commit ID in the tar metadata.
Verify archive integrity with `shasum -a 256 -c SHA256SUMS` from this
directory. To inspect the complete trees, extract the four archives with
`tar -xzf <archive>`; each uses a distinct top-level directory.

The OpenWrt archive is the pristine upstream tree. The R15 changes live in
the overlay archive and are applied by its build script. I verified that
the board target and all three production image patches apply in build
order to the archived OpenWrt code. The [build guide](../../../../docs/GENERIC-RELEASE.md)
has the exact reproduction commands. The build checks Git revisions, so use
the pinned Git checkouts for that procedure; the plain source archives do not
contain Git history. See the adjacent per-image `config.buildinfo`,
`feeds.buildinfo`, and provenance files for the build inputs. OpenWrt's
separate pinned package and toolchain downloads are fetched by the normal
build process; this is not an all-dependency offline mirror.
