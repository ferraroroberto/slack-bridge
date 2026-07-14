"""SessionStore: per-channel continuity, persistence, isolation."""

from bridge.session_store import SessionStore


def test_first_message_mints_new_session(tmp_path):
    store = SessionStore(tmp_path / "sessions.json")
    sid, is_new = store.get_or_create("D_1")
    assert is_new and sid

def test_second_message_reuses_session(tmp_path):
    store = SessionStore(tmp_path / "sessions.json")
    sid1, _ = store.get_or_create("D_1")
    sid2, is_new = store.get_or_create("D_1")
    assert sid2 == sid1 and not is_new

def test_different_channel_gets_fresh_context(tmp_path):
    store = SessionStore(tmp_path / "sessions.json")
    sid1, _ = store.get_or_create("D_1")
    sid2, is_new = store.get_or_create("D_2")
    assert sid2 != sid1 and is_new

def test_sessions_survive_restart(tmp_path):
    path = tmp_path / "sessions.json"
    sid1, _ = SessionStore(path).get_or_create("D_1")
    sid2, is_new = SessionStore(path).get_or_create("D_1")   # fresh instance
    assert sid2 == sid1 and not is_new

def test_reset_mints_fresh_id_and_persists(tmp_path):
    path = tmp_path / "sessions.json"
    store = SessionStore(path)
    old, _ = store.get_or_create("D_1")
    fresh = store.reset("D_1")
    assert fresh != old
    again, is_new = SessionStore(path).get_or_create("D_1")
    assert again == fresh and not is_new

def test_corrupt_state_file_starts_empty(tmp_path):
    path = tmp_path / "sessions.json"
    path.write_text("{not json", encoding="utf-8")
    sid, is_new = SessionStore(path).get_or_create("D_1")
    assert is_new and sid
