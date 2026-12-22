#!/usr/bin/env python3
"""PostToolUse hook (matcher: Grep) — 매치가 과도하게 많을 때(기본 100줄↑) 상위/하위 일부만
남기고 중간을 생략해 컨텍스트에 들어가는 토큰을 줄인다. read_guard(PreToolUse, 재독 차단)와
다른 능력을 쓴다 — PostToolUse는 도구 실행 자체를 막지 않고 결과만 `updatedToolOutput`으로
바꿔치기한다(공식 스키마: hookSpecificOutput.updatedToolOutput).

전체 매치 건수는 항상 그대로 알려준다 — "더 있다"는 신호를 숨기면 안 됨(정보 손실 최소화,
CLAUDE.md "필요한 추론은 자르지 마라" 원칙). 넓은 패턴으로 100건 넘게 쏟아지는 경우가
대상이고, 애초에 필요한 매치가 소수인 정상적인 grep은 건드리지 않는다.

LLM 호출 없음, 결정론(줄 수 세기·슬라이싱만). stdlib만 사용.
킬스위치: TOKEN_SAVER_DISABLE_GREP_TRIM=1 이면 무조건 원본 그대로.
fail-open: stdin 파싱 실패, tool_output 없음/문자열 아님 등 어떤 예외든 조용히 원본 유지.

DIY 설정(2026-08-09): config.json(config_store.py 참고)이 있으면 disabled·
match_threshold·keep_head·keep_tail을 오버라이드한다. read_guard.py와 동일한 이유로
env kill switch가 항상 config보다 우선.
"""
import json
import os
import sys
import tempfile
import time

MATCH_THRESHOLD = 100
KEEP_HEAD = 30
KEEP_TAIL = 10


def config_path():
    data_dir = os.environ.get("CLAUDE_PLUGIN_DATA")
    return os.path.join(data_dir, "config.json") if data_dir else os.path.join(
        tempfile.gettempdir(), "token-saver-config.json")


def load_config():
    try:
        with open(config_path(), "r") as f:
            return json.load(f).get("grep_trim", {})
    except Exception:
        return {}


def savings_log_dir():
    """read_guard.py와 동일한 규약(공유 모듈 없음 — hook은 각자 self-contained, 레포 기존
    스타일). measure.py가 세션별 합산 시 이 경로와 정확히 일치해야 한다."""
    data_dir = os.environ.get("CLAUDE_PLUGIN_DATA")
    d = os.path.join(data_dir, "token_savings") if data_dir else os.path.join(
        tempfile.gettempdir(), "token-saver-token-savings")
    os.makedirs(d, exist_ok=True)
    return d


def estimate_tokens(text):
    return max(1, len(text) // 4)


def log_savings(session_id, source, estimated_tokens):
    if not session_id:
        return
    try:
        path = os.path.join(savings_log_dir(), f"{session_id}.jsonl")
        with open(path, "a") as f:
            f.write(json.dumps({
                "source": source, "estimated_tokens": estimated_tokens, "ts": time.time(),
            }) + "\n")
    except Exception:
        pass

# 문서상 필드명이 tool_output으로 확인됐으나, 실제 배선에서 다를 가능성에 대비해
# 여러 후보를 순서대로 시도한다(방어적 — 하나도 안 맞으면 fail-open으로 원본 유지).
OUTPUT_FIELD_CANDIDATES = ("tool_output", "tool_response", "output")


def allow():
    sys.exit(0)


def rewrite(text):
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PostToolUse",
            "updatedToolOutput": text,
        }
    }))
    sys.exit(0)


def main():
    cfg = load_config()
    if os.environ.get("TOKEN_SAVER_DISABLE_GREP_TRIM") == "1" or cfg.get("disabled"):
        return allow()
    match_threshold = cfg.get("match_threshold", MATCH_THRESHOLD)
    keep_head = cfg.get("keep_head", KEEP_HEAD)
    keep_tail = cfg.get("keep_tail", KEEP_TAIL)

    try:
        payload = json.load(sys.stdin)
    except Exception:
        return allow()

    if payload.get("tool_name") != "Grep":
        return allow()

    tool_output = None
    for field in OUTPUT_FIELD_CANDIDATES:
        if field in payload:
            tool_output = payload[field]
            break

    # 실제 Claude Code는 tool_response를 도구 결과 객체로 넘긴다(2026-12-22 실측: 대화 기록의
    # grep 결과 객체에 "content" 키). 문자열만 받던 0.3.22까지는 실사용에서 한 번도 줄이지
    # 못했다(최근 14일 200줄 넘는 Bash 출력 434건, 절감 기록 0건). 객체면 "content"만 줄이고
    # 나머지 키는 그대로 둔 같은 모양으로 돌려준다(공식 hooks 문서: updatedToolOutput은 도구
    # 출력 모양과 맞아야 함).
    container = None
    if isinstance(tool_output, dict) and isinstance(tool_output.get("content"), str):
        container = tool_output
        tool_output = tool_output["content"]

    if not isinstance(tool_output, str):
        return allow()

    lines = tool_output.split("\n")
    total = len(lines)
    if total <= match_threshold:
        return allow()

    # keep_head/keep_tail은 config.json으로 match_threshold와 별개로 재설정 가능하다
    # (config_store.py는 셋 사이에 교차검증을 두지 않음). match_threshold를 head+tail
    # 합보다 작게 낮추면(실측: threshold=20, head/tail 기본값 30/10 그대로) 클램프 없이는
    # head·tail 슬라이스가 겹쳐 같은 줄이 두 번 출력되고 omitted가 음수로 찍히는 채,
    # 결과물이 원본보다 더 커지는 역설이 생긴다(트림의 목적과 정반대). head를 total로,
    # tail을 "남은 나머지"로 클램프해 항상 head+tail <= total을 보장한다.
    keep_head = max(0, min(keep_head, total))
    keep_tail = max(0, min(keep_tail, total - keep_head))
    if total - keep_head - keep_tail <= 0:
        # 클램프 후에도 생략할 게 없으면(head+tail==total) 트림해도 아무것도 안 줄고
        # 안내 문구 한 줄만 더 붙어 오히려 원본보다 커진다 — 그럴 땐 원본 그대로 허용.
        return allow()

    head = lines[:keep_head]
    tail = lines[-keep_tail:] if keep_tail else []
    omitted = total - len(head) - len(tail)
    note = f"... (중간 {omitted}건 생략, 전체 {total}건 매치 — 패턴을 좁히거나 파일 glob을 추가하세요) ..."
    omitted_lines = lines[keep_head: total - keep_tail if keep_tail else total]
    log_savings(payload.get("session_id"), "grep_trim",
                estimate_tokens("\n".join(omitted_lines)))
    trimmed = "\n".join(head + [note] + tail)
    if container is not None:
        return rewrite(dict(container, content=trimmed))
    return rewrite(trimmed)


if __name__ == "__main__":
    main()
