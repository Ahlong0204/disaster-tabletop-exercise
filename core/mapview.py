# 가상 상황도 그리기: 시나리오 JSON의 map 좌표(0~100)로 그림을 그린다.
#   - 좌표: x는 동쪽, y는 북쪽으로 갈수록 커진다.
#   - 각도: 0=북, 90=동 (시계방향). 풍향은 '불어오는 쪽', 확산은 '번져 가는 쪽'.
# 터미널에서 그림 확인: python -m core.mapview  (situation_map.png 파일을 만든다)
import io
import math
import re

import numpy as np
from matplotlib import font_manager
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.lines import Line2D
from matplotlib.patches import Circle, Ellipse, Patch, Polygon, Rectangle

DISCLAIMER = "가상 상황도입니다. 실제 지명·지형과 무관합니다."
KOREAN_FONTS = ["Malgun Gothic", "NanumGothic", "AppleGothic", "Noto Sans CJK KR", "Noto Sans KR"]

# map 값이 잘못됐을 때 쓰는 기본 예시 (시나리오와 헷갈리지 않게 '예시'라고 쓴다)
DEFAULT_MAP = {
    "meters_per_unit": 50,
    "hills": [{"name": "예시 봉우리", "x": 20, "y": 86, "height_m": 300, "r": 30}],
    "ignition": {"x": 20, "y": 78},
    "fire_area": {"x": 30, "y": 68, "r": 10},
    "wind": {"direction_deg": 315, "speed_ms": 5},
    "spread": {"direction_deg": 135, "length": 28},
    "villages": [{"name": "예시 마을", "x": 66, "y": 40, "residents": 100}],
    "facilities": [{"name": "예시 취약 시설", "x": 76, "y": 32, "kind": "요양시설"}],
    "roads": [{"name": "예시 도로(진입로)", "points": [{"x": 0, "y": 15}, {"x": 55, "y": 18}, {"x": 66, "y": 40}]}],
    "staging": {"name": "예시 집결지", "x": 85, "y": 18},
}


def find_korean_font():
    """컴퓨터에 설치된 한글 글꼴 이름을 돌려준다. 없으면 None."""
    installed = {f.name for f in font_manager.fontManager.ttflist}
    return next((name for name in KOREAN_FONTS if name in installed), None)


def short_name(name):
    """그림에 쓸 이름: 앞의 '가상', '가상마을', '가상시'를 뺀다.

    '가상1호선'처럼 숫자가 바로 붙은 것은 실제 도로 번호로 보일 수 있어 그대로 둔다.
    """
    return re.sub(r"가상(?:마을|시)?\s+", "", name).strip()[:20] or name[:20]


# ---- 값 검사 ----
def _num(v, low=0, high=100):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and low <= v <= high


def _name(v):
    return isinstance(v, str) and v.strip() != ""


def _point(p):
    return isinstance(p, dict) and _num(p.get("x")) and _num(p.get("y"))


def _place(p):
    return _point(p) and _name(p.get("name"))


def is_valid_map(m):
    """지도를 그리는 데 필요한 값이 모두 있고 범위 안인지 확인한다."""
    if not isinstance(m, dict):
        return False
    fire, wind, spread = m.get("fire_area"), m.get("wind"), m.get("spread")
    villages, facilities, roads = m.get("villages"), m.get("facilities"), m.get("roads")
    if not (_point(m.get("ignition")) and _point(fire) and _num(fire.get("r"), 0.1)):
        return False
    if not (isinstance(wind, dict) and _num(wind.get("direction_deg"), 0, 360)
            and _num(wind.get("speed_ms"), 0, 100)):
        return False
    if not (isinstance(spread, dict) and _num(spread.get("direction_deg"), 0, 360)
            and _num(spread.get("length"))):
        return False
    if not (isinstance(villages, list) and villages
            and all(_place(v) and _num(v.get("residents"), 0, 10**7) for v in villages)):
        return False
    if not (isinstance(facilities, list) and all(_place(f) for f in facilities)):
        return False
    if not (isinstance(roads, list) and roads and all(
            isinstance(r, dict) and _name(r.get("name")) and isinstance(r.get("points"), list)
            and len(r["points"]) >= 2 and all(_point(p) for p in r["points"]) for r in roads)):
        return False
    return _place(m.get("staging"))


def valid_hills(m):
    """등고선에 쓸 봉우리 목록. 값이 잘못된 것은 빼고, 없으면 빈 목록 (등고선만 생략)."""
    hills = m.get("hills") if isinstance(m, dict) else None
    if not isinstance(hills, list):
        return []
    return [h for h in hills
            if _place(h) and _num(h.get("height_m"), 1, 3000) and _num(h.get("r"), 1, 100)][:5]


def _draw_contours(ax, hills, label, tag, marks):
    """봉우리를 중심으로 약식 등고선을 그린다 (실제 측량이 아닌 모양 표현)."""
    grid = np.linspace(0, 100, 201)
    gx, gy = np.meshgrid(grid, grid)
    layers = [h["height_m"] * np.exp(-((gx - h["x"]) ** 2 + (gy - h["y"]) ** 2) / (2 * (h["r"] / 2) ** 2))
              for h in hills]
    # 가까운 봉우리끼리 부드럽게 이어져 능선처럼 보이게 합친다
    z = sum(layer ** 4 for layer in layers) ** 0.25
    top = max(h["height_m"] for h in hills)
    step = next((s for s in (10, 20, 50, 100, 200, 500) if top / s <= 7), 500)
    levels = np.arange(step, z.max(), step)
    if len(levels):
        lines = ax.contour(gx, gy, z, levels=levels, colors="#a1887f", linewidths=0.8, zorder=1)
        ax.clabel(lines, fmt="%d", fontsize=7)
    for i, h in enumerate(hills, 1):
        ax.plot(h["x"], h["y"], marker="^", markersize=6, color="#5d4037", zorder=5)
        marks.append(_box(h["x"], h["y"], 1.2))
        tag(_around(h["x"], h["y"]), label(f"{short_name(h['name'])} {h['height_m']}m", f"H{i} {h['height_m']}m"),
            size=7.5, color="#5d4037")


def _draw_compass(ax, cx, cy, text_style):
    """방위표: 8방향 눈금과 N/E/S/W, 방위각(0·90·180·270도)을 그린다."""
    ax.add_patch(Circle((cx, cy), 6, facecolor="white", alpha=0.85, edgecolor="#333333", zorder=7))
    for deg in range(0, 360, 45):
        ux, uy = math.sin(math.radians(deg)), math.cos(math.radians(deg))
        inner = 4 if deg % 90 == 0 else 5
        ax.plot([cx + ux * inner, cx + ux * 6], [cy + uy * inner, cy + uy * 6],
                color="#333333", linewidth=1, zorder=8)
    for deg, name in [(0, "N"), (90, "E"), (180, "S"), (270, "W")]:
        ux, uy = math.sin(math.radians(deg)), math.cos(math.radians(deg))
        ax.text(cx + ux * 8.6, cy + uy * 8.6, f"{name} {deg}°", fontsize=7, ha="center", va="center",
                zorder=8, clip_on=True, **text_style)
    # 바늘: 북쪽은 빨강, 남쪽은 회색
    ax.add_patch(Polygon([(cx - 1.1, cy), (cx, cy + 4.2), (cx + 1.1, cy)], color="#c62828", zorder=8))
    ax.add_patch(Polygon([(cx - 1.1, cy), (cx, cy - 4.2), (cx + 1.1, cy)], color="#9e9e9e", zorder=8))


def scale_bar_length(meters_per_unit):
    """축척 막대 길이(m): 지도 폭의 25% 안에서 가장 큰 보기 좋은 값."""
    fits = [m for m in (100, 200, 500, 1000, 2000, 5000, 10000, 20000) if m / meters_per_unit <= 25]
    return fits[-1] if fits else 100


def _draw_scale_bar(ax, meters_per_unit, text_style):
    """왼쪽 아래에 두 칸짜리 축척 막대를 그린다."""
    length = scale_bar_length(meters_per_unit)
    width = length / meters_per_unit
    x, y = 4, 4
    ax.add_patch(Rectangle((x - 2, y - 2), width + 8, 7.5, facecolor="white", alpha=0.85, zorder=7))
    for i, color in enumerate(["#222222", "white"]):
        ax.add_patch(Rectangle((x + width / 2 * i, y), width / 2, 1.2, facecolor=color,
                               edgecolor="#222222", linewidth=0.8, zorder=8))
    end = f"{length / 1000:g} km" if length >= 1000 else f"{length} m"
    for tx, s in [(x, "0"), (x + width, end)]:
        ax.text(tx, y + 2, s, fontsize=7.5, ha="center", zorder=8, **text_style)


# ---- 방향 ----
_DIRECTIONS = ["북", "북동", "동", "남동", "남", "남서", "서", "북서"]  # 45도 간격


def direction_name(deg):
    """각도를 8방위 이름으로 바꾼다."""
    return _DIRECTIONS[int((deg % 360 + 22.5) // 45) % 8]


def _text_to_deg(text):
    """'북서풍', '남동쪽' 같은 글에서 각도를 찾는다. 못 찾으면 None."""
    if not isinstance(text, str):
        return None
    # 두 글자 방위(북동 등)를 한 글자(북)보다 먼저 찾는다
    for name in sorted(_DIRECTIONS, key=len, reverse=True):
        if name in text:
            return _DIRECTIONS.index(name) * 45
    return None


def direction_mismatch(scenario):
    """본문의 풍향·확산 방향과 지도 각도가 45도 넘게 다른 항목 이름 목록."""
    m = scenario.get("map")
    if not is_valid_map(m):
        return []
    result = []
    for label, text, deg in [
        ("풍향", scenario.get("weather", {}).get("wind_direction"), m["wind"]["direction_deg"]),
        ("확산 방향", scenario.get("spread", {}).get("direction"), m["spread"]["direction_deg"]),
    ]:
        expected = _text_to_deg(text)
        if expected is not None and abs((deg - expected + 180) % 360 - 180) > 45:
            result.append(label)
    return result


def place_labels(map_data):
    """그림에 쓴 번호와 이름 목록 (한글 글꼴이 없을 때 화면에 글로 보여 주기 위함)."""
    m = map_data if is_valid_map(map_data) else DEFAULT_MAP
    rows = [f"V{i} 마을: {v['name']} (주민 {v['residents']}명)" for i, v in enumerate(m["villages"], 1)]
    rows += [f"F{i} 취약 시설: {f['name']}" for i, f in enumerate(m["facilities"], 1)]
    rows += [f"R{i} 도로: {r['name']}" for i, r in enumerate(m["roads"], 1)]
    rows.append(f"S 집결지: {m['staging']['name']}")
    rows += [f"H{i} 봉우리: {h['name']} ({h['height_m']}m)" for i, h in enumerate(valid_hills(m), 1)]
    return rows


# ---- 이름표 자리 잡기 ----
def _around(x, y):
    """표시(x, y) 주변에서 이름표를 놓아 볼 자리들: (x, y, 가로 맞춤). 앞에 있을수록 우선."""
    spots = [(0, 3.2, "center"), (0, -4.8, "center"), (3, -0.9, "left"), (-3, -0.9, "right"),
             (2, 3.2, "left"), (-2, 3.2, "right"), (2, -4.8, "left"), (-2, -4.8, "right"),
             (0, 7, "center"), (0, -8.6, "center"), (5, 6, "left"), (-5, 6, "right"),
             (5, -8, "left"), (-5, -8, "right"), (0, 10.8, "center"), (0, -12.4, "center")]
    return [(x + dx, y + dy, ha) for dx, dy, ha in spots]


def _along(points):
    """도로 이름을 놓아 볼 자리들: 각 구간의 가운데와 4분의 1, 4분의 3 지점의 아래·위·옆."""
    spots = []
    for share in (0.5, 0.75, 0.25, 0.9, 0.1):
        for a, b in zip(points, points[1:]):
            x = a["x"] + (b["x"] - a["x"]) * share
            y = a["y"] + (b["y"] - a["y"]) * share
            spots += [(x, y - 3.5, "center"), (x, y + 2, "center"), (x + 2.5, y - 1, "left"), (x - 2.5, y - 1, "right")]
    return spots


def _overlap(a, b):
    """두 네모(x0, y0, x1, y1)가 겹치는 넓이."""
    return max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))


def _box(x, y, half):
    return (x - half, y - half, x + half, y + half)


def place_tags(fig, ax, tags, taken):
    """이름표를 하나씩, 이미 자리 잡은 것과 가장 덜 겹치는 곳에 놓는다. 놓인 네모 목록을 돌려준다.

    tags  : [(놓아 볼 자리들, 글, 글 모양)]
    taken : 표시·방위표처럼 가리면 안 되는 네모 목록
    """
    renderer = FigureCanvasAgg(fig).get_renderer()
    ax.apply_aspect()
    taken = list(taken)
    placed = []
    for spots, text, style in tags:
        best = None
        for x, y, ha in spots:
            item = ax.text(x, y, text, ha=ha, **style)
            bb = item.get_window_extent(renderer).transformed(ax.transData.inverted())
            item.remove()
            box = (bb.x0 - 0.6, bb.y0 - 0.5, bb.x1 + 0.6, bb.y1 + 0.5)  # 흰 바탕 여백
            outside = (box[2] - box[0]) * (box[3] - box[1]) - _overlap(box, (0, 0, 100, 100))
            cost = outside * 10 + sum(_overlap(box, other) for other in taken)
            if best is None or cost < best[0]:
                best = (cost, x, y, ha, box)
            if cost < 1e-6:
                break
        _, x, y, ha, box = best
        ax.text(x, y, text, ha=ha, clip_on=True, **style)
        taken.append(box)
        placed.append(box)
    return placed


# ---- 그리기 ----
def draw_situation_map(map_data, wind_speed=None):
    """상황도를 그려 (matplotlib Figure, 기본 예시를 썼는지) 를 돌려준다.

    wind_speed : 본문 기상값의 풍속. 주면 지도에도 이 값을 쓴다 (본문과 어긋나지 않게).
    """
    used_default = not is_valid_map(map_data)
    m = DEFAULT_MAP if used_default else map_data
    if used_default or not _num(wind_speed, 0, 100):
        wind_speed = m["wind"]["speed_ms"]

    font = find_korean_font()
    text_style = {"fontfamily": font} if font else {}

    def label(korean, plain):
        """글꼴이 있으면 한글, 없으면 번호나 영어. ($ 는 수식 기호로 읽히지 않게 바꾼다)"""
        return (korean if font else plain).replace("$", "\\$")

    fig = Figure(figsize=(7, 7.6), dpi=130)
    ax = fig.add_axes([0.07, 0.2, 0.86, 0.76])

    def write(x, y, s, size=8.5, **kw):
        ax.text(x, y, s, fontsize=size, zorder=8, clip_on=True,
                bbox={"facecolor": "white", "alpha": 0.75, "edgecolor": "none", "pad": 1}, **text_style, **kw)

    tags = []   # 나중에 자리를 정할 이름표
    marks = []  # 이름표가 가리면 안 되는 표시들

    def tag(spots, s, size=8.5, **kw):
        style = {"fontsize": size, "zorder": 8,
                 "bbox": {"facecolor": "white", "alpha": 0.75, "edgecolor": "none", "pad": 1}, **text_style, **kw}
        tags.append((spots, s, style))

    # 격자 배경
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)
    ax.set_aspect("equal")
    ax.set_facecolor("#f1f5ea")
    ax.set_xticks(range(0, 101, 10))
    ax.set_yticks(range(0, 101, 10))
    ax.tick_params(length=0, labelbottom=False, labelleft=False)
    ax.grid(color="#d5ddcb", linewidth=0.8)
    ax.set_axisbelow(True)

    # 등고선 (맨 아래에 연하게)
    hills = valid_hills(m)
    hill_tags = []
    if hills:
        _draw_contours(ax, hills, label, lambda *a, **k: hill_tags.append((a, k)), marks)

    # 도로
    for i, r in enumerate(m["roads"], 1):
        xs = [p["x"] for p in r["points"]]
        ys = [p["y"] for p in r["points"]]
        ax.plot(xs, ys, color="#6b6b6b", linewidth=4, solid_capstyle="round", zorder=2)

    # 확산 예상 범위 (반투명 타원)
    fire = m["fire_area"]
    bearing = math.radians(m["spread"]["direction_deg"])
    ux, uy = math.sin(bearing), math.cos(bearing)
    length = m["spread"]["length"]
    ax.add_patch(Ellipse(
        (fire["x"] + ux * length / 2, fire["y"] + uy * length / 2),
        width=length + fire["r"] * 2, height=fire["r"] * 1.8,
        angle=90 - m["spread"]["direction_deg"],
        facecolor="#ff9800", alpha=0.28, edgecolor="#e65100", linestyle="--", zorder=3,
    ))

    # 화선과 발화 지점
    ax.add_patch(Circle((fire["x"], fire["y"]), fire["r"], facecolor="#e53935", alpha=0.45,
                        edgecolor="#b71c1c", linewidth=2, zorder=4))
    ig = m["ignition"]
    ax.plot(ig["x"], ig["y"], marker="*", markersize=17, color="#b71c1c", markeredgecolor="white", zorder=6)

    # 마을, 취약 시설, 집결지
    marks.append(_box(ig["x"], ig["y"], 2))
    for i, v in enumerate(m["villages"], 1):
        ax.plot(v["x"], v["y"], marker="s", markersize=12, color="#1565c0", zorder=6)
        marks.append(_box(v["x"], v["y"], 1.8))
        tag(_around(v["x"], v["y"]),
            label(f"{short_name(v['name'])} (주민 {v['residents']}명)", f"V{i} ({v['residents']})"))
    for i, f in enumerate(m["facilities"], 1):
        ax.plot(f["x"], f["y"], marker="P", markersize=12, color="#8e24aa", zorder=6)
        marks.append(_box(f["x"], f["y"], 1.8))
        tag(_around(f["x"], f["y"]), label(short_name(f["name"]), f"F{i}"))
    s = m["staging"]
    ax.plot(s["x"], s["y"], marker="^", markersize=13, color="#2e7d32", zorder=6)
    marks.append(_box(s["x"], s["y"], 1.9))
    tag(_around(s["x"], s["y"]), label(short_name(s["name"]), "S"))
    for args, kwargs in hill_tags:
        tag(*args, **kwargs)
    for i, r in enumerate(m["roads"], 1):
        tag(_along(r["points"]), label(short_name(r["name"]), f"R{i}"), size=8, color="#333333")

    # 풍향 화살표: 바람이 '가는 쪽'을 가리킨다 (오른쪽 위)
    wind_from = m["wind"]["direction_deg"]
    toward = math.radians(wind_from + 180)
    cx, cy = 87, 87
    dx, dy = math.sin(toward) * 7, math.cos(toward) * 7
    ax.annotate("", xy=(cx + dx, cy + dy), xytext=(cx - dx, cy - dy), zorder=7,
                arrowprops={"arrowstyle": "-|>", "color": "#0d47a1", "linewidth": 3, "mutation_scale": 22})
    write(cx, 74.5,
          label(f"{direction_name(wind_from)}풍({int(wind_from)}°) {wind_speed}m/s", f"Wind {int(wind_from)}deg {wind_speed}m/s"),
          size=9, ha="center", color="#0d47a1")
    # 방위표(왼쪽, 아래쪽)와 축척 막대(왼쪽 아래). 축척 값이 없으면 막대만 생략한다
    _draw_compass(ax, 14, 25, text_style)
    if _num(m.get("meters_per_unit"), 1, 1000):
        _draw_scale_bar(ax, m["meters_per_unit"], text_style)
    spread_deg = int(m["spread"]["direction_deg"])
    write(3, 40, label(f"확산 방위각 {spread_deg}°", f"Spread {spread_deg}deg"), size=8.5, color="#e65100")
    if used_default:
        write(50, 96, label("기본 예시 지도", "DEFAULT SAMPLE MAP"), size=10, ha="center", color="#b71c1c")

    # 방위표, 풍향, 축척 자리를 피해 이름표를 놓는다
    marks += [(2, 13, 27, 37), (2, 38, 32, 43), (73, 72, 100, 96), (0, 93, 9, 100)]
    if _num(m.get("meters_per_unit"), 1, 1000):
        marks.append((1, 1, 36, 10))
    fig.label_boxes = place_tags(fig, ax, tags, marks)  # 테스트에서 겹침을 확인할 수 있게 남긴다

    # 범례와 안내 문구 (지도 아래)
    names = [("발화 지점", "Ignition"), ("현재 화선", "Fire"), ("확산 예상 범위", "Spread"), ("마을", "Village"),
             ("취약 시설", "Facility"), ("집결지", "Staging"), ("도로", "Road"), ("바람 방향", "Wind")]
    mark = {"linestyle": "none", "markersize": 10}
    handles = [
        Line2D([], [], marker="*", color="#b71c1c", **mark),
        Patch(color="#e53935", alpha=0.45),
        Patch(color="#ff9800", alpha=0.28),
        Line2D([], [], marker="s", color="#1565c0", **mark),
        Line2D([], [], marker="P", color="#8e24aa", **mark),
        Line2D([], [], marker="^", color="#2e7d32", **mark),
        Line2D([], [], color="#6b6b6b", linewidth=4),
        Line2D([], [], marker=">", color="#0d47a1", **mark),
    ]
    if hills:
        names.append(("등고선", "Contour"))
        handles.append(Line2D([], [], color="#a1887f", linewidth=1.5))
    prop = {"size": 8.5, **({"family": font} if font else {})}
    fig.legend(handles, [label(*n) for n in names], loc="lower center", ncol=3, prop=prop,
               bbox_to_anchor=(0.5, 0.06), frameon=False)
    fig.text(0.5, 0.025, label(DISCLAIMER, "Fictional map. Not related to any real place."),
             ha="center", fontsize=9, color="#555555", **text_style)
    return fig, used_default


def to_png(fig):
    """그림을 PNG 파일 내용(bytes)으로 바꾼다."""
    buf = io.BytesIO()
    fig.savefig(buf, format="png")
    return buf.getvalue()


if __name__ == "__main__":
    # 모의 시나리오의 지도를 situation_map.png 로 저장한다
    from core.llm import _MOCK_SCENARIO

    figure, default = draw_situation_map(_MOCK_SCENARIO["map"], _MOCK_SCENARIO["weather"]["wind_speed_ms"])
    with open("situation_map.png", "wb") as out:
        out.write(to_png(figure))
    print("situation_map.png 저장 완료", "(기본 예시)" if default else "")
