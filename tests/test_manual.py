# core/manual.py 와 역할 표 관련 테스트 (MOCK_LLM=1 또는 가짜 응답, 실제 Gemini는 부르지 않는다)
import io
import json
from pathlib import Path

import pytest

import core.feedback as fb
import core.manual as mn
from core.llm import LLMError, _MOCK_SCENARIO
from core.prompts import build_feedback_prompt, build_scenario_prompt

ROOT = Path(__file__).resolve().parent.parent
INPUTS = {"disaster": "산불", "minutes": 60, "agencies": ["소방서"], "issues": [], "issue_text": ""}
ROLES = {"소방서": "인명 구조와 진화 지원", "경찰서": "교통 통제"}


def test_txt_utf8와_cp949_읽기():
    assert mn.extract_text("a.txt", "소방서 역할".encode("utf-8"))[0] == "소방서 역할"
    assert mn.extract_text("a.txt", "소방서 역할".encode("cp949"))[0] == "소방서 역할"


def test_샘플_매뉴얼_읽기():
    data = (ROOT / "samples" / "sample_manual.txt").read_bytes()
    text, truncated = mn.extract_text("sample_manual.txt", data)
    assert "기관별 역할" in text and truncated is False


def test_docx_문단과_표_읽기():
    from docx import Document

    doc = Document()
    doc.add_paragraph("가상 매뉴얼 문단")
    table = doc.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text = "소방서"
    table.rows[0].cells[1].text = "인명 구조"
    buf = io.BytesIO()
    doc.save(buf)
    text, _ = mn.extract_text("a.docx", buf.getvalue())
    assert "가상 매뉴얼 문단" in text and "소방서 | 인명 구조" in text


def test_글자가_없는_pdf는_오류():
    from pypdf import PdfWriter

    w = PdfWriter()
    w.add_blank_page(width=200, height=200)  # 스캔 이미지 PDF처럼 글자가 없는 파일
    buf = io.BytesIO()
    w.write(buf)
    with pytest.raises(mn.ManualError) as err:
        mn.extract_text("a.pdf", buf.getvalue())
    assert "글을 읽지 못했습니다" in str(err.value)


def test_분량_제한():
    text, truncated = mn.extract_text("a.txt", ("가" * 20000).encode("utf-8"))
    assert len(text) == mn.MAX_CHARS and truncated is True


def test_지원하지_않는_형식과_큰_파일():
    with pytest.raises(mn.ManualError):
        mn.extract_text("a.hwp", b"x")
    with pytest.raises(mn.ManualError):
        mn.extract_text("a.doc", b"x")
    with pytest.raises(mn.ManualError):
        mn.extract_text("a.txt", b"x" * (mn.MAX_BYTES + 1))


def test_모의_역할_추출(monkeypatch):
    monkeypatch.setenv("MOCK_LLM", "1")
    roles = mn.extract_roles("매뉴얼", ["소방서"])
    assert "소방서" in roles and "읍·면·동사무소" in roles


def test_역할_추출_결과가_이상하면_오류(monkeypatch):
    monkeypatch.setattr(mn, "call_llm", lambda *a, **k: "JSON 아님")
    with pytest.raises(LLMError):
        mn.extract_roles("매뉴얼", [])
    monkeypatch.setattr(mn, "call_llm", lambda *a, **k: json.dumps({"agencies": []}))
    with pytest.raises(LLMError):
        mn.extract_roles("매뉴얼", [])


def test_프롬프트에_매뉴얼과_역할표가_들어간다():
    _, user = build_scenario_prompt(INPUTS, ["상황 전파"], manual_text="매뉴얼본문", roles=ROLES)
    assert "매뉴얼본문" in user and "소방서: 인명 구조와 진화 지원" in user
    _, user2 = build_scenario_prompt(INPUTS, ["상황 전파"])
    assert "매뉴얼" not in user2

    item = {"id": "W01", "item": "상황 전파", "question": "q", "elements": [], "text": "글"}
    sys_with, user_with = build_feedback_prompt(_MOCK_SCENARIO, "소방서", [item], ROLES)
    assert "역할 부합 여부를 판단합니다" in sys_with and "role_check" in sys_with
    assert "[확정된 기관별 역할 표]" in user_with
    sys_no, _ = build_feedback_prompt(_MOCK_SCENARIO, "소방서", [item])
    assert "판단하지 않습니다" in sys_no and "role_check" not in sys_no


def test_역할표가_있으면_역할_부합을_판단한다(monkeypatch):
    monkeypatch.setenv("MOCK_LLM", "1")
    res = fb.generate_feedback(INPUTS, _MOCK_SCENARIO, "소방서", {"W01": "글"}, roles=ROLES)
    assert "일부 부합" in res["role_check"]


def test_내_역할이_표에_없으면_확인_불가(monkeypatch):
    monkeypatch.setenv("MOCK_LLM", "1")
    res = fb.generate_feedback(INPUTS, _MOCK_SCENARIO, "군부대", {"W01": "글"}, roles=ROLES)
    assert "판단하지 않았습니다" in res["role_check"]


def test_AI가_이상한_판정을_주면_확인_불가(monkeypatch):
    fake = {"items": [{"id": "W01", "met_elements": []}], "missed_points": [], "discussion_questions": [],
            "role_check": {"verdict": "완벽", "comment": "좋음"}}
    monkeypatch.setattr(fb, "call_llm", lambda *a, **k: json.dumps(fake, ensure_ascii=False))
    res = fb.generate_feedback(INPUTS, _MOCK_SCENARIO, "소방서", {"W01": "글"}, roles=ROLES)
    assert "확인 불가" in res["role_check"]


def test_역할표가_없으면_구체성만_평가한다(monkeypatch):
    monkeypatch.setenv("MOCK_LLM", "1")
    res = fb.generate_feedback(INPUTS, _MOCK_SCENARIO, "소방서", {"W01": "글"})
    assert "판단하지 않았습니다" in res["role_check"]
