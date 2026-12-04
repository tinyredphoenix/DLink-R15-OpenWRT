# Wi-Fi Calibration Extraction Guide (`RTL8852AE` & `RTL8192FE`)

> **Why calibration is NOT included in this repository:**
> Each R15 unit is factory-calibrated at manufacture (`config_hs.xml` in `ubi_Config`, MAC addresses in `ODM`). Shipping one unit's MACs, crystal trim (`xcap`), thermal offsets, or TSSI curves in a public repository leaks unit identity and can mistune another board's RF front end. Never commit calibration binaries, XML dumps, or unit MACs.

## 1. 5 GHz `RTL8852AE` factory-data contract

On the factory unit examined during earlier bring-up, the `RTL8852AE` OTP
left the MAC address (`0x400..0x405`) and RFE (`0x2ca`) blank. That was
not a test of this source checkpoint.

- **Designated PCI function:** the [R15 board DTS](../openwrt-overlay/target/linux/realtek/dts/rtl8198d_dlink_r15-a1.dts)
  aliases `/pcie@18b20000/wifi@1,0` as `r15-wifi5g`. The
  [rtw89 integration](../openwrt-overlay/patches/900-wifi-rtw89-efuse-nvmem-overlay.patch)
  checks the alias, PCI bus/function and Realtek `10ec:8852` identity.
  Unrelated cards retain the upstream OTP path.
- **Required MAC:** the designated function must read six valid unicast
  bytes from the indexed read-only `ODM + 0x82` MAC cell (index 3), and
  verify that they equal the valid raw ODM base plus 3. The lookup is made
  directly against those DT cells; there is no fallback
  to OTP or a static DT MAC property. Deferred NVMEM reads remain deferred;
  missing or invalid data prevents registration.
- **Required logical eFuse:** the [R15 NVMEM provider](../openwrt-overlay/efuse-nvmem/r15_efuse_nvmem.c)
  requires the explicit 1536-byte `rtw89/r15-8852ae-efuse.bin` binding.
  Both provider and consumer require both TSSI paths, the RFE and thermal/XCAP
  scalars, and the allowed offsets. The consumer validates before changing
  the OTP map; individual `0xff` TSSI entries keep their OTP values.
  Runtime logs report coverage without dumping the unit map.
- The [offline image verifier](../openwrt-overlay/g6-draft/verify-release-image.sh)
  checks both phandles and the factory MAC index in the appended DTB.
  This does not prove live device probing, uniqueness across a particular
  unit's interfaces, per-byte effective RF calibration, or conducted power.
  A missing blob must be corrected in the planned unit-specific image;
  do not substitute another unit's file.

### Board MAC defaults

The declared factory layout is ODM indices **0** for eth0/LAN, **1** for
WAN, **2** for the 2.4 GHz primary, and **3** for the 5 GHz primary.
The board script leaves eth0 under its kernel DT cell and retains a
validated WAN default because DSA may ignore a deferred MAC lookup.
The WAN fallback does the same full-width addition as the kernel and never
publishes a malformed, zero or multicast base. This does not rewrite saved
UCI settings or change the kernel's wired fallback when ODM is corrupt.

The 2.4 GHz driver requires the exact `r15-wifi2g` node and validates its
indexed MAC against the raw ODM base. Both radios reject blank raw ODM
even when index arithmetic produces a valid-looking unicast address.
The 2.4 GHz secondary VIF is locally administered and changes a high
address bit rather than colliding with an adjacent factory address. Check
actual interface identity and OEM parity on the exact approved unit without
publishing addresses.

### Mapping (`struct rtw8852a_efuse`)

| `struct rtw8852a_efuse` Offset | Size | XML Source (`config_hs.xml`) / DT Source | Purpose |
|---|---|---|---|
| `0x222..0x22f` | 14 B | `HW_5G_BW40_1S_TSSI_A` | Path A 5G TSSI slope/offset curve |
| `0x24c..0x259` | 14 B | `HW_5G_BW40_1S_TSSI_B` | Path B 5G TSSI slope/offset curve |
| `0x2b9` | 1 B | `HW_XCAP_WLAN0_AX` | Crystal frequency cap trim (`xcap`) |
| `0x2ca` | 1 B | Hardware board constant (`50` / `0x32`) | Selects RFE type `50` (iFEM, no eFEM) |
| `0x2cb..0x2cc` | 2 B | `0xff 0xff` | Preserves the corresponding OTP country bytes; it does not select a regulatory domain |
| `0x2d0` | 1 B | `HW_THERMAL_A_WLAN0` | Path A base thermal reference |
| `0x2d1` | 1 B | `HW_THERMAL_B_WLAN0` | Path B base thermal reference |
| `0x400..0x405` | 6 B | Left unchanged in the overlay | 5 GHz interface MAC is assigned separately by the DT/NVMEM consumer |

Only the listed TSSI and scalar slots may contain non-sentinel bytes. `0xff` is a no-write sentinel, so any such TSSI element keeps the corresponding OTP value; the release path requires at least one non-sentinel entry on each RF path. Partial coverage is not proof of physical transmit power. Note that [gen_8852ae_efuse.py](../stage2-cal/gen_8852ae_efuse.py) restricts `XCAP`, both thermal scalars (`parse_u8`), and `--rfe` (`build_efuse_overlay` and CLI validation) to `0..254`, rejecting `< 0`, `> 255`, and `0xff` so missing or invalid calibration scalars and `--rfe 255` cannot silently fall through as no-op `0xff` bytes. Note also that conducted 5 GHz RF TX-power accuracy and PCIe ASPM L1 parity versus OEM remain unverified without a spectrum/power meter.

### Generating Your Own `r15-8852ae-efuse.bin`

1. Extract `config_hs.xml` read-only from your backup or OEM `ubi_Config` volume (`mount -r -t ubifs ubi0:ubi_Config /tmp/ubi_Config` on the router, or `ubireader_extract_files` on a host backup — `ubi_Config` uses UBIFS LZO compression).
2. Run the generator offline on your host (never commit the output `.bin` or XML):

```sh
python3 stage2-cal/gen_8852ae_efuse.py -i /path/to/your/config_hs.xml -o r15-8852ae-efuse.bin
```

3. Keep the generated file private. The pinned builder stages it for the exact, separately qualified image; do not copy it to a live router as part of offline preparation.

## 2. Regulatory Domain Behavior (`IN`, `VERIFIED` Read-Only Comparison)

- `rtw89` maps ISO country code `"IN"` to **`RTW89_ETSI`** (`regd.c`: `COUNTRY_REGD("IN", RTW89_ETSI, RTW89_ETSI, RTW89_NA, 0x0)`).
- Passive live `txpwr_table` readings under `iw reg set IN`:
  - **Channel 36 (`5180 MHz`):** `OFDM_1TX = 14 dBm` (`MCS_1TX_20M_0 = 14 dBm`), `OFDM_2TX = 11 dBm`, `MCS_2TX_20M_0 = 11 / 8 dBm`. Matches OEM `RFE50/AP_5G/TXPWR_LMT.txt` (`14.5 / 11.5 / 8.5 dBm`, rounded down to integer by `debug.c`).
  - **Channel 149 (`5745 MHz`):** `OFDM_1TX = 7 dBm`, `OFDM_2TX = 4 dBm`, `MCS_2TX_20M_0 = 4 / 1 dBm`. This matches OEM **`RFE50/AP_5G/TXPWR_LMT.txt`** (`7 / 4 / 1 dBm` under `ETSI`), whereas top-level `RFE50/TXPWR_LMT.txt` lists `19 dBm` under `ETSI` `CH149`. This repo intentionally keeps `rtw89` built-in tables unmodified rather than raising limits silently.

## 3. 2.4 GHz `RTL8192FE` (`VERIFIED` Live R15 Hardware & Blob Loader)

A live `512`-byte physical hardware eFuse scan on the R15 A1 (`r15_8192fe_spike.ko dump_efuse=1`) confirmed only `46` non-`0xff` bytes exist (PCIe/EEPROM TLV headers at `0x000..0x01f` and chip block `0x1ee..0x1ff`). Thermal (`THER`), crystal cap (`XCAP`), TX power tables, `RFE` type, and MAC address are all `0xff` in silicon eFuse, so unit calibration must come from your board's flash backup (`config_hs.xml` + `ODM`).

### Binary Format & `config_hs.xml` Mapping (`r15-8192fe-cal.bin`, `124` Bytes, `VERIFIED`)

| Blob Field | Size / Format | XML Source (`config_hs.xml`) | Purpose & Notes |
|---|---|---|---|
| `magic`, `version`, `total_len` | `8 B` | Constants (`"R15C"`, `1`, `124`) | Header & length validation |
| `rfe_type`, `tx2path`, `regd_etsi` | `4 B` | Board constants (`RFE=3`, `tx2path=1`, `etsi=1`) | Selects RFE3 RF tables and enables 2-path `-3 dB` single-stream regulatory offset |
| `ther`, `xcap` | `2 B` (decimal ints) | `HW_WLAN1_11N_THER`, `HW_WLAN1_11N_XCAP` | Base thermal & crystal frequency trim (`0x24`/`0x28` ramp) |
| `cck_a[14]`, `cck_b[14]` | `28 B` (hex CSV bytes) | `HW_WLAN1_TX_POWER_CCK_A`, `_B` | Per-channel 11b TX power indices (`0.5 dB` steps) |
| `ht40_1s_a[14]`, `ht40_1s_b[14]` | `28 B` (hex CSV bytes) | `HW_WLAN1_TX_POWER_HT40_1S_A`, `_B` | Per-channel 11n 40M 1T base TX power indices (`0.5 dB` steps) |
| `diff_ht40_2s[14]`, `diff_ht20[14]`, `diff_ofdm[14]` | `42 B` (hex bytes, packed 4-bit signed nibbles) | `HW_WLAN1_TX_POWER_DIFF_HT40_2S`, `_HT20`, `_OFDM` | Bit `[3:0]` Path A, `[7:4]` Path B signed 4-bit offsets (`val - (16 - oft)` if bit 3 set) |
| `crc32` | `4 B` LE | Computed | CRC-32 integrity check verified before programming BB/RF |

> **Important XML Encoding Detail (`VERIFIED`):** Scalar fields (`HW_WLAN1_11N_THER`, `HW_WLAN1_11N_XCAP`) are decimal integers, while TX power arrays (`CCK_A/B`, `HT40_1S_A/B`, `DIFF_*`) are hexadecimal byte strings without `0x` prefixes (`gen_8192fe_cal.py` parses each field explicitly).

### Generating Your Own `r15-8192fe-cal.bin`

1. Run the generator offline on your host (never commit the output `.bin` or XML):

```sh
python3 stage2-cal/gen_8192fe_cal.py -i /path/to/your/config_hs.xml -o r15-8192fe-cal.bin
```

2. Keep the unit-generated `r15-8192fe-cal.bin` private. The pinned builder
   packages it separately from upstream `rtl8192fufw.bin`, which has its
   own redistribution license. The vendor v5.0 binary is not shipped.

Both generators require an extracted UTF-8 `config_hs.xml` with the
expected root and nonempty byte-array fields. They reject DTDs,
duplicate/incomplete records and malformed bytes, and do not scrape XML
fragments out of raw flash. Writes are atomic and private. The 2.4 GHz v1
KFREE, PA type and TSSI bytes are metadata only, not implemented settings.
CRC and structural checks cannot determine whether calibration belongs
to the intended unit; match the input to the unit in the private build
record and do not infer regulatory compliance from register readback.

### 2.4 GHz Regulatory Clamping (`IN` / `ETSI`)

The driver restricts scanning and TX strictly to channels `1..13` (channel `14` omitted) and clamps all TXAGC registers against Realtek's `TXPWR_LMT_92FE_type3.txt` `ETSI` (`IN`) ceilings:
- **20 MHz:** `CCK 1T = 13 dBm` (`10 dBm` per chain when `tx2path=1`), `OFDM 1T = 15 dBm` (`12 dBm`/chain), `HT20 1T = 15 dBm` (`12 dBm`/chain), `HT20 2T = 15 dBm` (`30` index sum).
- **40 MHz:** `HT40 1T = 13 dBm` (`10 dBm`/chain), `HT40 2T = 13 dBm` (`26` index).

## Required private build record

For a calibrated build, prepare a JSON file with mode 0600 (or more
restrictive) and supply it as `--calibration-record <local-file>` alongside
either `--config-xml` or `--cal-dir`. The XML form is:

```json
{
  "board": "dlink,r15-a1",
  "unit": "lab-spare",
  "input_kind": "xml",
  "sha256": { "config_hs.xml": "<64 lowercase hex digits>" }
}
```

For `--cal-dir`, use `"input_kind": "blobs"` and map the two exact names
`r15-8192fe-cal.bin` and `r15-8852ae-efuse.bin` to their SHA-256 digests
instead. The alias is a local label associated with the intended unit,
not the serial number or MAC address. The builder verifies the entire
input before staging, checks the extracted image against both prepared
blob digests, and emits a private calibration sidecar tied to the image
SHA-256. The sidecar, inputs and unit-calibrated image must stay private.
The record cannot independently prove that the operator identified the
right physical unit.
