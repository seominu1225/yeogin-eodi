"""지도·스타일 테스트: 지도 HTML에 번호 마커와 점선이 들어가는지."""
from core.models import Coord, Place
from view import map_view, style

BACKSLASH = chr(92)

PLACES = [
    Place("a", "롯데월드", Coord(37.5111, 127.0982), memo="자이로스윙"),
    Place("b", "롯데월드몰", Coord(37.5134, 127.1040)),
    Place("c", "롯데월드타워", Coord(37.5126, 127.1025)),
    Place("d", "석촌호수", Coord(37.5090, 127.1000)),
]


def test_marker_colors_repeat():
    assert style.marker_color(1) == "#FF6B4A"
    assert style.marker_color(2) == "#0077B6"
    assert style.marker_color(3) == "#E8A33D"
    assert style.marker_color(4) == "#FF6B4A"


def test_places_map_has_numbers_and_dashed_line():
    html = map_view.places_map(PLACES).get_root().render()
    for n in ("1", "2", "3", "4"):
        # 번호 원: folium은 HTML의 '<'를 역슬래시+u003c 글자로 바꿔 넣으므로 그 형태로 찾는다
        assert f"{n}{BACKSLASH}u003c/div" in html
    assert "8 8" in html             # 점선
    assert "자이로스윙" in html       # 메모 팝업


def test_dark_map_uses_dark_tiles_and_light_line():
    html = map_view.places_map(PLACES, theme="dark").get_root().render()
    assert "invert(100%)" in html     # 타일 층만 어둡게
    assert style.DARK["line"] in html


def test_nearby_map_has_circle_and_legend():
    html = map_view.nearby_map(PLACES[0], 1, PLACES[1:], 1.0).get_root().render()
    assert "반경 1km" in html and "L.circle(" in html


def test_css_uses_variables_per_theme():
    assert "--accent: #FF6B4A" in style.css("light")
    assert "--bg: #0E1526" in style.css("dark")


def test_logo_uri():
    assert style.logo_data_uri("light").startswith("data:image/svg+xml;base64,")
    assert style.logo_data_uri("light") != style.logo_data_uri("dark")


def test_josa_ieyo():
    assert style.josa_ieyo("경복궁") == "경복궁이에요"
    assert style.josa_ieyo("롯데월드타워") == "롯데월드타워예요"
    assert style.josa_ieyo("N서울타워") == "N서울타워예요"


def test_css_has_both_palettes_switched_by_real_theme():
    # 실제 테마 속성(data-ye-theme)에 따라 바뀌도록 라이트·다크 색이 둘 다 들어 있어야 한다
    out = style.css("dark")
    light_block = out.split(':root[data-ye-theme="light"]')[1].split("}")[0]
    dark_block = out.split(':root[data-ye-theme="dark"]')[1].split("}")[0]
    assert "--text: #14213D" in light_block and "--card: #FFFFFF" in light_block
    assert "--text: #E8EDF5" in dark_block and "--card: #172036" in dark_block


def test_auto_logo_contains_both_files():
    html_ = style.logo_html("auto")
    assert "ye-logo-light" in html_ and "ye-logo-dark" in html_
    assert style.logo_data_uri("light") in html_ and style.logo_data_uri("dark") in html_


def test_auto_map_follows_theme_attribute():
    from core.models import Coord, Place
    from view import map_view
    a, b = Place("a", "A", Coord(37.5, 127.0)), Place("b", "B", Coord(37.51, 127.01))
    out = map_view.places_map([a, b], "auto").get_root().render()
    assert "html[data-ye-theme=dark] .leaflet-tile-pane" in out and "ye-line" in out
