#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
# Run roaming through the same timed apply/rollback as role changes.
set -eu
dir=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
case "${1:-}" in
  --status|--confirm|--rollback) exec sh "$dir/apply-role-profile.sh" "$@" ;;
  *) exec sh "$dir/apply-role-profile.sh" usteer-roaming "$@" ;;
esac
