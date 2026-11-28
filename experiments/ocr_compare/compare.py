"""OCR 엔진 비교 실험: EasyOCR · PaddleOCR · Tesseract

사용법
  python experiments/ocr_compare/compare.py --make-samples   # 합성 간판 사진으로 동작 확인
  python experiments/ocr_compare/compare.py                  # photos/ 의 실제 사진으로 실험
  python experiments/ocr_compare/compare.py --locate         # + 카카오 검색까지 해서 위치 인식 성공률 측정

준비
  experiments/ocr_compare/photos/ 에 사진을 넣고 labels.csv에 정답을 적는다.
  (photos/와 results/는 .gitignore — 다른 사람 게시물 캡처가 섞일 수 있으므로)
  labels.csv 열: file, type(sign|insta), expected_text, expected_place

측정
  - 글자 정확도: 정답 글자가 인식 결과에 들어 있는 정도 (rapidfuzz partial_ratio, 80 이상이면 성공)
  - 속도: 사진 한 장 처리 시간(초). 첫 사진은 모델 로딩이 포함되어 따로 기록
  - (--locate) 위치 인식 성공: 위치 찾기 결과 장소 이름이 expected_place와 비슷하면 성공
설치되지 않은 엔진은 건너뛴다.
"""
from __future__ import annotations

import argparse
import csv
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from PIL import Image, ImageDraw, ImageFont  # noqa: E402
from rapidfuzz import fuzz  # noqa: E402

from locate.ocr import EasyOcrEngine, OcrEngine, RawOcr, clean_ocr_results, prepare_image  # noqa: E402

HERE = Path(__file__).resolve().parent
PHOTOS = HERE / "photos"
RESULTS = HERE / "results"
LABELS = HERE / "labels.csv"
SYN_LABELS = HERE / "labels_synthetic.csv"


# ---------------------------------------------------------------
# 비교할 엔진들 (없으면 None)
# ---------------------------------------------------------------
class PaddleEngine(OcrEngine):
    name = "paddleocr"

    def __init__(self):
        from paddleocr import PaddleOCR  # pip install paddleocr paddlepaddle

        self.ocr = PaddleOCR(lang="korean")

    def read(self, img):
        import numpy as np

        out = []
        for page in self.ocr.ocr(np.array(img)) or []:
            # PaddleOCR 버전에 따라 결과 형식이 다르다: 2.x는 [box, (text, conf)] 목록, 3.x는 dict
            if isinstance(page, dict):
                for text, conf, poly in zip(page.get("rec_texts", []), page.get("rec_scores", []), page.get("rec_polys", [])):
                    xs, ys = [p[0] for p in poly], [p[1] for p in poly]
                    out.append(RawOcr(text, float(conf), (min(xs), min(ys), max(xs), max(ys))))
            else:
                for box, (text, conf) in page or []:
                    xs, ys = [p[0] for p in box], [p[1] for p in box]
                    out.append(RawOcr(text, float(conf), (min(xs), min(ys), max(xs), max(ys))))
        return out


class TesseractEngine(OcrEngine):
    name = "tesseract"

    def __init__(self):
        import pytesseract  # pip install pytesseract + Tesseract 프로그램(kor 언어 데이터) 설치

        pytesseract.get_tesseract_version()  # 프로그램이 없으면 여기서 오류
        self.tess = pytesseract

    def read(self, img):
        d = self.tess.image_to_data(img, lang="kor+eng", output_type=self.tess.Output.DICT)
        out = []
        for i, text in enumerate(d["text"]):
            conf = float(d["conf"][i])
            if text.strip() and conf >= 0:
                x, y, w, h = d["left"][i], d["top"][i], d["width"][i], d["height"][i]
                out.append(RawOcr(text, conf / 100, (x, y, x + w, y + h)))
        return out


def load_engines() -> list[OcrEngine]:
    engines: list[OcrEngine] = [EasyOcrEngine()]
    for cls in (PaddleEngine, TesseractEngine):
        try:
            engines.append(cls())
        except Exception as e:
            print(f"[건너뜀] {cls.name}: 설치되어 있지 않거나 실행할 수 없어요 ({type(e).__name__})")
    return engines


# ---------------------------------------------------------------
# 합성 샘플 (실제 사진이 없을 때 스크립트 동작 확인용)
# ---------------------------------------------------------------
SAMPLES = [
    ("syn_sign_01.png", "sign", "롯데월드몰", "롯데월드몰"),
    ("syn_sign_02.png", "sign", "LOTTE WORLD MALL", "롯데월드몰"),
    ("syn_sign_03.png", "sign", "감천문화마을", "감천문화마을"),
    ("syn_insta_01.png", "insta", "경복궁", "경복궁"),
]


def _font(size: int):
    for path in ("C:/Windows/Fonts/malgunbd.ttf", "C:/Windows/Fonts/malgun.ttf",
                 "/System/Library/Fonts/AppleSDGothicNeo.ttc", "/usr/share/fonts/truetype/nanum/NanumGothic.ttf"):
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def make_samples() -> None:
    out_dir = PHOTOS / "synthetic"
    out_dir.mkdir(parents=True, exist_ok=True)
    for file, kind, text, _ in SAMPLES:
        if kind == "sign":
            img = Image.new("RGB", (1200, 800), (40, 60, 90))
            d = ImageDraw.Draw(img)
            d.rectangle((80, 200, 1120, 480), fill=(250, 250, 245))
            d.text((120, 280), text, fill=(20, 20, 20), font=_font(80 if len(text) > 8 else 110))
            d.text((120, 650), "영업시간 10:00 - 22:00", fill=(230, 230, 230), font=_font(36))
        else:  # 인스타 게시물 화면 흉내
            img = Image.new("RGB", (1080, 1920), "white")
            d = ImageDraw.Draw(img)
            d.text((130, 130), "travel_diary", fill="black", font=_font(40))
            d.text((130, 185), text, fill="black", font=_font(34))
            d.text((880, 140), "팔로우", fill=(0, 120, 240), font=_font(36))
            d.rectangle((0, 260, 1080, 1340), fill=(180, 200, 190))
            d.text((30, 1400), "좋아요 1,234개", fill="black", font=_font(36))
            d.text((30, 1460), "가을 나들이 #서울여행 #고궁", fill="black", font=_font(36))
            d.text((30, 1530), "3시간 전", fill=(130, 130, 130), font=_font(30))
        img.save(out_dir / file)
    with open(SYN_LABELS, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["file", "type", "expected_text", "expected_place"])
        for file, kind, text, place in SAMPLES:
            w.writerow([f"synthetic/{file}", kind, text, place])
    print(f"합성 샘플 {len(SAMPLES)}장을 {out_dir} 에 만들고 labels_synthetic.csv를 썼어요.")


# ---------------------------------------------------------------
# 실험
# ---------------------------------------------------------------
def _norm(t: str) -> str:
    return "".join(t.split()).lower()


def text_score(expected: str, recognized: list[str]) -> float:
    """정답 글자를 얼마나 읽었는지 0~100.

    인식 결과가 정답보다 길면 그 안에 정답이 들어 있는지(partial_ratio),
    짧으면 전체 비교(ratio)를 한다. "WORLD"만 읽었는데 "LOTTE WORLD MALL"과 100점이 되지 않게.
    """
    exp = _norm(expected)
    cands = recognized + [" ".join(recognized)]
    best = 0.0
    for c in cands:
        c = _norm(c)
        if not c:
            continue
        best = max(best, fuzz.partial_ratio(exp, c) if len(c) >= len(exp) else fuzz.ratio(exp, c))
    return best


def run(do_locate: bool, labels: Path = LABELS) -> None:
    if not labels.exists():
        print("labels.csv가 없어요. 사진을 photos/에 넣고 labels.csv를 만들거나 --make-samples로 시작하세요.")
        return
    with open(labels, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    rows = [r for r in rows if (PHOTOS / r["file"]).exists()]
    if not rows:
        print("labels.csv에 적힌 사진이 photos/에 없어요.")
        return

    locator = None
    if do_locate:
        from locate.locator import Locator
        from locate.place_search import KakaoPlaceSearcher

        searcher = KakaoPlaceSearcher()

    RESULTS.mkdir(exist_ok=True)
    records = []
    for engine in load_engines():
        if do_locate:
            locator = Locator(searcher, engine)
        first = True
        for r in rows:
            img = prepare_image(Image.open(PHOTOS / r["file"]))
            t0 = time.perf_counter()
            raws = engine.read(img)
            elapsed = time.perf_counter() - t0
            texts = [t.text for t in clean_ocr_results(raws, img.size)]
            # 읽는 순서(위→아래, 왼→오른)로 이어 붙인 글자도 함께 비교 (간판 단어가 끊겨 인식되는 경우)
            reading = " ".join(x.text for x in sorted(raws, key=lambda x: (round(x.box[1] / 30), x.box[0])))
            score = text_score(r["expected_text"], texts + [reading])
            rec = {
                "engine": engine.name, "file": r["file"], "type": r["type"],
                "expected": r["expected_text"], "recognized": " | ".join(texts[:6]),
                "text_score": round(score, 1), "text_ok": score >= 80,
                "seconds": round(elapsed, 2), "first_run": first,
            }
            if locator is not None:
                from core.models import PhotoInput

                found = locator.locate(PhotoInput(photo_id=r["file"], file_path=""), img)
                name = found.place.name if found.place else ""
                rec["found_place"] = name
                rec["place_ok"] = bool(name) and fuzz.partial_ratio(_norm(r["expected_place"]), _norm(name)) >= 80
            records.append(rec)
            first = False
            print(f"{engine.name:10s} {r['file']:28s} 글자 {score:5.1f}  {elapsed:5.2f}s  {rec['recognized'][:40]}")

    # 결과 저장
    with open(RESULTS / "results.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(records[0].keys()))
        w.writeheader()
        w.writerows(records)

    lines = ["| 엔진 | 사진 종류 | 장수 | 글자 인식 성공률 | 평균 글자 점수 | 평균 시간(초, 첫 장 제외) |"
             + (" 위치 인식 성공률 |" if do_locate else ""),
             "| --- | --- | --- | --- | --- | --- |" + (" --- |" if do_locate else "")]
    for eng in dict.fromkeys(r["engine"] for r in records):
        for kind in ("sign", "insta", "all"):
            rs = [r for r in records if r["engine"] == eng and (kind == "all" or r["type"] == kind)]
            if not rs:
                continue
            times = [r["seconds"] for r in rs if not r["first_run"]] or [r["seconds"] for r in rs]
            line = (f"| {eng} | {kind} | {len(rs)} | {sum(r['text_ok'] for r in rs) / len(rs):.0%} | "
                    f"{statistics.mean(r['text_score'] for r in rs):.1f} | {statistics.mean(times):.2f} |")
            if do_locate:
                line += f" {sum(r['place_ok'] for r in rs) / len(rs):.0%} |"
            lines.append(line)
    summary = "\n".join(lines)
    (RESULTS / "summary.md").write_text(summary + "\n", encoding="utf-8")
    print("\n" + summary)
    print(f"\n결과: {RESULTS / 'results.csv'}, {RESULTS / 'summary.md'}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="OCR 엔진 비교 실험")
    ap.add_argument("--make-samples", action="store_true", help="합성 샘플 사진을 만든 뒤 실험")
    ap.add_argument("--locate", action="store_true", help="카카오 검색까지 해서 위치 인식 성공률 측정 (API 키 필요)")
    args = ap.parse_args()
    if args.make_samples:
        make_samples()
    run(args.locate, SYN_LABELS if args.make_samples else LABELS)
