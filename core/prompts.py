# AI에게 보낼 프롬프트(질문 글) 모음
# 시나리오 프롬프트는 여기서 만든다. (피드백 프롬프트는 STEP 6에서 추가)

SCENARIO_SYSTEM = """당신은 재난안전 도상훈련 시나리오 작성자입니다.
교육생이 토의할 수 있는 모의 산불 상황을 만듭니다.

[반드시 지킬 것]
1. 지명은 실제 지명을 쓰지 말고 '가상시', '가상마을 ○○' 같은 가상 지명만 씁니다.
2. 아래 조건을 모두 숫자와 고유명사(가상)로 구체적으로 채웁니다. 하나라도 비우지 마세요.
   - 발생 시각과 현재 시각 (예: 14:10, 14:40)
   - 발생 위치(가상 지명)와 지형
   - 기상: 풍향, 풍속(m/s), 습도(%), 기온(℃)
   - 확산 방향과 속도(m/분), 현재 피해 범위(ha)
   - 인근 마을 이름, 주민 수, 취약 시설
   - 도로·진입로 상황
   - 사용 가능한 자원(인력·장비)
3. 법령 조항 번호나 법령 내용은 쓰지 않습니다.
4. 한국어로 씁니다.
5. map은 가상 상황도를 그리기 위한 좌표입니다.
   - 좌표(x, y)는 0~100 사이 숫자입니다. x는 동쪽으로, y는 북쪽으로 갈수록 커집니다.
   - 방향 각도는 0=북, 90=동, 180=남, 270=서 (시계방향)입니다.
   - wind.direction_deg는 바람이 불어오는 방향입니다 (북서풍=315).
   - spread.direction_deg는 불이 번져 가는 방향입니다 (남동쪽=135).
   - 방향, 풍속, 마을 이름, 주민 수, 취약 시설, 도로는 본문(weather, spread, villages, roads)과 똑같이 맞춥니다.
   - 마을과 취약 시설은 발화 지점에서 본문 설명에 맞는 방향에 둡니다.
   - hills는 등고선을 그릴 산봉우리 1~3개입니다. height_m은 높이(m), r은 산자락 넓이(좌표 단위 10~40)이며, 본문의 지형(경사, 능선, 계곡) 설명에 맞게 둡니다. 산자락이 인근 마을 가까이까지 이어지게 하고, 봉우리 하나는 마을 근처에 둡니다.
   - meters_per_unit은 좌표 1칸이 나타내는 거리(m)입니다. 본문에 쓴 거리(예: 마을까지 1.5km)와 좌표 간격이 맞도록 정합니다.
   - roads에는 주 진입로를 반드시 넣습니다. 모든 이름은 가상으로 하고 실제 지명은 쓰지 않습니다.

[출력 형식] 아래 JSON 하나만 출력합니다. (숫자 칸에는 숫자만 넣습니다)
{
  "title": "시나리오 제목",
  "occurred_at": "HH:MM",
  "current_time": "HH:MM",
  "location": {"name": "가상 지명", "terrain": "지형 설명"},
  "weather": {"wind_direction": "풍향", "wind_speed_ms": 0, "humidity_pct": 0, "temperature_c": 0},
  "spread": {"direction": "확산 방향", "speed_m_per_min": 0, "damage_area_ha": 0},
  "villages": [{"name": "가상 마을", "residents": 0, "vulnerable_facilities": ["취약 시설(인원)"]}],
  "roads": "도로·진입로 상황",
  "resources": {"personnel": "사용 가능한 인력", "equipment": "사용 가능한 장비"},
  "timeline": [
    {"time": "HH:MM", "situation": "그 시각의 상황",
     "questions": [{"agency": "참여 기관 이름", "question": "그 기관에 묻는 토의 질문"}]}
  ],
  "key_issues": ["핵심 쟁점"],
  "map": {
    "meters_per_unit": 0,
    "hills": [{"name": "가상 봉우리", "x": 0, "y": 0, "height_m": 0, "r": 0}],
    "ignition": {"x": 0, "y": 0},
    "fire_area": {"x": 0, "y": 0, "r": 0},
    "wind": {"direction_deg": 0, "speed_ms": 0},
    "spread": {"direction_deg": 0, "length": 0},
    "villages": [{"name": "가상 마을", "x": 0, "y": 0, "residents": 0}],
    "facilities": [{"name": "가상 취약 시설", "x": 0, "y": 0, "kind": "시설 종류"}],
    "roads": [{"name": "가상 도로(주 진입로)", "points": [{"x": 0, "y": 0}, {"x": 0, "y": 0}]}],
    "staging": {"name": "가상 집결지", "x": 0, "y": 0}
  }
}
timeline은 훈련 시간에 맞게 시간대별로 나누고, 각 시간대마다 참여 기관별 토의 질문을 넣습니다."""


FEEDBACK_SYSTEM = """당신은 재난안전 도상훈련의 피드백 담당자입니다.
교육생이 쓴 대응안이 점검 항목마다 얼마나 구체적인지 살펴봅니다.

[판단 규칙]
1. 점검 항목마다 주어진 '요소 목록' 안에서만 판단합니다. 목록에 없는 기준을 만들지 마세요.
2. 교육생의 글에 그 요소가 구체적으로(누가·어디·언제·무엇을처럼 분명한 정보로) 적혀 있을 때만 충족으로 봅니다.
   "경찰에 협조 요청한다"처럼 장소·시각·주체가 없는 원론적 문장은 충족이 아닙니다.
3. 법령 조항이나 법령 내용은 말하지 않습니다.
<<ROLE_RULE>>
5. 한국어로 씁니다.
6. (선택) 표시가 있는 요소도 적혀 있으면 met_elements에 넣습니다. 다만 (선택) 요소가 없다는 점은 missed_points와 comment에 쓰지 마세요 (화면에서 따로 안내합니다).

[출력 형식] 아래 JSON 하나만 출력합니다.
{
  "items": [
    {"id": "점검 항목 id", "met_elements": ["충족한 요소 id", "..."],
     "comment": "한두 문장 평가",
     "follow_up_questions": ["빠진 요소를 묻는 꼬리 질문 2~3개"]}
  ],
  "missed_points": ["전체에서 가장 크게 놓친 사항 3가지"],
  "discussion_questions": ["추가 토의 질문 3개"]<<ROLE_FORMAT>>
}
items에는 입력으로 받은 점검 항목을 모두 넣습니다. 요소 목록이 없는 항목은 met_elements를 빈 목록으로 두고 comment만 씁니다.
꼬리 질문은 빠진 요소를 직접 묻는 말투로 씁니다. 예: "통제 구역은 어디서부터 어디까지입니까?" """


_ROLE_RULE_NONE = "4. 기관의 역할이 맞는지(역할 부합 여부)는 판단하지 않습니다. 구체성만 봅니다."
_ROLE_RULE_TABLE = (
    "4. 교육생의 역할(기관)에 해당하는 [확정된 기관별 역할 표]의 내용과 대응안 전체를 견주어 "
    "역할 부합 여부를 판단합니다. 표에 있는 내용만 기준으로 삼고, 표 밖의 역할이나 법령을 지어내지 마세요."
)
_ROLE_FORMAT = (
    ',\n  "role_check": {"verdict": "부합 또는 일부 부합 또는 확인 불가", '
    '"comment": "역할 표와 견준 한두 문장"}'
)


def build_roles_prompt(manual_text, known_agencies):
    """매뉴얼에서 기관별 역할·임무를 뽑아 달라는 (시스템 글, 사용자 글)을 돌려준다."""
    system = (
        "당신은 재난 대응 행동매뉴얼을 읽고 기관별 역할·임무를 정리하는 도우미입니다.\n"
        "[규칙]\n"
        "1. 매뉴얼에 실제로 적힌 내용만 정리합니다. 적혀 있지 않은 역할이나 법령은 지어내지 마세요.\n"
        "2. 기관마다 역할·임무를 한두 문장으로 요약합니다.\n"
        "3. 아래 '기존 기관 이름' 목록의 기관이 매뉴얼에 나오면 그 이름을 그대로 쓰고, "
        "목록에 없는 기관은 매뉴얼에 나온 이름으로 씁니다.\n"
        "4. 매뉴얼에 나오지 않는 기관은 넣지 않습니다.\n"
        "5. 한국어로 씁니다.\n"
        '[출력 형식] 아래 JSON 하나만 출력합니다.\n{"agencies": [{"name": "기관 이름", "role": "역할·임무 요약"}]}'
    )
    user = (
        f"기존 기관 이름: {', '.join(known_agencies)}\n\n"
        f"[매뉴얼]\n{manual_text}"
    )
    return system, user


def _roles_text(roles):
    return "\n".join(f"- {name}: {text}" for name, text in roles.items())


def build_feedback_prompt(scenario, role, answered_items, roles=None):
    """피드백을 요청하는 (시스템 글, 사용자 글)을 돌려준다.

    scenario       : 만들어진 시나리오(dict)
    role           : 교육생이 고른 역할(기관)
    answered_items : 교육생이 쓴 점검 항목들 [{id, item, question, elements, text}]
    roles          : 확정된 기관별 역할 표 {기관: 역할·임무}. 없으면 역할 부합은 판단하지 않는다.
    """
    lines = []
    for it in answered_items:
        lines.append(f"## {it['id']} {it['item']}")
        lines.append(f"점검 질문: {it['question']}")
        if it["elements"]:
            lines.append("요소 목록:")
            for e in it["elements"]:
                tag = " (대안)" if e.get("is_alternative") else ""
                tag += " (선택)" if e.get("optional") else ""
                lines.append(f"- {e['id']} {e['label']}{tag}: {e['question']}")
        else:
            lines.append("요소 목록: (없음)")
        lines.append(f"교육생의 대응안: {it['text']}")
        lines.append("")

    import json

    scenario = {k: v for k, v in scenario.items() if k != "map"}
    user = (
        f"교육생의 역할(기관): {role}\n\n"
        f"[시나리오]\n{json.dumps(scenario, ensure_ascii=False)}\n\n"
    )
    if roles:
        user += f"[확정된 기관별 역할 표]\n{_roles_text(roles)}\n\n"
    user += "[점검 항목과 교육생의 대응안]\n" + "\n".join(lines)

    system = FEEDBACK_SYSTEM.replace("<<ROLE_RULE>>", _ROLE_RULE_TABLE if roles else _ROLE_RULE_NONE)
    system = system.replace("<<ROLE_FORMAT>>", _ROLE_FORMAT if roles else "")
    return system, user


def build_scenario_prompt(inputs, checklist_items, missing=None, manual_text=None, roles=None):
    """시나리오를 만들어 달라는 (시스템 글, 사용자 글)을 돌려준다.

    inputs          : 1단계에서 입력한 값 (st.session_state.inputs)
    checklist_items : 점검 항목 이름 목록 (시나리오가 이 주제를 다루도록)
    missing         : 지난번 답에서 빠진 항목 이름 목록 (다시 만들 때만)
    manual_text     : 업로드한 매뉴얼 글 (있으면 그 절차와 용어를 반영)
    roles           : 확정된 기관별 역할 표 {기관: 역할·임무}
    """
    issues = list(inputs["issues"])
    if inputs["issue_text"].strip():
        issues.append(inputs["issue_text"].strip())
    issue_part = (
        "\n".join(f"- {x}" for x in issues)
        if issues
        else "(없음: 일반적인 산불 시나리오로 만들어 주세요)"
    )

    user = (
        f"재난 유형: {inputs['disaster']}\n"
        f"훈련 시간: {inputs['minutes']}분\n"
        f"참여 기관: {', '.join(inputs['agencies'])}\n"
        f"현장 애로사항:\n{issue_part}\n\n"
        f"시나리오에서 토의할 수 있게 다룰 점검 주제: {', '.join(checklist_items)}\n"
        "현장 애로사항이 있으면 시나리오 상황과 토의 질문에 반영해 주세요."
    )
    if roles:
        user += (
            "\n\n[확정된 기관별 역할·임무 표 (매뉴얼에서 가져온 것)]\n" + _roles_text(roles)
            + "\n토의 질문은 이 표의 역할을 바탕으로 만들고, 표에 없는 역할을 지어내지 마세요."
        )
    if manual_text:
        user += (
            "\n\n[현장조치 행동매뉴얼]\n" + manual_text
            + "\n위 매뉴얼의 절차와 용어를 시나리오와 토의 질문에 반영해 주세요."
        )
    if missing:
        user += (
            "\n\n[다시 요청] 지난 답에서 아래 항목이 비어 있거나 숫자가 아니었습니다. "
            "모두 채워서 다시 만들어 주세요:\n- " + "\n- ".join(missing)
        )
    return SCENARIO_SYSTEM, user
