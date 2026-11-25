"""데모 모드 데이터 만들기 (API 키가 있는 상태에서 한 번 실행).

demo/photos/의 사진 3장을 실제로 분석해 결과를 demo/cache/에 저장한다.
데모 모드는 이 결과만 불러오고 외부 API·OCR을 부르지 않는다 (인터넷이 없어도 동작).

  python scripts/build_demo.py            # 예상 API 호출 횟수를 보여주고 확인을 받은 뒤 실행
  python scripts/build_demo.py --yes      # 확인 없이 실행

만드는 것
- demo/cache/demo_trip.json : 사진 썸네일(원본·GPS 제외), 위치 결과, 주변 추천, 이동 정보
- demo/cache/api/           : 위 결과를 만들 때 받은 API 응답 (데모 중 반경·카테고리를 바꿔도 다시 쓰도록)
이동 정보는 순서를 바꿔도 되도록 세 장소의 모든 두 장소 조합(6방향)을 저장한다.
"""
from __future__ import annotations

import argparse
import itertools
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.cache import DiskCache  # noqa: E402
from core.config import DEMO_API_CACHE, DEMO_DIR, NEAR_KM, get_key  # noqa: E402
from core.models import PhotoInput, TripArea, UserHint  # noqa: E402
from core.serialize import save_trip  # noqa: E402
from core.trip import TripState  # noqa: E402
from locate import exif_reader as er  # noqa: E402

# 데모 사진 (CLAUDE.md 10-1장): 파일, 미리 채울 장소 입력, 메모
DEMO_PHOTOS = [
    ("01_gyroswing.jpg", "롯데월드", "자이로스윙 타기"),
    ("02_lotteworldmall.jpg", "", "쇼핑하기"),
    ("03_night_view.jpg", "", "야경 보기"),
]
NIGHT_VIEW_FALLBACK = "롯데월드타워"  # 3번 사진에 GPS가 없으면 직접 입력으로
DEMO_CITY = "서울"


def load_photos(photo_dir: Path, trip: TripState) -> list[PhotoInput]:
    photos = []
    for file, hint, memo in DEMO_PHOTOS:
        path = photo_dir / file
        if not path.exists():
            raise SystemExit(f"데모 사진이 없어요: {path}")
        data = path.read_bytes()
        img = er.open_image(data)
        gps = er.read_gps(img)
        if file.startswith("03") and gps is None:
            hint = NIGHT_VIEW_FALLBACK
            print(f"  {file}: GPS가 없어 직접 입력 '{hint}'로 찾아요")
        photo = PhotoInput(er.file_hash(data), "", er.make_thumbnail(img, 320), er.read_taken_at(img), gps,
                           UserHint(hint, memo), file)
        trip.add_photo(photo, data, er.make_thumbnail(img, 900))
        photos.append(photo)
    return photos


def build(trip: TripState, photos, searcher, tour, planner, ocr_engine, modes=("walk", "transit", "car")) -> TripState:
    """사진 분석 → 주변 추천 → 이동 정보(모든 두 장소 조합). 외부 객체는 인자로 받아 테스트할 수 있게 했다."""
    from locate.locator import Locator
    from recommend.nearby import recommend_nearby

    area = TripArea(city=DEMO_CITY, modes=list(modes))
    for photo in photos:
        print(f"  위치 찾기: {photo.file_name}")
        located = Locator(searcher, ocr_engine, area).locate(photo, er.open_image(trip.photo_bytes[photo.photo_id]))
        trip.apply_located(located)
        print(f"    → {located.place.name if located.place else '못 찾음'} "
              f"({located.place.basis if located.place else ''}) 글자: {located.ocr_texts[:4]}")
    for place in trip.places:
        print(f"  주변 추천: {place.name}")
        recs, warns = recommend_nearby(place, searcher, tour, 1.0, exclude=trip.places)
        trip.recs[place.place_id], trip.rec_radius[place.place_id], trip.rec_warnings[place.place_id] = recs, 1.0, warns
    for a, b in itertools.permutations(trip.places, 2):
        res = planner.segment(a, b, list(modes), trip.legs)
        print(f"  이동: {a.name} → {b.name} {res.straight_km:.2f}km, 추천 {res.recommended}")
    return trip


def expected_odsay_calls(trip: TripState) -> int:
    """1km 이상인 두 장소 조합 수 = ODsay 예상 호출 수 (가까운 구간은 부르지 않는다)."""
    return sum(1 for a, b in itertools.permutations(trip.places, 2) if a.coord.distance_km(b.coord) >= NEAR_KM)


def main() -> None:
    ap = argparse.ArgumentParser(description="데모 모드 데이터 만들기")
    ap.add_argument("--yes", action="store_true", help="확인 없이 실행")
    args = ap.parse_args()

    if not get_key("KAKAO_REST_API_KEY"):
        raise SystemExit("KAKAO_REST_API_KEY가 .env에 없어요.")
    from locate.ocr import EasyOcrEngine
    from locate.place_search import KakaoPlaceSearcher
    from recommend.nearby import TourApiClient
    from travel.travel import KakaoCarProvider, OdsayTransitProvider, OdsayUsage, TravelPlanner

    # 데모에 쓸 API 응답은 demo/cache/api에 따로 저장한다 (같은 요청은 덮어쓴다)
    cache = DiskCache(DEMO_API_CACHE)
    searcher = KakaoPlaceSearcher(cache=cache)
    tour = TourApiClient(cache=cache)
    usage = OdsayUsage()

    trip = TripState()
    photos = load_photos(DEMO_DIR / "photos", trip)
    print("1) 위치 찾기 (카카오 로컬, EasyOCR)")
    from locate.locator import Locator

    area = TripArea(city=DEMO_CITY)
    for photo in photos:
        located = Locator(searcher, EasyOcrEngine(), area).locate(photo, er.open_image(trip.photo_bytes[photo.photo_id]))
        trip.apply_located(located)
        print(f"  {photo.file_name} → {located.place.name if located.place else '못 찾음'}")
    calls = expected_odsay_calls(trip)
    print(f"\nODsay 예상 호출: 최대 {calls}회 (오늘 남은 횟수 {usage.remaining()}회). 1km 미만 구간은 부르지 않아요.")
    if calls and not args.yes and input("계속할까요? [y/N] ").strip().lower() != "y":
        raise SystemExit("취소했어요.")

    planner = TravelPlanner({"car": KakaoCarProvider(cache=cache), "transit": OdsayTransitProvider(cache=cache, usage=usage)})
    # 위치는 이미 찾았으므로 추천·이동 정보만 (build는 위치 찾기도 하므로 사진 목록을 비워서 넘긴다)
    build(trip, [], searcher, tour, planner, None)
    out = DEMO_DIR / "cache" / "demo_trip.json"
    save_trip(trip, out)  # 원본 사진 바이트는 저장하지 않는다 (GPS 등 메타데이터 보호)
    print(f"\n완료: {out}\nAPI 응답: {DEMO_API_CACHE}")


if __name__ == "__main__":
    main()
