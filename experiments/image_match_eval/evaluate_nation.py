"""(확장) 전국 정답지 정확도 확인 — 서울·부산 시험 사진.

방법
- 양성: 서울(지난 측정과 같은 19곳)·부산(정답지에서 고르게 20곳) 장소의 "다른 사진"(TourAPI detailImage2)을
  전국 정답지에 넣어, 1위가 그 장소인지(정확), 1위 장소가 1km 안인지(위치는 맞음)를 본다.
- 음성: 랜드마크가 없는 사진 — 서울·부산 음식점(TourAPI 39) 대표 사진. 전국 정답지(관광지·문화시설)에 정답이 없으므로
  유사도가 기준값보다 낮아야 한다 ("카페 내부·음식 사진은 찾기 어렵다"를 숫자로 확인).
- 도시를 골랐을 때(서울 정답지 먼저 → 못 찾으면 전국)도 서울 양성으로 같이 잰다.

사진은 메모리에서만 쓰고 저장하지 않는다. 결과(숫자·장소 이름·URL)만 results/nation_summary.json에 남긴다.
TourAPI 호출: 부산 detailImage2 약 20회 + 음식점 목록 2회 (서울 detailImage2는 지난 측정의 캐시를 쓴다).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from core.config import TOUR_APP_NAME  # noqa: E402
from locate.image_match import (MATCH_MIN_SIMILARITY, MATCH_TOP_K, NATION, ImageMatcher,  # noqa: E402
                                OpenClipEmbedder, fetch_image, ref_from_tour_item, resolve_city_codes)
from recommend.nearby import TourApiClient  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from evaluate import detail_images  # noqa: E402

OUT = Path(__file__).resolve().parent / "results"
THRESHOLDS = [0.76, 0.78, 0.80, 0.82, 0.84, 0.86, 0.88, 0.90, 0.92]


def positives_for(matcher, tour, refs, city_label, per_place):
    rows = []
    for ref in refs:
        try:
            items = detail_images(tour, ref.content_id)
        except Exception as e:  # noqa: BLE001
            print("  detailImage2 실패:", ref.name, e)
            continue
        urls = [i.get("originimgurl", "").replace("http://", "https://", 1) for i in items if i.get("originimgurl")]
        urls = [u for u in urls if u.split("/")[-1] != ref.image_url.split("/")[-1]]
        for url in urls[:per_place]:
            try:
                img = fetch_image(url)
            except Exception:  # noqa: BLE001
                continue
            vec = matcher.embedder.embed([img])
            nat = matcher.index_for(NATION).search(vec, MATCH_TOP_K)
            row = {"city": city_label, "place": ref.name, "url": url,
                   "sim1": nat[0][1], "answer": nat[0][0].name,
                   "top1": nat[0][0].content_id == ref.content_id,
                   "top3": ref.content_id in [r.content_id for r, _ in nat],
                   "near1km": nat[0][0].coord.distance_km(ref.coord) <= 1.0}
            city_idx = matcher.index_for(city_label)
            if city_idx is not None:  # 도시를 골랐을 때: 도시 먼저, 기준 미달이면 전국
                c = city_idx.search(vec, 1)[0]
                use = c if c[1] >= MATCH_MIN_SIMILARITY else nat[0]
                row.update({"cityfirst_sim1": use[1], "cityfirst_top1": use[0].content_id == ref.content_id,
                            "cityfirst_near1km": use[0].coord.distance_km(ref.coord) <= 1.0})
            rows.append(row)
            print(f"  + [{city_label}] {ref.name:<16} → {row['answer']:<16} {row['sim1']:.3f} "
                  f"{'O' if row['top1'] else ('~' if row['near1km'] else 'X')}")
    return rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--busan-places", type=int, default=20)
    ap.add_argument("--per-place", type=int, default=2)
    ap.add_argument("--negatives", type=int, default=20, help="도시마다 음식점 사진 수")
    args = ap.parse_args()

    tour = TourApiClient()
    matcher = ImageMatcher(OpenClipEmbedder(), tour)
    nation = matcher.index_for(NATION)
    if nation is None:
        raise SystemExit("전국 정답지가 없어요. 먼저 python scripts/build_image_index.py 를 실행하세요.")
    t0 = time.time()

    # 양성: 서울은 지난 측정(summary.json)과 같은 장소, 부산은 정답지에서 고르게
    prev = json.loads((OUT / "summary.json").read_text(encoding="utf-8"))
    seoul_names = list(dict.fromkeys(p["place"] for p in prev["positives"]))
    seoul_refs = [r for r in nation.refs if r.name in seoul_names and r.address.startswith("서울")]
    busan_all = [r for r in nation.refs if r.address.startswith("부산")]
    step = max(len(busan_all) // max(args.busan_places, 1), 1)
    busan_refs = busan_all[::step][: args.busan_places]
    positives = positives_for(matcher, tour, seoul_refs, "서울", args.per_place)
    positives += positives_for(matcher, tour, busan_refs, "부산", args.per_place)

    # 음성: 음식점 사진 (랜드마크 없음)
    negatives = []
    for city in ["서울", "부산"]:
        regn, sg = resolve_city_codes(tour, city)[0]
        params = {"MobileOS": "ETC", "MobileApp": TOUR_APP_NAME, "_type": "json", "contentTypeId": "39",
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
            r, sim = nation.search(matcher.embedder.embed([img]), 1)[0]
            negatives.append({"city": city, "place": ref.name, "sim1": sim, "answer": r.name})
            print(f"  - [{city}] {ref.name:<16} → {r.name:<16} {sim:.3f}")

    def sweep(rows, key_sim="sim1", key_ok="top1", key_near="near1km"):
        out = []
        for th in THRESHOLDS:
            shown = [p for p in rows if p[key_sim] >= th]
            out.append({"threshold": th, "pos_shown": len(shown) / max(len(rows), 1),
                        "correct_top1": sum(p[key_ok] for p in shown) / max(len(shown), 1),
                        "near_1km": sum(p[key_near] for p in shown) / max(len(shown), 1),
                        "neg_shown": sum(n["sim1"] >= th for n in negatives) / max(len(negatives), 1)})
        return out

    summary = {"index": NATION, "index_size": len(nation), "model": matcher.embedder.name,
               "positives": len(positives), "negatives": len(negatives),
               "by_city": {c: {"n": len([p for p in positives if p["city"] == c]),
                               "top1": sum(p["top1"] for p in positives if p["city"] == c) / max(1, len([p for p in positives if p["city"] == c])),
                               "near1km": sum(p["near1km"] for p in positives if p["city"] == c) / max(1, len([p for p in positives if p["city"] == c]))}
                           for c in ["서울", "부산"]},
               "sweep_nation": sweep(positives),
               "sweep_seoul_cityfirst": sweep([p for p in positives if "cityfirst_sim1" in p],
                                              "cityfirst_sim1", "cityfirst_top1", "cityfirst_near1km"),
               "tourapi_calls": tour.calls_made, "seconds": round(time.time() - t0)}
    OUT.mkdir(exist_ok=True)
    (OUT / "nation_summary.json").write_text(json.dumps({"summary": summary, "positives": positives,
                                                         "negatives": negatives}, ensure_ascii=False, indent=1),
                                             encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
