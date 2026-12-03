# core/scenario.py 테스트 (MOCK_LLM=1, 실제 Gemini는 부르지 않는다)
import copy
import json

import pytest

import core.scenario as sc
from core.llm import LLMError, _MOCK_SCENARIO

INPUTS = {
    "disaster": "산불",
    "minutes": 60,
    "agencies": ["소방서", "경찰서"],
    "issues": [],
    "issue_text": "",
}


def test_모의_시나리오는_필수조건을_모두_갖춘다():
    assert sc.validate_scenario(_MOCK_SCENARIO) == []


def test_빠진_항목을_찾아낸다():
    s = copy.deepcopy(_MOCK_SCENARIO)
    del s["weather"]["wind_speed_ms"]
    s["weather"]["humidity_pct"] = "건조"  # 숫자가 아님
    s["roads"] = ""
    missing = sc.validate_scenario(s)
    assert "풍속" in missing and "습도" in missing and "도로·진입로 상황" in missing


def test_모의모드에서_시나리오_생성(monkeypatch):
    monkeypatch.setenv("MOCK_LLM", "1")
    data, missing = sc.generate_scenario(INPUTS)
    assert missing == [] and data["weather"]["wind_speed_ms"] == 8


def test_빠지면_한번_다시_만든다(monkeypatch):
    bad = copy.deepcopy(_MOCK_SCENARIO)
    del bad["roads"]
    answers = [json.dumps(bad, ensure_ascii=False), json.dumps(_MOCK_SCENARIO, ensure_ascii=False)]
    calls = []

    def fake(system, user, **kw):
        calls.append(user)
        return answers[len(calls) - 1]

    monkeypatch.setattr(sc, "call_llm", fake)
    data, missing = sc.generate_scenario(INPUTS)
    assert len(calls) == 2 and missing == []
    assert "도로·진입로 상황" in calls[1]  # 다시 요청에 빠진 항목이 들어간다


def test_두번_다_빠지면_빠진_목록을_돌려준다(monkeypatch):
    bad = copy.deepcopy(_MOCK_SCENARIO)
    del bad["roads"]
    monkeypatch.setattr(sc, "call_llm", lambda *a, **k: json.dumps(bad, ensure_ascii=False))
    data, missing = sc.generate_scenario(INPUTS)
    assert missing == ["도로·진입로 상황"]


def test_JSON이_아니면_오류(monkeypatch):
    monkeypatch.setattr(sc, "call_llm", lambda *a, **k: "이건 JSON이 아님")
    with pytest.raises(LLMError):
        sc.generate_scenario(INPUTS)


def test_map_항목이_유지된다(monkeypatch):
    monkeypatch.setenv("MOCK_LLM", "1")
    data, missing = sc.generate_scenario(INPUTS)
    assert missing == []
    m = data["map"]
    for key in ["ignition", "fire_area", "wind", "spread", "villages", "facilities", "roads", "staging"]:
        assert key in m
    # 북서풍(315)이면 남동쪽(135)으로 번진다. 마을 이름과 주민 수는 본문과 같다
    assert m["wind"]["direction_deg"] == 315 and m["spread"]["direction_deg"] == 135
    assert m["villages"][0]["name"] == data["villages"][0]["name"]
    assert m["villages"][0]["residents"] == data["villages"][0]["residents"]


def test_map이_없어도_다시_만들지_않는다(monkeypatch):
    s = copy.deepcopy(_MOCK_SCENARIO)
    del s["map"]
    calls = []

    def fake(*a, **k):
        calls.append(1)
        return json.dumps(s, ensure_ascii=False)

    monkeypatch.setattr(sc, "call_llm", fake)
    data, missing = sc.generate_scenario(INPUTS)
    assert len(calls) == 1 and missing == [] and data["map"] is None


def test_축척_막대_길이():
    from core.mapview import scale_bar_length

    assert scale_bar_length(45) == 1000  # 1000m = 약 22칸
    assert scale_bar_length(10) == 200
