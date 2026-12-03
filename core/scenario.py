# 시나리오 만들기: AI 호출 + 필수 조건 검사 + 한 번 다시 만들기
import json

from core.criteria import load_criteria
from core.llm import LLMError, call_llm
from core.prompts import build_scenario_prompt


def _text(v):
    """비어 있지 않은 글자인가?"""
    return isinstance(v, str) and v.strip() != ""


def _num(v):
    """숫자인가? (True/False는 숫자로 치지 않는다)"""
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _get(d, *keys):
    """d["a"]["b"] 처럼 안쪽 값을 꺼내되, 없으면 None."""
    for k in keys:
        if not isinstance(d, dict):
            return None
        d = d.get(k)
    return d


def validate_scenario(s):
    """필수 조건 중 빠진 것의 이름 목록을 돌려준다. 비어 있으면 모두 갖춘 것."""
    missing = []
    # (이름, 꺼낼 경로, 검사 방법)
    checks = [
        ("발생 시각", ("occurred_at",), _text),
        ("현재 시각", ("current_time",), _text),
        ("발생 위치(가상 지명)", ("location", "name"), _text),
        ("지형", ("location", "terrain"), _text),
        ("풍향", ("weather", "wind_direction"), _text),
        ("풍속", ("weather", "wind_speed_ms"), _num),
        ("습도", ("weather", "humidity_pct"), _num),
        ("기온", ("weather", "temperature_c"), _num),
        ("확산 방향", ("spread", "direction"), _text),
        ("확산 속도", ("spread", "speed_m_per_min"), _num),
        ("현재 피해 범위", ("spread", "damage_area_ha"), _num),
        ("도로·진입로 상황", ("roads",), _text),
        ("사용 가능한 인력", ("resources", "personnel"), _text),
        ("사용 가능한 장비", ("resources", "equipment"), _text),
    ]
    for name, path, check in checks:
        if not check(_get(s, *path)):
            missing.append(name)

    # 인근 마을: 최소 1곳, 이름·주민 수·취약 시설이 있어야 한다
    villages = _get(s, "villages")
    if not (isinstance(villages, list) and villages):
        missing.append("인근 마을")
    else:
        v = villages[0]
        if not _text(_get(v, "name")):
            missing.append("마을 이름")
        if not _num(_get(v, "residents")):
            missing.append("주민 수")
        fac = _get(v, "vulnerable_facilities")
        if not (isinstance(fac, list) and fac):
            missing.append("취약 시설")

    # 시간대별 상황과 토의 질문
    timeline = _get(s, "timeline")
    if not (isinstance(timeline, list) and timeline):
        missing.append("시간대별 상황")
    elif not any(_get(t, "questions") for t in timeline):
        missing.append("기관별 토의 질문")
    if not _get(s, "key_issues"):
        missing.append("핵심 쟁점")
    return missing


def _val(v):
    """화면에 쓸 수 있는 글자나 숫자면 그대로, 아니면 '-'."""
    return v if _text(v) or _num(v) else "-"


def _list(v):
    """목록이면 그대로, 글자 하나면 목록으로 감싸고, 그 밖은 빈 목록."""
    if isinstance(v, list):
        return v
    return [v] if _text(v) else []


def _fields(d, *keys):
    d = d if isinstance(d, dict) else {}
    return {k: _val(d.get(k)) for k in keys}


def normalize_scenario(s):
    """AI 답의 모양이 어긋나도 화면이 죽지 않게, 정해진 모양으로 다듬는다."""
    return {
        "title": s["title"] if _text(s.get("title")) else "시나리오",
        **_fields(s, "occurred_at", "current_time", "roads"),
        "location": _fields(s.get("location"), "name", "terrain"),
        "weather": _fields(
            s.get("weather"), "wind_direction", "wind_speed_ms", "humidity_pct", "temperature_c"
        ),
        "spread": _fields(s.get("spread"), "direction", "speed_m_per_min", "damage_area_ha"),
        "resources": _fields(s.get("resources"), "personnel", "equipment"),
        "villages": [
            {
                **_fields(v, "name", "residents"),
                "vulnerable_facilities": [str(x) for x in _list(v.get("vulnerable_facilities"))],
            }
            for v in _list(s.get("villages"))
            if isinstance(v, dict)
        ],
        "timeline": [
            {
                **_fields(t, "time", "situation"),
                "questions": [
                    _fields(q, "agency", "question")
                    for q in _list(t.get("questions"))
                    if isinstance(q, dict)
                ],
            }
            for t in _list(s.get("timeline"))
            if isinstance(t, dict)
        ],
        "key_issues": [str(x) for x in _list(s.get("key_issues"))],
        # 지도 좌표는 그대로 넘긴다 (빠지거나 틀린 값은 지도를 그릴 때 검사한다)
        "map": s.get("map"),
    }


def generate_scenario(inputs, manual_text=None, roles=None):
    """시나리오를 만들어 (시나리오 dict, 빠진 항목 목록)을 돌려준다.

    manual_text : 업로드한 매뉴얼 글 (있으면 절차와 용어를 반영)
    roles       : 확정된 기관별 역할 표 {기관: 역할}
    필수 조건이 빠지면 한 번 다시 만든다. 그래도 빠지면 빠진 목록을 함께 돌려준다.
    AI 호출이 실패하면 LLMError 가 난다.
    """
    items = [c["item"] for c in load_criteria(inputs["disaster"])["checklist"]]
    missing = None
    last = None
    for _ in range(2):  # 처음 한 번 + 다시 한 번
        system, user = build_scenario_prompt(inputs, items, missing, manual_text, roles)
        text = call_llm(system, user, json_mode=True, mock_kind="scenario")
        try:
            data = json.loads(text)
        except ValueError:
            missing = ["JSON 형식(전체)"]
            continue
        if not isinstance(data, dict):
            missing = ["JSON 형식(전체)"]
            continue
        missing = validate_scenario(data)
        last = data
        if not missing:
            return normalize_scenario(data), []
    if last is None:
        raise LLMError("AI 답을 읽을 수 없었습니다. 다시 시도해 주세요.")
    return normalize_scenario(last), missing
