# 매뉴얼 파일 읽기: txt / pdf / docx 에서 글을 뽑고, 분량을 제한한다.
# 그리고 매뉴얼에서 기관별 역할·임무를 AI로 뽑는다.
import io
import json
from pathlib import Path

from core.llm import LLMError, call_llm
from core.prompts import build_roles_prompt

MAX_CHARS = 15000  # AI에게 보내는 글자 수 제한 (넘으면 앞부분만 쓴다)
MAX_BYTES = 5 * 1024 * 1024  # 파일 크기 제한 5MB
MAX_AGENCIES = 20  # 역할 표에 넣을 최대 기관 수


class ManualError(Exception):
    """매뉴얼을 읽지 못할 때 쓰는 오류. 메시지는 사용자에게 보여 줘도 되는 한국어 문장."""


def _read_txt(data):
    # 한글 텍스트 파일은 utf-8 또는 cp949(윈도우 메모장 옛 방식)인 경우가 많다
    for enc in ("utf-8-sig", "cp949"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    raise ManualError("텍스트 파일의 글자 형식을 읽지 못했습니다. UTF-8로 저장해서 다시 올려 주세요.")


def _read_pdf(data):
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted:
        raise ManualError("암호가 걸린 PDF입니다. 암호를 풀고 다시 올려 주세요.")
    parts = []
    total = 0
    for page in reader.pages:
        text = page.extract_text() or ""
        parts.append(text)
        total += len(text)
        if total > MAX_CHARS * 2:  # 충분히 읽었으면 멈춘다 (큰 파일 시간 절약)
            break
    return "\n".join(parts)


def _read_docx(data):
    from docx import Document

    doc = Document(io.BytesIO(data))
    parts = [p.text for p in doc.paragraphs]
    for table in doc.tables:  # 표 안의 글도 읽는다
        for row in table.rows:
            parts.append(" | ".join(cell.text.strip() for cell in row.cells))
    return "\n".join(parts)


def extract_text(filename, data):
    """파일 이름과 내용(bytes)으로 글을 뽑아 (글, 잘렸는지) 를 돌려준다. 실패하면 ManualError."""
    ext = Path(filename).suffix.lower()
    if ext not in (".txt", ".pdf", ".docx"):
        if ext == ".doc":
            raise ManualError("옛 워드 형식(.doc)은 읽을 수 없습니다. .docx로 저장해서 올려 주세요.")
        raise ManualError("txt, pdf, docx 파일만 올릴 수 있습니다.")
    if len(data) > MAX_BYTES:
        raise ManualError("파일이 너무 큽니다. 5MB 이하 파일을 올려 주세요.")

    try:
        text = {".txt": _read_txt, ".pdf": _read_pdf, ".docx": _read_docx}[ext](data)
    except ManualError:
        raise
    except Exception:
        raise ManualError("파일을 읽는 중 문제가 생겼습니다. 파일이 깨졌는지 확인해 주세요.") from None

    # 빈 줄을 정리한다
    lines = [line.strip() for line in text.splitlines()]
    text = "\n".join(line for line in lines if line)
    if not text:
        raise ManualError("파일에서 글을 읽지 못했습니다. 스캔한 이미지 PDF라면 글자가 있는 파일로 올려 주세요.")

    truncated = len(text) > MAX_CHARS
    return text[:MAX_CHARS], truncated


def extract_roles(manual_text, known_agencies):
    """매뉴얼 글에서 기관별 역할·임무를 AI로 뽑아 {기관 이름: 역할} 로 돌려준다.

    AI 호출이 실패하면 LLMError 가 난다.
    """
    system, user = build_roles_prompt(manual_text, known_agencies)
    data = None
    for _ in range(2):  # JSON을 못 읽으면 한 번 더 묻는다
        text = call_llm(system, user, json_mode=True, mock_kind="roles")
        try:
            data = json.loads(text)
        except ValueError:
            continue
        if isinstance(data, dict):
            break
        data = None
    if data is None:
        raise LLMError("AI 답을 읽을 수 없었습니다. 다시 시도해 주세요.")

    roles = {}
    rows = data.get("agencies")
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        name, role = row.get("name"), row.get("role")
        if isinstance(name, str) and name.strip() and name.strip() not in roles:
            roles[name.strip()] = role.strip() if isinstance(role, str) else ""
        if len(roles) >= MAX_AGENCIES:
            break
    if not roles:
        raise LLMError("매뉴얼에서 기관별 역할을 찾지 못했습니다. 매뉴얼 내용을 확인해 주세요.")
    return roles
