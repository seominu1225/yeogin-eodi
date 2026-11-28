"""실제 EasyOCR로 영어 자막 장면 확인: 직접 그린 '영상 자막 같은' 이미지(배경 + 흰 글자·검은 테두리)를 읽어 장소를 찾는다.
이미지는 메모리에서만 만들고 저장하지 않는다. 외부 호출: 카카오 로컬만."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from PIL import Image, ImageDraw, ImageFilter, ImageFont  # noqa: E402

from core.models import PhotoInput  # noqa: E402
from locate.english_names import PlaceNameIndex  # noqa: E402
from locate.locator import Locator  # noqa: E402
from locate.ocr import EasyOcrEngine  # noqa: E402
from locate.place_search import KakaoPlaceSearcher  # noqa: E402

SUBS = [
    ("We finally made it to Gamcheon Culture Village!", "감천문화마을"),
    ("This is Gyeongbokgung Palace, the biggest palace in Seoul", "경복궁"),
    ("Walking around Ikseon-dong Hanok Street", "익선동"),
    ("The view from N Seoul Tower is amazing", "서울타워"),
    ("Next stop: Hwangnidan-gil in Gyeongju", "황리단길"),
    ("Sunset at Gwangalli Beach", "광안리"),
    ("Street food at Gwangjang Market", "광장시장"),
    ("so good!! I love it", None),   # 장소 없는 자막 → 찾지 않아야 한다
]
FONT = "C:/Windows/Fonts/arialbd.ttf"


def frame(text):
    w, h = 1280, 720
    img = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(img)
    for y in range(h):   # 하늘·땅 느낌의 그라데이션 배경
        d.line([(0, y), (w, y)], fill=(90 + y // 8, 130 + y // 12, 170 - y // 10))
    d.rectangle([200, 260, 520, 560], fill=(150, 110, 90)); d.rectangle([700, 200, 1000, 560], fill=(120, 120, 140))
    img = img.filter(ImageFilter.GaussianBlur(3))
    d = ImageDraw.Draw(img)
    f = ImageFont.truetype(FONT, 40)
    tw = d.textlength(text, font=f)
    d.text(((w - tw) / 2, 620), text, font=f, fill="white", stroke_width=3, stroke_fill="black")
    return img


def main():
    lc_args = dict(searcher=KakaoPlaceSearcher(), ocr_engine=EasyOcrEngine(), name_index=PlaceNameIndex.load())
    ok = 0
    for text, ko in SUBS:
        r = Locator(**lc_args).locate(PhotoInput("p", ""), frame(text))
        name = r.place.name if r.place else None
        good = (name is None) if ko is None else bool(name) and ko in name.replace(" ", "")
        ok += good
        print(f"{'O' if good else 'X'} 자막 '{text}' → OCR {r.ocr_texts[:2]} → {name} ({r.place.basis_text if r.place else ''})")
    print(f"{ok}/{len(SUBS)}")


if __name__ == "__main__":
    main()
