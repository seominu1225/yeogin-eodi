"""발표 시연용 사진(영상 캡처 등)이 각각 어떤 방법으로 찾아지는지(또는 못 찾는지) 표로 정리한다.

사용법
    python scripts/eval_presentation_photos.py                 # demo/presentation_photos/ 의 사진 모두
    python scripts/eval_presentation_photos.py --city 부산      # 앱 사이드바에서 '부산'을 고른 것과 같게
    python scripts/eval_presentation_photos.py --no-image      # 이미지 유사도(open_clip) 단계 건너뛰기

- 사진마다 "직접 입력할 글자"와 "정답"을 주고 싶으면 같은 폴더에 hints.csv를 둔다 (선택):
      파일,입력,정답
      cap01.png,,감천문화마을
      cap02.png,경주,황리단길
  정답을 적으면 찾은 곳이 맞는지도 표시한다 ('|'로 여러 이름 허용: 해운대|해운대해수욕장).
- 결과 표는 같은 폴더의 results.md(사람이 보는 표)와 results.csv에 저장한다.
  이 폴더는 .gitignore에 들어 있어 사진과 결과 모두 커밋되지 않는다 (영상 캡처 저작권, CLAUDE.md 10-2장).
- 외부 호출: 카카오 로컬(장소 검색)만. 응답은 캐시되므로 발표장에서는 같은 요청을 다시 보내지 않는다.
  ODsay·카카오모빌리티·TourAPI는 부르지 않는다 (이미지 유사도는 미리 만든 정답지만 읽는다).
"""
from __future__ import annotations

import argparse
import csv
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.models import LocatedPhoto, PhotoInput, TripArea, UserHint  # noqa: E402

DEFAULT_DIR = ROOT / "demo" / "presentation_photos"
PHOTO_EXTS = {".jpg", ".jpeg", ".png", ".heic", ".heif", ".webp"}

# 앱 화면의 근거 배지와 같은 이름
BASIS_LABEL = {"user": "직접 입력", "gps": "GPS", "ocr": "OCR(글자)", "image": "이미지 유사도", "manual": "직접 지정"}


@dataclass
class Row:
    """표 한 줄 (사진 한 장)."""

    file: str
    status: str            # 찾음 / 후보만 / 못 찾음 / 열 수 없음
    method: str            # 근거 배지 이름
    place: str
    address: str
    basis_text: str        # 근거 글자 (OCR이 읽은 글자 등)
    score: float
    n_candidates: int
    ocr_texts: str
    warnings: str
    expected: str = ""
    correct: Optional[bool] = None   # 정답을 적었을 때만
    advice: str = ""


def collect_photos(folder: Path) -> list[Path]:
    """폴더 안의 사진 파일 (이름순)."""
    if not folder.is_dir():
        return []
    return sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in PHOTO_EXTS)


def read_hints(path: Path) -> dict[str, tuple[str, str]]:
    """hints.csv → {파일 이름: (입력, 정답)}. 파일이 없으면 빈 사전."""
    if not path.is_file():
        return {}
    out = {}
    with path.open(encoding="utf-8-sig", newline="") as f:
        for r in csv.reader(f):
            if not r or r[0].strip() in ("", "파일") or r[0].startswith("#"):
                continue
            r = (r + ["", ""])[:3]
            out[r[0].strip()] = (r[1].strip(), r[2].strip())
    return out


def is_correct(name: str, expected: str) -> bool:
    """찾은 이름에 정답 이름이 들어 있으면 맞음 (띄어쓰기 무시, '|'로 여러 정답)."""
    n = name.replace(" ", "")
    return bool(n) and any(e.replace(" ", "") in n for e in expected.split("|") if e.strip())


def advise(status: str, score: float, correct: Optional[bool]) -> str:
    """시연에 쓸지 판단 도움말 (CLAUDE.md 10-2: 불안정한 장면은 빼거나 '못 찾는 예'로)."""
    if status == "열 수 없음":
        return "빼기 (파일 확인)"
    if correct is False:
        return "빼기 (다른 곳을 찾음)"
    if status == "찾음":
        return "시연 추천" if score >= 80 else "써도 됨 (점수 낮음, 리허설 때 확인)"
    if status == "후보만":
        return "주의: 후보 중 고르는 장면으로"
    return "'못 찾는 예'로 쓰기 (직접 입력 안내)"


def to_row(file: str, lp: Optional[LocatedPhoto], expected: str = "") -> Row:
    """위치 찾기 결과 → 표 한 줄."""
    if lp is None:
        return Row(file, "열 수 없음", "-", "", "", "", 0.0, 0, "", "", expected, None if not expected else False,
                   advise("열 수 없음", 0, None))
    if lp.place is not None:
        best = next((c for c in lp.candidates if c.name == lp.place.name), lp.candidates[0] if lp.candidates else None)
        status, method = "찾음", BASIS_LABEL.get(lp.place.basis, lp.place.basis)
        place, address, basis_text = lp.place.name, lp.place.address, lp.place.basis_text
        score = best.score if best else 0.0
    elif lp.candidates:
        c = lp.candidates[0]
        status, method = "후보만", BASIS_LABEL.get(c.basis, c.basis)
        place, address, basis_text, score = c.name, c.address, c.basis_text, c.score
    else:
        status, method, place, address, basis_text, score = "못 찾음", "-", "", "", "", 0.0
    correct = is_correct(place, expected) if expected else None
    return Row(file, status, method, place, address, basis_text, round(float(score), 1), len(lp.candidates),
               " / ".join(lp.ocr_texts[:4]), " / ".join(lp.warnings), expected, correct,
               advise(status, float(score), correct))


def _md(text: str) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def render_markdown(rows: list[Row], city: Optional[str]) -> str:
    """사람이 보는 표 (results.md)."""
    found = sum(r.status == "찾음" for r in rows)
    lines = [
        "# 발표 시연 사진 위치 찾기 결과",
        "",
        f"- 사진 {len(rows)}장 · 찾음 {found} · 후보만 {sum(r.status == '후보만' for r in rows)} · "
        f"못 찾음 {sum(r.status == '못 찾음' for r in rows)}",
        f"- 여행 도시: {city or '선택 안 함 (전국)'}",
    ]
    by_method: dict[str, int] = {}
    for r in rows:
        if r.status == "찾음":
            by_method[r.method] = by_method.get(r.method, 0) + 1
    if by_method:
        lines.append("- 찾은 방법: " + ", ".join(f"{k} {v}장" for k, v in by_method.items()))
    graded = [r for r in rows if r.correct is not None]
    if graded:
        lines.append(f"- 정답과 비교: {sum(bool(r.correct) for r in graded)}/{len(graded)}장 맞음")
    lines += ["", "| # | 파일 | 결과 | 방법 | 찾은 곳 | 근거 글자 | 점수 | 정답 | 시연 | 경고 |",
              "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for i, r in enumerate(rows, 1):
        mark = "" if r.correct is None else ("✓ " if r.correct else "✗ ") + r.expected
        lines.append(f"| {i} | {_md(r.file)} | {r.status} | {r.method} | {_md(r.place)} | {_md(r.basis_text)} | "
                     f"{r.score:g} | {_md(mark)} | {r.advice} | {_md(r.warnings)} |")
    lines += ["", "OCR이 읽은 글자 (앞 4개)", ""]
    lines += [f"- {_md(r.file)}: {_md(r.ocr_texts) or '(없음)'}" for r in rows]
    return "\n".join(lines) + "\n"


def write_csv(rows: list[Row], path: Path) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["파일", "결과", "방법", "찾은 곳", "주소", "근거 글자", "점수", "후보 수", "OCR 글자", "경고", "정답", "맞음", "시연"])
        for r in rows:
            w.writerow([r.file, r.status, r.method, r.place, r.address, r.basis_text, r.score, r.n_candidates,
                        r.ocr_texts, r.warnings, r.expected, "" if r.correct is None else r.correct, r.advice])


def make_locator(city: Optional[str], use_image: bool):
    """앱과 같은 설정의 Locator (카카오 검색 + EasyOCR + 영어 이름 목록 + 이미지 유사도)."""
    from core.config import CITIES
    from locate.english_names import PlaceNameIndex
    from locate.locator import Locator
    from locate.ocr import EasyOcrEngine
    from locate.place_search import KakaoPlaceSearcher

    center, radius = CITIES.get(city, (None, 20)) if city else (None, 20)
    matcher = None
    if use_image:
        try:
            import open_clip  # noqa: F401
            from locate.image_match import ImageMatcher, OpenClipEmbedder
            from recommend.nearby import TourApiClient

            matcher = ImageMatcher(OpenClipEmbedder(), TourApiClient())
        except ImportError:
            print("open_clip이 없어 이미지 유사도 단계는 건너뜁니다.")
    area = TripArea(city=city, center=center, radius_km=radius)
    return Locator(KakaoPlaceSearcher(), EasyOcrEngine(), area, image_matcher=matcher, name_index=PlaceNameIndex.load())


def evaluate(folder: Path, locator, hints: dict[str, tuple[str, str]]) -> list[Row]:
    """폴더의 사진을 하나씩 찾는다. 사진 한 장이 실패해도 멈추지 않는다."""
    from locate.exif_reader import PhotoOpenError, file_hash, open_image, read_gps, read_taken_at

    rows = []
    photos = collect_photos(folder)
    for i, path in enumerate(photos, 1):
        hint_text, expected = hints.get(path.name, ("", ""))
        print(f"[{i}/{len(photos)}] {path.name} ...", flush=True)
        try:
            data = path.read_bytes()
            img = open_image(data)
        except (OSError, PhotoOpenError):
            rows.append(to_row(path.name, None, expected))
            continue
        photo = PhotoInput(file_hash(data), str(path), taken_at=read_taken_at(img), gps=read_gps(img),
                           hint=UserHint(hint_text, ""), file_name=path.name)
        lp = locator.locate(photo, img)
        if locator.api_errors:
            lp.warnings.append(locator.api_errors[0].user_message)
        rows.append(to_row(path.name, lp, expected))
    return rows


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="발표 시연 사진이 어떤 방법으로 찾아지는지 표로 정리")
    ap.add_argument("--folder", type=Path, default=DEFAULT_DIR)
    ap.add_argument("--city", default=None, help="앱 사이드바의 여행 도시 (예: 부산). 없으면 전국")
    ap.add_argument("--no-image", action="store_true", help="이미지 유사도 단계 건너뛰기")
    args = ap.parse_args(argv)

    photos = collect_photos(args.folder)
    if not photos:
        print(f"{args.folder} 에 사진이 없어요. 영상 캡처(JPG·PNG·HEIC)를 넣고 다시 실행해 주세요.")
        return 1
    from core.config import CITIES, get_key

    if args.city and args.city not in CITIES:
        print(f"'{args.city}'은(는) 목록에 없는 도시예요. 가능한 도시: {', '.join(CITIES)}")
        return 1
    if not get_key("KAKAO_REST_API_KEY"):
        print("KAKAO_REST_API_KEY가 .env에 없어요. 장소 검색 없이 OCR 글자만 볼 수 있어요.")
    rows = evaluate(args.folder, make_locator(args.city, not args.no_image), read_hints(args.folder / "hints.csv"))
    md = render_markdown(rows, args.city)
    (args.folder / "results.md").write_text(md, encoding="utf-8")
    write_csv(rows, args.folder / "results.csv")
    print()
    print(md)
    print(f"저장: {args.folder / 'results.md'} , results.csv (커밋되지 않는 폴더)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
