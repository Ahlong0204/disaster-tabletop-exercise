# 피드백 만들기: AI는 '어떤 요소를 채웠는지'만 고르고, 1/2/3단계는 코드가 정한다.
import json

from core.criteria import load_criteria
from core.llm import LLMError, call_llm
from core.prompts import build_feedback_prompt

# 매뉴얼 기능(STEP 7) 전까지는 기관 역할 부합을 판단하지 않는다
ROLE_CHECK_NO_MANUAL = "매뉴얼이 없어 기관 역할 부합 여부는 판단하지 않았습니다. (구체성만 평가했습니다)"
LEGAL_UNSET = "법령 근거 미확정"
ROLE_VERDICTS = ("부합", "일부 부합", "확인 불가")

LEVEL_NAMES = {1: "1단계(원론)", 2: "2단계(보통)", 3: "3단계(구체)"}


def compute_level(item, met_ids):
    """점검 항목의 단계(1~3)를 정한다. 구체성 요소가 없는 항목은 None.

    - 3단계: 대안을 뺀 충족 요소가 min_elements 이상, 그리고 (대안이 필요한 항목이면) 대안도 충족
    - 1단계: 충족한 요소가 0~1개
    - 2단계: 그 사이
    선택 요소(optional)는 개수에 넣지 않는다.
    """
    elements = item.get("elements")
    if not elements:
        return None
    rule = item["level3_rule"]
    met = [e for e in elements if not e.get("optional") and e["id"] in met_ids]
    main_count = sum(1 for e in met if not e.get("is_alternative"))
    has_alt = any(e.get("is_alternative") for e in met)
    if main_count >= rule["min_elements"] and (has_alt or not rule["require_alternative"]):
        return 3
    if len(met) <= 1:
        return 1
    return 2


def _str_list(value, limit):
    """AI가 준 값에서 글자 목록만 골라 limit 개까지 돌려준다."""
    if not isinstance(value, list):
        return []
    return [x.strip() for x in value if isinstance(x, str) and x.strip()][:limit]


def _ask_ai(system, user):
    """AI에게 묻고 JSON(dict)으로 읽는다. 읽지 못하면 한 번 더 묻는다."""
    for _ in range(2):
        text = call_llm(system, user, json_mode=True, mock_kind="feedback")
        try:
            data = json.loads(text)
        except ValueError:
            continue
        if isinstance(data, dict):
            return data
    raise LLMError("AI 답을 읽을 수 없었습니다. 다시 시도해 주세요.")


def _role_check_text(data, role, roles):
    """역할 부합 판단 문장을 만든다. 역할 표가 없거나 내 역할이 표에 없으면 판단하지 않는다."""
    if not roles:
        return ROLE_CHECK_NO_MANUAL
    if not roles.get(role, "").strip():
        return f"확정된 역할 표에 '{role}'의 역할이 없어 역할 부합 여부는 판단하지 않았습니다."
    rc = data.get("role_check")
    verdict, comment = "확인 불가", ""
    if isinstance(rc, dict):
        if rc.get("verdict") in ROLE_VERDICTS:
            verdict = rc["verdict"]
        if isinstance(rc.get("comment"), str):
            comment = rc["comment"].strip()
    return f"역할 부합 여부({role}): {verdict}" + (f" — {comment}" if comment else "")


def _items_by_id(data):
    """AI 답의 items 를 {점검 항목 번호: 평가} 로 바꾼다.

    번호가 "W08 통제와 교통 관리"처럼 이름까지 붙어 와도 앞의 번호만 쓴다.
    """
    raw = data.get("items")
    result = {}
    for x in raw if isinstance(raw, list) else []:
        if isinstance(x, dict) and isinstance(x.get("id"), str) and x["id"].split():
            result[x["id"].split()[0].rstrip(".:")] = x
    return result


def generate_feedback(inputs, scenario, role, responses, roles=None):
    """피드백 결과(dict)를 만든다.

    responses : {점검 항목 id: 교육생이 쓴 글}
    roles     : 확정된 기관별 역할 표 {기관: 역할}. 없으면 역할 부합은 판단하지 않는다.
    AI 호출이 실패하면 LLMError 가 난다.
    """
    checklist = load_criteria(inputs["disaster"])["checklist"]
    answered = [c for c in checklist if responses.get(c["id"], "").strip()]
    if not answered:
        raise LLMError("작성한 대응안이 없습니다. ③단계에서 한 칸 이상 써 주세요.")

    system, user = build_feedback_prompt(
        scenario,
        role,
        [
            {
                "id": c["id"],
                "item": c["item"],
                "question": c["question"],
                "elements": c.get("elements", []),
                "text": responses[c["id"]].strip(),
            }
            for c in answered
        ],
        roles,
    )
    # 항목별 평가가 빠진 답이 가끔 오므로, 그때는 한 번 더 묻는다
    for _ in range(2):
        data = _ask_ai(system, user)
        ai_items = _items_by_id(data)
        if any(c["id"] in ai_items for c in answered):
            break
    else:
        # 그래도 없으면 전부 1단계로 잘못 보여 주지 말고 오류로 알린다
        raise LLMError("AI가 점검 항목별 평가를 돌려주지 않았습니다. 다시 시도해 주세요.")

    items = []
    derived_missed = []  # AI가 놓친 사항을 3개 못 채우면 쓸 대체 문장
    extra_points = []  # 빠진 선택 요소: 단계에는 영향이 없고 "보완하면 좋은 사항"으로 알려 준다
    for c in checklist:
        row = {
            "id": c["id"],
            "item": c["item"],
            "answered": c in answered,
            "has_criteria": bool(c.get("elements")),
            "legal_basis": c.get("legal_basis") or LEGAL_UNSET,
            "level": None,
            "met": [],
            "missing": [],
            "comment": "",
            "follow_up_questions": [],
        }
        if row["answered"]:
            ai = ai_items.get(c["id"], {})
            elements = c.get("elements", [])
            valid_ids = {e["id"] for e in elements}
            met_ids = {m for m in ai.get("met_elements", []) if isinstance(m, str) and m in valid_ids} \
                if isinstance(ai.get("met_elements", []), list) else set()
            row["level"] = compute_level(c, met_ids)
            row["met"] = [e["label"] for e in elements if e["id"] in met_ids]
            missing = [e for e in elements if not e.get("optional") and e["id"] not in met_ids]
            row["missing"] = [e["label"] for e in missing]
            row["comment"] = ai.get("comment", "").strip() if isinstance(ai.get("comment"), str) else ""
            follow = _str_list(ai.get("follow_up_questions"), 3)
            # 꼬리 질문이 2개보다 적으면 빠진 요소의 질문으로 채운다
            for e in missing:
                if len(follow) >= 2:
                    break
                follow.append(e["question"])
            row["follow_up_questions"] = follow
            for e in elements:
                if e.get("optional") and e["id"] not in met_ids:
                    extra_points.append(f"[{c['item']}] {e['label']}: {e['question']}")
            for e in missing:
                derived_missed.append(f"[{c['item']}] {e['label']}이(가) 빠져 있습니다.")
        items.append(row)

    missed = _str_list(data.get("missed_points"), 3)
    for text in derived_missed:
        if len(missed) >= 3:
            break
        if text not in missed:
            missed.append(text)

    return {
        "items": items,
        "missed_points": missed,
        "extra_points": extra_points,
        "discussion_questions": _str_list(data.get("discussion_questions"), 3),
        "role_check": _role_check_text(data, role, roles),
    }
