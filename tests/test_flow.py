"""전체 흐름 통합 테스트: 사진 → 위치 찾기 → 주변 추천 → 지도 (외부 API는 가짜).

M2 완료 기준 "사진 업로드 → 위치 찾기 → 주변 정보 → 지도가 한 번에 동작"을 확인한다.
"""
import io
from dataclasses import replace

from PIL import Image

from core.models import PhotoInput, UserHint
from core.trip import TripState
from locate import exif_reader as er
from locate.locator import Locator
from locate.ocr import RawOcr
from recommend.nearby import recommend_nearby
from tests.fakes import LOTTE_MALL, LOTTE_TOWER, LOTTE_WORLD, FakeOcr, FakeSearcher
from tests.test_nearby import FakeTour, kakao_hit, tour_item
from view import map_view


def jpeg(gps=None) -> bytes:
    img = Image.new("RGB", (800, 600), "white")
    exif = Image.Exif()
    if gps:
        exif[er.TAG_GPS_IFD] = gps
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif.tobytes())
    return buf.getvalue()


def ingest(trip: TripState, data: bytes, hint: str = "") -> PhotoInput:
    img = er.open_image(data)
    photo = PhotoInput(er.file_hash(data), "", er.make_thumbnail(img), er.read_taken_at(img), er.read_gps(img),
                       UserHint(hint, ""))
    trip.add_photo(photo, data)
    return photo


def test_full_flow_with_continue_adding():
    searcher = FakeSearcher(
        keyword={"롯데월드": [LOTTE_WORLD], "LOTTE WORLD MALL": [LOTTE_MALL]},
        category={"AT4": [replace(LOTTE_TOWER, distance_m=12)],
                  "FD6": [kakao_hit("잠실 칼국수", 0.001, "FD6")]},
        reverse={"address": "서울 송파구 신천동 29", "road_address": "", "building_name": "롯데월드타워"},
    )
    trip = TripState()

    # 1장: 직접 입력 사진
    ingest(trip, jpeg(), hint="롯데월드")
    for p in trip.pending_photos():
        trip.apply_located(Locator(searcher, FakeOcr([])).locate(p, er.open_image(trip.photo_bytes[p.photo_id])))
    assert [p.name for p in trip.places] == ["롯데월드 어드벤처"]

    # 2장째: GPS 사진 + 3장째: 간판 사진 (이어서 추가 → 새 사진만 분석)
    gps_photo = ingest(trip, jpeg({1: "N", 2: (37.0, 30.0, 45.4), 3: "E", 4: (127.0, 6.0, 9.0)}))
    ingest(trip, jpeg() + b"x")  # 내용이 다른 사진
    pending = trip.pending_photos()
    assert len(pending) == 2
    sign_ocr = FakeOcr([RawOcr("LOTTE", 0.9, (100, 100, 300, 200)), RawOcr("WORLD", 0.9, (320, 100, 520, 200)),
                        RawOcr("MALL", 0.9, (540, 100, 700, 200))])
    for p in pending:
        ocr = FakeOcr([]) if p.photo_id == gps_photo.photo_id else sign_ocr
        trip.apply_located(Locator(searcher, ocr).locate(p, er.open_image(trip.photo_bytes[p.photo_id])))
    assert [p.name for p in trip.places] == ["롯데월드 어드벤처", "롯데월드타워", "롯데월드몰"]
    assert [p.basis for p in trip.places] == ["user", "gps", "ocr"]

    # 주변 추천 → 내 장소에 추가
    tour = FakeTour({"12": [tour_item("석촌호수", -0.003, "12", "77")]})
    recs, warns = recommend_nearby(trip.places[0], searcher, tour, exclude=trip.places)
    assert recs["see"].places[0].name == "석촌호수" and not warns
    trip.add_recommended(recs["see"].places[0])
    assert trip.places[-1].source == "recommend"

    # 지도: 4개 장소 번호 마커 + 점선
    html = map_view.places_map(trip.places).get_root().render()
    assert "석촌호수" in html and "8 8" in html
    assert len(trip.segments()) == 3
