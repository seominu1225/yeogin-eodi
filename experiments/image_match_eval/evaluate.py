"""(확장) 이미지 유사도 위치 추정 정확도 확인.

방법
- 양성: 서울 인덱스(관광지 대표 사진 firstimage)에 들어 있는 장소 N곳의 "다른 사진"(TourAPI detailImage2)을
  질의로 넣어, 1위/3위 안에 그 장소가 나오는지 본다. 인덱스에 쓴 사진과 같은 사진은 빼서 정답을 외운 효과를 없앤다.
- 음성: 다른 도시(부산) 관광지 대표 사진을 넣는다. 서울 인덱스에는 정답이 없으므로 유사도가 기준값보다 낮아야 한다.
- 양성·음성 유사도 분포로 기준값(MATCH_MIN_SIMILARITY)을 정한다.

사진은 메모리에서만 쓰고 저장하지 않는다. 결과(숫자·장소 이름·URL)만 results/에 JSON으로 남긴다.

실행 (TOUR_API_KEY 필요, 실행 전 호출 수 확인):
    python experiments/image_match_eval/evaluate.py --places 20 --negatives 20
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from core.config import TOUR_API_BASE, TOUR_APP_NAME  # noqa: E402
from locate.image_match import (MATCH_TOP_K, ImageMatcher, OpenClipEmbedder, fetch_image,  # noqa: E402
                                ref_from_tour_item, resolve_city_codes)
from recommend.nearby import TourApiClient  # noqa: E402

OUT = Path(__file__).resolve().parent / "results"


def detail_images(tour: TourApiClient, content_id: str) -> list[dict]:
    """TourAPI 이미지정보조회(detailImage2): 그 장소의 다른 사진들. 응답은 디스크 캐시."""
    params = {"MobileOS": "ETC", "MobileApp": TOUR_APP_NAME, "_type": "json", "contentId": content_id,
              "imageYN": "Y", "numOfRows": 10, "pageNo": 1}
    cache_params = {"op": "detailImage2", **params}
    cached = tour.cache.get("tourapi", cache_params)
    if cached is not None:
        return cached
    res = requests.get(f"{TOUR_API_BASE}/detailImage2", params={"serviceKey": tour.service_key, **params},
                       timeout=tour.timeout)
    items = tour._parse(res)
    tour.cache.set("tourapi", cache_params, items)
    return items


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--city", default="서울")
    ap.add_argument("--neg-city", default="부산")
    ap.add_argument("--places", type=int, default=20, help="양성 질의를 만들 장소 수 (detailImage2 호출 수)")
    ap.add_argument("--per-place", type=int, default=2, help="장소마다 쓸 다른 사진 수")
    ap.add_argument("--negatives", type=int, default=20, help="다른 도시 음성 사진 수")
    ap.add_argument("--must", default="경복궁,롯데월드 어드벤처,롯데월드타워&롯데월드몰,롯데월드타워 서울스카이",
                    help="양성 질의에 꼭 넣을 장소 (쉼표로 구분)")
    args = ap.parse_args()

    tour = TourApiClient()
    matcher = ImageMatcher(OpenClipEmbedder(), tour)
    t0 = time.time()
    idx = matcher.index_for(args.city)
    built = idx is None
    if built:
        idx, skipped = matcher.build_index(args.city, progress=lambda f, m: print(f"  [{f:4.0%}] {m}", flush=True))
    build_sec = time.time() - t0
    print(f"인덱스: {args.city} {len(idx)}곳 ({'새로 만듦' if built else '캐시'}, {build_sec:.0f}초)")

    # --- 양성 ---
    positives = []
    must = [n.strip() for n in args.must.split(",") if n.strip()]
    chosen = [r for r in idx.refs if r.name in must]
    step = max(len(idx.refs) // max(args.places, 1), 1)  # 나머지는 목록 전체에서 고르게
    chosen += [r for r in idx.refs[::step] if r not in chosen][: max(args.places - len(chosen), 0)]
    for ref in chosen:
        try:
            items = detail_images(tour, ref.content_id)
        except Exception as e:  # noqa: BLE001
            print("  detailImage2 실패:", ref.name, e)
            continue
        urls = [i.get("originimgurl", "") for i in items if i.get("originimgurl")]
        urls = [u.replace("http://", "https://", 1) for u in urls if u.split("/")[-1] != ref.image_url.split("/")[-1]]
        for url in urls[: args.per_place]:
            try:
                img = fetch_image(url)
            except Exception:  # noqa: BLE001
                continue
            t1 = time.time()
            res = matcher.match(img, args.city, k=MATCH_TOP_K)
            ids = [r.content_id for r, _ in res]
            positives.append({"place": ref.name, "url": url, "top1": ids[:1] == [ref.content_id],
                              "top3": ref.content_id in ids, "sim1": res[0][1] if res else 0.0,
                              "answer": res[0][0].name if res else "", "sec": time.time() - t1})
            print(f"  + {ref.name:<18} → {positives[-1]['answer']:<18} {positives[-1]['sim1']:.3f} "
                  f"{'O' if positives[-1]['top1'] else ('3' if positives[-1]['top3'] else 'X')}")

    # --- 음성 (다른 도시) ---
    negatives = []
    regn, sg = resolve_city_codes(tour, args.neg_city)[0]
    params = {"MobileOS": "ETC", "MobileApp": TOUR_APP_NAME, "_type": "json", "contentTypeId": "12",
              "lDongRegnCd": regn, "arrange": "O", "numOfRows": args.negatives, "pageNo": 1}
    if sg:
        params["lDongSignguCd"] = sg
    for item in tour._get_items("areaBasedList2", params):
        ref = ref_from_tour_item(item)
        if not ref:
            continue
        try:
            img = fetch_image(ref.image_url)
        except Exception:  # noqa: BLE001
            continue
        res = matcher.match(img, args.city, k=1)
        negatives.append({"place": ref.name, "sim1": res[0][1] if res else 0.0, "answer": res[0][0].name if res else ""})
        print(f"  - {ref.name:<18} → {negatives[-1]['answer']:<18} {negatives[-1]['sim1']:.3f}")

    def rate(rows, key):
        return sum(r[key] for r in rows) / len(rows) if rows else 0.0

    # 기준값 후보별: 양성 중 1위가 맞고 기준 이상인 비율 / 음성 중 기준 이상(잘못 보여줌) 비율
    sweep = []
    for th in [0.70, 0.72, 0.74, 0.76, 0.78, 0.80, 0.82, 0.84, 0.86, 0.88, 0.90]:
        shown_pos = [p for p in positives if p["sim1"] >= th]
        sweep.append({"threshold": th,
                      "pos_shown": len(shown_pos) / max(len(positives), 1),
                      "pos_shown_correct_top1": sum(p["top1"] for p in shown_pos) / max(len(shown_pos), 1),
                      "pos_shown_correct_top3": sum(p["top3"] for p in shown_pos) / max(len(shown_pos), 1),
                      "neg_shown": sum(n["sim1"] >= th for n in negatives) / max(len(negatives), 1)})
    summary = {
        "city": args.city, "index_size": len(idx), "model": matcher.embedder.name,
        "build_seconds": round(build_sec, 1),
        "positives": len(positives), "top1": rate(positives, "top1"), "top3": rate(positives, "top3"),
        "avg_query_seconds": round(sum(p["sec"] for p in positives) / max(len(positives), 1), 2),
        "negatives": len(negatives), "sweep": sweep,
    }
    OUT.mkdir(exist_ok=True)
    (OUT / "summary.json").write_text(json.dumps({"summary": summary, "positives": positives,
                                                  "negatives": negatives}, ensure_ascii=False, indent=1),
                                      encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
