"""Durability, incremental replay and disposable-checkpoint recovery."""
import json

import pytest

from examples.desktop_event_log import CorruptLog, EventLog, replay


def test_checkpoint_reads_only_tail_and_can_be_deleted(tmp_path):
    log = EventLog(tmp_path, checkpoint_every=2)
    log.append("spec", after={"nodes": {"task": {"attempts": []}}})
    log.append("action", after={"nodes": {"task": {"attempts": ["a"]}}})
    log.append("finding", after={"nodes": {"task": {"attempts": ["a", "b"]}}})
    expected = log.state.copy()
    log.close(checkpoint=False)
    resumed = EventLog(tmp_path)
    assert resumed.replayed_events == 1 and resumed.state == expected
    resumed.close(checkpoint=False)
    (tmp_path / "graph.json").unlink()
    rebuilt = EventLog(tmp_path)
    assert rebuilt.replayed_events == 3 and rebuilt.state == expected
    assert replay(rebuilt.path, through=1)["nodes"]["task"]["attempts"] == []
    event = json.loads(rebuilt.path.read_text().splitlines()[-1])
    assert event["changes"] == [{"op": "append", "path": ["nodes", "task", "attempts"], "value": ["b"]}]
    rebuilt.close()


def test_corrupt_checkpoint_falls_back_to_events(tmp_path):
    log = EventLog(tmp_path)
    log.append("spec", after={"value": 1})
    log.close()
    cache = json.loads((tmp_path / "graph.json").read_text())
    cache["state"]["value"] = 99
    (tmp_path / "graph.json").write_text(json.dumps(cache))
    resumed = EventLog(tmp_path)
    assert resumed.state == {"value": 1} and resumed.replayed_events == 1
    resumed.close()


def test_failed_durable_append_never_changes_live_state(tmp_path, monkeypatch):
    log = EventLog(tmp_path)
    log.append("spec", after={"value": 1})
    def fail(fd):
        raise OSError("simulated disk failure")
    monkeypatch.setattr("examples.desktop_event_log.os.fsync", fail)
    with pytest.raises(OSError, match="disk failure"):
        log.append("action", after={"value": 2})
    assert log.state == {"value": 1} and log.seq == 1 and log.poisoned
    with pytest.raises(RuntimeError, match="previous append failed"):
        log.append("action", after={"value": 3})
    log.close(checkpoint=False)


@pytest.mark.parametrize("damage", ["truncate", "tamper", "sequence"])
def test_damaged_events_fail_closed_without_repairing_the_log(tmp_path, damage):
    log = EventLog(tmp_path)
    log.append("spec", after={"value": 1})
    log.close(checkpoint=False)
    raw = (tmp_path / "events.jsonl").read_bytes()
    if damage == "truncate":
        raw = raw[:-2]
    else:
        event = json.loads(raw)
        event["changes"][0]["value"] = 9
        if damage == "sequence":
            event["seq"] = 2
        raw = json.dumps(event).encode() + b"\n"
    (tmp_path / "events.jsonl").write_bytes(raw)
    with pytest.raises(CorruptLog):
        EventLog(tmp_path)
    assert (tmp_path / "events.jsonl").read_bytes() == raw


def test_second_writer_is_rejected_and_readonly_replay_is_allowed(tmp_path):
    log = EventLog(tmp_path)
    log.append("spec", after={"value": 1})
    with pytest.raises(RuntimeError, match="already has a writer"):
        EventLog(tmp_path)
    assert replay(log.path) == {"value": 1}
    log.close()


def test_checkpoint_failure_does_not_undo_a_committed_event(tmp_path, monkeypatch):
    log = EventLog(tmp_path, checkpoint_every=1)
    def fail():
        raise OSError("checkpoint unavailable")
    monkeypatch.setattr(log, "checkpoint", fail)
    log.append("spec", after={"value": 1})
    assert log.seq == 1 and log.state["value"] == 1
    assert "unavailable" in log.checkpoint_error
    assert replay(log.path) == log.state
    log.close(checkpoint=False)
