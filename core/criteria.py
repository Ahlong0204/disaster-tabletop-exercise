# 점검 기준 파일(criteria/*.json)을 읽는 코드
# 재난 유형별 내용은 코드에 넣지 않고 json 파일에만 둔다.
# 새 유형을 넣고 싶으면 criteria 폴더에 json 파일만 추가하면 된다.
import json
import sys
from pathlib import Path

# 이 파일(core/criteria.py)의 한 칸 위 폴더 안의 criteria 폴더
CRITERIA_DIR = Path(__file__).resolve().parent.parent / "criteria"


def list_disaster_types():
    """점검 기준 파일이 있는 재난 유형 이름 목록을 돌려준다."""
    types = []
    for path in sorted(CRITERIA_DIR.glob("*.json")):
        with open(path, encoding="utf-8") as f:
            types.append(json.load(f)["disaster_type"])
    return types


def load_criteria(disaster_type):
    """재난 유형 이름(예: '산불')에 맞는 점검 기준을 읽어서 돌려준다."""
    for path in sorted(CRITERIA_DIR.glob("*.json")):
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if data.get("disaster_type") == disaster_type:
            return data
    raise ValueError(f"'{disaster_type}'의 점검 기준 파일이 criteria 폴더에 없습니다.")


if __name__ == "__main__":
    # 터미널에서 확인용: python -m core.criteria
    sys.stdout.reconfigure(encoding="utf-8")  # 윈도우에서 한글이 깨지지 않게
    for name in list_disaster_types():
        c = load_criteria(name)
        print(f"[{c['disaster_type']}] ({c['category']}) - {c['status']}")
        print("주요 법령:", ", ".join(law["name"] for law in c["main_laws"]))
        print("참여 기관:", ", ".join(a["name"] for a in c["agencies"]))
        print("점검 항목:")
        for item in c["checklist"]:
            print(f"  {item['id']} {item['item']}: {item['question']}")
            # 구체성 기준이 있는 항목은 요소와 3단계 규칙도 보여 준다
            if "elements" in item:
                rule = item["level3_rule"]
                alt = " + 대안" if rule["require_alternative"] else ""
                labels = ", ".join(e["label"] for e in item["elements"])
                print(f"      요소: {labels}")
                print(f"      3단계: 요소 {rule['min_elements']}개 이상{alt}")
            else:
                print("      (구체성 기준 아직 없음)")
