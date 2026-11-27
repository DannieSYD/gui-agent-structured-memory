"""Write-ahead, incremental JSON state with disposable, verified checkpoints.

Only the program supplies patches. Models submit domain facts through the
desktop protocol; they never submit patches, sequence numbers or hashes.
"""
import copy
import fcntl
import hashlib
import json
import os
from pathlib import Path


FORMAT = 1
GENESIS = "0" * 64


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode()


def checksum(value):
    return hashlib.sha256(encode(value)).hexdigest()


def changes(before, after, path=()):
    """Diff mappings recursively and append growing lists without copying history."""
    if before == after:
        return []
    if isinstance(before, dict) and isinstance(after, dict):
        result = []
        for key in sorted(before.keys() - after.keys()):
            result.append({"op": "delete", "path": [*path, key]})
        for key in sorted(after):
            if key not in before:
                result.append({"op": "set", "path": [*path, key], "value": after[key]})
            else:
                result.extend(changes(before[key], after[key], (*path, key)))
        return result
    if isinstance(before, list) and isinstance(after, list) and after[:len(before)] == before:
        return [{"op": "append", "path": list(path), "value": after[len(before):]}]
    return [{"op": "set", "path": list(path), "value": after}]


def apply(state, patches):
    """The same deterministic reducer serves live commits and historical replay."""
    for patch in patches:
        path = patch["path"]
        if not path:
            if patch["op"] != "set" or not isinstance(patch["value"], dict):
                raise ValueError("The state root must be a mapping")
            state.clear()
            state.update(copy.deepcopy(patch["value"]))
            continue
        target = state
        for key in path[:-1]:
            target = target[key]
        key = path[-1]
        if patch["op"] == "set":
            target[key] = copy.deepcopy(patch["value"])
        elif patch["op"] == "delete":
            del target[key]
        elif patch["op"] == "append":
            target[key].extend(copy.deepcopy(patch["value"]))
        else:
            raise ValueError("Unknown state patch")
    return state


class CorruptLog(ValueError):
    """Never silently truncate a damaged log or skip an incomplete event."""


def checked_event(line, seq, head, state):
    try:
        if not line.endswith(b"\n"):
            raise ValueError("incomplete event; preserve the log for recovery")
        event = json.loads(line)
        unsigned = {k: v for k, v in event.items() if k != "sha256"}
        if (event["format"] != FORMAT or event["seq"] != seq + 1
                or event["previous"] != head or checksum(unsigned) != event["sha256"]):
            raise ValueError("sequence/hash mismatch")
        apply(state, event["changes"])
        if checksum(state) != event["state_sha256"]:
            raise ValueError("reduced state hash mismatch")
        return event
    except (ValueError, KeyError, TypeError) as error:
        raise CorruptLog(f"Invalid event after sequence {seq}: {error}") from error


def replay(path, *, through=None):
    """Read-only historical reconstruction; no checkpoint creation or tool execution."""
    state, seq, head = {}, 0, GENESIS
    with Path(path).open("rb") as stream:
        while through is None or seq < through:
            line = stream.readline()
            if not line:
                break
            event = checked_event(line, seq, head, state)
            seq, head = event["seq"], event["sha256"]
    if through is not None and seq != through:
        raise ValueError("Requested event sequence does not exist")
    return state


class EventLog:
    """One writer per episode; an fsynced event precedes every live state update."""

    def __init__(self, directory, *, checkpoint_every=5):
        if type(checkpoint_every) is not int or checkpoint_every < 1:
            raise ValueError("checkpoint_every must be a positive integer")
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.path = self.directory / "events.jsonl"
        self.checkpoint_path = self.directory / "graph.json"
        self.stream = self.path.open("a+b", buffering=0)
        try:
            fcntl.flock(self.stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.stream.close()
            raise RuntimeError("This episode already has a writer") from None
        self.checkpoint_every = checkpoint_every
        self.state, self.seq, self.head = {}, 0, GENESIS
        self.offset = self.event_offset = 0
        self.replayed_events = 0
        self.poisoned = False
        self.checkpoint_error = None
        try:
            self._load()
        except Exception:
            self.close(checkpoint=False)
            raise

    def _load(self):
        # Verify the checkpoint against its actual event, then read only the tail.
        try:
            checkpoint = json.loads(self.checkpoint_path.read_bytes())
            self.stream.seek(checkpoint["event_offset"])
            line = self.stream.readline()
            anchor = json.loads(line)
            unsigned = {k: v for k, v in anchor.items() if k != "sha256"}
            if (checkpoint["format"] != FORMAT or not line.endswith(b"\n")
                    or self.stream.tell() != checkpoint["offset"]
                    or checksum(unsigned) != anchor["sha256"]
                    or anchor["seq"] != checkpoint["seq"]
                    or anchor["sha256"] != checkpoint["head"]
                    or checksum(checkpoint["state"]) != anchor["state_sha256"]):
                raise ValueError("checkpoint does not match its event")
            self.state = checkpoint["state"]
            self.seq, self.head = checkpoint["seq"], checkpoint["head"]
            self.offset, self.event_offset = checkpoint["offset"], checkpoint["event_offset"]
        except (OSError, ValueError, KeyError, TypeError):
            self.stream.seek(0)
        while True:
            start = self.stream.tell()
            line = self.stream.readline()
            if not line:
                break
            event = checked_event(line, self.seq, self.head, self.state)
            self.seq, self.head = event["seq"], event["sha256"]
            self.offset, self.event_offset = self.stream.tell(), start
            self.replayed_events += 1

    def append(self, kind, *, node=None, data=None, after=None):
        if self.poisoned:
            raise RuntimeError("A previous append failed; reopen and inspect the event log")
        proposed = self.state if after is None else after
        patches = changes(self.state, proposed)
        # Validate JSON and the reducer before writing anything.
        candidate = apply(copy.deepcopy(self.state), patches)
        event = {"format": FORMAT, "seq": self.seq + 1, "previous": self.head,
                 "event": kind, "node": node, "data": data or {}, "changes": patches,
                 "state_sha256": checksum(candidate)}
        event["sha256"] = checksum(event)
        raw = encode(event) + b"\n"
        self.stream.seek(0, os.SEEK_END)
        if self.stream.tell() != self.offset:
            raise RuntimeError("Event log changed outside its writer")
        try:
            written = self.stream.write(raw)
            if written != len(raw):
                raise OSError("Incomplete event write")
            os.fsync(self.stream.fileno())
        except OSError:
            self.poisoned = True
            raise
        # No state mutation or tool execution precedes the durable event above.
        apply(self.state, patches)
        self.seq, self.head = event["seq"], event["sha256"]
        self.event_offset, self.offset = self.offset, self.offset + len(raw)
        if self.seq % self.checkpoint_every == 0:
            try:
                self.checkpoint()
            except OSError as error:
                # The log commit succeeded. A failed disposable cache must not
                # turn a completed desktop operation into an apparent failure.
                self.checkpoint_error = str(error)
        return event

    def checkpoint(self):
        if not self.seq:
            return
        value = {"format": FORMAT, "seq": self.seq, "head": self.head,
                 "offset": self.offset, "event_offset": self.event_offset, "state": self.state}
        temporary = self.checkpoint_path.with_suffix(".json.tmp")
        with temporary.open("wb") as stream:
            stream.write(encode(value))
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(self.checkpoint_path)
        self.checkpoint_error = None

    def close(self, *, checkpoint=True):
        if not self.stream.closed:
            try:
                if checkpoint and not self.poisoned:
                    self.checkpoint()
            finally:
                self.stream.close()
