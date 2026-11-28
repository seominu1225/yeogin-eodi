"""Folium 지도 만들기.

- 장소마다 번호 원 마커(목록·이동 정보와 같은 번호·색)와 이름 라벨
- 장소 사이는 점선으로 잇는다 (로고의 "두 점을 잇는 점선"과 같은 표현)
- 다크 모드에서는 지도 타일을 어둡게 바꾸고(아래 DARK_TILE_CSS) 밝은 점선을 쓴다
  CartoDB dark_matter 등 어두운 타일 서비스는 이제 API 키가 필요해서(folium 경고 확인),
  기본 OpenStreetMap 타일에 CSS 필터(색 반전)를 타일 층에만 걸어 어둡게 만든다. 마커·선 색은 그대로다.
지도 객체만 만들고, 화면에 그리는 것은 app.py(st_folium) 또는 export.py(HTML)가 한다.
"""
from __future__ import annotations

from typing import Optional

import folium

from core.models import Coord, Place
from view.style import esc, marker_color, palette

SEOUL = Coord(37.5665, 126.9780)


DARK_TILE_CSS = (
    "<style>.leaflet-tile-pane{filter:invert(100%) hue-rotate(180deg) brightness(95%) contrast(88%) "
    "saturate(60%);} .leaflet-container{background:#0E1526;}</style>"
)


# theme="auto"(앱 화면)용: 지도 iframe의 <html data-ye-theme="...">를 따라 바뀐다.
# 이 속성은 앱 쪽 스크립트(view/style.py THEME_JS)가 실제 테마를 재서 달아 준다.
AUTO_THEME_CSS = (
    "<style>"
    "html[data-ye-theme=dark] .leaflet-tile-pane{filter:invert(100%) hue-rotate(180deg) brightness(95%) "
    "contrast(88%) saturate(60%);} html[data-ye-theme=dark] .leaflet-container{background:#0E1526;}"
    ".ye-line{stroke:#14213D;} html[data-ye-theme=dark] .ye-line{stroke:#E8EDF5;}"
    ".ye-dot{fill:#14213D;} html[data-ye-theme=dark] .ye-dot{fill:#E8EDF5;stroke:#172036;}"
    ".ye-legend{background:#FFFFFF;color:#14213D;border:1px solid #EDF0F3;}"
    "html[data-ye-theme=dark] .ye-legend{background:#172036;color:#E8EDF5;border-color:#232C45;}"
    ".ye-legend .dot{color:#14213D;} html[data-ye-theme=dark] .ye-legend .dot{color:#E8EDF5;}"
    # 다크: 장소 이름표·확대 버튼·팝업도 어둡게 (콘티 12~15)
    "html[data-ye-theme=dark] .leaflet-tooltip,html[data-ye-theme=dark] .leaflet-popup-content-wrapper,"
    "html[data-ye-theme=dark] .leaflet-popup-tip,html[data-ye-theme=dark] .leaflet-bar a"
    "{background:#172036;color:#E8EDF5;border-color:#232C45;}"
    "html[data-ye-theme=dark] .leaflet-tooltip-bottom:before{border-bottom-color:#172036;}"
    "</style>"
)


def base_map(center: Coord, zoom: int = 15, theme: str = "light") -> folium.Map:
    """theme: "light"(HTML 내보내기 등 고정), "dark"(고정), "auto"(앱 화면, 실제 테마를 따라감)."""
    # 기본 OpenStreetMap 타일과 출처 표기를 그대로 쓴다
    m = folium.Map(location=[center.lat, center.lng], zoom_start=zoom)
    if theme == "dark":
        m.get_root().header.add_child(folium.Element(DARK_TILE_CSS))
    elif theme == "auto":
        m.get_root().header.add_child(folium.Element(AUTO_THEME_CSS))
    return m


def number_icon(number: int, size: int = 30) -> folium.DivIcon:
    color = marker_color(number)
    html = (
        f'<div style="background:{color};color:#fff;width:{size}px;height:{size}px;border-radius:50%;'
        f'border:3px solid #fff;box-shadow:0 1px 4px rgba(0,0,0,.35);display:flex;align-items:center;'
        f'justify-content:center;font-weight:700;font-size:14px;font-family:sans-serif">{number}</div>'
    )
    return folium.DivIcon(html=html, icon_size=(size, size), icon_anchor=(size // 2, size // 2))


def add_numbered_place(m: folium.Map, place: Place, number: int, label: bool = True) -> None:
    popup = f"<b>{esc(place.name)}</b><br>{esc(place.address)}"
    if place.memo:
        popup += f"<br>📝 {esc(place.memo)}"
    folium.Marker(
        [place.coord.lat, place.coord.lng],
        icon=number_icon(number),
        popup=folium.Popup(popup, max_width=260),
        tooltip=folium.Tooltip(esc(place.name), permanent=label, direction="bottom", offset=(0, 14)),
    ).add_to(m)


def fit(m: folium.Map, coords: list[Coord]) -> None:
    """모든 점이 보이게 지도 범위를 맞춘다 (점이 1개면 그대로)."""
    if len(coords) >= 2:
        lats = [c.lat for c in coords]
        lngs = [c.lng for c in coords]
        m.fit_bounds([[min(lats), min(lngs)], [max(lats), max(lngs)]], padding=(40, 40))


def dashed_line(m: folium.Map, coords: list[Coord], theme: str = "light") -> None:
    if len(coords) >= 2:
        folium.PolyLine(
            [[c.lat, c.lng] for c in coords], color=palette(theme)["line"], weight=3, opacity=0.85, dash_array="8 8",
            class_name="ye-line" if theme == "auto" else None,
        ).add_to(m)


def places_map(places: list[Place], theme: str = "light", connect: bool = True,
               focus: Optional[Place] = None, labels: bool = True) -> folium.Map:
    """장소 목록 지도: 번호 마커 + 순서대로 이은 점선.
    focus를 주면 그 장소를 가운데에 두고, 이름 라벨도 그 장소만 항상 보인다 (나머지는 마우스를 올리면)."""
    coords = [p.coord for p in places]
    center = focus.coord if focus else (coords[0] if coords else SEOUL)
    m = base_map(center, 15 if places else 11, theme)
    for i, p in enumerate(places, start=1):
        always = (focus is None and labels) or (focus is not None and p.place_id == focus.place_id)
        add_numbered_place(m, p, i, label=always)
    if connect:
        dashed_line(m, coords, theme)
    if focus is None:
        fit(m, coords)
    return m


def nearby_map(base: Place, number: int, nearby: list[Place], radius_km: float, theme: str = "light") -> folium.Map:
    """주변 정보 지도: 기준 장소(번호 마커) + 반경 점선 원 + 주변 장소(남색 점) + 범례."""
    pal = palette(theme)
    m = base_map(base.coord, 15, theme)
    folium.Circle(
        [base.coord.lat, base.coord.lng], radius=radius_km * 1000, color=pal["accent"], weight=2,
        dash_array="6 6", fill=True, fill_color=pal["accent"], fill_opacity=0.06,
    ).add_to(m)
    dot = pal["line"]
    for p in nearby:
        folium.CircleMarker(
            [p.coord.lat, p.coord.lng], radius=7, color="#FFFFFF", weight=2, fill=True,
            fill_color=dot, fill_opacity=1, tooltip=esc(p.name), class_name="ye-dot" if theme == "auto" else None,
            popup=folium.Popup(f"<b>{esc(p.name)}</b><br>{esc(p.category)}", max_width=220),
        ).add_to(m)
    add_numbered_place(m, base, number)
    if theme == "auto":   # 색은 AUTO_THEME_CSS의 .ye-legend가 정한다
        box, dot_style = 'class="ye-legend" style="', 'class="dot"'
    else:
        box = (f'style="background:{pal["card"]};color:{pal["text"]};border:1px solid {pal["border"]};')
        dot_style = f'style="color:{dot}"'
    legend = (
        f'<div {box}position:absolute;bottom:18px;left:18px;z-index:9999;'
        f'border-radius:10px;padding:6px 12px;font-size:12px;'
        f'font-family:sans-serif"><span style="color:{marker_color(number)}">●</span> 사진 위치 &nbsp; '
        f'<span {dot_style}>●</span> 주변 장소 &nbsp; <span style="color:{pal["accent"]}">◌</span> '
        f'반경 {radius_km:g}km</div>'
    )
    m.get_root().html.add_child(folium.Element(legend))
    return m


def leg_map(a: Place, a_num: int, b: Place, b_num: int, theme: str = "light") -> folium.Map:
    """이동 정보 지도: 두 장소 마커 + 직선 점선 (실제 경로 선은 그리지 않는다)."""
    m = base_map(a.coord, 14, theme)
    add_numbered_place(m, a, a_num)
    add_numbered_place(m, b, b_num)
    dashed_line(m, [a.coord, b.coord], theme)
    fit(m, [a.coord, b.coord])
    return m
