"""사진 속 글자 인식(OCR)과 정제.

흐름
1. 사진을 긴 변 1600px 정도로 줄인다 (너무 크면 느리고, 너무 작으면 못 읽는다)
2. OCR 엔진으로 글자 덩어리(글자, 신뢰도, 박스)를 얻는다
3. clean_ocr_results()로 쓸모없는 글자를 버리고 장소 이름일 가능성(priority)을 매긴다
   - 신뢰도 0.4 미만, 2글자 미만, 숫자·기호만 있는 글자 제거
   - 박스가 큰 글자(간판)일수록 높은 점수
   - 인스타그램 캡처면: 위쪽 위치 태그·해시태그에 높은 점수, 좋아요·버튼 같은 UI 글자 제거

OCR 엔진은 OcrEngine 인터페이스 뒤에 숨겨 두어, 비교 실험 결과에 따라 바꿀 수 있게 했다.
"""
from __future__ import annotations

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass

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


class EasyOcrEngine(OcrEngine):
    """EasyOCR (한국어+영어). Reader는 무거우므로 처음 쓸 때 한 번만 만든다."""

    name = "easyocr"

    def __init__(self, langs: tuple[str, ...] = ("ko", "en"), gpu: bool = False):
        self.langs = list(langs)
        self.gpu = gpu
        self._reader = None

    def _get_reader(self):
        if self._reader is None:
            import easyocr  # 불러오는 데 시간이 걸려 필요할 때만 import

            self._reader = easyocr.Reader(self.langs, gpu=self.gpu, verbose=False)
        return self._reader

    def read(self, img: Image.Image) -> list[RawOcr]:
        results = self._get_reader().readtext(np.array(img.convert("RGB")))
        out = []
        for points, text, conf in results:
            xs = [p[0] for p in points]
            ys = [p[1] for p in points]
            box = (float(min(xs)), float(min(ys)), float(max(xs)), float(max(ys)))
            out.append(RawOcr(str(text), float(conf), box))
        return out


def prepare_image(img: Image.Image, max_side: int = OCR_MAX_SIDE) -> Image.Image:
    """회전 바로잡기 + 긴 변을 max_side로 줄이기 (작은 사진은 그대로)."""
    img = ImageOps.exif_transpose(img).convert("RGB")
    scale = max_side / max(img.size)
    if scale < 1:
        img = img.resize((round(img.width * scale), round(img.height * scale)))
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
]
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

    # 인스타 위치 태그 찾기: 화면 위쪽 25% 안의 줄들을 위에서부터 보면
    # "게시자 이름" 바로 아래 줄이 위치 태그다.
    top_lines = sorted(
        [r for r in raws if r.box[1] < h * 0.25 and not is_ui_text(r.text)],
        key=lambda r: r.box[1],
    )
    location_tag_ids = set()
    if insta and len(top_lines) >= 2:
        first = top_lines[0]
        for r in top_lines[1:]:
            # 이름 줄 바로 아래(줄 높이의 3배 이내), 왼쪽 정렬이 비슷한 줄
            line_h = first.box[3] - first.box[1]
            if 0 < r.box[1] - first.box[1] <= max(line_h * 3, h * 0.05) and abs(r.box[0] - first.box[0]) < w * 0.1:
                location_tag_ids.add(id(r))
                break

    # 본문 중간의 해시태그("가을 나들이 #서울여행 #고궁")는 따로 떼어 해시태그 후보로 만든다
    split: list[RawOcr] = []
    for r in raws:
        tags = _HASHTAG.findall(r.text)
        if insta and tags and not r.text.strip().startswith("#"):
            split.extend(RawOcr("#" + t, r.confidence, r.box) for t in tags)
    raws = list(raws) + split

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
        if insta and is_ui_text(text):
            continue

        # 기본 점수: 박스 면적이 클수록(간판) 높다. 화면의 5%를 차지하면 만점에 가깝다.
        box_area = max(r.box[2] - r.box[0], 1) * max(r.box[3] - r.box[1], 1)
        size_score = min(box_area / img_area / 0.05, 1.0) * 60
        priority = size_score + r.confidence * 20
        kind = "sign" if size_score >= 20 else "text"

        if insta:
            if id(r) in location_tag_ids:
                priority, kind = 100 + r.confidence, "insta_location"
            elif is_hashtag:
                priority, kind = 70 + r.confidence * 10, "hashtag"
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
    prepared = prepare_image(img)
    raws = engine.read(prepared)
    return clean_ocr_results(raws, prepared.size)
