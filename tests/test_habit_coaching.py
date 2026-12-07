"""hooks/habit_coaching.py 검증 — UserPromptSubmit 채팅 습관 코칭(연결어 과다·회고+재확인
결합·방향전환·긴 배경설명·짧은 재확인·명령 앞 긴 사유, 6개 패턴 중 첫 매치만 1줄 출력).
이 repo의 다른 5개 훅과 달리 킬스위치/config.json 오버라이드가 없다 — 순수 advisory,
전용 테스트가 지금까지 없었던 유일한 훅(2026-08-10 라운드3에서 발견해 추가).
pytest 없음, stdlib assert + PASS/FAIL 러너(레포 컨벤션). 실행: python3 tests/test_habit_coaching.py
"""
import json
import os
import subprocess
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOOK = os.path.join(REPO, "hooks", "habit_coaching.py")


def _call(prompt):
    """systemMessage 텍스트만 반환 — 패턴 매칭 자체를 검증하는 기존 테스트들은 이 텍스트만
    보면 되므로 그대로 재사용 가능(2026-08-10: JSON 출력으로 바뀌며 파싱 계층만 추가)."""
    raw = _call_raw(prompt)
    if not raw:
        return ""
    return json.loads(raw)["systemMessage"]


def _call_raw(prompt, entrypoint="cli"):
    env = dict(os.environ, CLAUDE_CODE_ENTRYPOINT=entrypoint)
    proc = subprocess.run([sys.executable, HOOK], input=json.dumps({"prompt": prompt}),
                          capture_output=True, text=True, env=env, timeout=10)
    assert proc.returncode == 0, f"hook exited {proc.returncode}, stderr={proc.stderr!r}"
    return proc.stdout.strip()


def test_noninteractive_entrypoint_is_silent():
    """예약 실행(sdk-cli)·Agent SDK(sdk-py)에서는 받을 사람이 없으니 코칭하지 않는다(실험24)."""
    long_prompt = "그리고 또한 그런데 근데 그래서 " + "가" * 400
    assert _call_raw(long_prompt, entrypoint="cli")
    assert _call_raw(long_prompt, entrypoint="claude-desktop")
    assert _call_raw(long_prompt, entrypoint="sdk-cli") == ""
    assert _call_raw(long_prompt, entrypoint="sdk-py") == ""


def test_system_event_is_not_coached():
    """앱이 끼워 넣은 백그라운드 작업 알림은 사용자 글이 아니라 코칭하지 않는다(2026-12-02 실측 오탐)."""
    note = ("<task-notification>\n<task-id>b1</task-id>\n<status>failed</status>\n"
            "<summary>Background command \"서버 켜기\" failed with exit code 1</summary>\n"
            + "<output-file>/private/tmp/" + "x" * 300 + "</output-file>\n</task-notification>")
    assert _call(note) == ""
    assert _call("<side-sessions-event>" + "가" * 400) == ""
    for head in ("Another Claude session sent a message while you were working:\n",
                 "<system-reminder>\nThe session ", "Stop hook feedback:\n", "[Image: source: /tmp/a.png]\n",
                 # 2026-12-07 실측: 보조 에이전트 보고는 대화 기록엔 "Another Claude session sent"로 남지만
                 # 훅에는 그 머리말 없이 <agent-message ...>로 들어온다. 12-06 뒤 헛발동 40건 중 30건.
                 '<agent-message from="a73e48281bbf1346b">\n[Subagent hand-back] The text below ',
                 "[Subagent hand-back] The text below is the final report ",
                 # 2026-12-07 실측(14일): 다른 세션 메시지 39번, 예약 작업 지시 16번, ! 셸 명령 171번에 코칭이 붙었다.
                 '<cross-session-message from="local_x">\n', '<scheduled-task name="daily">\n',
                 "<bash-input>cd ~/Work && ls</bash-input>"):
        assert _call(head + "그리고 또한 그런데 근데 그래서 " + "가" * 400) == "", head
    assert "배경 설명" in _call("가" * 400)  # 사람이 쓴 긴 글은 여전히 잡는다


def test_clean_specific_request_stays_silent():
    out = _call("이 함수 리팩터해줘, 테스트 통과가 완료 기준")
    assert out == "", out


def test_empty_prompt_is_noop():
    out = _call("")
    assert out == "", out


def test_pattern1_excess_connectors_flagged():
    out = _call("이거 하고 그리고 저거 하고 또한 이것도 하고 그런데 잠깐 근데 이건 왜 그래서 다시")
    assert "연결어" in out, out


def test_pattern1_three_connectors_stays_silent():
    """임계값은 '4개 초과'(> 3) — 정확히 3개는 안 걸려야 한다."""
    out = _call("이거 하고 그리고 저거 하고 또한 이것도 하고 그런데 확인해줘")
    assert out == "", out


def test_pattern2_retro_plus_recheck_combo_flagged():
    out = _call("어제 그거 확인해줘 맞나요")
    assert "회고" in out, out


def test_pattern2_retro_alone_without_recheck_stays_silent():
    out = _call("어제 작업한 내용 이어서 해줘")
    assert out == "", out


def test_pattern3_pivot_flagged():
    out = _call("대신에 다른 방식으로 해줘")
    assert "방향전환" in out, out


def test_pattern4_long_background_flagged():
    out = _call("x" * 301)
    assert "배경 설명 과다" in out, out


def test_pattern4_just_under_threshold_stays_silent():
    out = _call("x" * 300)
    assert out == "", out


def test_pattern5_short_recheck_flagged():
    out = _call("이거 맞나요")
    assert "재확인" in out, out


def test_pattern5_long_recheck_stays_silent():
    """재확인 신호가 있어도 15단어↑면 이미 맥락이 충분하다고 보고 침묵."""
    out = _call("맞나요 " + "설명 " * 20)
    assert out == "", out


def test_pattern6_long_reason_before_command_flagged():
    out = _call("왜냐하면 " + "배경설명 " * 30 + "만들어줘")
    assert "요청 전 배경" in out, out


def test_pattern6_short_reason_before_command_stays_silent():
    out = _call("왜냐하면 급해서 만들어줘")
    assert out == "", out


def test_only_first_matching_pattern_reported():
    """여러 패턴이 동시에 걸려도 한 줄만 출력(패턴1이 먼저 체크되므로 우선)."""
    out = _call(
        "어제 그리고 또한 그런데 근데 그래서 확인해줘 맞나요"  # 연결어 4개↑ AND 회고+재확인 둘 다 해당
    )
    assert out.count("\n") == 0
    assert "연결어" in out, out


def test_output_is_json_with_system_message_and_context():
    """2026-08-10 변경 핵심 검증: 이 훅의 존재 이유(사용자 코칭)가 실제로 성립하려면
    systemMessage(사용자 화면 직접 렌더링, 공식 hooks 스키마)가 있어야 한다 — plain
    stdout 시절엔 어시스턴트 컨텍스트에만 들어가고 사용자에게는 절대 안 보였다."""
    raw = _call_raw("어제 그거 확인해줘 맞나요")
    out = json.loads(raw)
    assert out["systemMessage"], out
    assert out["hookSpecificOutput"]["hookEventName"] == "UserPromptSubmit"
    assert out["hookSpecificOutput"]["additionalContext"] == out["systemMessage"]


def test_malformed_stdin_fails_open():
    proc = subprocess.run([sys.executable, HOOK], input="not json{{{",
                          capture_output=True, text=True, timeout=10)
    assert proc.returncode == 0
    assert proc.stdout.strip() == ""


def test_missing_prompt_key_fails_open():
    proc = subprocess.run([sys.executable, HOOK], input="{}",
                          capture_output=True, text=True, timeout=10)
    assert proc.returncode == 0
    assert proc.stdout.strip() == ""


def test_non_string_prompt_fails_open():
    proc = subprocess.run([sys.executable, HOOK], input=json.dumps({"prompt": 5}),
                          capture_output=True, text=True, timeout=10)
    assert proc.returncode == 0
    assert proc.stdout.strip() == ""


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
