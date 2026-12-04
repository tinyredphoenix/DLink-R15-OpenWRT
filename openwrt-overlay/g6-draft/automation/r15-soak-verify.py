#!/usr/bin/env python3
"""Verify a soak journal on a peer; optionally detect lost live heartbeats."""
import argparse
import os
from pathlib import Path
import re
import stat
import sys
import time

MAX_JOURNAL = 16 * 1024 * 1024  # Covers seven days at five-second cadence.
BOOT = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\Z")


class InvalidJournal(ValueError):
    """A published record contradicts the run contract."""


def number(field):
    if not re.fullmatch(r"0|[1-9][0-9]{0,8}", field):
        raise InvalidJournal(f"invalid integer: {field!r}")
    return int(field)


class Journal:
    def __init__(self):
        self.header = False
        self.boot = ""
        self.pending = b""
        self.samples = self.last_end = 0
        self.complete = False

    def feed(self, data):
        progress = False
        *lines, self.pending = (self.pending + data).split(b"\n")
        for line in lines:
            progress = True
            if len(line) > 192:
                raise InvalidJournal("record exceeds length limit")
            try:
                words = line.decode("ascii").split(" ")
            except UnicodeError as exc:
                raise InvalidJournal("non-ASCII journal") from exc
            self.record(words)
        if len(self.pending) > 192 or (self.complete and self.pending):
            raise InvalidJournal("unexpected data after the last newline")
        return progress

    def record(self, words):
        if not self.header:
            if words != ["r15-soak-v1"]:
                raise InvalidJournal("unexpected journal header")
            self.header = True
            return
        if self.complete:
            raise InvalidJournal("record after terminal state")
        if words[0] == "failed":
            reason = words[1] if len(words) == 2 else "invalid failure record"
            raise InvalidJournal(f"router reported {reason}")
        if not self.boot:
            if len(words) != 7 or words[0] != "start":
                raise InvalidJournal("invalid start record")
            _, boot, start, duration, period, lag, mode = words
            number(start)
            self.duration, self.period, self.lag = map(number, (duration, period, lag))
            if not (BOOT.fullmatch(boot) and mode in {"idle", "loaded"} and
                    1 <= self.duration <= 604800 and 5 <= self.period <= 3600 and
                    1 <= self.lag <= self.period):
                raise InvalidJournal("invalid boot identity, sampling window or mode")
            self.boot, self.mode = boot, mode
            self.expected = (self.duration + self.period - 1) // self.period
            return
        if words[0] == "complete" and len(words) == 4:
            final_count, finish = map(number, words[1:3])
            if (words[3] != self.boot or self.samples != self.expected or
                    final_count != self.samples or finish != self.last_end):
                raise InvalidJournal("terminal record contradicts schedule, boot or sample count")
            self.complete = True
            return
        if words[0] != "sample" or len(words) != 6:
            raise InvalidJournal("invalid sample record")
        idx, due, began, ended = map(number, words[1:5])
        if idx != self.samples + 1 or idx > self.expected or due != self.due(idx):
            raise InvalidJournal(f"missing, duplicate or out-of-order sample: {idx}")
        if words[5] != self.boot or not (max(due, self.last_end) <= began <= ended <= due + self.lag):
            raise InvalidJournal(f"boot identity or deadline violation at sample {idx}")
        self.samples = idx
        self.last_end = ended

    def due(self, idx):
        return min(idx * self.period, self.duration)

    def next_wait(self):
        return max(1, self.due(self.samples + 1) + self.lag - self.last_end)


def read(path, offset, identity):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    except FileNotFoundError:
        if identity is not None:
            raise InvalidJournal("journal disappeared")
        return b"", identity
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        current = info.st_dev, info.st_ino
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_JOURNAL:
            raise InvalidJournal("not a regular, bounded journal")
        if (identity is not None and current != identity) or info.st_size < offset:
            raise InvalidJournal("journal was replaced or truncated")
        stream.seek(offset)
        data = stream.read(MAX_JOURNAL + 1 - offset)
    if offset + len(data) > MAX_JOURNAL:
        raise InvalidJournal("journal exceeds size limit")
    return data, current


def run(path, follow, wait_start, poll):
    state = Journal()
    offset = 0
    identity = None
    deadline = time.monotonic() + wait_start
    while True:
        data, identity = read(path, offset, identity)
        offset += len(data)
        now = time.monotonic()
        if state.feed(data) and state.boot:
            deadline = now + state.next_wait() + poll
        if state.complete:
            # Recheck the complete on-disk journal once to catch inconsistent
            # earlier records even though the live reader only reads appends.
            full, _ = read(path, 0, identity)
            final = Journal()
            final.feed(full)
            if not final.complete or len(full) != offset or final.samples != state.samples or final.boot != state.boot:
                raise InvalidJournal("journal changed during final verification")
            print(f"Evidence complete: {final.samples}/{final.expected} {final.mode} samples. "
                  "This checks continuity, not throughput, all error counters or RF behavior.")
            return 0
        if not follow:
            raise InvalidJournal("missing terminal record; soak incomplete")
        if now >= deadline:
            raise InvalidJournal("no scheduled heartbeat observed before deadline")
        time.sleep(min(poll, deadline - now))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("journal", type=Path)
    parser.add_argument("--follow", action="store_true", help="watch a fresh run from the log server's local filesystem")
    parser.add_argument("--wait-start", type=int, default=30)
    parser.add_argument("--poll", type=float, default=1.0)
    args = parser.parse_args()
    if not (1 <= args.wait_start <= 3600 and 0.1 <= args.poll <= 10):
        parser.error("use --wait-start 1..3600 and --poll 0.1..10")
    try:
        return run(args.journal, args.follow, args.wait_start, args.poll)
    except (OSError, InvalidJournal) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
