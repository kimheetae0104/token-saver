"""앱·다른 세션·훅이 사용자 차례에 끼워 넣는 글인지 가린다. 사용자가 쓴 글이 아니라 코칭하면 안 된다.

2026-12-02 실측: 7일 대화 기록에서 습관 코칭 1861번 중 1587번(85%)이 이런 글에 붙었다.
"배경 설명 과다"는 1533번 중 1450번(95%). 목록은 그 기록에서 실제로 나온 머리말이다.
"""
import re

APP_INJECTED = re.compile(
    r"\s*(<(task-notification|side-sessions-event|ci-monitor-event|system-reminder)\b"
    r"|Another Claude session sent|Stop hook feedback:|\[Image: source:|\[Earlier usage-limit notes"
    r"|Background \(from the session)")


def is_app_injected(prompt: str) -> bool:
    return APP_INJECTED.match(prompt) is not None
