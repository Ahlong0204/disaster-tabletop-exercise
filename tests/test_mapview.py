# core/mapview.py 테스트: 어떤 데이터가 와도 에러 없이 그림을 만들어야 한다
import copy

import pytest

import core.mapview as mv
from core.llm import _MOCK_SCENARIO

GOOD = _MOCK_SCENARIO["map"]
PNG_HEADER = b"\x89PNG"


def _draw(data):
    fig, used_default = mv.draw_situation_map(data)
    assert mv.to_png(fig).startswith(PNG_HEADER)
    return used_default


def test_정상_데이터():
    assert _draw(GOOD) is False


def test_빠진_필드는_기본_지도():
    data = copy.deepcopy(GOOD)
    del data["staging"]
    assert _draw(data) is True
    assert _draw(None) is True


@pytest.mark.parametrize("bad", [150, -1, "50", None])
def test_범위_밖_좌표는_기본_지도(bad):
    data = copy.deepcopy(GOOD)
    data["villages"][0]["x"] = bad
    assert _draw(data) is True


def test_등고선과_축척이_틀려도_지도는_그린다():
    assert _draw(dict(GOOD, hills="x", meters_per_unit=-5)) is False


def test_한글_글꼴이_없어도_그린다(monkeypatch):
    monkeypatch.setattr(mv, "find_korean_font", lambda: None)
    assert _draw(GOOD) is False


def test_본문과_지도_방향_비교():
    s = copy.deepcopy(_MOCK_SCENARIO)
    assert mv.direction_mismatch(s) == []
    s["map"]["wind"]["direction_deg"] = 135  # 본문은 북서풍인데 지도는 남동풍
    assert mv.direction_mismatch(s) == ["풍향"]


def test_이름에서_가상을_뺀다():
    assert mv.short_name("가상마을 솔바람마을") == "솔바람마을"
    assert mv.short_name("가상 햇살요양원") == "햇살요양원"
    assert mv.short_name("국도 가상1호선") == "국도 가상1호선"


CROWDED = dict(
    GOOD,
    hills=[{"name": "가상봉우리 A", "x": 30, "y": 70, "height_m": 350, "r": 25}],
    ignition={"x": 35, "y": 65}, fire_area={"x": 40, "y": 55, "r": 10},
    villages=[{"name": "가상마을 솔밭골", "x": 65, "y": 35, "residents": 85}],
    facilities=[{"name": "가상요양원", "x": 60, "y": 40, "kind": "요양원"}],
    roads=[{"name": "가상로(주 진입로)", "points": [{"x": 65, "y": 35}, {"x": 80, "y": 10}]}],
    staging={"name": "가상 집결지", "x": 75, "y": 21},
)


@pytest.mark.parametrize("data", [GOOD, CROWDED])
def test_이름표가_서로_겹치지_않는다(data):
    fig, used_default = mv.draw_situation_map(data)
    boxes = fig.label_boxes
    assert not used_default and len(boxes) >= 5
    for i, a in enumerate(boxes):
        for b in boxes[i + 1:]:
            assert mv._overlap(a, b) < 1e-6
