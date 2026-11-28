"""scripts/eval_presentation_photos.py 테스트 (가짜 Locator, 외부 API 없음)."""
import importlib.util
import sys
from pathlib import Path

from PIL import Image

from core.models import Coord, LocatedPhoto, Place, PlaceCandidate

spec = importlib.util.spec_from_file_location(
    "eval_presentation_photos", Path(__file__).resolve().parents[1] / "scripts" / "eval_presentation_photos.py")
ev = importlib.util.module_from_spec(spec)
sys.modules["eval_presentation_photos"] = ev   # dataclass가 모듈을 찾을 수 있게
spec.loader.exec_module(ev)


class FakeLocator:
    """파일 이름에 따라 정해진 결과를 돌려주는 가짜."""

    def __init__(self):
        self.api_errors = []
        self.seen_hints = {}

    def locate(self, photo, image):
        self.seen_hints[photo.file_name] = photo.hint.place_text
        if photo.file_name.startswith("found"):
            c = PlaceCandidate("감천문화마을", Coord(35.1, 129.0), "부산 사하구", score=92, basis="ocr",
                               basis_text="Gamcheon Culture Village")
            p = Place("photo:x", c.name, c.coord, c.address, basis="ocr", basis_text=c.basis_text)
            return LocatedPhoto(photo, p, [c], ocr_texts=["We made it to Gamcheon Culture Village"])
        if photo.file_name.startswith("cand"):
            c = PlaceCandidate("경복궁", Coord(37.57, 126.97), score=60, basis="image")
            return LocatedPhoto(photo, None, [c], ["어디인지 확실하지 않아요"])
        return LocatedPhoto(photo, None, [], ["이 사진은 위치를 찾지 못했어요"])


def _save(folder: Path, name: str) -> None:
    Image.new("RGB", (64, 48), "white").save(folder / name)


def test_evaluate_folder_with_hints(tmp_path):
    for n in ("found.png", "cand.jpg", "none.png"):
        _save(tmp_path, n)
    (tmp_path / "broken.jpg").write_bytes(b"not an image")
    (tmp_path / "memo.txt").write_text("사진 아님")
    (tmp_path / "hints.csv").write_text("파일,입력,정답\nfound.png,부산,감천문화마을\ncand.jpg,,창덕궁\n", encoding="utf-8")

    assert [p.name for p in ev.collect_photos(tmp_path)] == ["broken.jpg", "cand.jpg", "found.png", "none.png"]
    loc = FakeLocator()
    rows = {r.file: r for r in ev.evaluate(tmp_path, loc, ev.read_hints(tmp_path / "hints.csv"))}
    assert loc.seen_hints["found.png"] == "부산"               # hints.csv의 입력이 사진 정보 칸으로 들어간다
    assert rows["found.png"].status == "찾음" and rows["found.png"].method == "OCR(글자)"
    assert rows["found.png"].correct is True and rows["found.png"].advice == "시연 추천"
    assert rows["cand.jpg"].status == "후보만" and rows["cand.jpg"].correct is False
    assert rows["none.png"].status == "못 찾음" and "못 찾는 예" in rows["none.png"].advice
    assert rows["broken.jpg"].status == "열 수 없음"            # 깨진 파일 한 장 때문에 멈추지 않는다

    md = ev.render_markdown(list(rows.values()), "부산")
    assert "사진 4장 · 찾음 1" in md and "OCR(글자) 1장" in md and "정답과 비교: 1/2장" in md
    ev.write_csv(list(rows.values()), tmp_path / "results.csv")
    assert "감천문화마을" in (tmp_path / "results.csv").read_text(encoding="utf-8-sig")


def test_is_correct_and_markdown_escape():
    assert ev.is_correct("해운대 해수욕장", "해운대해수욕장|해운대")
    assert not ev.is_correct("", "경복궁")
    row = ev.to_row("a|b.png", None)
    assert r"a\|b.png" in ev.render_markdown([row], None)       # 표가 깨지지 않게 '|'를 바꾼다


def test_main_without_photos(tmp_path, capsys):
    assert ev.main(["--folder", str(tmp_path)]) == 1
    assert "사진이 없어요" in capsys.readouterr().out
