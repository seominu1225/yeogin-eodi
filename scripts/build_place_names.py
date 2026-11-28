"""영어 장소 이름 찾기용 TourAPI 국문 장소 이름 목록 만들기 (전국 관광지·문화시설·레포츠·쇼핑).

- TourAPI areaBasedList2(전국, 1,000건씩) 약 33회 호출. 페이지마다 디스크 캐시되므로 다시 실행하면 0회
- 저장: data/place_names/names.json (이름·좌표·주소·관광 타입만, 약 3MB, 커밋하지 않음)
- 없어도 앱은 동작한다 (영어 이름은 카카오 검색 + 로마자 비교로만 찾는다)

사용: python scripts/build_place_names.py
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.config import get_key  # noqa: E402
from core.errors import ApiError  # noqa: E402
from locate.english_names import NAME_INDEX_PATH, PlaceNameIndex  # noqa: E402
from recommend.nearby import TourApiClient  # noqa: E402


def main() -> None:
    if not get_key("TOUR_API_KEY"):
        raise SystemExit("TOUR_API_KEY가 .env에 없어요.")
    tour = TourApiClient()
    t0 = time.time()
    try:
        idx = PlaceNameIndex.build(tour, progress=lambda m: print(" ", m, flush=True))
    except ApiError as err:
        raise SystemExit(f"멈춤: {err.user_message} (TourAPI {tour.calls_made}회 사용, 받은 페이지는 캐시돼 있어 다시 실행하면 이어서 받아요)")
    print(f"완료: {len(idx):,}곳, TourAPI {tour.calls_made}회, {time.time() - t0:.0f}초 → {NAME_INDEX_PATH}")


if __name__ == "__main__":
    main()
