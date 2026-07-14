"""Router: the security gate, mode split, and chunker — the bridge's brain."""

import pytest

from bridge.config import Config
from bridge.router import (
    MODE_CAPTURE, MODE_CHAT, MODE_COMMAND,
    Rejection, RunSpec, chunk_text, classify, gate, is_processable_event, route,
)


def make_config(**overrides) -> Config:
    base = dict(
        allowed_users=["U_ME"],
        allowed_channels=["C_PRIVATE"],
        command_allowlist={
            "/system-map": "E:/automation/fleet-config",
            "!note": "E:/automation/life-os",
        },
        default_repo="E:/automation/fleet-config",
    )
    base.update(overrides)
    return Config(**base)


def dm_event(text: str, user: str = "U_ME", channel: str = "D_DM", **extra) -> dict:
    event = {
        "type": "message", "user": user, "channel": channel,
        "channel_type": "im", "text": text, "ts": "111.222",
    }
    event.update(extra)
    return event


# -- is_processable_event: the echo-loop + noise filter -----------------------

def test_plain_human_dm_is_processable():
    assert is_processable_event(dm_event("hello"))

def test_own_bot_reply_is_skipped():
    # The critical case: our own replies come back as message events with a
    # bot_id — processing them would loop forever.
    assert not is_processable_event(dm_event("reply", bot_id="B123"))

def test_subtyped_messages_are_skipped():
    assert not is_processable_event(dm_event("edited", subtype="message_changed"))
    assert not is_processable_event(dm_event("bot", subtype="bot_message"))

def test_non_message_and_empty_are_skipped():
    assert not is_processable_event({"type": "reaction_added"})
    assert not is_processable_event(dm_event("   "))
    ev = dm_event("x"); del ev["user"]
    assert not is_processable_event(ev)


# -- gate: DM-only + allowlist -------------------------------------------------

def test_allowed_user_in_dm_passes():
    assert gate(dm_event("hi"), make_config()) is None

def test_unknown_user_rejected_even_in_dm():
    assert gate(dm_event("hi", user="U_EVIL"), make_config()) is not None

def test_allowed_user_in_random_channel_rejected():
    ev = dm_event("hi"); ev["channel_type"] = "channel"; ev["channel"] = "C_RANDOM"
    assert gate(ev, make_config()) is not None

def test_allowed_user_in_allowlisted_channel_passes():
    ev = dm_event("hi"); ev["channel_type"] = "group"; ev["channel"] = "C_PRIVATE"
    assert gate(ev, make_config()) is None


# -- classify + route ----------------------------------------------------------

def test_classify_modes():
    assert classify("/system-map") == MODE_COMMAND
    assert classify("!note buy milk") == MODE_CAPTURE
    assert classify("what changed this week?") == MODE_CHAT

def test_route_allowlisted_command_gets_its_repo_cwd():
    spec = route(dm_event("/system-map"), make_config())
    assert isinstance(spec, RunSpec)
    assert spec.mode == MODE_COMMAND
    assert spec.cwd == "E:/automation/fleet-config"
    assert spec.prompt == "/system-map"

def test_route_unlisted_command_rejected_even_from_allowed_user():
    decision = route(dm_event("/issue-yolo 99"), make_config())
    assert isinstance(decision, Rejection)

def test_route_capture_maps_shorthand_to_skill_and_repo():
    spec = route(dm_event("!note buy milk"), make_config())
    assert isinstance(spec, RunSpec)
    assert spec.mode == MODE_CAPTURE
    assert spec.cwd == "E:/automation/life-os"
    assert spec.prompt == "/journal-daily buy milk"

def test_route_chat_runs_raw_text_in_default_repo():
    spec = route(dm_event("summarize the fleet's open issues"), make_config())
    assert isinstance(spec, RunSpec)
    assert spec.mode == MODE_CHAT
    assert spec.cwd == "E:/automation/fleet-config"

def test_route_rejected_user_never_reaches_mode_split():
    decision = route(dm_event("/system-map", user="U_EVIL"), make_config())
    assert isinstance(decision, Rejection)

def test_route_threads_off_triggering_message():
    spec = route(dm_event("hi"), make_config())
    assert spec.thread_ts == "111.222"
    spec2 = route(dm_event("hi", thread_ts="000.111"), make_config())
    assert spec2.thread_ts == "000.111"


# -- chunk_text ------------------------------------------------------------------

def test_short_text_is_one_chunk():
    assert chunk_text("hello", 100) == ["hello"]

def test_long_text_splits_on_newline_within_limit():
    text = "a" * 50 + "\n" + "b" * 50
    chunks = chunk_text(text, 60)
    assert chunks == ["a" * 50, "b" * 50]

def test_unbroken_text_hard_splits():
    chunks = chunk_text("x" * 250, 100)
    assert [len(c) for c in chunks] == [100, 100, 50]

def test_empty_text_gives_no_chunks():
    assert chunk_text("   ", 100) == []
