"""데모 모드 데이터 만들기 (API 키가 있는 상태에서 한 번 실행).

demo/photos/의 사진 3장을 실제로 분석하고, 사진 없는 장소 1곳(경복궁)을 이름으로 더해 결과를 demo/cache/에 저장한다.
데모 모드는 이 결과만 불러오고 외부 API·OCR을 부르지 않는다 (인터넷이 없어도 동작).

  python scripts/build_demo.py              # 위치를 먼저 찾고, ODsay·카카오모빌리티 예상 호출 수를 보여준 뒤 확인을 받는다
  python scripts/build_demo.py --yes        # 확인 없이 실행
  python scripts/build_demo.py --plan-only  # 위치만 찾고 예상 호출 수만 보여준다 (ODsay·카카오모빌리티는 부르지 않음)

데모 장소 (CLAUDE.md 10-1장, 발표 시나리오 docs/presentation_notes.md)
  ① 롯데월드 어드벤처  — 직접 입력 "롯데월드" + OCR "GYRO SWING"
  ② 롯데월드몰        — 간판 OCR "LOTTE WORLD MALL"
  ③ 롯데월드타워      — 사진 모양 비교(이미지 유사도). 기준을 넘지 못하면 직접 입력 "롯데월드타워"
  ④ 경복궁            — 사진 없이 장소 이름으로 추가
①~③은 1km 안이라 도보만, ④와 잇는 구간은 대중교통·자동차를 비교한다.

만드는 것
- demo/cache/demo_trip.json : 사진 썸네일(원본·GPS 제외), 위치 결과, 주변 추천, 이동 정보
- demo/cache/api/           : 위 결과를 만들 때 받은 API 응답 (데모 중 반경·카테고리를 바꾸거나 '경복궁'을 다시 검색해도 쓰도록)
이동 정보는 순서를 바꿔도 되도록 네 장소의 모든 두 장소 조합(12방향)을 저장한다.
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

# 데모 사진: 파일, 미리 채울 장소 입력, 메모
DEMO_PHOTOS = [
    ("01_gyroswing.jpg", "롯데월드", "자이로스윙 타기"),
    ("02_lotteworldmall.jpg", "", "쇼핑하기"),
    ("03_night_view.jpg", "", "야경 보기"),
]
NIGHT_VIEW_FALLBACK = "롯데월드타워"  # 3번 사진을 사진 모양으로 못 찾으면 직접 입력으로
# 사진 없이 이름으로 추가하는 장소: (검색어, 메모)
NAMED_PLACES = [("경복궁", "고궁 산책")]
DEMO_CITY = "서울"
DEMO_MODES = ("walk", "transit", "car")


def load_photos(photo_dir: Path, trip: TripState) -> list[PhotoInput]:
    photos = []
    for file, hint, memo in DEMO_PHOTOS:
        path = photo_dir / file
        if not path.exists():
            raise SystemExit(f"데모 사진이 없어요: {path}")
        data = path.read_bytes()
        img = er.open_image(data)
        photo = PhotoInput(er.file_hash(data), "", er.make_thumbnail(img, 320), er.read_taken_at(img), er.read_gps(img),
                           UserHint(hint, memo), file)
        trip.add_photo(photo, data, er.make_thumbnail(img, 900))
        photos.append(photo)
    return photos


def locate_photos(trip: TripState, photos, searcher, ocr_engine, image_matcher=None) -> None:
    """사진마다 위치 찾기. 3번 사진은 사진 모양으로 못 찾으면 직접 입력으로 다시 찾는다."""
    from locate.locator import Locator

    area = TripArea(city=DEMO_CITY, modes=list(DEMO_MODES))
    for photo in photos:
        img = er.open_image(trip.photo_bytes[photo.photo_id])
        located = Locator(searcher, ocr_engine, area, image_matcher=image_matcher).locate(photo, img)
        if photo.file_name.startswith("03") and located.place is None and photo.gps is None:
            print(f"    사진 모양으로 확정하지 못해 직접 입력 '{NIGHT_VIEW_FALLBACK}'로 다시 찾아요")
            photo.hint.place_text = NIGHT_VIEW_FALLBACK
            located = Locator(searcher, ocr_engine, area).locate(photo, img)
        trip.apply_located(located)
        print(f"  {photo.file_name} → {located.place.name if located.place else '못 찾음'} "
              f"({located.place.basis if located.place else ''}) 글자: {located.ocr_texts[:4]}")


def add_named_places(trip: TripState, searcher) -> None:
    """사진 없는 장소를 이름으로 추가 (앱의 '사진 없이 장소 이름으로 추가'와 같은 검색 — 도시 선택 없음)."""
    from locate.locator import Locator, named_place

    for query, memo in NAMED_PLACES:
        cands = Locator(searcher, None, TripArea()).search_manual(query)
        if not cands:
            raise SystemExit(f"'{query}'을(를) 찾지 못했어요.")
        best = next((c for c in cands if c.name == query), cands[0])
        place = named_place(best, memo)
        trip.add_recommended(place)
        print(f"  이름으로 추가: {query} → {place.name} ({place.address})")


def build(trip: TripState, photos, searcher, tour, planner, ocr_engine, image_matcher=None,
          modes=DEMO_MODES, with_named: bool = True) -> TripState:
    """위치 찾기 → 이름으로 추가 → 주변 추천 → 이동 정보(모든 두 장소 조합). 외부 객체는 인자로 받아 테스트할 수 있다."""
    locate_photos(trip, photos, searcher, ocr_engine, image_matcher)
    if with_named:
        add_named_places(trip, searcher)
    fill_recs_and_legs(trip, searcher, tour, planner, modes)
    return trip


def fill_recs_and_legs(trip: TripState, searcher, tour, planner, modes=DEMO_MODES) -> None:
    from recommend.nearby import recommend_nearby

    for place in trip.places:
        print(f"  주변 추천: {place.name}")
        recs, warns = recommend_nearby(place, searcher, tour, 1.0, exclude=trip.places)
        trip.recs[place.place_id], trip.rec_radius[place.place_id], trip.rec_warnings[place.place_id] = recs, 1.0, warns
    for a, b in itertools.permutations(trip.places, 2):
        res = planner.segment(a, b, list(modes), trip.legs)
        print(f"  이동: {a.name} → {b.name} {res.straight_km:.2f}km, 추천 {res.recommended}, "
              + ", ".join(f"{leg.mode} {leg.duration_min:.0f}분{'(추정)' if leg.estimated else ''}" for leg in res.legs))


def far_pairs(trip: TripState) -> list:
    """1km 이상 떨어진 두 장소 조합 (방향 포함). 가까운 구간은 대중교통·자동차 API를 부르지 않는다."""
    return [(a, b) for a, b in itertools.permutations(trip.places, 2) if a.coord.distance_km(b.coord) >= NEAR_KM]


def expected_odsay_calls(trip: TripState) -> int:
    """ODsay 예상 호출 수 = 1km 이상인 두 장소 조합 수 (카카오모빌리티도 같은 수)."""
    return len(far_pairs(trip))


def main() -> None:
    ap = argparse.ArgumentParser(description="데모 모드 데이터 만들기")
    ap.add_argument("--yes", action="store_true", help="확인 없이 실행")
    ap.add_argument("--plan-only", action="store_true", help="위치만 찾고 예상 호출 수만 보여주기")
    args = ap.parse_args()

    if not get_key("KAKAO_REST_API_KEY"):
        raise SystemExit("KAKAO_REST_API_KEY가 .env에 없어요.")
    from locate.ocr import EasyOcrEngine
    from locate.place_search import KakaoPlaceSearcher
    from recommend.nearby import TourApiClient
    from travel.travel import KakaoCarProvider, OdsayTransitProvider, OdsayUsage, TravelPlanner

    # 데모에 쓸 API 응답은 demo/cache/api에 따로 저장한다 (같은 요청은 다시 보내지 않는다)
    cache = DiskCache(DEMO_API_CACHE)
    searcher = KakaoPlaceSearcher(cache=cache)
    tour = TourApiClient(cache=cache)
    usage = OdsayUsage()
    matcher = None
    try:
        import open_clip  # noqa: F401
        from locate.image_match import ImageMatcher, OpenClipEmbedder

        matcher = ImageMatcher(OpenClipEmbedder(), tour)   # 미리 만든 정답지(data/image_index/)만 읽는다
    except ImportError:
        print("open_clip이 없어 사진 모양 비교는 건너뛰어요.")

    trip = TripState()
    photos = load_photos(DEMO_DIR / "photos", trip)
    print("1) 위치 찾기 (카카오 로컬, EasyOCR, 사진 모양 비교)")
    locate_photos(trip, photos, searcher, EasyOcrEngine(), matcher)
    print("2) 사진 없는 장소 이름으로 추가")
    add_named_places(trip, searcher)

    pairs = far_pairs(trip)
    print(f"\n1km 이상 구간 {len(pairs)}개: " + ", ".join(f"{a.name}→{b.name}" for a, b in pairs))
    print(f"ODsay 예상 호출: 최대 {len(pairs)}회 (오늘 남은 횟수 {usage.remaining()}회), "
          f"카카오모빌리티 예상 호출: 최대 {len(pairs)}회. 이미 저장한 구간은 다시 부르지 않아요.")
    if args.plan_only:
        return
    if pairs and not args.yes and input("계속할까요? [y/N] ").strip().lower() != "y":
        raise SystemExit("취소했어요.")

    planner = TravelPlanner({"car": KakaoCarProvider(cache=cache), "transit": OdsayTransitProvider(cache=cache, usage=usage)})
    print("3) 주변 추천과 이동 정보")
    fill_recs_and_legs(trip, searcher, tour, planner)
    out = DEMO_DIR / "cache" / "demo_trip.json"
    save_trip(trip, out)  # 원본 사진 바이트는 저장하지 않는다 (GPS 등 메타데이터 보호)
    print(f"\n완료: {out}\nAPI 응답: {DEMO_API_CACHE}")


if __name__ == "__main__":
    main()
