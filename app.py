# 도상훈련 지원 프로그램 - Streamlit 화면 (4단계: 입력 → 시나리오 → 대응안 → 피드백)
import copy
import logging

import streamlit as st

from core.criteria import load_criteria
from core.feedback import LEVEL_NAMES, generate_feedback
from core.llm import LLMError, is_mock
from core.mapview import (
    direction_mismatch, draw_situation_map, find_korean_font, place_labels, to_png,
)
from core.manual import MAX_CHARS, ManualError, extract_roles, extract_text
from core.scenario import generate_scenario

st.set_page_config(page_title="도상훈련 지원 프로그램", page_icon="🔥")

# 4단계 이름 목록
STEPS = ["① 현장 문제·매뉴얼 입력", "② 시나리오 생성", "③ 대응안 입력", "④ 피드백"]

# 현재 단계를 기억해 둔다 (처음에는 0번 = 1단계)
if "step" not in st.session_state:
    st.session_state.step = 0


# ---- 입력 항목 (임시 초안: 전문가 검토 후 고칠 것) ----
DISASTER_TYPES = ["산불"]
AGENCIES = ["시·군·구청", "산림부서", "소방서", "경찰서", "군부대", "보건소", "마을 주민(이장)"]
ISSUES = [
    "기관 간 정보 공유가 늦음",
    "지휘체계(누가 지휘하는지)가 불분명함",
    "대피 결정과 안내 시점이 애매함",
    "취약계층(노약자 등) 대피 지원이 어려움",
    "진화 자원(헬기·인력) 요청 절차가 복잡함",
    "주민 홍보·통제 방법이 부족함",
]

# 입력값은 inputs 라는 한 곳에 모아 둔다 (단계를 옮겨도 사라지지 않게)
if "inputs" not in st.session_state:
    st.session_state.inputs = {
        "disaster": DISASTER_TYPES[0],
        "minutes": 60,
        "agencies": [],
        "issues": [],
        "issue_text": "",
    }


def show_unexpected_error():
    """예상하지 못한 오류: 화면에는 쉬운 안내만, 자세한 내용은 터미널에 남긴다."""
    logging.exception("예상하지 못한 오류")
    st.error("예상하지 못한 문제가 생겼습니다. 다시 시도해 주세요. 계속되면 터미널의 오류 내용을 확인해 주세요.")


# 여러 개 선택 칸은 하나를 골라도 목록이 열린 채로 남는다(Streamlit에 닫는 설정이 없음).
# 그래서 항목을 고르면(마우스 클릭이나 Enter) 입력칸에서 커서를 빼서 목록을 접는 작은 스크립트를 넣는다.
# 이 스크립트가 동작하지 않아도 선택 기능은 그대로이다.
CLOSE_DROPDOWN_JS = """
<script>
if (!window.closeDropdownInstalled) {
  window.closeDropdownInstalled = true;
  const closeAfterPick = () => setTimeout(() => {
    const el = document.activeElement;
    if (el && el.closest('[data-testid="stMultiSelect"]')) el.blur();
  }, 100);
  document.addEventListener('click', (e) => {
    if (e.target.closest('[role="option"]')) closeAfterPick();
  }, true);
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') closeAfterPick();
  }, true);
}
</script>
"""


def agency_options():
    """참여 기관 선택 목록: 기본 목록 + 매뉴얼에서 찾은 기관."""
    extra = [n for n in st.session_state.get("roles_draft", {}) if n not in AGENCIES]
    return AGENCIES + extra


def clean_roles():
    """고른 기관 중 역할이 적힌 것만 {기관: 역할} 로 돌려준다."""
    work = st.session_state.get("roles_work", {})
    out = {}
    for a in st.session_state.inputs["agencies"]:
        # 입력칸에 방금 쓴 값이 있으면 그 값을, 없으면 저장해 둔 값을 쓴다
        text = st.session_state.get("role_" + a, work.get(a, "")).strip()
        if text:
            out[a] = text
    return out


def confirm_roles():
    """[이 표로 확정]: 지금 표를 확정 상태로 저장한다."""
    st.session_state.roles_confirmed = clean_roles()


def cancel_roles():
    """[확정 취소]: 확정 상태를 푼다 (표 내용은 그대로 둔다)."""
    st.session_state.pop("roles_confirmed", None)


def roles_in_use():
    """시나리오·피드백에 쓸 확정된 역할 표. 매뉴얼이 없으면 None."""
    if "manual" not in st.session_state:
        return None
    return st.session_state.get("roles_confirmed")


def roles_ready():
    """매뉴얼이 없거나, 역할 표를 확정했고 그 뒤 고치지 않았으면 True."""
    if "manual" not in st.session_state:
        return True
    confirmed = st.session_state.get("roles_confirmed")
    return confirmed is not None and confirmed == clean_roles()


def clear_manual(reset_uploader=True):
    """매뉴얼과 역할 표를 모두 지운다. reset_uploader 가 True 이면 업로드 칸도 비운다."""
    for key in ["manual", "roles_draft", "roles_work", "roles_confirmed"]:
        st.session_state.pop(key, None)
    for key in [k for k in st.session_state if k.startswith("role_")]:
        del st.session_state[key]
    if reset_uploader:
        st.session_state.uploader_n = st.session_state.get("uploader_n", 0) + 1


def render_manual_upload():
    """① 매뉴얼 업로드: 파일에서 글을 뽑고, 기관별 역할·임무를 AI로 가져온다."""
    st.subheader("현장조치 행동매뉴얼 (선택)")
    st.warning("업로드한 내용은 외부 AI 서비스(Google Gemini)로 전송되며, 대외비·개인정보 문서는 올리지 마세요. 무료 키를 쓰면 입력한 내용이 Google의 서비스 개선에 쓰이고 사람이 검토할 수 있습니다.")
    st.caption("txt, pdf, docx 파일 한 개 (5MB 이하). 시연용 가상 매뉴얼: samples/sample_manual.txt")

    n = st.session_state.get("uploader_n", 0)
    file = st.file_uploader("매뉴얼 파일", type=["txt", "pdf", "docx"], key=f"w_manual_{n}")
    if file is not None:
        sig = (file.name, file.size)
        if st.session_state.get("manual", {}).get("sig") != sig:  # 새 파일일 때만 읽는다
            try:
                text, truncated = extract_text(file.name, file.getvalue())
                clear_manual(reset_uploader=False)  # 이전 매뉴얼의 역할 표를 지운다
                st.session_state.manual = {
                    "sig": sig, "name": file.name, "text": text, "truncated": truncated,
                }
            except ManualError as e:
                st.error(str(e))

    manual = st.session_state.get("manual")
    if not manual:
        return
    st.success(f"업로드된 매뉴얼: {manual['name']} ({len(manual['text']):,}자)")
    if manual["truncated"]:
        st.warning(f"매뉴얼이 길어 앞 {MAX_CHARS:,}자만 사용합니다.")
    left, right = st.columns(2)
    if left.button("역할 추출" if "roles_draft" not in st.session_state else "다시 추출"):
        try:
            with st.spinner("매뉴얼에서 기관별 역할·임무를 찾는 중입니다... (최대 1~2분)"):
                draft = extract_roles(manual["text"], AGENCIES)
            st.session_state.roles_draft = draft
            st.session_state.roles_work = dict(draft)
            st.session_state.pop("roles_confirmed", None)
            for key in [k for k in st.session_state if k.startswith("role_")]:
                del st.session_state[key]
        except LLMError as e:
            st.error(str(e))
        except Exception:
            show_unexpected_error()
    if right.button("매뉴얼 삭제"):
        clear_manual()
        st.rerun()


def render_roles_table():
    """고른 기관별 역할·임무 표: 매뉴얼에서 가져온 내용을 고치고 확정한다."""
    if "manual" not in st.session_state:
        return
    st.subheader("기관별 역할·임무 (매뉴얼에서 가져옴)")
    draft = st.session_state.get("roles_draft")
    if not draft:
        st.info("[역할 추출]을 누르면 매뉴얼에서 기관별 역할·임무를 가져옵니다.")
    else:
        work = st.session_state.setdefault("roles_work", dict(draft))
        agencies = st.session_state.inputs["agencies"]
        if not agencies:
            st.caption("참여 기관을 고르면 표가 나타납니다.")
        for a in agencies:
            if "role_" + a not in st.session_state:
                st.session_state["role_" + a] = work.get(a, draft.get(a, ""))
            c1, c2 = st.columns([1, 3])
            c1.markdown(f"**{a}**")
            c2.text_area(f"{a} 역할·임무", key="role_" + a, height=80, label_visibility="collapsed")
            work[a] = st.session_state["role_" + a]
            if a not in draft:
                c2.caption("매뉴얼에서 찾지 못했습니다. 직접 쓰거나 비워 둘 수 있습니다 (비우면 판단에서 빠집니다).")
        st.caption("※ AI가 뽑은 내용이므로 틀릴 수 있습니다. 매뉴얼과 맞는지 확인하고 고쳐 주세요.")
        # 버튼 누름은 on_click 으로 먼저 처리해서, 이 아래 화면이 바로 새 상태로 그려지게 한다
        b1, b2 = st.columns(2)
        b1.button("이 표로 확정", on_click=confirm_roles, disabled=roles_ready())
        b2.button(
            "확정 취소",
            on_click=cancel_roles,
            disabled=st.session_state.get("roles_confirmed") is None,
        )
    if roles_ready():
        st.success("역할 표가 확정되었습니다.")
    else:
        st.warning("역할 표를 확정해야 ②단계로 넘어갈 수 있습니다.")


def render_input_form():
    """① 입력 화면: 입력칸을 그리고, 값을 inputs 에 다시 저장한다."""
    data = st.session_state.inputs
    st.caption("※ 참여 기관과 애로사항 목록은 임시 초안입니다 (전문가 검토 필요).")
    st.html(CLOSE_DROPDOWN_JS, unsafe_allow_javascript=True)

    # 입력칸마다 고정 이름(key)을 준다. 다른 단계에 갔다 오면 칸이 사라지므로,
    # 칸의 값이 없을 때만 저장해 둔 값(inputs)에서 다시 채운다.
    for name in ["disaster", "minutes", "agencies", "issues", "issue_text"]:
        if "w_" + name not in st.session_state:
            st.session_state["w_" + name] = data[name]

    st.selectbox("재난 유형", DISASTER_TYPES, key="w_disaster")
    st.number_input(
        "훈련 시간(분)", min_value=10, max_value=480, step=10, key="w_minutes"
    )
    render_manual_upload()

    # 매뉴얼을 지워서 선택지가 줄었으면, 선택해 둔 값 중 없어진 것을 뺀다
    options = agency_options()
    st.session_state["w_agencies"] = [a for a in st.session_state["w_agencies"] if a in options]
    st.multiselect(
        "참여 기관 (여러 개 선택)",
        options,
        key="w_agencies",
        format_func=lambda a: a if a in AGENCIES else f"{a} (매뉴얼)",
    )
    data["agencies"] = st.session_state["w_agencies"]  # 역할 표가 바로 쓸 수 있게 먼저 저장
    render_roles_table()

    st.multiselect("현장 애로사항 (목록에서 선택)", ISSUES, key="w_issues")
    st.text_area(
        "현장 애로사항 (짧게 직접 쓰기, 선택)",
        max_chars=300,
        height=100,
        key="w_issue_text",
    )

    # 입력칸의 값을 inputs 에 저장한다 (다른 단계에서 쓰는 값)
    for name in ["disaster", "minutes", "agencies", "issues", "issue_text"]:
        data[name] = st.session_state["w_" + name]

    # 입력 확인 안내
    if not data["agencies"]:
        st.warning("참여 기관을 하나 이상 선택해야 ②단계로 넘어갈 수 있습니다.")
    if not data["issues"] and not data["issue_text"].strip():
        st.info("현장 애로사항 없이 일반 시나리오가 만들어집니다.")


def scenario_context():
    """시나리오를 만들 때 쓴 입력 전체 (바뀌었는지 비교하려고 기억해 둔다)."""
    manual = st.session_state.get("manual")
    return {
        "inputs": copy.deepcopy(st.session_state.inputs),
        "manual": manual["text"] if manual else None,
        "roles": roles_in_use(),
    }


def render_map(s):
    """가상 상황도와 PNG 내려받기 버튼. 지도에 문제가 생겨도 시나리오는 계속 보여 준다."""
    try:
        fig, used_default = draw_situation_map(s.get("map"), s.get("weather", {}).get("wind_speed_ms"))
        png = to_png(fig)
    except Exception:
        logging.exception("상황도를 그리지 못함")
        st.info("상황도를 그리지 못했습니다. 아래 글로 상황을 확인해 주세요.")
        return

    if used_default:
        st.info("상황도는 기본 예시로 표시됩니다. (아래 본문의 상황과 다릅니다)")
    else:
        wrong = direction_mismatch(s)
        if wrong:
            st.warning(f"상황도와 본문의 방향이 다를 수 있습니다: {', '.join(wrong)}. 본문을 기준으로 해 주세요.")
    st.image(png)
    if not find_korean_font():  # 한글 글꼴이 없으면 그림의 번호를 글로 풀어 준다
        st.caption(" / ".join(place_labels(s.get("map"))))
    st.download_button("지도 PNG 내려받기", png, file_name="situation_map.png", mime="image/png")


def render_scenario():
    """② 시나리오 화면: 만들기 버튼, 가상 기상 조건 카드, 시간대별 상황과 토의 질문."""
    if st.button("시나리오 생성" if "scenario" not in st.session_state else "다시 생성"):
        try:
            with st.spinner("시나리오를 만드는 중입니다... (최대 1~2분)"):
                ctx = scenario_context()
                data, missing = generate_scenario(ctx["inputs"], ctx["manual"], ctx["roles"])
            st.session_state.scenario = data
            st.session_state.scenario_missing = missing
            # 어떤 입력으로 만들었는지 기억해 둔다 (입력이 바뀌었는지 알려 주기 위해)
            st.session_state.scenario_inputs = ctx
        except LLMError as e:
            st.error(str(e))
        except Exception:
            show_unexpected_error()

    if "scenario" not in st.session_state:
        st.caption("1단계에서 입력한 내용으로 시나리오를 만듭니다.")
        return

    s = st.session_state.scenario
    if st.session_state.scenario_inputs != scenario_context():
        st.warning("1단계 입력(매뉴얼·역할 표 포함)이 바뀌었습니다. [다시 생성]을 누르면 새 입력으로 만듭니다.")
    if st.session_state.scenario_missing:
        st.warning(
            "AI가 만든 시나리오에 빠진 조건이 있습니다: "
            + ", ".join(st.session_state.scenario_missing)
            + ". [다시 생성]을 눌러 보세요."
        )

    st.subheader(s.get("title", "시나리오"))
    st.caption("※ 지명·시각·숫자는 모두 가상입니다.")

    # 가상 기상 조건 카드 (작게)
    w = s.get("weather", {})
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("풍향", w.get("wind_direction", "-"))
    c2.metric("풍속", f"{w.get('wind_speed_ms', '-')} m/s")
    c3.metric("습도", f"{w.get('humidity_pct', '-')} %")
    c4.metric("기온", f"{w.get('temperature_c', '-')} ℃")
    render_map(s)

    loc = s.get("location", {})
    sp = s.get("spread", {})
    st.write(f"- 발생 {s.get('occurred_at', '-')} / 현재 {s.get('current_time', '-')}")
    st.write(f"- 위치: {loc.get('name', '-')} ({loc.get('terrain', '-')})")
    st.write(
        f"- 확산: {sp.get('direction', '-')}으로 분당 약 {sp.get('speed_m_per_min', '-')}m, "
        f"현재 피해 약 {sp.get('damage_area_ha', '-')}ha"
    )
    for v in s.get("villages", []):
        fac = ", ".join(v.get("vulnerable_facilities", [])) or "없음"
        st.write(f"- 인근 마을: {v.get('name', '-')} (주민 {v.get('residents', '-')}명, 취약 시설: {fac})")
    st.write(f"- 도로·진입로: {s.get('roads', '-')}")
    res = s.get("resources", {})
    st.write(f"- 사용 가능 자원: 인력 {res.get('personnel', '-')} / 장비 {res.get('equipment', '-')}")

    st.subheader("시간대별 상황과 토의 질문")
    for t in s.get("timeline", []):
        st.markdown(f"**{t.get('time', '')}** {t.get('situation', '')}")
        for q in t.get("questions", []):
            st.write(f"  - [{q.get('agency', '')}] {q.get('question', '')}")

    st.subheader("핵심 쟁점")
    for k in s.get("key_issues", []):
        st.write(f"- {k}")


def get_responses():
    """③ 단계에서 쓴 대응안을 {점검 항목 id: 글} 로 돌려준다."""
    return st.session_state.setdefault("responses", {})


def has_any_response():
    return any(v.strip() for k, v in get_responses().items() if k != "role")


def render_responses():
    """③ 대응안 입력: 역할을 고르고, 점검 항목마다 입력칸을 나눈다."""
    data = get_responses()
    agencies = st.session_state.inputs["agencies"]
    checklist = load_criteria(st.session_state.inputs["disaster"])["checklist"]

    # 입력칸은 다른 단계에 가면 사라지므로, 값이 없을 때만 저장해 둔 값에서 다시 채운다
    if data.get("role") not in agencies:
        data["role"] = agencies[0]
    if "w_role" not in st.session_state:
        st.session_state["w_role"] = data["role"]
    for c in checklist:
        if "r_" + c["id"] not in st.session_state:
            st.session_state["r_" + c["id"]] = data.get(c["id"], "")

    st.caption("시나리오를 보고, 맡은 기관의 입장에서 점검 항목마다 대응안을 쓰세요. 쓰고 싶은 항목만 써도 됩니다.")
    st.selectbox("내 역할(기관)", agencies, key="w_role")

    for c in checklist:
        st.text_area(f"{c['id']} {c['item']}", key="r_" + c["id"], height=110)
        # 힌트: 구체성 요소 질문 (누가/어디/언제/어떻게/대안)
        if c.get("elements"):
            hints = [
                e["question"] + (" (선택)" if e.get("optional") else "")
                for e in c["elements"]
            ]
            st.caption("💡 " + "  /  ".join(hints))
        else:
            st.caption(f"💡 {c['question']}")

    data["role"] = st.session_state["w_role"]
    for c in checklist:
        data[c["id"]] = st.session_state["r_" + c["id"]]
    if not has_any_response():
        st.warning("한 칸 이상 써야 ④단계로 넘어갈 수 있습니다.")


def render_feedback():
    """④ 피드백: 항목별 단계, 빠진 요소, 꼬리 질문, 놓친 사항 3가지, 추가 토의 질문."""
    st.warning("참고용 피드백입니다. AI가 만든 결과이므로 그대로 믿지 말고 토의의 출발점으로 쓰세요.")
    # 점검 기준 파일의 status 가 draft 인 동안에는 초안임을 알린다
    if load_criteria(st.session_state.inputs["disaster"]).get("status") == "draft":
        st.caption("※ 점검 기준은 전문가 검토 전 초안입니다.")
    if st.button("피드백 받기" if "feedback" not in st.session_state else "다시 받기"):
        try:
            with st.spinner("피드백을 만드는 중입니다... (최대 1~2분)"):
                result = generate_feedback(
                    st.session_state.inputs,
                    st.session_state.scenario,
                    get_responses()["role"],
                    get_responses(),
                    roles_in_use(),
                )
            st.session_state.feedback = result
            st.session_state.feedback_responses = copy.deepcopy(get_responses())
        except LLMError as e:
            st.error(str(e))
        except Exception:
            show_unexpected_error()

    if "feedback" not in st.session_state:
        st.caption("③단계에서 쓴 대응안으로 피드백을 만듭니다.")
        return
    if st.session_state.feedback_responses != get_responses():
        st.warning("③단계 대응안이 바뀌었습니다. [다시 받기]를 누르면 새 내용으로 만듭니다.")

    fb = st.session_state.feedback
    st.info(fb["role_check"])

    st.subheader("점검 항목별 결과")
    for r in fb["items"]:
        if not r["answered"]:
            continue
        if r["level"] is not None:
            color = {1: "red", 2: "orange", 3: "green"}[r["level"]]
            head = f"{r['id']} {r['item']} — :{color}[{LEVEL_NAMES[r['level']]}]"
        else:
            head = f"{r['id']} {r['item']} — 구체성 기준 아직 없음 (단계 판정 안 함)"
        st.markdown(f"**{head}**")
        if r["comment"]:
            st.write(r["comment"])
        if r["has_criteria"]:
            st.write("- 충족한 요소: " + (", ".join(r["met"]) or "없음"))
            st.write("- 빠진 요소: " + (", ".join(r["missing"]) or "없음"))
        for q in r["follow_up_questions"]:
            st.write(f"  ❓ {q}")
        st.caption(f"법령 근거: {r['legal_basis']}")
    skipped = [f"{r['id']} {r['item']}" for r in fb["items"] if not r["answered"]]
    if skipped:
        st.caption("쓰지 않아 평가하지 않은 항목: " + ", ".join(skipped))

    st.subheader("놓친 사항")
    for i, m in enumerate(fb["missed_points"], 1):
        st.write(f"{i}. {m}")
    if fb.get("extra_points"):
        st.markdown("**➕ 보완하면 좋은 사항** (단계 판정에는 넣지 않았습니다)")
        for m in fb["extra_points"]:
            st.write(f"- {m}")
    st.subheader("추가 토의 질문")
    for q in fb["discussion_questions"]:
        st.write(f"- {q}")


def go_prev():
    st.session_state.step -= 1


def go_next():
    st.session_state.step += 1


st.title("도상훈련 지원 프로그램")
if is_mock():
    st.caption("🧪 모의 모드: 실제 AI를 부르지 않고, 입력과 상관없이 미리 만든 예시 응답을 보여 줍니다.")

# 단계 표시: 현재 단계는 굵게, 나머지는 흐리게 보여 준다
cols = st.columns(4)
for i, name in enumerate(STEPS):
    if i == st.session_state.step:
        cols[i].markdown(f"**:red[{name}]**")
    else:
        cols[i].markdown(f":gray[{name}]")

st.progress((st.session_state.step + 1) / len(STEPS))

st.divider()

# 현재 단계 화면
st.header(STEPS[st.session_state.step])

if st.session_state.step == 0:
    render_input_form()
elif st.session_state.step == 1:
    render_scenario()
elif st.session_state.step == 2:
    render_responses()
else:
    render_feedback()

st.divider()

# 이동 버튼: 첫 단계에서는 '이전', 마지막 단계에서는 '다음'을 막아 둔다
left, right = st.columns(2)
left.button("← 이전", on_click=go_prev, disabled=st.session_state.step == 0)
# 1단계에서 참여 기관을 하나도 고르지 않았으면 다음으로 못 넘어간다
step = st.session_state.step
blocked = (
    (step == 0 and not st.session_state.inputs["agencies"])
    # 매뉴얼을 올렸으면 역할 표를 확정해야 ②로 간다
    or (step == 0 and not roles_ready())
    # ②에서 시나리오를 만들어야 ③으로, ③에서 한 칸 이상 써야 ④로 간다
    or (step == 1 and "scenario" not in st.session_state)
    or (step == 2 and not has_any_response())
)
right.button(
    "다음 →",
    on_click=go_next,
    disabled=step == len(STEPS) - 1 or blocked,
)
