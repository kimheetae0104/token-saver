"""hooks/bash_trim.py 검증 — PostToolUse Bash 출력 트리밍(200줄↑ 시 상위/하위만 남기고
중간 생략, 전체 줄수는 항상 명시). pytest 없음, stdlib assert + PASS/FAIL 러너(레포 컨벤션).
실행: python3 tests/test_bash_trim.py
"""
import json
import os
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOOK = os.path.join(REPO, "hooks", "bash_trim.py")


def _call(tool_output, tool_name="Bash", disable=False, field="tool_output",
          session_id="sess-1", data_dir=None):
    """data_dir 미지정 시에도 매 호출 격리된 tempdir 사용 — grep_trim 테스트와 동일한
    이유(로깅 부산물이 호스트 tempdir에 무한 축적되지 않도록)."""
    payload = {"session_id": session_id, "hook_event_name": "PostToolUse", "tool_name": tool_name,
               field: tool_output}
    env = dict(os.environ)
    if disable:
        env["TOKEN_SAVER_DISABLE_BASH_TRIM"] = "1"
    with tempfile.TemporaryDirectory() as auto_dir:
        env["CLAUDE_PLUGIN_DATA"] = data_dir or auto_dir
        proc = subprocess.run([sys.executable, HOOK], input=json.dumps(payload),
                              capture_output=True, text=True, env=env, timeout=10)
    assert proc.returncode == 0, f"hook exited {proc.returncode}, stderr={proc.stderr!r}"
    out = proc.stdout.strip()
    return None if not out else json.loads(out)


def _lines(n, prefix="line"):
    return "\n".join(f"{prefix} {i}" for i in range(n))


def _write_config(data_dir, cfg):
    with open(os.path.join(data_dir, "config.json"), "w") as f:
        json.dump({"bash_trim": cfg}, f)


def test_small_output_passthrough():
    resp = _call(_lines(50))
    assert resp is None


def test_exactly_at_threshold_not_trimmed():
    resp = _call(_lines(200))  # 임계값(200) 이하는 그대로
    assert resp is None


def test_large_output_trimmed():
    resp = _call(_lines(300))
    assert resp is not None
    trimmed = resp["hookSpecificOutput"]["updatedToolOutput"]
    assert resp["hookSpecificOutput"]["hookEventName"] == "PostToolUse"
    assert "line 0" in trimmed        # 앞부분 유지
    assert "line 39" in trimmed       # HEAD=40
    assert "line 299" in trimmed      # 마지막 줄(TAIL=20) 유지 — 테스트 요약 등 결론 보존
    assert "line 40" not in trimmed   # 중간은 생략
    assert "300" in trimmed           # 전체 줄수 명시
    assert "생략" in trimmed


def test_omitted_count_arithmetic():
    resp = _call(_lines(300))
    trimmed = resp["hookSpecificOutput"]["updatedToolOutput"]
    # HEAD 40 + TAIL 20 = 60 유지, 240줄 생략
    assert "240" in trimmed


def test_non_bash_tool_is_noop():
    resp = _call(_lines(300), tool_name="Grep")
    assert resp is None


def test_missing_tool_output_fails_open():
    proc = subprocess.run([sys.executable, HOOK],
                          input=json.dumps({"session_id": "s", "tool_name": "Bash"}),
                          capture_output=True, text=True, env=dict(os.environ), timeout=10)
    assert proc.returncode == 0
    assert proc.stdout.strip() == ""


def test_malformed_stdin_fails_open():
    proc = subprocess.run([sys.executable, HOOK], input="not json{{{",
                          capture_output=True, text=True, env=dict(os.environ), timeout=10)
    assert proc.returncode == 0
    assert proc.stdout.strip() == ""


def test_kill_switch_disables():
    resp = _call(_lines(300), disable=True)
    assert resp is None


def test_non_string_output_fails_open():
    proc = subprocess.run([sys.executable, HOOK],
                          input=json.dumps({"session_id": "s", "tool_name": "Bash", "tool_output": 12345}),
                          capture_output=True, text=True, env=dict(os.environ), timeout=10)
    assert proc.returncode == 0
    assert proc.stdout.strip() == ""


def test_trim_logs_estimated_tokens_saved():
    """트림 발생 시 생략된 부분의 추정 토큰 수를 세션별 절감 로그에 남긴다 —
    measure.py가 이걸 합산해 '절대 토큰 절감'을 statusline에 노출한다."""
    with tempfile.TemporaryDirectory() as data_dir:
        resp = _call(_lines(300), session_id="sess-trim", data_dir=data_dir)
        assert resp is not None
        log_path = os.path.join(data_dir, "token_savings", "sess-trim.jsonl")
        assert os.path.isfile(log_path), log_path
        with open(log_path) as f:
            records = [json.loads(line) for line in f if line.strip()]
        assert len(records) == 1, records
        assert records[0]["source"] == "bash_trim"
        assert records[0]["estimated_tokens"] > 0


def test_config_disabled_skips_trim():
    """config.json의 bash_trim.disabled=true — DIY로 이 hook을 통째로 끌 수 있다
    (env kill switch를 안 쓰고도, Desktop MCP token_saver_config_set으로 조작 가능)."""
    with tempfile.TemporaryDirectory() as data_dir:
        _write_config(data_dir, {"disabled": True})
        resp = _call(_lines(300), data_dir=data_dir)
        assert resp is None


def test_config_custom_line_threshold_applies():
    """config.json으로 임계값을 낮추면 기본값(200)에선 안 걸릴 출력도 트림된다.
    (기본 keep_head+keep_tail=60을 넘는 총량으로 잡아야 실제 트림이 일어난다 —
    총량이 그 이하면 클램프가 개입해 원본을 그대로 반환한다. 그 클램프 경로는
    test_low_threshold_with_default_head_tail_falls_back_to_original에서 별도 검증.)"""
    with tempfile.TemporaryDirectory() as data_dir:
        _write_config(data_dir, {"line_threshold": 10})
        resp = _call(_lines(100), data_dir=data_dir)
        assert resp is not None
        assert "생략" in resp["hookSpecificOutput"]["updatedToolOutput"]


def test_config_custom_keep_head_tail_applies():
    with tempfile.TemporaryDirectory() as data_dir:
        _write_config(data_dir, {"keep_head": 2, "keep_tail": 1})
        resp = _call(_lines(300), data_dir=data_dir)
        trimmed = resp["hookSpecificOutput"]["updatedToolOutput"]
        assert "line 1" in trimmed and "line 2" not in trimmed.split("...")[0]
        assert "line 299" in trimmed


def test_env_kill_switch_wins_over_config_enabled():
    """env kill switch가 config.json보다 항상 우선(운영 중 즉시 차단 수단 무회귀)."""
    with tempfile.TemporaryDirectory() as data_dir:
        _write_config(data_dir, {"disabled": False})
        resp = _call(_lines(300), disable=True, data_dir=data_dir)
        assert resp is None


def test_low_threshold_with_default_head_tail_falls_back_to_original():
    """grep_trim.py의 같은 클래스 버그(그쪽 테스트 참고) — line_threshold를 keep_head+
    keep_tail 합(기본 40+20=60)보다 낮게 재설정하면 클램프 없이는 head/tail이 겹쳐
    일부 줄이 중복 출력되고 트림 결과가 원본보다 커진다. 클램프하면 이 구간에서는 항상
    omitted=0이 되므로 트림을 건너뛰고 원본을 그대로 반환한다."""
    with tempfile.TemporaryDirectory() as data_dir:
        _write_config(data_dir, {"line_threshold": 30})  # keep_head/tail은 기본 40/20 그대로
        resp = _call(_lines(45), data_dir=data_dir)
        assert resp is None, resp



def test_real_tool_response_object_is_trimmed_in_same_shape():
    """실제 Claude Code는 tool_response에 결과 객체(stdout·stderr·interrupted·isImage)를
    넘긴다. 0.3.22까지는 문자열만 받아 실사용에서 한 번도 줄이지 못했다(2026-12-22 실측)."""
    obj = {"stdout": _lines(500), "stderr": "warn", "interrupted": False,
           "isImage": False, "noOutputExpected": False}
    with tempfile.TemporaryDirectory() as data_dir:
        resp = _call(obj, field="tool_response", data_dir=data_dir)
        assert resp is not None, "실제 모양 입력을 줄이지 않음"
        out = resp["hookSpecificOutput"]["updatedToolOutput"]
        assert isinstance(out, dict), out
        assert set(out) == set(obj), out.keys()
        assert out["stderr"] == "warn" and out["interrupted"] is False
        assert "전체 500줄" in out["stdout"] and len(out["stdout"]) < len(obj["stdout"])
        logs = os.listdir(os.path.join(data_dir, "token_savings"))
        assert logs, "절감 기록 없음"


def test_real_tool_response_object_short_passes_through():
    obj = {"stdout": _lines(10), "stderr": "", "interrupted": False, "isImage": False}
    assert _call(obj, field="tool_response") is None

def main():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for t in tests:
        try:
            t()
            print(f"PASS {t.__name__}")
        except AssertionError as e:
            failed += 1
            print(f"FAIL {t.__name__}: {e}")
        except Exception as e:
            failed += 1
            print(f"ERROR {t.__name__}: {e}")
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
