"""(확장) 사진 모양 찾기 정답지(관광지 대표 사진 임베딩) 만들기 — 전국 또는 도시.

전국 정답지는 사진이 1만 5천 장이 넘어 오래 걸리므로, 앱 버튼 대신 이 스크립트로 만드는 것을 권한다.
- 끊기거나 멈춰도 다시 실행하면 **이어서** 만든다 (중간 결과는 data/image_index/<이름>/_partial 에 저장)
- TourAPI 목록은 페이지마다 디스크 캐시되므로, 하루 한도에 걸리면 다음 날 다시 실행하면 된다
- --max-calls 로 이번 실행의 TourAPI 호출 수를, --max-photos 로 이번 실행에 계산할 사진 수를 제한할 수 있다
- 사진은 메모리에서만 쓰고 저장하지 않는다. 저장되는 것은 임베딩 숫자와 장소 정보뿐 (커밋하지 않음, .gitignore)

사용 예
    python scripts/build_image_index.py                       # 전국, 예상치를 보여주고 확인을 받는다
    python scripts/build_image_index.py --max-calls 100       # 오늘은 TourAPI 100회까지만
    python scripts/build_image_index.py --city 부산 --yes
"""
from __future__ import annotations

import argparse
import math
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.config import get_key  # noqa: E402
from core.errors import ApiError  # noqa: E402
from locate.image_match import (MODEL_DOWNLOAD_MB, NATION, REF_CONTENT_TYPES, REF_ROWS_PER_CALL,  # noqa: E402
                                BuildPaused, ImageMatcher, OpenClipEmbedder)
from recommend.nearby import TourApiClient  # noqa: E402

# 실측값 (2026-11-28, docs/dev_log.md): 서울 1,299장 114초, 원본 사진 평균 약 1MB, 작은 사진 약 17KB, 정답지 1곳당 약 2.3KB
PHOTOS_PER_SEC = {False: 11.4, True: 25.0}
PHOTO_KB = {False: 1078, True: 17}
INDEX_KB_PER_PLACE = 2.3


def estimate(tour: TourApiClient, city: str, small: bool) -> dict:
    """전국 건수는 1건짜리 조회 2회로 확인 (캐시되면 0회)."""
    from core.config import TOUR_APP_NAME
    totals = {}
    for ct in REF_CONTENT_TYPES:
        params = {"MobileOS": "ETC", "MobileApp": TOUR_APP_NAME, "_type": "json", "contentTypeId": ct,
                  "arrange": "O", "numOfRows": 1, "pageNo": 1}
        tour._get_items("areaBasedList2", params)
        totals[ct] = tour.last_total or 0
    photos = sum(totals.values())
    pages = sum(math.ceil(n / REF_ROWS_PER_CALL) for n in totals.values())
    cached = sum(1 for ct, n in totals.items() for p in range(1, math.ceil(n / REF_ROWS_PER_CALL) + 1)
                 if tour.cache.get("tourapi", {"op": "areaBasedList2", "MobileOS": "ETC", "MobileApp": TOUR_APP_NAME,
                                               "_type": "json", "contentTypeId": ct, "arrange": "O",
                                               "numOfRows": REF_ROWS_PER_CALL, "pageNo": p}) is not None)
    return {"totals": totals, "photos": photos, "calls": pages - cached, "pages": pages,
            "minutes": photos / PHOTOS_PER_SEC[small] / 60 + pages * 0.8 / 60,
            "download_gb": photos * PHOTO_KB[small] / 1024 / 1024,
            "index_mb": photos * INDEX_KB_PER_PLACE / 1024}


def main() -> None:
    ap = argparse.ArgumentParser(description="사진 모양 찾기 정답지 만들기 (이어받기 지원)")
    ap.add_argument("--city", default=NATION, help="전국(기본) 또는 도시 이름")
    ap.add_argument("--max-calls", type=int, default=None, help="이번 실행의 TourAPI 최대 호출 수")
    ap.add_argument("--max-photos", type=int, default=None, help="이번 실행에 계산할 최대 사진 수")
    ap.add_argument("--small", action="store_true", help="작은 대표 사진(약 300px)으로 계산 (빠르지만 덜 정확할 수 있음)")
    ap.add_argument("--yes", action="store_true", help="확인 없이 실행")
    args = ap.parse_args()

    if not get_key("TOUR_API_KEY"):
        raise SystemExit("TOUR_API_KEY가 .env에 없어요.")
    tour = TourApiClient()
    matcher = ImageMatcher(OpenClipEmbedder(), tour, small_images=args.small)
    if matcher.index_for(args.city) is not None:
        print(f"{args.city} 정답지가 이미 있어요 ({len(matcher.index_for(args.city))}곳). 다시 만들려면 폴더를 지우세요.")
        return
    status = matcher.partial_status(args.city)
    if status:
        print(f"이어서 만들어요: {status[0]}/{status[1]}장 끝남")
    if args.city == NATION:
        e = estimate(tour, args.city, args.small)
        print(f"전국 관광지 {e['totals'].get('12', 0):,} + 문화시설 {e['totals'].get('14', 0):,} = 사진 {e['photos']:,}장")
        print(f"TourAPI 목록 조회 {e['pages']}회 중 새로 부를 것 {e['calls']}회 (나머지는 캐시)")
        print(f"사진 내려받기 약 {e['download_gb']:.1f}GB ({'작은 사진' if args.small else '원본'}), "
              f"예상 시간 약 {e['minutes']:.0f}분, 저장 용량 약 {e['index_mb']:.0f}MB, 모델 {MODEL_DOWNLOAD_MB}MB(처음만)")
    if not args.yes and input("진행할까요? [y/N] ").strip().lower() != "y":
        return
    tour.max_calls = args.max_calls
    t0 = time.time()
    last = [0.0]

    def progress(f: float, msg: str) -> None:
        if time.time() - last[0] > 10 or f >= 1:
            last[0] = time.time()
            print(f"  [{f:5.1%}] {msg}  ({time.time() - t0:.0f}초)", flush=True)

    try:
        idx, skipped = matcher.build_index(args.city, progress=progress, max_photos=args.max_photos)
    except BuildPaused as p:
        print(f"멈춤: {p.reason}. {p.done}/{p.total}장 끝남. 다시 실행하면 이어서 만들어요.")
        return
    except ApiError as err:
        print(f"멈춤: {err.user_message} (TourAPI {tour.calls_made}회 사용). 받은 목록은 캐시돼 있어 다시 실행하면 이어서 만들어요.")
        return
    print(f"완료: {args.city} {len(idx):,}곳, 사진을 못 받은 곳 {len(skipped)}곳, TourAPI {tour.calls_made}회, "
          f"{(time.time() - t0) / 60:.1f}분")


if __name__ == "__main__":
    main()
