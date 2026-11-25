"""결과를 HTML 파일 하나로 내보내기 (인쇄·공유용, 라이트 테마 고정).

담는 것: 로고, 장소 목록(순서, 이름, 주소, 메모, 작은 썸네일), 구간별 이동 정보, 지도, 데이터 출처
- 썸네일은 작게 줄여 base64로 파일 안에 넣는다. 원본 사진과 GPS 같은 메타데이터는 넣지 않는다.
- 지도는 iframe(srcdoc) 안에 넣는다. 인터넷이 없으면 지도 타일만 안 보이고, 목록과 이동 정보는 그대로 보인다.
"""
from __future__ import annotations

import base64
import html
import io
from datetime import datetime
from typing import Optional

from PIL import Image

from core.config import ASSETS_DIR
from core.models import Place, TravelLeg
from travel.travel import SegmentResult
from view import map_view
from view.style import LIGHT, marker_color

MODE_NAMES = {"walk": "도보", "transit": "대중교통", "car": "자동차"}
MODE_ICONS = {"walk": "🚶", "transit": "🚇", "car": "🚗"}
SOURCES = ("카카오(장소 검색·자동차 길찾기) · 한국관광공사 TourAPI(주변 관광정보) · "
           "ODsay LAB(대중교통 길찾기, powered by www.ODsay.com) · "
           "지도 © OpenStreetMap contributors")


def tiny_thumb(jpeg: Optional[bytes], size: int = 120) -> str:
    """썸네일을 더 작게 줄여 data URI로. EXIF는 다시 저장하지 않으므로 남지 않는다."""
    if not jpeg:
        return ""
    img = Image.open(io.BytesIO(jpeg)).convert("RGB")
    img.thumbnail((size, size))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=70)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def format_minutes(minutes: float) -> str:
    m = int(round(minutes))
    return f"{m // 60}시간 {m % 60}분" if m >= 60 else f"{m}분"


def leg_detail(leg: TravelLeg) -> str:
    """이동수단별 세부 정보 한 줄."""
    parts = [f"{leg.distance_km:.1f}km"]
    if leg.mode == "transit" and not leg.estimated:
        if leg.transfers is not None:
            parts.append(f"환승 {leg.transfers}회")
        if leg.fare_won:
            parts.append(f"요금 {leg.fare_won:,}원")
    if leg.mode == "car" and not leg.estimated:
        if leg.extra.get("toll"):
            parts.append(f"통행료 {leg.extra['toll']:,}원")
        if leg.extra.get("taxi"):
            parts.append(f"택시 약 {leg.extra['taxi']:,}원")
    return " · ".join(parts)


def _e(text) -> str:
    return html.escape(str(text or ""))


def build_html(places: list[Place], segments: list[tuple[Place, Place, Optional[SegmentResult]]],
               thumbs: dict[str, bytes], title: str = "여긴어디 여행 결과") -> str:
    """내보낼 HTML 문자열을 만든다.

    segments: (출발, 도착, 구간 결과 또는 None) 목록. None이면 아직 조회하지 않은 구간.
    thumbs: 사진 ID → 썸네일 JPEG
    """
    c = LIGHT
    logo = (ASSETS_DIR / "logo.svg").read_text(encoding="utf-8")
    logo = logo[logo.find("<svg"):]  # XML 머리말 빼고 SVG만 넣기

    place_rows = []
    for i, p in enumerate(places, start=1):
        thumb = tiny_thumb(thumbs.get(p.photo_id or "")) if p.photo_id else ""
        img = f'<img src="{thumb}" alt="">' if thumb else '<div class="noimg"></div>'
        memo = f'<div class="memo">📝 {_e(p.memo)}</div>' if p.memo else ""
        place_rows.append(
            f'<li class="place"><span class="num" style="background:{marker_color(i)}">{i}</span>{img}'
            f'<div><div class="name">{_e(p.name)}</div><div class="sub">{_e(p.address)}</div>{memo}</div></li>'
        )

    seg_rows = []
    for idx, (a, b, res) in enumerate(segments, start=1):
        i, j = places.index(a) + 1, places.index(b) + 1
        head = (f'<div class="seghead"><span class="num" style="background:{marker_color(i)}">{i}</span> {_e(a.name)} '
                f'→ <span class="num" style="background:{marker_color(j)}">{j}</span> {_e(b.name)}')
        if res is None:
            seg_rows.append(f'<div class="seg">{head}</div><div class="sub">아직 조회하지 않은 구간이에요. '
                            f'(직선 {a.coord.distance_km(b.coord):.1f}km)</div></div>')
            continue
        head += f' <span class="sub">직선 {res.straight_km:.2f}km</span></div>'
        cards = []
        for leg in res.legs:
            rec = leg.mode == res.recommended
            badges = ('<span class="badge rec">추천</span>' if rec else "") + \
                     ('<span class="badge est">추정</span>' if leg.estimated else "")
            route = f'<div class="sub">{_e(leg.summary)}</div>' if leg.mode == "transit" and not leg.estimated else ""
            cards.append(
                f'<div class="card{" best" if rec else ""}"><div class="row"><b>{MODE_ICONS[leg.mode]} '
                f'{MODE_NAMES[leg.mode]}</b> {badges}<span class="time">{format_minutes(leg.duration_min)}</span></div>'
                f'{route}<div class="sub">{_e(leg_detail(leg))}</div></div>'
            )
        near = '<div class="near">가까워서 걸어가는 걸 추천해요</div>' if res.near else ""
        seg_rows.append(f'<div class="seg">{head}{"".join(cards)}{near}</div>')

    map_html = ""
    if places:
        m = map_view.places_map(places, theme="light")
        map_html = (f'<iframe class="map" srcdoc="{html.escape(m.get_root().render(), quote=True)}" '
                    f'title="지도"></iframe><div class="sub">지도는 인터넷에 연결되어 있을 때 보여요.</div>')

    return f"""<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_e(title)}</title>
<style>
body {{ margin:0; background:{c['bg']}; color:{c['text']}; font-family:'Pretendard','Malgun Gothic',sans-serif; }}
main {{ max-width:960px; margin:0 auto; padding:28px 20px 40px; }}
header {{ display:flex; align-items:center; gap:16px; border-bottom:1px solid {c['border']}; padding-bottom:14px; }}
header svg {{ width:120px; height:auto; }}
h1 {{ font-size:1.5rem; margin:0; }} h2 {{ font-size:1.15rem; margin:28px 0 10px; }}
.sub {{ color:{c['sub']}; font-size:.88rem; margin-top:2px; }}
ol {{ list-style:none; padding:0; margin:0; }}
.place {{ display:flex; gap:12px; align-items:center; background:{c['card']}; border:1px solid {c['border']};
  border-radius:12px; padding:10px 12px; margin-bottom:8px; }}
.place img, .noimg {{ width:64px; height:48px; object-fit:cover; border-radius:8px; background:{c['empty']}; flex-shrink:0; }}
.name {{ font-weight:700; }} .memo {{ font-size:.85rem; margin-top:2px; }}
.num {{ display:inline-flex; width:24px; height:24px; border-radius:50%; color:#fff; font-weight:700; font-size:.8rem;
  align-items:center; justify-content:center; flex-shrink:0; }}
.seg {{ background:{c['card']}; border:1px solid {c['border']}; border-radius:12px; padding:12px 14px; margin-bottom:12px; }}
.seghead {{ display:flex; align-items:center; gap:6px; font-weight:700; margin-bottom:8px; flex-wrap:wrap; }}
.card {{ border:1px solid {c['border']}; border-radius:10px; padding:8px 12px; margin-top:6px; }}
.card.best {{ border:2px solid {c['text']}; }}
.row {{ display:flex; align-items:center; gap:6px; }} .time {{ margin-left:auto; font-weight:800; }}
.badge {{ font-size:.75rem; border-radius:999px; padding:1px 8px; font-weight:600; }}
.badge.rec {{ background:{c['accent-soft']}; color:{c['accent']}; }} .badge.est {{ background:{c['border']}; color:{c['sub']}; }}
.near {{ background:{c['ok-bg']}; color:{c['ok-text']}; border-radius:8px; padding:6px 10px; margin-top:8px; font-size:.88rem; }}
.map {{ width:100%; height:420px; border:1px solid {c['border']}; border-radius:12px; }}
footer {{ color:{c['sub']}; font-size:.78rem; border-top:1px solid {c['border']}; margin-top:30px; padding-top:10px; }}
</style></head>
<body><main>
<header>{logo}<div><h1>{_e(title)}</h1><div class="sub">장소 {len(places)}곳 · {datetime.now():%Y-%m-%d} 저장</div></div></header>
<h2>장소 목록</h2><ol>{"".join(place_rows) or '<li class="sub">장소가 없어요.</li>'}</ol>
<h2>이동 정보</h2>{"".join(seg_rows) or '<div class="sub">장소가 2곳 이상이면 이동 정보가 생겨요.</div>'}
<h2>지도</h2>{map_html}
<footer>데이터 출처: {SOURCES}<br>"추정" 표시는 직선거리 × 1.3 ÷ 평균 속도(도보 4km/h, 대중교통 15km/h, 자동차 40km/h)로 계산한 값이에요.
<br>만든 곳: 여긴어디 — 사진으로 찾는 여행지</footer>
</main></body></html>"""
