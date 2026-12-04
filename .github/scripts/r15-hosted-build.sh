#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-only
# Public CI helper: pinned upstream source; no per-unit or site inputs.
set -euo pipefail
umask 022
export GIT_TERMINAL_PROMPT=0

checkout=$(cd -- "$(dirname -- "$0")/../.." && pwd)
release="$checkout/openwrt-overlay/g6-draft/build-release.sh"
: "${RUNNER_TEMP:?run in a GitHub-hosted job}"
root="$RUNNER_TEMP/r15-hosted"
upstream="$root/openwrt"
artifact="$root/artifact"
pins() {
    local value
    value=$(sed -n -E "s/^$1=\"([a-f0-9]{40})\"$/\1/p" "$release")
    [[ "$value" =~ ^[a-f0-9]{40}$ ]] || { echo "Invalid pinned revision: $1" >&2; return 1; }
    printf '%s\n' "$value"
}
fresh_git() {
    local dir=$1 url=$2 rev=$3
    git init -q "$dir"
    git -C "$dir" fetch --quiet --depth=1 --no-tags "$url" "$rev"
    git -C "$dir" checkout --quiet --detach FETCH_HEAD
    test "$(git -C "$dir" rev-parse HEAD)" = "$rev"
}
case "${1:-}" in
    pins)
        printf '%s-%s-%s\n' "$(pins OPENWRT_REV)" "$(pins PACKAGES_REV)" "$(pins LUCI_REV)"
        ;;
    prepare)
        test ! -e "$upstream" && test ! -e "$artifact"
        mkdir -p "$root" "$artifact"
        ow=$(pins OPENWRT_REV)
        packages=$(pins PACKAGES_REV)
        luci=$(pins LUCI_REV)
        fresh_git "$upstream" https://github.com/openwrt/openwrt.git "$ow"
        fresh_git "$upstream/feeds/packages" https://github.com/openwrt/packages.git "$packages"
        fresh_git "$upstream/feeds/luci" https://github.com/openwrt/luci.git "$luci"
        printf 'src-git packages https://github.com/openwrt/packages.git^%s\nsrc-git luci https://github.com/openwrt/luci.git^%s\n' \
            "$packages" "$luci" > "$upstream/feeds.conf"
        mkdir -p "$upstream/dl"
        ;;
    build|squashfs|initramfs)
        test "$(id -u)" -ne 0
        test -d "$artifact" && test -d "$upstream/dl"
        df -h "$root"
        mode=$1
        opts=(--allow-uncalibrated)
        if [ "$mode" != build ]; then
            opts=(--public-mode "$mode")
            python3 "$checkout/tests/r15-generic-calibration.py" | tee "$artifact/calibration-parity.txt"
        fi
        case "${R15_HOSTED_CCACHE:-0}" in
            0) ;;
            1) test "$mode" = squashfs; opts+=(--ccache) ;;
            *) echo "Invalid R15_HOSTED_CCACHE" >&2; exit 2 ;;
        esac
        sh "$release" --openwrt-dir "$upstream" "${opts[@]}" --update-feeds --jobs "$(nproc)" \
            2>&1 | tee "$artifact/build.log"
        target="$upstream/bin/targets/realtek/rtl960x"
        stem=openwrt-realtek-rtl960x-dlink_r15-a1
        # Explicit allowlist. Do not collect build trees, arbitrary files or unit data.
        case "$mode" in
            initramfs)
                install -m 0644 "$target/$stem-initramfs-kernel.bin" \
                    "$target/$stem-initramfs-kernel.source.json" "$artifact/"
                ;;
            squashfs)
                install -m 0644 "$target/$stem-squashfs-sysupgrade.bin" \
                    "$target/$stem.manifest" "$target/$stem.provenance.txt" "$artifact/"
                ;;
            build)
                install -m 0644 "$target/$stem-squashfs-sysupgrade.bin" "$artifact/DO-NOT-FLASH-$stem-squashfs-sysupgrade.bin"
                install -m 0644 "$target/$stem.manifest" "$target/$stem.provenance.txt" "$artifact/"
                printf '%s\n' 'Compile-only, uncalibrated. Do not install on a router. No hardware qualification.' > "$artifact/README.txt"
                ;;
        esac
        install -m 0644 "$target/config.buildinfo" "$target/feeds.buildinfo" "$artifact/"
        (
            cd "$artifact"
            stat -c '%s %n' ./*.bin > IMAGE-SIZES.txt
            sha256sum -- ./* > .SHA256SUMS
            mv .SHA256SUMS SHA256SUMS
            sha256sum -c SHA256SUMS
        )
        ;;
    *) echo 'Usage: r15-hosted-build.sh pins | prepare | build | squashfs | initramfs' >&2; exit 2;;
esac
