# 문서에 넣을 화면 캡처를 자동으로 만든다 (개발용 도구, 앱 코드는 바꾸지 않는다)
#
#   .\.venv\Scripts\python.exe scripts\capture_screens.py          # 01~04 (모의 모드, AI 호출 없음)
#   .\.venv\Scripts\python.exe scripts\capture_screens.py --real   # 01~06 (실제 AI)
#
# - API 키는 이 스크립트가 읽지도 출력하지도 않는다 (앱이 .env 에서 직접 읽는다).
# - 05, 06 은 --real 일 때만 만든다. 결과가 어떻든 한 번 찍은 그대로 저장한다.
# - 모든 장면을 다 찍었을 때만 docs/screenshots/ 에 저장한다 (섞이지 않게).
import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
PORT = 8597
URL = f"http://localhost:{PORT}"
WIDTH = 1280
AI_TIMEOUT = 400_000  # AI 응답을 기다리는 최대 시간(1/1000초). 앱의 재시도까지 감안

ANSWER_VAGUE = "경찰에 협조를 요청해 통제하고 교통을 관리한다."
ANSWER_CONCRETE = (
    "산불 담당 부서가 14:40 ○○ 입산로 입구부터 ○○ 마을 진입 교차로까지를 통제구역으로 정한다. "
    "14:50부터 경찰이 차량 통행을 통제하고 진화 차량 진입로를 확보한다. "
    "경찰 인력이 부족하면 시 공무원과 의용소방대가 주요 길목을 대신 통제한다."
)


class CaptureError(Exception):
    """캡처를 계속할 수 없을 때. 어느 화면인지 알려 준다."""


def start_server(mock):
    """앱을 별도 포트에서 띄운다. 모드는 이 실행에만 적용하고 .env 는 고치지 않는다."""
    with socket.socket() as s:
        if s.connect_ex(("localhost", PORT)) == 0:
            raise CaptureError(f"{PORT} 포트를 이미 다른 프로그램이 쓰고 있습니다.")
    env = dict(os.environ, MOCK_LLM="1" if mock else "0")
    server = subprocess.Popen(
        [sys.executable, "-m", "streamlit", "run", "app.py",
         "--server.headless", "true", "--server.port", str(PORT),
         "--browser.gatherUsageStats", "false", "--client.toolbarMode", "viewer"],
        cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    for _ in range(90):
        try:
            urllib.request.urlopen(URL + "/_stcore/health", timeout=1)
            return server
        except Exception:
            time.sleep(1)
    server.terminate()
    raise CaptureError("앱이 시작되지 않았습니다.")


class Screen:
    """브라우저 화면 조작 모음."""

    def __init__(self, page, out_dir):
        self.page = page
        self.out = out_dir

    def settle(self, ms=1500):
        """화면이 다시 그려질 때까지 잠깐 기다린다."""
        self.page.wait_for_timeout(ms)
        self.page.wait_for_selector('[data-testid="stSpinner"]', state="detached", timeout=AI_TIMEOUT)
        self.page.wait_for_timeout(500)

    def check_error(self, where):
        """빨간 오류 상자가 있으면 멈춘다."""
        errors = self.page.locator('[data-testid="stAlertContentError"]')
        if errors.count():
            text = errors.first.inner_text()
            if "호출 한도" in text:
                raise CaptureError(f"{where}: 호출 한도(429)에 걸렸습니다. 잠시 뒤에 다시 실행해 주세요.")
            raise CaptureError(f"{where}: 앱 오류 안내 - {text}")

    def button(self, name):
        return self.page.get_by_role("button", name=name)

    def click(self, name, where):
        self.button(name).click()
        self.settle()
        self.check_error(where)

    def pick(self, box_index, label):
        """여러 개 선택 칸에서 항목 하나를 고른다."""
        box = self.page.locator('[data-testid="stMultiSelect"]').nth(box_index)
        box.evaluate("e => e.scrollIntoView({block: 'center'})")
        self.page.wait_for_timeout(500)
        box.locator("input").click()
        self.page.wait_for_timeout(500)
        self.page.locator('[role="option"]:visible').filter(has_text=label).first.click()
        self.settle(1000)

    def write(self, label, text):
        """글 입력칸에 쓰고 저장되게 한다."""
        area = self.page.get_by_role("textbox", name=label)
        area.fill(text)
        area.press("Tab")
        self.settle(1000)

    def fit(self):
        """내용이 잘리지 않게 창 높이를 내용 높이에 맞춘다."""
        self.page.set_viewport_size({"width": WIDTH, "height": 900})
        self.page.wait_for_timeout(500)
        height = self.page.evaluate(
            "() => document.querySelector('[data-testid=\"stMainBlockContainer\"]').scrollHeight"
        )
        self.page.set_viewport_size({"width": WIDTH, "height": int(height) + 80})
        self.page.wait_for_timeout(1500)
        self.page.mouse.click(5, 5)  # 입력칸의 커서와 열린 목록을 없앤다
        self.page.wait_for_timeout(500)

    def shot(self, name, bottom_of=None):
        """화면을 저장한다. bottom_of 를 주면 그 요소 위까지만 잘라 찍는다."""
        self.fit()
        path = str(self.out / name)
        if bottom_of is None:
            self.page.screenshot(path=path)
        else:
            y = bottom_of.bounding_box()["y"]
            self.page.screenshot(path=path, clip={"x": 0, "y": 0, "width": WIDTH, "height": y - 8})
        print(f"  찍음: {name}")
        self.page.set_viewport_size({"width": WIDTH, "height": 900})


def run(real, out_dir):
    data = json.loads((ROOT / "samples" / "wildfire_issues.json").read_text(encoding="utf-8"))
    inputs, samples = data["step1_input"], data["step3_responses"]
    server = start_server(mock=not real)
    where = "시작"
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": WIDTH, "height": 900})
            s = Screen(page, out_dir)
            page.goto(URL)
            page.wait_for_selector('[data-testid="stMultiSelect"]', timeout=60_000)
            s.settle()

            where = "① 입력 화면"
            page.locator('input[type="file"]').set_input_files(str(ROOT / "samples" / "sample_manual.txt"))
            s.settle(2500)
            s.click("역할 추출", where)
            s.button("이 표로 확정").wait_for(timeout=AI_TIMEOUT)
            for agency in inputs["agencies"]:
                s.pick(0, agency)
            for issue in inputs["issues"]:
                s.pick(1, issue)
            s.write("현장 애로사항 (짧게 직접 쓰기, 선택)", inputs["issue_text"])
            s.click("이 표로 확정", where)
            page.get_by_text("역할 표가 확정되었습니다").wait_for()
            s.shot("01_input.png")

            where = "② 시나리오 화면"
            s.click("다음 →", where)
            started = time.time()
            s.click("시나리오 생성", where)
            page.get_by_text("시간대별 상황과 토의 질문").wait_for(timeout=AI_TIMEOUT)
            print(f"  시나리오 생성 시간: 약 {time.time() - started:.0f}초")
            for note in page.locator('[data-testid="stAlertContentWarning"], [data-testid="stAlertContentInfo"]').all():
                print("  화면 안내:", note.inner_text())
            s.shot("02_scenario.png")
            s.fit()
            page.locator('[data-testid="stImage"] img').first.screenshot(path=str(out_dir / "03_map.png"))
            print("  찍음: 03_map.png")
            page.set_viewport_size({"width": WIDTH, "height": 900})

            where = "③ 대응안 입력 화면"
            s.click("다음 →", where)
            s.write("W01 상황 전파", samples["W01_원론"])
            s.write("W03 대피", samples["W03_구체"])
            s.shot("04_response.png")
            if not real:
                browser.close()
                return

            where = "④ 피드백 (원론 답변)"
            s.write("W01 상황 전파", "")
            s.write("W03 대피", "")
            s.write("W08 통제와 교통 관리", ANSWER_VAGUE)
            feedback_shot(s, "피드백 받기", "05_feedback_level1.png", where)

            where = "④ 피드백 (구체 답변)"
            s.click("← 이전", where)
            s.write("W08 통제와 교통 관리", ANSWER_CONCRETE)
            feedback_shot(s, "다시 받기", "06_feedback_level3.png", where)
            browser.close()
    except CaptureError:
        raise
    except Exception as e:
        # 요소를 못 찾는 등 자동화가 막힌 경우: 어느 화면인지 알려 준다 (우회하지 않는다)
        raise CaptureError(f"{where}: 화면 자동 조작이 막혔습니다 ({type(e).__name__}).") from None
    finally:
        server.terminate()


def feedback_shot(s, button, name, where):
    """④로 가서 피드백을 받고, '놓친 사항' 위까지(안내와 W08 결과)를 찍는다."""
    s.click("다음 →", where)
    s.click(button, where)
    s.page.get_by_text("점검 항목별 결과").wait_for(timeout=AI_TIMEOUT)
    stale = s.page.get_by_text("대응안이 바뀌었습니다")
    if stale.count():
        raise CaptureError(f"{where}: 새 피드백을 받지 못했습니다.")
    head = s.page.get_by_text("W08 통제와 교통 관리 —").first
    head.wait_for()
    print(f"  판정: {head.inner_text()}")
    s.shot(name, bottom_of=s.page.get_by_role("heading", name="놓친 사항"))


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="화면 캡처 만들기")
    parser.add_argument("--real", action="store_true", help="실제 AI로 01~06을 찍는다")
    parser.add_argument("--out", default=str(ROOT / "docs" / "screenshots"), help="저장 폴더")
    args = parser.parse_args()
    target = Path(args.out)

    print("실제 AI 모드 (01~06)" if args.real else "모의 모드 (01~04, AI 호출 없음)")
    with tempfile.TemporaryDirectory() as tmp:
        try:
            run(args.real, Path(tmp))
        except CaptureError as e:
            print(f"중단: {e}")
            print("저장 폴더는 바꾸지 않았습니다.")
            return 1
        target.mkdir(parents=True, exist_ok=True)
        for file in sorted(Path(tmp).glob("*.png")):
            shutil.copy(file, target / file.name)
            print(f"저장: {target / file.name} ({file.stat().st_size / 1024:,.0f} KB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
