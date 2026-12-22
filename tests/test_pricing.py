"""measure.py 단가 — 공식 pricing(https://platform.claude.com/docs/en/about-claude/pricing,
2026-12-22 확인)과 맞는지. 0.3.22까지는 등급(opus/sonnet/haiku/fable) 하나에 단가 하나,
캐시 읽기 0.1배 고정이라 Opus 5.5 세션 비용을 약 1.6배, Haiku 5.5는 10배 부풀렸다."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import measure  # noqa: E402


def _close(a, b):
    return abs(a - b) < 1e-9


def test_model_key_parses_ids():
    assert measure._model_key("claude-opus-5-5") == ("opus", 5, 5)
    assert measure._model_key("us.anthropic.claude-sonnet-5-6[1m]") == ("sonnet", 5, 6)
    assert measure._model_key("claude-opus-4-20250514") == ("opus", 4, 0)
    assert measure._model_key("claude-opus-4-1-20250805") == ("opus", 4, 1)
    assert measure._model_key("claude-sonnet-5-20260101") == ("sonnet", 5, 0)
    assert measure._model_key("claude-mythos-5-2") == ("fable", 5, 2)
    assert measure._model_key("<synthetic>") is None


def test_current_lineup_prices():
    assert measure.price_of("claude-fable-5-2") == (8.0, 0.025)
    assert measure.price_of("claude-opus-5-6") == (4.0, 0.05)
    assert measure.price_of("claude-opus-5-5") == (4.0, 0.05)
    assert measure.price_of("claude-sonnet-5-6") == (2.0, 0.05)
    assert measure.price_of("claude-haiku-5-5") == (0.10, 0.1)
    assert measure.price_of("claude-opus-4-7") == (5.0, 0.1)
    assert measure.price_of("claude-haiku-4-5-20251001") == (1.0, 0.1)


def test_unknown_version_falls_back_to_family_latest():
    assert measure.price_of("claude-opus-9-9") == (4.0, 0.05)
    assert measure.price_of("weird-model") == (measure.DEFAULT_BASE, 0.05)


def test_haiku_55_long_prompt_price():
    assert measure.price_of("claude-haiku-5-5", 100_000) == (0.10, 0.1)
    assert measure.price_of("claude-haiku-5-5", 100_001) == (0.50, 0.1)


def test_record_cost_opus_55_matches_official_table():
    # 공식 표: Opus 5.5 입력 $4, 1h 쓰기 $8, 캐시 읽기 $0.20, 출력 $20 (/MTok)
    u = {"input_tokens": 1_000_000, "cache_read_input_tokens": 1_000_000,
         "output_tokens": 1_000_000,
         "cache_creation": {"ephemeral_1h_input_tokens": 1_000_000}}
    assert _close(measure.record_cost(u, "claude-opus-5-5"), 4 + 8 + 0.20 + 20)


def test_record_cost_haiku_55_long_prompt():
    # 프롬프트 15만 토큰 → 요청 전체가 $0.50 단가: 읽기 0.05, 출력 2.50 (/MTok)
    u = {"input_tokens": 0, "cache_read_input_tokens": 150_000, "output_tokens": 1_000}
    expected = 150_000 * 0.50 * 0.1 / 1e6 + 1_000 * 0.50 * 5 / 1e6
    assert _close(measure.record_cost(u, "claude-haiku-5-5"), expected)


def test_tier_of_maps_mythos_to_fable():
    assert measure.tier_of("claude-mythos-5-2") == "fable"
    assert measure.tier_of("claude-opus-5-5") == "opus"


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
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
