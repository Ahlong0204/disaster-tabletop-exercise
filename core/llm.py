# Google Gemini API 호출 + 모의 모드
# 화면 코드는 call_llm() 하나만 부르면 된다.
#   - MOCK_LLM=1 이면 AI를 부르지 않고 미리 만든 예시 응답을 돌려준다 (키가 없어도 된다).
#   - 그렇지 않으면 .env 의 GEMINI_API_KEY, GEMINI_MODEL 로 Gemini를 부른다.
import json
import os
import time

from dotenv import load_dotenv

# .env 파일의 값을 환경변수로 읽어 온다 (키는 .env 에만 둔다)
load_dotenv()

RATE_LIMIT_WAIT = 5  # 다시 시도하기 전에 기다리는 시간(초)
RETRY_CODES = (429, 503)  # 한 번 더 시도할 오류 번호: 호출 한도 초과, 서버 혼잡
RATE_LIMIT_MESSAGE = "잠시 후 다시 시도해 주세요(무료 호출 한도 초과)"
DEFAULT_TIMEOUT = 120  # 응답을 기다리는 최대 시간(초)


class LLMError(Exception):
    """AI 호출이 안 될 때 쓰는 오류. 메시지는 사용자에게 보여 줘도 되는 한국어 문장."""


# ---- 모의 응답 (지명·시각·숫자는 모두 가상) ----
# 아래 모양은 임시이다. STEP 5, 6에서 프롬프트와 함께 맞춘다.
_MOCK_SCENARIO = {
    "title": "가상시 푸른골 야산 산불 (모의)",
    "occurred_at": "14:10",
    "current_time": "14:40",
    "location": {
        "name": "가상시 푸른골 뒷산 (가상 지명)",
        "terrain": "경사 25도의 소나무 숲, 능선 아래 계곡",
    },
    "weather": {
        "wind_direction": "북서풍",
        "wind_speed_ms": 8,
        "humidity_pct": 22,
        "temperature_c": 27,
    },
    "spread": {
        "direction": "남동쪽",
        "speed_m_per_min": 20,
        "damage_area_ha": 12,
    },
    "villages": [
        {
            "name": "가상마을 솔바람마을",
            "residents": 143,
            "vulnerable_facilities": ["가상 햇살요양원(입소자 38명)"],
        }
    ],
    "roads": "마을 진입로(편도 1차로)는 연기로 시야가 좁고, 국도 가상1호선 구간은 차량이 몰려 정체 중",
    "resources": {
        "personnel": "산불진화대 24명, 소방대원 15명",
        "equipment": "산불진화차 2대, 소방차 3대, 진화헬기 1대(15:00 도착 예정)",
    },
    "timeline": [
        {
            "time": "14:40",
            "situation": "불이 능선을 넘어 남동쪽으로 번지고 있고, 솔바람마을까지 약 1.5km 남았습니다.",
            "questions": [
                {"agency": "시·군·구청", "question": "대피 결정은 누가, 언제 내리며 주민에게 어떻게 알립니까?"},
                {"agency": "소방서", "question": "요양원 입소자 38명은 어떤 순서와 수단으로 옮깁니까?"},
            ],
        },
        {
            "time": "15:10",
            "situation": "바람이 더 강해져 불길이 국도 쪽으로 번질 우려가 있습니다.",
            "questions": [
                {"agency": "경찰서", "question": "국도 가상1호선의 어느 구간을 언제부터 통제합니까?"},
            ],
        },
    ],
    "key_issues": ["대피 결정 시점", "취약시설 이동 지원", "국도 통제와 우회로"],
    # 가상 상황도 좌표 (0~100, x=동쪽, y=북쪽). 북서풍(315도) → 남동쪽(135도) 확산
    "map": {
        "meters_per_unit": 45,  # 좌표 1칸의 실제 거리(m). 마을까지 약 1.5km
        # 발화 지점 북쪽에 능선, 마을 쪽으로 낮아지는 지형
        "hills": [
            {"name": "가상 푸른봉", "x": 15, "y": 88, "height_m": 320, "r": 34},
            {"name": "가상 솔고개", "x": 46, "y": 78, "height_m": 240, "r": 36},
            {"name": "가상 솔바람뒷산", "x": 79, "y": 53, "height_m": 190, "r": 34},
        ],
        "ignition": {"x": 22, "y": 80},
        "fire_area": {"x": 32, "y": 70, "r": 10},
        "wind": {"direction_deg": 315, "speed_ms": 8},
        "spread": {"direction_deg": 135, "length": 28},
        "villages": [{"name": "가상마을 솔바람마을", "x": 64, "y": 40, "residents": 143}],
        "facilities": [{"name": "가상 햇살요양원", "x": 74, "y": 33, "kind": "요양원"}],
        "roads": [
            {"name": "국도 가상1호선", "points": [{"x": 0, "y": 14}, {"x": 55, "y": 16}, {"x": 100, "y": 12}]},
            {"name": "마을 진입로", "points": [{"x": 55, "y": 16}, {"x": 60, "y": 28}, {"x": 64, "y": 40}]},
        ],
        "staging": {"name": "가상 마을회관 앞 집결지", "x": 84, "y": 22},
    },
}

# 피드백 모의 응답: AI는 '어떤 요소를 채웠는지'만 고르고, 1/2/3단계는 코드가 정한다.
_MOCK_FEEDBACK = {
    "items": [
        {
            "id": "W01",
            "met_elements": ["W01-E1", "W01-E3"],
            "comment": "전파 대상과 수단은 적었지만, 누가 언제 알리는지가 없습니다.",
            "follow_up_questions": ["상황을 알리는 책임자는 누구입니까?", "확산을 확인한 뒤 몇 시까지 알립니까?"],
        },
        {
            "id": "W03",
            "met_elements": ["W03-E1", "W03-E4"],
            "comment": "결정 주체와 대피 장소는 있으나 대상 인원과 이동 지원이 빠졌습니다.",
            "follow_up_questions": ["대피 대상은 몇 명입니까?", "요양원 입소자 38명은 무엇으로 옮깁니까?"],
        },
        {
            "id": "W05",
            "met_elements": ["W05-E1"],
            "comment": "필요한 자원만 적혀 있고 요청 절차가 없습니다.",
            "follow_up_questions": ["누가 어떤 경로로 요청합니까?", "집결지는 어디입니까?"],
        },
        {
            "id": "W07",
            "met_elements": ["W07-E1", "W07-E2", "W07-E3", "W07-E4"],
            "comment": "근거와 예측, 영향 대상, 판단 주체가 구체적입니다.",
            "follow_up_questions": ["언제 다시 판단합니까?"],
        },
        {
            "id": "W08",
            "met_elements": ["W08-E1", "W08-E3", "W08-E4"],
            "comment": "통제 구역과 수행 주체는 있으나 인력이 부족할 때의 대안이 없습니다.",
            "follow_up_questions": ["통제 인력이 부족하면 누가 대신합니까?", "통제를 누가 결정합니까?"],
        },
    ],
    "missed_points": [
        "대피 대상 인원과 취약시설(요양원) 이동 지원 방법이 빠져 있습니다.",
        "진화 자원을 누가 어떤 경로로 요청하는지 없습니다.",
        "통제 인력이 부족할 때의 대안이 없습니다.",
    ],
    "discussion_questions": [
        "헬기가 도착하기 전 30분 동안 지상 인력은 어디에 배치합니까?",
        "마을 진입로가 막히면 대피 경로를 어떻게 바꿉니까?",
        "기관 간 상황 공유는 어떤 방법으로 몇 분마다 합니까?",
    ],
    # 확정된 역할 표가 있을 때만 쓰인다 (표가 없으면 코드가 무시한다)
    "role_check": {
        "verdict": "일부 부합",
        "comment": "대응안의 대피 안내는 역할 표와 맞지만, 표에 있는 취약시설 이동 지원이 빠져 있습니다.",
    },
}

# 매뉴얼에서 기관별 역할·임무를 뽑은 모의 응답 (가상 내용)
_MOCK_ROLES = {
    "agencies": [
        {"name": "시·군·구청", "role": "(모의) 현장 총괄, 대피 결정과 주민 안내, 자원 요청 창구"},
        {"name": "산림부서", "role": "(모의) 산불 확산 예측, 진화 인력·헬기 운영 조정"},
        {"name": "소방서", "role": "(모의) 인명 구조와 진화 지원, 취약시설 입소자 이동 지원"},
        {"name": "경찰서", "role": "(모의) 통제 구역 교통 통제, 진화 차량 진입로 확보"},
        {"name": "마을 주민(이장)", "role": "(모의) 고령 가구 방문 안내, 대피 여부 확인 보고"},
        {"name": "읍·면·동사무소", "role": "(모의) 주민 명단 확인, 대피소 운영 지원"},
    ]
}


def _mock_response(mock_kind):
    """모의 모드에서 돌려줄 예시 응답(JSON 글자)을 고른다."""
    if mock_kind == "scenario":
        return json.dumps(_MOCK_SCENARIO, ensure_ascii=False)
    if mock_kind == "feedback":
        return json.dumps(_MOCK_FEEDBACK, ensure_ascii=False)
    if mock_kind == "roles":
        return json.dumps(_MOCK_ROLES, ensure_ascii=False)
    raise LLMError("모의 응답 종류는 'scenario', 'feedback', 'roles' 중 하나여야 합니다.")


def is_mock():
    """모의 모드(MOCK_LLM=1)인가?"""
    return os.getenv("MOCK_LLM") == "1"


def _api_message(e):
    """화면에 보여 줄 안내를 만든다. 원인을 구분할 수 있게 끝에 오류 번호만 붙인다."""
    if e.code == 429:
        return RATE_LIMIT_MESSAGE
    return f"{_api_reason(e)} (오류 번호 {e.code})"


def _api_reason(e):
    """Gemini가 돌려준 오류 번호를 쉬운 한국어로 바꾼다. 원문은 보여 주지 않는다 (키 보호)."""
    code = e.code
    detail = str(e.details)  # 원인을 가르는 데만 쓰고 화면에는 내보내지 않는다
    bad_key = "API_KEY_INVALID" in detail or "API key not valid" in detail
    if code == 401 or (code == 400 and bad_key):
        return "API 키가 올바르지 않습니다. .env 파일의 GEMINI_API_KEY를 확인해 주세요."
    if code == 400:
        return "AI가 요청을 받지 않았습니다. GEMINI_MODEL 이름과 매뉴얼 분량을 확인해 주세요."
    if code == 403:
        return "이 API 키로는 사용할 권한이 없습니다. AI Studio에서 키와 모델 설정을 확인해 주세요."
    if code == 404:
        return "모델을 찾을 수 없습니다. .env 파일의 GEMINI_MODEL 이름을 AI Studio에서 확인해 주세요."
    if code == 504:
        return "AI 응답이 시간 안에 오지 않았습니다. 잠시 후 다시 시도해 주세요."
    if code >= 500:
        return "AI 서비스에서 오류가 났거나 혼잡합니다. 잠시 후 다시 시도해 주세요."
    return "AI 호출 중 오류가 발생했습니다. 설정을 확인해 주세요."


def _request(client, model, user_prompt, config):
    """한 번 묻는다. 호출 한도(429)나 혼잡(503)이면 5초 기다렸다가 한 번만 더 시도한다."""
    from google.genai import errors

    try:
        return client.models.generate_content(model=model, contents=user_prompt, config=config)
    except errors.APIError as e:
        if e.code not in RETRY_CODES:
            raise
    time.sleep(RATE_LIMIT_WAIT)
    return client.models.generate_content(model=model, contents=user_prompt, config=config)


def call_llm(
    system_prompt,
    user_prompt,
    json_mode=False,
    timeout=DEFAULT_TIMEOUT,
    mock_kind="scenario",
):
    """AI에게 질문하고 답을 글자로 돌려준다.

    json_mode : True 이면 JSON 형식으로 답하게 한다.
    timeout   : 응답을 기다리는 최대 시간(초). 기본 120초.
    mock_kind : 모의 모드에서 어떤 예시를 쓸지 ('scenario', 'feedback', 'roles').
    실패하면 LLMError 를 던진다 (메시지는 한국어, API 키는 절대 포함하지 않음).
    """
    # 1) 모의 모드: AI를 부르지 않는다
    if is_mock():
        return _mock_response(mock_kind)

    # 2) 키와 모델 이름 확인 (값은 화면이나 로그에 쓰지 않는다)
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    model = os.getenv("GEMINI_MODEL", "").strip()
    if not api_key:
        raise LLMError("GEMINI_API_KEY가 설정되지 않았습니다. .env 파일을 확인해 주세요.")
    if not model:
        raise LLMError("GEMINI_MODEL이 설정되지 않았습니다. .env 파일을 확인해 주세요.")
    if not api_key.isascii():  # 설명 글 같은 것을 키 자리에 넣은 경우
        raise LLMError("GEMINI_API_KEY에 한글 등 키가 아닌 글자가 있습니다. .env 파일을 확인해 주세요.")

    # 3) Gemini 호출 (필요할 때만 불러온다)
    from google import genai
    from google.genai import errors, types

    try:
        import httpx2 as httpx  # google-genai 가 쓰는 통신 도구
    except ImportError:
        import httpx

    try:
        client = genai.Client(
            api_key=api_key,
            vertexai=False,
            http_options=types.HttpOptions(timeout=int(timeout * 1000)),  # 단위: 1/1000초
        )
        config = types.GenerateContentConfig(
            system_instruction=system_prompt,
            response_mime_type="application/json" if json_mode else None,
        )
        # JSON을 요청했는데 깨진 답이 오면 한 번 더 묻는다
        for _ in range(2 if json_mode else 1):
            text = _request(client, model, user_prompt, config).text
            if not text:
                raise LLMError("AI가 빈 답을 돌려줬습니다. 다시 시도해 주세요.")
            if not json_mode:
                return text
            try:
                json.loads(text)
                return text
            except ValueError:
                continue
        raise LLMError("AI 답을 JSON 형식으로 읽을 수 없었습니다. 다시 시도해 주세요.")
    except LLMError:
        raise
    except errors.APIError as e:
        raise LLMError(_api_message(e)) from None
    except httpx.TimeoutException:
        raise LLMError(f"AI 응답이 {timeout}초 안에 오지 않았습니다. 잠시 후 다시 시도해 주세요.") from None
    except httpx.TransportError:
        raise LLMError("AI 서비스에 연결하지 못했습니다. 인터넷 연결을 확인해 주세요.") from None
    except Exception:
        # 원문 오류에는 설정값이 섞일 수 있어서 화면에는 보여 주지 않는다
        raise LLMError("AI를 호출하는 중 예상하지 못한 문제가 생겼습니다. 설정을 확인해 주세요.") from None
