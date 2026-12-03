# core/llm.py 테스트 (실제 Gemini는 부르지 않는다)
# 실행: .\.venv\Scripts\python.exe -m pytest
import json

import pytest

from core.llm import LLMError, call_llm


def test_모의모드_시나리오_응답(monkeypatch):
    monkeypatch.setenv("MOCK_LLM", "1")
    text = call_llm("시스템", "사용자", json_mode=True, mock_kind="scenario")
    data = json.loads(text)  # JSON으로 읽혀야 한다
    for key in ["occurred_at", "location", "weather", "spread", "villages", "roads", "resources"]:
        assert key in data


def test_모의모드_피드백_응답(monkeypatch):
    monkeypatch.setenv("MOCK_LLM", "1")
    data = json.loads(call_llm("시스템", "사용자", json_mode=True, mock_kind="feedback"))
    assert len(data["missed_points"]) == 3
    assert "discussion_questions" in data and data["items"]


def test_모의모드_종류가_다르면_응답도_다르다(monkeypatch):
    monkeypatch.setenv("MOCK_LLM", "1")
    a = call_llm("s", "u", mock_kind="scenario")
    b = call_llm("s", "u", mock_kind="feedback")
    assert a != b


def test_키가_없으면_한국어_오류(monkeypatch):
    # 키가 없으면 인터넷 호출 전에 멈추므로 실제 API는 부르지 않는다
    monkeypatch.setenv("MOCK_LLM", "0")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(LLMError) as err:
        call_llm("s", "u")
    assert "GEMINI_API_KEY" in str(err.value)
