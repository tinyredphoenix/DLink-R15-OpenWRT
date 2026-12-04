# R15 A1 qualification and test reports

This is a test plan, not permission to flash or contact a device.
Complete [the flash and recovery gates](FLASHING.md) first. Use a separately
approved lab unit, keep a local management path, and test one exact
unit-calibrated image in the combined session.

## Baseline and recovery

Record image SHA-256, tagged source and harness revision, the board revision,
active/committed/trial bank state, and calibration digest. Check both PCI
endpoints using sysfs (the image need not provide lspci), active driver
bindings, both calibration paths, LEDs, read-only image admission, pstore
and local serial access. Record AER counters for the expected endpoints
before and after; missing counters are not zero.

An accepted read-only validation is not a write test. Config-preserving and
clean-config boots are separate cases. The old Bank-0 writer is not the
installation path; the repaired writer still does not promise atomic or
power-cut-safe updates. See [BANK0-UPGRADE.md](BANK0-UPGRADE.md).

## Network and radio

- For Ethernet and switch qualification, test each physical port at the
  intended negotiated speeds. Measure bidirectional forwarding between
  distinct hosts on opposite sides of the route or bridge. An iperf process
  running on the router is an endpoint benchmark, not forwarding evidence.
- [Role profiles](NETWORK-ROLES.md) need separate coverage for DHCP/static
  routing, untagged and tagged PPPoE against an isolated peer, IPv6
  delegation where offered, wired AP/repeater, and four-address WDS.
  FTTH qualification means Ethernet from an external ONT; do not infer ISP
  credentials or optical support. Check rollback, expiry and fresh-login
  confirmation during role transitions.
- With antennas/load appropriate to the setup and the chosen regulatory
  domain, exercise AP/STA and mixed-client traffic on both radios, AP
  teardown while a STA remains active, scan/channel changes, and
  reconnect/recovery. PHY settings or debug counters alone do not prove
  conducted power; record actual measurements.
- Capture before/after throughput, drops, AER/SER, stalls, restarts and
  pstore for the combined soak. A reboot or missing sample must not be
  interpreted as a clean interval.

## Sanitized report template

- Board revision and lab unit alias:
- Image SHA-256 / overlay commit and tag / harness commit:
- Calibration input digest (not its contents):
- Role, topology and separate wired/RF peers:
- Procedure, exact traffic endpoints, conditions and duration:
- Outcome: PASS / FAIL / NOT RUN:
- Raw evidence location and sanitized observations:

Do not publish credentials, calibration, unit MACs, serials, private host
paths, or identifiers. Keep archived runs and host checks separate from
hardware results for the image under test.
