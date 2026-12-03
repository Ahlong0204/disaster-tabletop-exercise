# core/feedback.py 테스트 (MOCK_LLM=1 또는 가짜 응답, 실제 Gemini는 부르지 않는다)
import json

import pytest

import core.feedback as fb
from core.criteria import load_criteria
from core.llm import LLMError, _MOCK_SCENARIO

INPUTS = {"disaster": "산불", "minutes": 60, "agencies": ["소방서"], "issues": [], "issue_text": ""}
ITEMS = {c["id"]: c for c in load_criteria("산불")["checklist"]}


def test_단계_판정_규칙():
    w01 = ITEMS["W01"]  # 요소 4개 이상 + 대안
    assert fb.compute_level(w01, set()) == 1
    assert fb.compute_level(w01, {"W01-E1"}) == 1
    assert fb.compute_level(w01, {"W01-E1", "W01-E2"}) == 2
    # 요소가 충분해도 대안이 없으면 2단계
    assert fb.compute_level(w01, {"W01-E1", "W01-E2", "W01-E3", "W01-E4"}) == 2
    assert fb.compute_level(w01, {"W01-E1", "W01-E2", "W01-E3", "W01-E4", "W01-E5"}) == 3


def test_대안이_필요없는_항목과_선택요소():
    w07 = ITEMS["W07"]  # 대안 불필요
    assert fb.compute_level(w07, {"W07-E1", "W07-E2", "W07-E3", "W07-E4"}) == 3
    w08 = ITEMS["W08"]  # 선택 요소(E6)는 개수에 넣지 않는다
    assert fb.compute_level(w08, {"W08-E1", "W08-E2", "W08-E3", "W08-E5", "W08-E6"}) == 2
    assert fb.compute_level(w08, {"W08-E1", "W08-E2", "W08-E3", "W08-E4", "W08-E5"}) == 3


def test_구체성_요소가_없는_항목은_단계가_없다():
    assert fb.compute_level(ITEMS["W02"], {"x"}) is None


def test_모의모드_피드백(monkeypatch):
    monkeypatch.setenv("MOCK_LLM", "1")
    res = fb.generate_feedback(
        INPUTS, _MOCK_SCENARIO, "소방서", {"W01": "주민에게 알린다", "W07": "풍향을 보고 판단"}
    )
    by_id = {r["id"]: r for r in res["items"]}
    assert by_id["W01"]["level"] == 2 and by_id["W07"]["level"] == 3
    assert by_id["W03"]["answered"] is False  # 쓰지 않은 항목은 평가하지 않는다
    assert len(res["missed_points"]) == 3
    assert "판단하지 않았습니다" in res["role_check"]
    assert by_id["W01"]["legal_basis"] == "법령 근거 미확정"
    assert "전파 주체" in by_id["W01"]["missing"]


def test_쓴_내용이_없으면_오류(monkeypatch):
    monkeypatch.setenv("MOCK_LLM", "1")
    with pytest.raises(LLMError):
        fb.generate_feedback(INPUTS, _MOCK_SCENARIO, "소방서", {"W01": "  "})


def test_AI가_엉뚱한_요소_id를_주면_무시한다(monkeypatch):
    fake = {"items": [{"id": "W01", "met_elements": ["W01-E1", "가짜"], "comment": "ok"}],
            "missed_points": [], "discussion_questions": []}
    monkeypatch.setattr(fb, "call_llm", lambda *a, **k: json.dumps(fake, ensure_ascii=False))
    res = fb.generate_feedback(INPUTS, _MOCK_SCENARIO, "소방서", {"W01": "글"})
    row = res["items"][0]
    assert row["met"] == ["전파 대상"] and row["level"] == 1
    assert len(row["follow_up_questions"]) >= 2  # 부족하면 요소 질문으로 채운다
    assert len(res["missed_points"]) == 3  # 부족하면 빠진 요소로 채운다


def test_JSON이_아니면_오류(monkeypatch):
    monkeypatch.setattr(fb, "call_llm", lambda *a, **k: "JSON 아님")
    with pytest.raises(LLMError):
        fb.generate_feedback(INPUTS, _MOCK_SCENARIO, "소방서", {"W01": "글"})


def test_장소만_쓰면_충족이고_경로는_보완사항(monkeypatch):
    met = ["W03-E1", "W03-E2", "W03-E3", "W03-E4", "W03-E5", "W03-E6"]  # 경로(W03-E7)만 없음
    fake = {"items": [{"id": "W03", "met_elements": met}]}
    monkeypatch.setattr(fb, "call_llm", lambda *a, **k: json.dumps(fake, ensure_ascii=False))
    res = fb.generate_feedback(INPUTS, _MOCK_SCENARIO, "소방서", {"W03": "글"})
    row = {r["id"]: r for r in res["items"]}["W03"]
    assert row["level"] == 3 and "대피 경로" not in row["missing"]
    assert res["extra_points"] == ["[대피] 대피 경로: 어느 길로 대피합니까?"]

    fake["items"][0]["met_elements"] = met + ["W03-E7"]  # 경로까지 쓰면 보완 사항 없음
    res = fb.generate_feedback(INPUTS, _MOCK_SCENARIO, "소방서", {"W03": "글"})
    assert res["extra_points"] == []


def test_항목_평가가_빠지면_한번_더_묻는다(monkeypatch):
    answers = [{"items": []}, {"items": [{"id": "W01", "met_elements": ["W01-E1"]}]}]
    calls = []

    def fake(*a, **k):
        calls.append(1)
        return json.dumps(answers[len(calls) - 1])

    monkeypatch.setattr(fb, "call_llm", fake)
    res = fb.generate_feedback(INPUTS, _MOCK_SCENARIO, "소방서", {"W01": "글"})
    assert len(calls) == 2
    assert res["items"][0]["met"] == ["전파 대상"]


def test_번호에_이름이_붙어_와도_알아본다(monkeypatch):
    fake = {"items": [{"id": "W01 상황 전파", "met_elements": ["W01-E1", "W01-E2"]}]}
    monkeypatch.setattr(fb, "call_llm", lambda *a, **k: json.dumps(fake, ensure_ascii=False))
    res = fb.generate_feedback(INPUTS, _MOCK_SCENARIO, "소방서", {"W01": "글"})
    assert res["items"][0]["level"] == 2
