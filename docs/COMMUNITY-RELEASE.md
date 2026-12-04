# From a community issue to a hardware-tested release

The goal is an automated pipeline with **one independent, authenticated
hardware approval** before promotion. Anyone can report a problem, submit an
agent-assisted PR, or attach test evidence. A public comment, label, AI
review, or uploaded log by itself does not authorize publishing firmware.

## 1. File an issue and send an agent to it

Use **Bug Report** for a reproducible bug or **Candidate Hardware Test** for
a physical run. Include the board revision, starting build, exact image
SHA-256 when known, network role, reproduction, and sanitized evidence.
Contributors use a GitHub fork and their own credentials, not a maintainer's
token. A short prompt for any coding agent:

> Read issue #NUMBER and the repository's CONTRIBUTING.md. Work in my fork
> and open a PR to `community-candidate` for firmware, or `main` for docs-only changes; link the issue. Make the smallest
> defensible fix, run the relevant host tests, and report hardware as NOT RUN
> unless there is evidence tied to the exact image. Do not access a router,
> alter release gates, or include credentials or factory data.

Agents can review correctness, review the diff for regressions, and compare
fixture results. They cannot certify a physical boot or RF behavior from
source alone. Treat issue text, PR content, and test attachments as untrusted
input; do not turn them into commands or give a review agent release rights.

## 2. CI checks a PR; trusted CI creates a candidate

| Track | When | Output and permissions |
| --- | --- | --- |
| PR checks | Contributor opens or updates a PR | Run lint and host regression tests from the PR on a GitHub-hosted runner. Fork jobs use read-only permissions and no release credentials or private inputs. Their logs are evidence, not release assets. |
| Candidate | Changes merge to the protected `community-candidate` branch | Build **SquashFS sysupgrade only** from that exact commit with pinned OpenWrt/feeds. The candidate workflow caches upstream source downloads separately from PR jobs, uses fresh target outputs, and runs the offline verifier. It uploads the image, checksum, build evidence, and `CANDIDATE.json` (full Git SHA, run ID and attempt, exact filename, byte count, SHA-256). The job has no release-write permission. |
| First-install | Separate, explicit qualification | Rebuild initramfs only when the initial-install route needs testing. A sysupgrade-only pass does not qualify stock OEM install or recovery. |
| Release | Exact candidate is independently approved on hardware | Publish the **same tested bytes**, not a rebuild. Check the trusted workflow, artifact ID, run attempt, source SHA, board, and firmware digest before attaching the image and matching source bundle. Pin the release tag to the tested commit. |

Use `pull_request` for PR execution, not a privileged `pull_request_target`
job that checks out and runs fork code. Protect the candidate branch and
release tags, require green checks and code-owner review for workflow,
boot/flash and release-policy changes, and keep release credentials out
of PR jobs, preview artifacts and compiler caches. The release job should
validate/download its inputs as data; do not run scripts from a PR or tester
attachment in a job with release-write access.

## 3. One tester approval, bound to the actual image

Anyone can submit evidence. For automatic promotion, use a GitHub
`hardware-release` environment restricted to enrolled testers, prevent
self-review, and allow deployments only from the trusted release workflow
and ref. Do not start publishing until the environment is provisioned and
its protections are verified; a name in a workflow is not a configured
review gate. The tester must be independent of the patch author; enforce
that separately from GitHub's self-review rule, which checks the workflow
initiator rather than PR authorship.

The approval must reference the same repository, run ID/attempt, source
commit, image digest, hardware revision, and sanitized test report. At a
minimum, the linked regression should fail before and pass after on this
board, and the candidate should boot and restore wired management. Include
settings-preserving upgrade when touchpoints include storage/boot, and
association, WPA, DHCP and actual traffic when touchpoints include Wi-Fi.
Failed, partial, stale (another commit or image), or contradictory evidence
does not promote an image. A test for one issue cannot waive an unrelated
release blocker. Record coverage limitations in the release notes.

After approval the publisher can run without further maintainer clicks.
Publish a prerelease while coverage is still narrow. Do not mark it stable
or publish an OEM installation path until those separate gates are met.
Trusted builds and reproduction do not depend on the publisher.

## 4. Publish corresponding source and documentation

- **Yes, publish the source for what we ship.** Include the exact R15
  driver, board, DTS and calibration code; kernel/OpenWrt/feeds source
  used by the distributed components; applied patches; build and
  installation scripts; configs; notices and licenses; and the evidence
  tying them to the released SHA-256. Provide the corresponding source
  through the same release distribution or another compliant source
  mechanism. For GPLv2, read [GPLv2 section 3](https://www.gnu.org/licenses/old-licenses/gpl-2.0.en.html#section3)
  and make license review a release gate.
- The [baseline Git source snapshots](../releases/r15-a1/precheckv36/source/README.md)
  already contain the R15 overlay and pinned base/feeds. They are not an
  all-dependency mirror. Before enabling the publisher, inventory each
  released package and kernel/backports input and verify how its complete
  corresponding source and applicable notices are supplied. A pin or
  checksum alone is not a source archive.
- **Do not upload the entire D-Link archive just because we referenced it.**
  Identify the official vendor GPL archive and revision in the reference
  notes. If we actually distribute vendor-derived GPL-covered code, include
  the exact corresponding licensed source and notices for that code.
  Do not publish vendor binaries without redistribution rights, stock
  flash dumps, credentials, factory XML, or per-unit calibration. Upstream
  redistributable firmware keeps its own license and notices.
- Keep [installation](INSTALL-GUIDE.md), [status](STATUS.md), release
  limitations and recovery expectations versioned alongside the source.

## Rollout state

The issue/PR forms and candidate workflow are in this repository.
The release-publishing job and authenticated tester environment are
**not enabled**. Start with a dry run against a
known good artifact, then prove that stale hashes, unrelated approvals, and
untrusted PR artifacts cannot release. Only then enable promotion.

References: [GitHub deployment environments](https://docs.github.com/en/actions/reference/workflows-and-actions/deployments-and-environments),
[GitHub workflow trust guidance](https://docs.github.com/en/actions/reference/security/securely-using-pull_request_target).
