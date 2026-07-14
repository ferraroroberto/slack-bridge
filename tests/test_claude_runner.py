"""claude_runner: argv assembly and JSON-output parsing (no subprocess)."""

from bridge.claude_runner import _parse_json_result, build_command


def test_new_session_uses_session_id():
    cmd = build_command("claude", "hi", "abc-123", is_new_session=True)
    assert "--session-id" in cmd and "abc-123" in cmd
    assert "--resume" not in cmd

def test_followup_uses_resume():
    cmd = build_command("claude", "hi", "abc-123", is_new_session=False)
    assert "--resume" in cmd and "abc-123" in cmd
    assert "--session-id" not in cmd

def test_always_json_output_and_bypass():
    cmd = build_command("claude", "hi", "abc", True)
    assert "--output-format" in cmd and "json" in cmd
    assert "--permission-mode" in cmd and "bypassPermissions" in cmd

def test_no_model_is_hardcoded():
    assert "--model" not in build_command("claude", "hi", "abc", True)

def test_parse_valid_result():
    payload = _parse_json_result('{"result": "done", "is_error": false}')
    assert payload["result"] == "done"

def test_parse_garbage_is_none():
    assert _parse_json_result("not json") is None
    assert _parse_json_result("") is None
    assert _parse_json_result("[1,2]") is None
