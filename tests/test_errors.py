# 오류 처리 테스트: 가짜 Gemini를 써서 오류를 흉내 낸다 (실제 API는 부르지 않는다)
import json
from types import SimpleNamespace

import pytest
from google import genai
from google.genai import errors

try:  # google-genai 가 쓰는 통신 도구
    import httpx2 as httpx
except ImportError:
    import httpx

import core.feedback as fb
import core.llm as llm
import core.scenario as sc
from core.llm import LLMError, _MOCK_SCENARIO, call_llm

SECRET = "test-key-do-not-show"


def _api_error(code, message="원문 오류"):
    cls = errors.ClientError if code < 500 else errors.ServerError
    return cls(code, {"error": {"code": code, "message": message + " " + SECRET}})


def _fake_gemini(monkeypatch, answers):
    """answers 를 순서대로 돌려주는 가짜 Gemini (오류 객체는 던진다). 호출 기록을 돌려준다."""
    log = {"calls": [], "sleeps": [], "client": None}

    class FakeClient:
        def __init__(self, **kwargs):
            log["client"] = kwargs
            self.models = self

        def generate_content(self, **kwargs):
            log["calls"].append(kwargs)
            answer = answers[min(len(log["calls"]), len(answers)) - 1]
            if isinstance(answer, Exception):
                raise answer
            return SimpleNamespace(text=answer)

    monkeypatch.setenv("MOCK_LLM", "0")
    monkeypatch.setenv("GEMINI_API_KEY", SECRET)
    monkeypatch.setenv("GEMINI_MODEL", "test-model")
    monkeypatch.setattr(genai, "Client", FakeClient)
    monkeypatch.setattr(llm.time, "sleep", log["sleeps"].append)  # 실제로 기다리지 않는다
    return log


@pytest.mark.parametrize(
    "error, expected",
    [
        (httpx.TimeoutException("x"), "안에 오지 않았습니다"),
        (httpx.ConnectError("x"), "연결하지 못했습니다"),
        (_api_error(400, "API key not valid."), "키가 올바르지 않습니다"),
        (_api_error(400), "요청을 받지 않았습니다"),
        (_api_error(401), "키가 올바르지 않습니다"),
        (_api_error(403), "권한이 없습니다"),
        (_api_error(404), "모델을 찾을 수 없습니다"),
        (_api_error(429), "잠시 후 다시 시도해 주세요(무료 호출 한도 초과)"),
        (_api_error(503), "혼잡합니다"),
        (_api_error(504), "시간 안에 오지 않았습니다"),
        (ValueError(SECRET), "예상하지 못한 문제"),
    ],
)
def test_오류마다_한국어_안내(monkeypatch, error, expected):
    _fake_gemini(monkeypatch, [error])
    with pytest.raises(LLMError) as err:
        call_llm("s", "u")
    assert expected in str(err.value)
    assert SECRET not in str(err.value)  # 키가 안내 문구에 섞이면 안 된다
    assert err.value.__suppress_context__  # 원문 오류가 로그에 딸려 나오지 않는다


def test_429는_5초_뒤_한번만_다시(monkeypatch):
    log = _fake_gemini(monkeypatch, [_api_error(429), "성공"])
    assert call_llm("s", "u") == "성공"
    assert len(log["calls"]) == 2 and log["sleeps"] == [5]

    log = _fake_gemini(monkeypatch, [_api_error(429)])
    with pytest.raises(LLMError):
        call_llm("s", "u")
    assert len(log["calls"]) == 2 and log["sleeps"] == [5]


def test_503도_한번_다시_시도하고_번호를_알려준다(monkeypatch):
    log = _fake_gemini(monkeypatch, [_api_error(503), "성공"])
    assert call_llm("s", "u") == "성공" and log["sleeps"] == [5]

    log = _fake_gemini(monkeypatch, [_api_error(503)])
    with pytest.raises(LLMError) as err:
        call_llm("s", "u")
    assert "(오류 번호 503)" in str(err.value) and len(log["calls"]) == 2


def test_500은_다시_시도하지_않는다(monkeypatch):
    log = _fake_gemini(monkeypatch, [_api_error(500)])
    with pytest.raises(LLMError) as err:
        call_llm("s", "u")
    assert "(오류 번호 500)" in str(err.value)
    assert len(log["calls"]) == 1 and log["sleeps"] == []


def test_설정이_SDK에_전달된다(monkeypatch):
    log = _fake_gemini(monkeypatch, ['{"a": 1}'])
    call_llm("시스템글", "사용자글", json_mode=True)
    sent = log["calls"][0]
    assert sent["model"] == "test-model" and sent["contents"] == "사용자글"
    assert sent["config"].system_instruction == "시스템글"
    assert sent["config"].response_mime_type == "application/json"
    assert log["client"]["http_options"].timeout == 120000


def test_JSON이_깨지면_한번_더_묻고_안되면_안내(monkeypatch):
    _fake_gemini(monkeypatch, ["깨진 답", '{"a": 1}'])
    assert call_llm("s", "u", json_mode=True) == '{"a": 1}'
    log = _fake_gemini(monkeypatch, ["깨진 답"])
    with pytest.raises(LLMError) as err:
        call_llm("s", "u", json_mode=True)
    assert "JSON" in str(err.value) and len(log["calls"]) == 2


def test_키_자리에_한글이_있으면_안내(monkeypatch):
    monkeypatch.setenv("MOCK_LLM", "0")
    monkeypatch.setenv("GEMINI_API_KEY", "여기에키")
    monkeypatch.setenv("GEMINI_MODEL", "test-model")
    with pytest.raises(LLMError):
        call_llm("s", "u")


def test_시나리오_모양이_어긋나도_정해진_모양으로(monkeypatch):
    bad = dict(_MOCK_SCENARIO, weather="맑음", villages=["마을"], timeline=[1], key_issues="대피")
    monkeypatch.setattr(sc, "call_llm", lambda *a, **k: json.dumps(bad, ensure_ascii=False))
    inputs = {"disaster": "산불", "minutes": 60, "agencies": ["소방서"], "issues": [], "issue_text": ""}
    data, missing = sc.generate_scenario(inputs)
    assert data["weather"]["wind_direction"] == "-"
    assert data["villages"] == [] and data["timeline"] == []
    assert data["key_issues"] == ["대피"]
    assert missing  # 빠진 조건 안내는 그대로 나온다


@pytest.mark.parametrize("items", [None, "x", [], [{"id": ["W01"]}]])
def test_항목별_평가가_없으면_오류(monkeypatch, items):
    monkeypatch.setattr(fb, "call_llm", lambda *a, **k: json.dumps({"items": items}))
    inputs = {"disaster": "산불"}
    with pytest.raises(LLMError):
        fb.generate_feedback(inputs, _MOCK_SCENARIO, "소방서", {"W01": "글"})
