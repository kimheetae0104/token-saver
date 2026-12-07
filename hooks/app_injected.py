"""앱·다른 세션·훅이 사용자 차례에 끼워 넣는 글인지 가린다. 사용자가 쓴 글이 아니라 코칭하면 안 된다.

2026-12-02 실측: 7일 대화 기록에서 습관 코칭 1861번 중 1587번(85%)이 이런 글에 붙었다.
"배경 설명 과다"는 1533번 중 1450번(95%). 목록은 그 기록에서 실제로 나온 머리말이다.
2026-12-07: 보조 에이전트 보고는 대화 기록엔 "Another Claude session sent ..."로 남지만 훅이 받는
prompt는 그 머리말 없이 `<agent-message from=...>`로 시작한다(훅 입력을 직접 기록해 확인).
그래서 기록만 보고 만든 목록이 이것을 놓쳐 12-06 뒤에도 헛발동 40건 중 30건이 여기서 났다.
같은 날 14일 기록을 훅이 받은 글(작업 도중 끼어든 글은 queued_command의 prompt) 기준으로 다시 재서
다른 세션 메시지(<cross-session-message>), 예약 작업 지시(<scheduled-task>), 사용자가 !로 돌린 셸 명령
(<bash-input>와 그 출력)도 더했다. 사람이 쓴 요청이 아니라 코칭할 것이 없다.
"""
import re

APP_INJECTED = re.compile(
    r"\s*(<(task-notification|side-sessions-event|ci-monitor-event|system-reminder|agent-message|cross-session-message|scheduled-task|bash-input|bash-stdout|bash-stderr)\b"
    r"|Another Claude session sent|Stop hook feedback:|\[Image: source:|\[Earlier usage-limit notes"
    r"|Background \(from the session|\[Subagent hand-back\])")


def is_app_injected(prompt: str) -> bool:
    return APP_INJECTED.match(prompt) is not None
