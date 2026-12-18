"""사진 속 글자 인식(OCR)과 정제.

흐름
1. 사진을 긴 변 1600px 정도로 줄인다 (너무 크면 느리고, 너무 작으면 못 읽는다)
2. OCR 엔진으로 글자 덩어리(글자, 신뢰도, 박스)를 얻는다
3. clean_ocr_results()로 쓸모없는 글자를 버리고 장소 이름일 가능성(priority)을 매긴다
   - 신뢰도 0.4 미만, 2글자 미만, 숫자·기호만 있는 글자 제거
   - 박스가 큰 글자(간판)일수록 높은 점수
   - 인스타그램 캡처면: 위쪽 위치 태그, 본문의 📍·"위치:" 뒤 글자, 장소 끝말(궁·타워·해수욕장…)로 끝나는 낱말,
     해시태그에 높은 점수. #서울여행 #데일리 같은 흔한 해시태그와 게시자 이름은 낮은 점수, 좋아요·버튼 같은 UI 글자는 제거

OCR 엔진은 OcrEngine 인터페이스 뒤에 숨겨 두어, 비교 실험 결과에 따라 바꿀 수 있게 했다.
"""
from __future__ import annotations

import re
import threading
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Optional

import numpy as np
from PIL import Image, ImageOps

from core.config import OCR_MAX_SIDE, OCR_MIN_CONFIDENCE, OCR_MIN_LENGTH
from core.models import OcrText


@dataclass
class RawOcr:
    """OCR 엔진이 돌려준 가공 전 결과 한 덩어리."""

    text: str
    confidence: float
    box: tuple[float, float, float, float]  # x0, y0, x1, y1


class OcrEngine(ABC):
    """OCR 엔진 인터페이스. read()는 RGB 사진을 받아 RawOcr 목록을 돌려준다."""

    name = "base"

    @abstractmethod
    def read(self, img: Image.Image) -> list[RawOcr]: ...


_HANGUL_CHAR = re.compile(r"[가-힣]")


def needs_english_pass(r: RawOcr) -> bool:
    """한국어+영어 모델 결과 중 영어 문장(한글 없음, 영어 4글자 이상)이 있으면 영어 전용 모델로 다시 읽는다."""
    return not _HANGUL_CHAR.search(r.text) and len(re.findall(r"[A-Za-z]", r.text)) >= 4


def _overlap(a: tuple, b: tuple) -> float:
    """두 글자 상자가 겹치는 정도 (작은 상자 넓이 기준 0~1)."""
    w = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    h = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    small = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1])) or 1.0
    return w * h / small


def merge_english_pass(base: list[RawOcr], english: list[RawOcr]) -> list[RawOcr]:
    """영어 전용 모델 결과를 합친다: 같은 자리의 한글 없는 결과는 영어 모델 결과로 바꾸고, 한글이 있는 결과는 그대로 둔다."""
    out = list(base)
    for e in english:
        if _HANGUL_CHAR.search(e.text) or len(e.text.strip()) < 3:
            continue
        same_spot = [b for b in out if _overlap(b.box, e.box) > 0.5]
        if any(_HANGUL_CHAR.search(b.text) and b.confidence >= max(e.confidence, LOW_CONF) for b in same_spot):
            continue                      # 한글 간판은 한국어 모델 결과를 믿는다 (단, 거의 못 읽은 잡음은 빼고)
        out = [b for b in out if b not in same_spot] + [e]
    return out


LOW_CONF = 0.3          # 이보다 낮으면 '거의 못 읽음'
COLOR_MIN_WIDTH = 0.2   # 사진 폭의 20% 이상인 글자 상자만 색 분리로 다시 읽는다 (큰 간판)


def color_masks(crop: Image.Image, threshold: int = 40) -> list[Image.Image]:
    """색 있는 글자만 남긴 흑백 이미지들 (빨강·초록·파랑이 다른 색보다 뚜렷한 곳 → 검은 글자, 나머지 → 흰 바탕).
    유리창에 붙은 빨간 간판처럼 배경이 비쳐 글자가 묻힐 때 쓴다 (실제: 데모 사진 2 'LOTTE WORLD MALL')."""
    a = np.asarray(crop.convert("RGB")).astype(int)
    out = []
    for ch in range(3):
        others = np.max(np.delete(a, ch, axis=2), axis=2)
        mask = (a[..., ch] - others) > threshold
        if 0.02 <= mask.mean() <= 0.5:     # 글자라고 보기 어려운 경우(거의 없음·대부분)는 건너뜀
            out.append(Image.fromarray(np.where(mask, 0, 255).astype("uint8")).convert("RGB"))
    return out


def color_retry_targets(raws: list[RawOcr], width: int) -> list[RawOcr]:
    """색 분리로 다시 읽을 글자 상자: 넓은데(큰 간판) 거의 못 읽은 것."""
    return [r for r in raws if r.confidence < LOW_CONF and (r.box[2] - r.box[0]) >= COLOR_MIN_WIDTH * width]


class EasyOcrEngine(OcrEngine):
    """EasyOCR (한국어+영어). Reader는 무거우므로 처음 쓸 때 한 번만 만든다."""

    name = "easyocr"

    def __init__(self, langs: tuple[str, ...] = ("ko", "en"), gpu: bool = False, english_pass: bool = True,
                 max_pixels: Optional[int] = None):
        self.langs = list(langs)
        self.gpu = gpu
        self.english_pass = english_pass
        # 사진 크기 상한(픽셀 수). 글자 위치 찾기(CRAFT)는 사진 넓이에 비례해 메모리를 쓴다:
        # 1600×1600 사진 한 장에 약 2.1GB, 100만 화소(약 1000×1000)면 약 1GB (2026-12-18 실측, docs/dev_log.md).
        # 메모리가 작은 공개 사이트(Community Cloud 2.7GB)에서만 줄인다. None이면 OCR_MAX_SIDE만 적용
        self.max_pixels = max_pixels
        self._reader = None
        self._en_reader = None
        # 앱에서는 이 엔진 하나를 모든 방문자가 같이 쓴다 (st.cache_resource).
        # 동시에 두 장을 읽으면 메모리가 두 배로 들므로 한 번에 한 장씩 읽는다
        self._lock = threading.Lock()

    def _get_reader(self):
        if self._reader is None:
            import easyocr  # 불러오는 데 시간이 걸려 필요할 때만 import

            self._reader = easyocr.Reader(self.langs, gpu=self.gpu, verbose=False)
        return self._reader

    def _get_en_reader(self):
        if self._en_reader is None:
            import easyocr

            self._en_reader = easyocr.Reader(["en"], gpu=self.gpu, verbose=False)
        return self._en_reader

    @staticmethod
    def _to_raws(results) -> list[RawOcr]:
        out = []
        for points, text, conf in results:
            xs = [p[0] for p in points]
            ys = [p[1] for p in points]
            box = (float(min(xs)), float(min(ys)), float(max(xs)), float(max(ys)))
            out.append(RawOcr(str(text), float(conf), box))
        return out

    def read(self, img: Image.Image) -> list[RawOcr]:
        with self._lock:
            return self._read(img)

    def _read(self, img: Image.Image) -> list[RawOcr]:
        arr = np.array(img.convert("RGB"))
        raws = self._to_raws(self._get_reader().readtext(arr))
        # 영어 글자가 보이면 영어 전용 모델로 한 번 더 읽는다 (영상 자막처럼 테두리 있는 영어 문장을 한국어+영어 모델은
        # "Weffinally mmadefftoGamcheon"처럼 붙여 읽고 신뢰도도 낮다. 실측: docs/dev_log.md)
        if self.english_pass and any(needs_english_pass(r) for r in raws):
            raws = merge_english_pass(raws, self._to_raws(self._get_en_reader().readtext(arr)))
        if self.english_pass:
            raws = self._color_retry(img, raws)
        return raws

    def _color_retry(self, img: Image.Image, raws: list[RawOcr]) -> list[RawOcr]:
        """넓은데 거의 못 읽은 글자 상자를 색 분리 이미지로 한 번 더 읽는다. 더 잘 읽히면(신뢰도 0.4 이상) 바꾼다."""
        for r in color_retry_targets(raws, img.width):
            pad = 12
            x0, y0 = max(0, int(r.box[0]) - pad), max(0, int(r.box[1]) - pad)
            crop = img.crop((x0, y0, min(img.width, int(r.box[2]) + pad), min(img.height, int(r.box[3]) + pad)))
            best = None
            for m in color_masks(crop):
                arr = np.array(m)
                for reader in (self._get_en_reader(), self._get_reader()):
                    for _, text, conf in reader.readtext(arr):
                        if conf >= 0.4 and (best is None or conf > best[1]):
                            best = (str(text), float(conf))
            if best:
                raws = [x for x in raws if x is not r] + [RawOcr(best[0], best[1], r.box)]
        return raws


def prepare_image(img: Image.Image, max_side: int = OCR_MAX_SIDE, max_pixels: Optional[int] = None) -> Image.Image:
    """회전 바로잡기 + 긴 변을 max_side로 줄이기 (작은 사진은 그대로).
    max_pixels를 주면 넓이(가로×세로)도 그 이하가 되게 줄인다 (메모리가 작은 공개 사이트용)."""
    img = ImageOps.exif_transpose(img).convert("RGB")
    scale = max_side / max(img.size)
    if max_pixels:
        scale = min(scale, (max_pixels / (img.width * img.height)) ** 0.5)
    if scale < 1:
        # 내림(int): 반올림하면 넓이가 max_pixels를 살짝 넘을 수 있다 (1e-6은 0.4×4000=1599.999… 같은 소수 오차 보정)
        img = img.resize((max(1, int(img.width * scale + 1e-6)), max(1, int(img.height * scale + 1e-6))))
    return img


# ---------------------------------------------------------------
# 정제 규칙
# ---------------------------------------------------------------

# 인스타그램 화면에 늘 나오는 UI 글자 (장소와 상관없음)
INSTA_UI_WORDS = {
    "좋아요", "댓글", "공유", "저장", "팔로우", "팔로잉", "메시지", "더보기", "번역보기",
    "답글달기", "댓글달기", "모두보기", "게시물", "릴스", "스토리", "홈", "검색", "프로필",
    "인기게시물", "최근게시물", "회원님을위한추천", "추천게시물", "광고", "sponsored",
    "instagram", "follow", "following", "likes", "like", "comments", "comment", "share",
    "seemore", "more", "reply", "viewallcomments", "liked", "likedby", "seetranslation",
    "원본오디오", "originalaudio", "오디오", "suggestedforyou", "회원님을위한추천게시물", "번역", "숨기기", "수정됨",
}
# "3시간 전", "5분", "2일 전", "1,234명", "좋아요 120개", "11월 3일" 같은 UI 패턴
INSTA_UI_PATTERNS = [
    re.compile(r"^\d+\s*(초|분|시간|일|주|개월|년)(\s*전)?$"),
    re.compile(r"^(좋아요|댓글|조회)\s*[\d,.]+\s*(개|회|만)?.*$"),
    re.compile(r"^[\d,.]+\s*(명|개|회|만|천)?\s*(이|가)?\s*(좋아합니다|좋아해요)?$"),
    re.compile(r"^\d{1,2}월\s*\d{1,2}일$"),
    re.compile(r"^\d{4}년\s*\d{1,2}월\s*\d{1,2}일$"),
    re.compile(r"^[\d,.]+\s*(likes?|comments?|views?)$", re.I),
    re.compile(r"^\d+\s*(s|m|h|d|w)$", re.I),
    re.compile(r"^(view all|liked by|see translation)", re.I),
    re.compile(r"님\s*외\s*[\d,]+\s*명"),  # "○○님 외 120명이 좋아합니다"
    re.compile(r"모두\s*보기$"),             # "댓글 12개 모두 보기" (OCR이 '덧글'로 읽기도 한다)
    re.compile(r"^(댓글|덧글)\s*[\d,]+\s*개"),
]
# 사진 저작권 표시(워터마크) — 장소 이름이 아니다. 관광공사·구석구석 사진 오른쪽 아래에 "한국관광공사"가 찍혀 있어
# 실제로 '한국관광공사 서울센터'로 잘못 찾은 일이 있었다 (2026-11-29, 부산 정관온천 사진)
WATERMARK_WORDS = ("한국관광공사", "koreatourismorganization", "visitkorea", "대한민국구석구석", "ⓒ", "©", "copyright")

# 장소 이름 끝에 잘 붙는 말 (본문·해시태그에서 장소 이름 후보를 고를 때)
PLACE_SUFFIXES = (
    "궁", "타워", "공원", "해수욕장", "해변", "박물관", "미술관", "전시관", "기념관", "시장", "거리", "마을", "골목",
    "사", "사찰", "성당", "교회", "산", "봉", "호수", "저수지", "계곡", "폭포", "섬", "항", "포구", "등대", "다리", "대교",
    "전망대", "랜드", "월드", "파크", "몰", "아울렛", "백화점", "역", "터미널", "카페", "베이커리", "식당", "한옥",
    "수목원", "식물원", "동물원", "아쿠아리움", "숲", "길", "광장", "성", "문", "정원", "온천", "스키장", "캠핑장",
)
# 장소가 아닌 흔한 해시태그 끝말 (#서울여행 #카페스타그램 #데일리 같은 것) → 검색 순위를 낮춘다
GENERIC_TAG_SUFFIXES = (
    "스타그램", "그램", "맛집", "맛집투어", "여행", "여행지", "데이트", "데이트코스", "일상", "데일리", "추천", "핫플", "핫플레이스",
    "투어", "나들이", "감성", "맞팔", "선팔", "소통", "좋아요", "팔로우", "먹방", "주말", "휴가", "여름", "겨울", "봄", "가을",
    "코스", "가볼만한곳", "가볼만한곳추천", "카페투어", "카페추천", "브이로그", "vlog", "ootd", "daily", "travel", "trip",
)
# 본문에서 장소를 직접 가리키는 표시: "📍어니언 성수", "위치: 감천문화마을", "장소 - 경복궁"
_PIN_PATTERN = re.compile(r"(?:📍|📌|🗺️?|(?<![가-힣])(?:위치|장소|주소|location)\s*[:：\-]?)\s*(.+)", re.I)
# 본문 속 장소 이름 같은 낱말 (공백으로 나눈 낱말 중 PLACE_SUFFIXES로 끝나는 3글자 이상)
_WORD = re.compile(r"[0-9A-Za-z가-힣&]+")

# 숫자·기호만 있는 글자 (전화번호, 가격, 시간 등)
_ONLY_DIGITS_SYMBOLS = re.compile(r"^[\d\W_]+$")
_HASHTAG = re.compile(r"#([0-9A-Za-z가-힣_]{2,})")


def _normalize(text: str) -> str:
    return re.sub(r"\s+", "", text).lower()


def is_ui_text(text: str) -> bool:
    """인스타그램 UI 글자인지."""
    norm = _normalize(text).strip(".·•…")
    if norm in INSTA_UI_WORDS:
        return True
    return any(p.search(text.strip()) for p in INSTA_UI_PATTERNS)


def is_generic_tag(tag: str) -> bool:
    """#서울여행, #카페스타그램, #데일리 처럼 장소 이름이 아닌 흔한 해시태그인지."""
    t = _normalize(tag).lstrip("#")
    return any(t == s or t.endswith(s) for s in GENERIC_TAG_SUFFIXES)


def has_place_suffix(word: str) -> bool:
    """'경복궁', '남산타워', '해운대해수욕장'처럼 장소 이름 끝말로 끝나는지 (3글자 이상)."""
    w = _normalize(word)
    return len(w) >= 3 and any(w.endswith(s) for s in PLACE_SUFFIXES)


def caption_place_words(text: str) -> list[str]:
    """본문 한 줄에서 장소 이름 같은 부분을 골라낸다.
    - 📍·'위치:' 뒤의 글자는 통째로 (예: '📍 카페 어니언 성수' → '카페 어니언 성수')
    - 그 밖에는 장소 끝말로 끝나는 낱말 (예: '오늘은 경복궁 산책' → '경복궁')"""
    found: list[str] = []
    m = _PIN_PATTERN.search(text)
    if m:
        pinned = _HASHTAG.sub("", m.group(1)).strip(" ·,.!~")
        if len(pinned.replace(" ", "")) >= 2:
            found.append(pinned[:30])
    for w in _WORD.findall(_HASHTAG.sub(" ", text)):
        if has_place_suffix(w) and not is_generic_tag(w) and w not in found:
            found.append(w)
    return found


def looks_like_instagram(raws: list[RawOcr], img_size: tuple[int, int]) -> bool:
    """인스타그램 게시물 캡처인지 추측: 세로로 긴 화면 + UI 글자가 2개 이상."""
    w, h = img_size
    ui_count = sum(1 for r in raws if is_ui_text(r.text))
    tall = h / max(w, 1) >= 1.3
    return ui_count >= 2 or (tall and ui_count >= 1)


def _clean_text(text: str) -> str:
    """앞뒤 기호·공백 정리. 해시태그의 #과 위치 핀 기호도 뗀다."""
    text = text.strip()
    text = re.sub(r"^[#@📍\s·•\-_|:;,.]+", "", text)
    text = re.sub(r"[\s·•\-_|:;,.]+$", "", text)
    return text.strip()


def clean_ocr_results(raws: list[RawOcr], img_size: tuple[int, int]) -> list[OcrText]:
    """OCR 원시 결과를 걸러내고 장소 이름 가능성(priority) 순으로 정렬해 돌려준다."""
    w, h = img_size
    insta = looks_like_instagram(raws, img_size)
    img_area = max(w * h, 1)

    # 인스타 위치 태그 찾기: 화면 위쪽 30% 안의 줄들을 위에서부터 보면
    # 첫 줄은 "게시자 이름", 그 바로 아래 줄이 위치 태그다. ("팔로우"·"Sponsored" 같은 UI 글자는 건너뛴다)
    top_lines = sorted(
        [r for r in raws if r.box[1] < h * 0.3 and not is_ui_text(r.text)],
        key=lambda r: r.box[1],
    )
    location_tag_ids = set()
    user_ids = set()
    username = ""
    if insta and top_lines:
        first = top_lines[0]
        user_ids.add(id(first))
        username = _normalize(first.text)
        line_h = max(first.box[3] - first.box[1], 1)
        for r in top_lines[1:]:
            gap = r.box[1] - first.box[1]
            if gap <= 0 or gap > max(line_h * 3.5, h * 0.06):
                continue
            # 이름 줄과 왼쪽이 비슷하게 맞춰진 줄 (프로필 사진 오른쪽에 이름·위치가 세로로 놓인다)
            if abs(r.box[0] - first.box[0]) < w * 0.15:
                location_tag_ids.add(id(r))
                break

    # 본문에서 장소를 가리키는 부분을 따로 떼어 후보로 만든다
    # - 해시태그: "가을 나들이 #서울여행 #고궁" → "#서울여행", "#고궁"
    # - 📍·위치: 뒤의 글자, 장소 끝말(궁·타워·해수욕장…)로 끝나는 낱말: "오늘은 경복궁 산책" → "경복궁"
    split: list[RawOcr] = []
    extra_kind: dict[int, str] = {}
    drop_ids: set[int] = set()
    stripped: list[RawOcr] = []
    for r in raws:
        if not insta or id(r) in user_ids or id(r) in location_tag_ids:
            stripped.append(r)
            continue
        body = r.text.strip()
        words = body.split()
        if username and len(words) > 1 and _normalize(words[0]) == username:
            # 본문 첫 줄은 "게시자이름 본문…" → 게시자 이름을 떼고 본문만 쓴다
            body = body[len(words[0]):].strip()
            r = RawOcr(body, r.confidence, r.box)
        stripped.append(r)
        tags = _HASHTAG.findall(body)
        if tags and (not body.startswith("#") or len(tags) > 1):
            split.extend(RawOcr("#" + t, r.confidence, r.box) for t in tags)
            if body.startswith("#"):
                drop_ids.add(id(r))      # "#서울여행 #해운대해수욕장" 줄 자체는 버리고 낱개 해시태그만 쓴다
        if not body.startswith("#"):
            for word in caption_place_words(body):
                if _normalize(word) == _normalize(body):
                    continue  # 줄 전체가 그 낱말이면 원래 줄로 충분
                extra = RawOcr(word, r.confidence, r.box)
                extra_kind[id(extra)] = "insta_pin" if _PIN_PATTERN.search(body) and body.find(word) > 0 else "caption_place"
                split.append(extra)
    raws = [r for r in stripped if id(r) not in drop_ids] + split

    results: list[OcrText] = []
    for r in raws:
        original = r.text.strip()
        is_hashtag = original.startswith("#")
        text = _clean_text(original)
        if r.confidence < OCR_MIN_CONFIDENCE:
            continue
        if len(text.replace(" ", "")) < OCR_MIN_LENGTH:
            continue
        if _ONLY_DIGITS_SYMBOLS.match(text):
            continue
        if not _HANGUL_CHAR.search(text) and len(re.findall(r"[A-Za-z]", text)) < 3:
            continue  # 영어 1~2글자("SO", "N")는 잡음이거나 너무 짧아 엉뚱한 곳이 나온다 (실제: 자막 "so good" → '소')
        if insta and is_ui_text(text):
            continue
        if any(wm in _normalize(text) for wm in WATERMARK_WORDS):
            continue  # 사진 저작권 표시

        # 기본 점수: 박스 면적이 클수록(간판) 높다. 화면의 5%를 차지하면 만점에 가깝다.
        box_area = max(r.box[2] - r.box[0], 1) * max(r.box[3] - r.box[1], 1)
        size_score = min(box_area / img_area / 0.05, 1.0) * 60
        priority = size_score + r.confidence * 20
        kind = "sign" if size_score >= 20 else "text"

        if insta:
            if id(r) in location_tag_ids:
                priority, kind = 100 + r.confidence, "insta_location"
            elif id(r) in user_ids:
                priority, kind = 5 + r.confidence, "insta_user"          # 게시자 이름은 장소가 아닐 때가 많다
            elif extra_kind.get(id(r)) == "insta_pin":
                priority, kind = 95 + r.confidence, "insta_pin"          # 📍·위치: 로 직접 적은 장소
            elif extra_kind.get(id(r)) == "caption_place":
                priority, kind = 75 + r.confidence * 10, "caption_place"
            elif is_hashtag and is_generic_tag(text):
                priority, kind = 15 + r.confidence * 5, "hashtag_generic"   # #서울여행 #데일리 → 맨 뒤로 (게시자 이름보다만 앞)
            elif is_hashtag:
                bonus = 8 if has_place_suffix(text) else 0                 # #경복궁 #해운대해수욕장 → 앞으로
                priority, kind = 70 + bonus + r.confidence * 10, "hashtag"
            elif r.box[1] > h * 0.6:
                priority += 15  # 본문(사진 아래 글)은 장소 이름이 나올 수 있다
        results.append(OcrText(text, r.confidence, r.box, kind, round(priority, 2)))

    # 같은 글자가 여러 번 나오면 점수가 높은 것만 남긴다
    best: dict[str, OcrText] = {}
    for t in results:
        key = _normalize(t.text)
        if key not in best or t.priority > best[key].priority:
            best[key] = t
    return sorted(best.values(), key=lambda t: t.priority, reverse=True)


def merge_sign_lines(texts: list[OcrText]) -> list[str]:
    """검색어 후보 만들기: 정제된 글자 + 같은 줄에 나란히 있는 큰 글자를 이어 붙인 것.

    간판은 "LOTTE" "WORLD" "MALL"처럼 단어마다 끊겨 인식되는 경우가 많아,
    높이가 비슷하고 같은 줄에 있는 큰 글자는 이어 붙여 한 검색어로도 만든다.
    """
    queries: list[str] = []
    signs = sorted([t for t in texts if t.kind == "sign"], key=lambda t: (round(t.box[1] / 20), t.box[0]))
    line: list[OcrText] = []
    for t in signs:
        if line:
            prev = line[-1]
            prev_h = prev.box[3] - prev.box[1]
            same_row = abs(t.box[1] - prev.box[1]) < prev_h * 0.5
            similar_h = abs((t.box[3] - t.box[1]) - prev_h) < prev_h * 0.4
            if not (same_row and similar_h):
                if len(line) > 1:
                    queries.append(" ".join(x.text for x in line))
                line = []
        line.append(t)
    if len(line) > 1:
        queries.append(" ".join(x.text for x in line))
    # 이어 붙인 간판 글자를 맨 앞에, 그다음 점수 순 개별 글자.
    # 이어 붙인 검색어에 이미 들어간 낱단어("WORLD")는 너무 흔해 엉뚱한 곳이 나오므로 따로 검색하지 않는다.
    merged_words = {w for q in queries for w in q.split()}
    for t in texts:
        if t.text not in queries and t.text not in merged_words:
            queries.append(t.text)
    return queries


def run_ocr(engine: OcrEngine, img: Image.Image) -> list[OcrText]:
    """사진 한 장을 OCR하고 정제한 결과를 돌려준다."""
    prepared = prepare_image(img, max_pixels=getattr(engine, "max_pixels", None))
    raws = engine.read(prepared)
    return clean_ocr_results(raws, prepared.size)
