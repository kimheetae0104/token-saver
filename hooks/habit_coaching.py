#!/usr/bin/env python3
"""UserPromptSubmit hook: 사용자 채팅 습관에서 토큰 낭비 패턴 감지.
장황, 방향전환, 불필요한 재확인 등을 한 줄 피드백으로 제시.

2026-08-10: 이 훅은 "사용자"의 습관을 코칭하는 게 목적인데, 기존엔 plain stdout만
출력했다 — UserPromptSubmit hook의 plain stdout은 공식 문서상 시스템 리마인더로
감싸져 어시스턴트 컨텍스트에만 들어가고 사용자 화면엔 안 뜬다(measure.py의
check_line()과 같은 문제, HANDOFF.md 10차 근본 설계 오류). 즉 이 훅은 지금까지
사용자에게 실제로는 절대 도달하지 못하는 피드백을 만들고 있었다 — 목적 자체가
성립 안 하는 상태였음. top-level systemMessage(전체 이벤트 공통 필드, 사용자 화면에
직접 렌더링)로 전환해 실제로 사용자에게 보이게 한다.
"""
import json
import os
import re
import sys
import tempfile


def _config_path():
    data_dir = os.environ.get("CLAUDE_PLUGIN_DATA")
    return os.path.join(data_dir, "config.json") if data_dir else os.path.join(
        tempfile.gettempdir(), "token-saver-config.json")


def is_disabled():
    """킬스위치 env TOKEN_SAVER_DISABLE_HABIT_COACHING=1 또는 config.json의 habit_coaching.disabled. 읽기 실패·잘못된 형식은
    켜진 것으로 본다(fail-open, 다른 훅과 같은 관례)."""
    if os.environ.get("TOKEN_SAVER_DISABLE_HABIT_COACHING") == "1":
        return True
    try:
        with open(_config_path(), "r") as f:
            cfg = json.load(f).get("habit_coaching", {})
        return isinstance(cfg, dict) and cfg.get("disabled") is True
    except Exception:
        return False


def is_noninteractive():
    """예약 실행·SDK 호출(`claude -p`, Agent SDK)처럼 코칭을 받을 사람이 없는 실행인가.
    Claude Code가 자기 프로세스에 CLAUDE_CODE_ENTRYPOINT를 넣고 훅이 이를 물려받는다 —
    빈 환경에서 `claude -p`를 돌리면 훅이 "sdk-cli"를 받는 것을 2026-10-12 실측. 자동 실행
    프롬프트의 99.1%에서 이 훅이 발화하고 있었다(experiments/PROTOCOL.md 실험24)."""
    return os.environ.get("CLAUDE_CODE_ENTRYPOINT", "").startswith("sdk-")


# 앱이 사용자 차례에 끼워 넣는 알림(백그라운드 작업 끝남·다른 세션 보고·CI 감시)은 사용자가
# 쓴 글이 아니다. 길이 300자를 넘기 쉬워 "배경 설명 과다"로 사용자를 코칭하던 오탐(2026-12-02 실측).
SYSTEM_EVENT = re.compile(r"<(task-notification|side-sessions-event|ci-monitor-event)\b")


def main():
    if is_disabled() or is_noninteractive():
        return
    try:
        payload = json.load(sys.stdin)
    except Exception:
        return
    prompt = payload.get("prompt")
    if not isinstance(prompt, str):
        return
    prompt = prompt.strip()
    if not prompt or SYSTEM_EVENT.match(prompt):
        return

    feedback = None

    # 패턴 1: 과도한 연결어 → 장황 경향(구어체 축약형 포함)
    connectors = len(re.findall(r"(그리고|또한|그런데|근데|그래서|하지만|그렇지만|그래도|게다가|혹시)", prompt))
    if connectors > 3:
        feedback = "💬 연결어 4개↑ — 문장 분리나 핵심 선별로 간결화"

    # 패턴 2: 과거 회고형 배경 서두 + 재확인 요청 결합(전형적 낭비 패턴)
    retro = re.search(r"^(어제|저번에|아까|전에|이전에)", prompt) is not None
    recheck = re.search(r"(맞죠|맞나|맞나요|맞게|확인해\s?주|다시\s?확인|정확\s?한가|진짜)", prompt) is not None
    if not feedback and retro and recheck:
        feedback = "💬 과거 회고 서두+재확인 결합 — 배경 생략하고 '결과만' 요청하면 절감"

    # 패턴 3: 방향전환 — 진행 중이던 작업을 폐기하고 다른 접근으로 재지시
    # (교정 마커와 달리 "틀렸다"가 아니라 "그 방향 말고 이 방향으로"류 — 이미 진행된
    # 작업의 컨텍스트가 그대로 버려지는 패턴이라 별도로 감지)
    pivot = re.search(
        r"(대신에?\s|차라리|방향을?\s?바꿔|방향\s?전환|처음부터\s?다시|"
        r"다른\s?방식으로|다른\s?방향으로|그거\s?말고|그건\s?됐고|말고\s?다른)",
        prompt,
    ) is not None
    if not feedback and pivot:
        feedback = "🔀 방향전환 감지 — 착수 전 방향을 먼저 확정하면 진행 중이던 작업 폐기를 줄일 수 있음"

    # 패턴 4: 불필요한 긴 배경 설명(300자↑, 의존문 적음)
    if not feedback and len(prompt) > 300:
        feedback = "💬 배경 설명 과다(300자↑) — 핵심 요청만 앞에 두고 나머지는 참고로"

    # 패턴 5: 재확인 반복(짧은 요청)
    if not feedback and recheck:
        words = len(re.findall(r"\S+", prompt))
        if words < 15:
            feedback = "💭 짧은 재확인 — 이전 결과를 신뢰하고 다음으로 (확신 부족 = 컨텍스트 비용)"

    # 패턴 6: 명령 앞에 이유/배경이 너무 길면
    if not feedback and re.search(r"(왜냐하면|이유는|배경은)", prompt):
        cmd_match = re.search(r"(만들|구현|고쳐|하자)", prompt)
        before_cmd = prompt[: cmd_match.start()] if cmd_match else ""
        if len(before_cmd) > 150:
            feedback = "💬 요청 전 배경이 150자↑ — 핵심만 앞에, 나머지 요청 중 언급"

    if feedback:
        print(json.dumps({
            "systemMessage": feedback,
            "hookSpecificOutput": {
                "hookEventName": "UserPromptSubmit",
                "additionalContext": feedback,
            },
        }))


if __name__ == "__main__":
    main()
