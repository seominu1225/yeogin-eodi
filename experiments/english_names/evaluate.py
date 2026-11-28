"""영어 장소 이름으로 찾기 — 전후 비교.

- 전: 예전 방식. 카카오에 영어 그대로 검색 → 1위를 확정 (한글 이름과 글자 비교가 안 되니 순위를 믿었다)
- 후: 로마자 비교로 카카오 결과 중 맞는 곳 고르기 + 못 찾으면 TourAPI 국문 이름 목록 → 한국어 이름으로 다시 검색
  locate()를 그대로 부른다 (OCR은 가짜: 영어 글자가 간판처럼 읽혔다고 가정). 자막 문장 형태("We finally made it to …!")도 같이 잰다.

판정: 확정한 장소 이름에 정답 한국어 이름이 들어 있으면 정답. 확정 못 하면 '보류'(후보만 보여줌 — 틀린 확정보다 낫다).
외부 호출: 카카오 로컬만 (결과는 디스크 캐시). TourAPI는 이름 목록이 이미 있으면 0회.
결과: results/summary.json (영어 이름·정답·찾은 이름·점수만)
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(HERE))
from PIL import Image  # noqa: E402

from cases import CASES, HARD, HOLDOUT  # noqa: E402
from locate.english_names import PlaceNameIndex  # noqa: E402
from locate.locator import NATIONWIDE, Locator  # noqa: E402
from locate.ocr import RawOcr  # noqa: E402
from locate.place_search import KakaoPlaceSearcher  # noqa: E402

IMG = Image.new("RGB", (1000, 800))


class OneLineOcr:
    def __init__(self, text):
        self.text = text

    def read(self, img):
        return [RawOcr(self.text, 0.9, (100, 300, 900, 420))]


def judge(name, ko):
    return bool(name) and any(k.replace(" ", "") in name.replace(" ", "") for k in ko.split("|"))


def main():
    searcher = KakaoPlaceSearcher()
    idx = PlaceNameIndex.load()
    if idx is None:
        raise SystemExit("먼저 python scripts/build_place_names.py")
    rows = []
    for group, cases in (("유명", CASES), ("덜 유명", HARD), ("처음 보는", HOLDOUT)):
        for en, ko in cases:
            row = {"group": group, "english": en, "answer": ko}
            # 전: 카카오 1위 확정
            hits = Locator(searcher)._search(en, NATIONWIDE)
            row["before"] = hits[0].name if hits else ""
            # 후: 간판 / 자막 문장
            for key, text, use_idx in (("after_kakao", en, None), ("after", en, idx),
                                       ("after_sentence", f"We finally made it to {en}!", idx)):
                r = Locator(searcher, OneLineOcr(text), name_index=use_idx).locate(
                    __import__("core.models", fromlist=["PhotoInput"]).PhotoInput("p", ""), IMG)
                row[key] = r.place.name if r.place else ""
                row[key + "_cands"] = [c.name for c in r.candidates[:3]]
            rows.append(row)
            print(f"{en:<30} 전 {'O' if judge(row['before'], ko) else 'X'} {row['before'][:14]:<14} | "
                  f"후 {'O' if judge(row['after'], ko) else ('-' if not row['after'] else 'X')} {row['after'][:14]:<14} | "
                  f"문장 {'O' if judge(row['after_sentence'], ko) else ('-' if not row['after_sentence'] else 'X')}")

    def stat(key, group=None):
        rs = [r for r in rows if group is None or r["group"] == group]
        ok = sum(judge(r[key], r["answer"]) for r in rs)
        wrong = sum(bool(r[key]) and not judge(r[key], r["answer"]) for r in rs)
        return {"n": len(rs), "correct": ok, "wrong": wrong, "pending": len(rs) - ok - wrong}

    summary = {k: {g or "전체": stat(k, g) for g in ("유명", "덜 유명", "처음 보는", None)}
               for k in ("before", "after_kakao", "after", "after_sentence")}
    (HERE / "results").mkdir(exist_ok=True)
    (HERE / "results" / "summary.json").write_text(json.dumps({"summary": summary, "rows": rows}, ensure_ascii=False,
                                                              indent=1), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
