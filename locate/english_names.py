"""영어 장소 이름 → 한국어 장소 찾기.

외국인 여행 영상의 자막·간판에는 "Gamcheon Culture Village"처럼 영어 이름이 많다.
카카오 키워드 검색은 유명한 곳은 영어로도 찾지만(실측 80곳 중 70곳), 1위가 엉뚱한 곳일 때가 있고
("Myeongdong" → 남산케이블카, "Busan Tower" → CGV 서면삼정타워), "Garosu-gil"·"Hwangnidan-gil"처럼 아예 못 찾는 곳도 있다.

그래서 두 가지를 더한다 (자세한 비교와 선택 이유: docs/oss_choices.md "영어 장소 이름").
1. **로마자 비교**: 한국어 장소 이름을 국어의 로마자 표기법(2000년 고시)으로 바꿔 영어 이름과 글자를 비교한다.
   영어의 장소 낱말은 한국어로 바꾼 뒤 비교한다 (Culture Village → 문화마을 → munhwamaeul).
   → 카카오 결과 중 진짜 맞는 곳을 고를 수 있고, 엉뚱한 1위를 확정하지 않는다.
2. **TourAPI 국문 장소 이름 목록**: 카카오에서 맞는 곳이 없으면, 미리 받아 둔 전국 관광지·문화시설·레포츠·쇼핑 이름(약 3만 곳)을
   로마자로 바꿔 영어 이름과 가장 비슷한 곳을 찾고, 그 한국어 이름으로 다시 검색한다.

외부 라이브러리 없이 rapidfuzz(이미 쓰는 글자 유사도)만 쓴다.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Optional

from rapidfuzz import fuzz, process

from core.config import DATA_DIR
from core.models import Coord

NAME_INDEX_PATH = DATA_DIR / "place_names" / "names.json"
NAME_INDEX_TYPES = ("12", "14", "28", "38")   # 관광지, 문화시설, 레포츠, 쇼핑(시장 포함)
NAME_INDEX_ROWS = 1000                         # TourAPI 한 번에 받을 수 있는 최대 건수 (실제 확인)

# ---------------------------------------------------------------
# 1. 한글 → 로마자 (국어의 로마자 표기법, 비교용으로 단순화)
# ---------------------------------------------------------------
_INITIAL = ["g", "kk", "n", "d", "tt", "r", "m", "b", "pp", "s", "ss", "", "j", "jj", "ch", "k", "t", "p", "h"]
_MEDIAL = ["a", "ae", "ya", "yae", "eo", "e", "yeo", "ye", "o", "wa", "wae", "oe", "yo", "u", "wo", "we", "wi", "yu",
           "eu", "ui", "i"]
# 받침 → 대표음 (홑받침·겹받침)
_FINAL = ["", "k", "k", "k", "n", "n", "n", "t", "l", "k", "m", "l", "l", "l", "p", "l", "m", "p", "p", "t", "t", "ng",
          "t", "t", "k", "t", "p", "t"]
# 받침 뒤에 'ㅇ'으로 시작하는 글자가 오면 받침이 다음 글자 첫소리로 넘어간다 (예: 정관온천의 '관온' → gwanon)
_FINAL_AS_INITIAL = ["", "g", "kk", "ks", "n", "nj", "nh", "d", "r", "lg", "lm", "lb", "ls", "lt", "lp", "lh", "m", "b",
                     "bs", "s", "ss", "", "j", "ch", "k", "t", "p", ""]


def _syllable(ch: str) -> Optional[tuple[int, int, int]]:
    code = ord(ch) - 0xAC00
    if 0 <= code < 11172:
        return code // 588, (code % 588) // 28, code % 28
    return None


def romanize(text: str) -> str:
    """한글을 로마자로 (소문자, 띄어쓰기·기호 없음). 영어·숫자는 소문자로 그대로 둔다.
    예: 경복궁 → gyeongbokgung, 감천문화마을 → gamcheonmunhwamaeul, 광안리 → gwangalli, BIFF광장 → biffgwangjang"""
    chars = [c for c in text if _syllable(c) or c.isascii() and c.isalnum()]
    out: list[str] = []
    for i, c in enumerate(chars):
        s = _syllable(c)
        if s is None:
            out.append(c.lower())
            continue
        ini, med, fin = s
        prev = _syllable(chars[i - 1]) if i > 0 else None
        nxt = _syllable(chars[i + 1]) if i + 1 < len(chars) else None
        # 첫소리
        if prev and prev[2] not in (0, 21, 27) and ini == 11:   # 앞 받침이 넘어온 경우 (ㅇ·ㅎ 받침은 넘어가지 않는다)
            onset = _FINAL_AS_INITIAL[prev[2]]
        elif ini == 5 and prev and prev[2] in (4, 8):   # ㄴ·ㄹ 받침 + ㄹ → ll (신라 silla, 광안리 gwangalli)
            onset = "l"
        elif ini == 5 and prev and prev[2]:          # 그 밖의 받침 + ㄹ → n (국립 gungnip, 종로 jongno)
            onset = "n"
        else:
            onset = _INITIAL[ini]
        # 받침 (다음 글자로 넘어가면 비운다)
        coda = _FINAL[fin]
        if fin not in (0, 21, 27) and nxt and nxt[0] == 11:
            coda = ""
        elif fin == 27 and nxt and nxt[0] == 11:     # ㅎ 받침 + ㅇ → 소리 나지 않음 (좋은 joeun)
            coda = ""
        elif fin == 4 and nxt and nxt[0] == 5:       # ㄴ+ㄹ → ll
            coda = "l"
        elif coda == "k" and nxt and nxt[0] in (2, 5, 6):   # ㄱ+ㄴ·ㄹ·ㅁ → ng (국립 gungnip, 백마 baengma)
            coda = "ng"
        elif coda == "p" and nxt and nxt[0] in (2, 5, 6):   # ㅂ+ㄴ·ㄹ·ㅁ → m (십리 simni)
            coda = "m"
        out.append(onset + _MEDIAL[med] + coda)
    return "".join(out)


# ---------------------------------------------------------------
# 2. 영어 장소 낱말 → 한국어 (긴 것부터 맞춘다)
# ---------------------------------------------------------------
PLACE_WORDS_EN = {
    "hanok village": "한옥마을", "culture village": "문화마을", "cultural village": "문화마을", "mural village": "벽화마을",
    "folk village": "민속마을", "fish market": "수산시장", "night market": "야시장", "traditional market": "전통시장",
    "national park": "국립공원", "coastal walk": "해안산책로", "cafe street": "카페거리", "art museum": "미술관",
    "green tea field": "녹차밭", "tea field": "녹차밭", "tea museum": "티뮤지엄", "cable car": "케이블카", "hangang park": "한강공원",
    "palace": "궁", "temple": "사", "beach": "해수욕장", "market": "시장", "village": "마을", "tower": "타워",
    "island": "섬", "stream": "천", "park": "공원", "bridge": "대교", "lake": "호수", "museum": "박물관",
    "mountain": "산", "mt": "산", "station": "역", "street": "거리", "road": "로", "falls": "폭포", "waterfall": "폭포",
    "fortress": "성", "gate": "문", "cathedral": "성당", "library": "도서관", "garden": "정원", "arboretum": "수목원",
    "peak": "봉", "cave": "굴", "observatory": "전망대", "port": "항", "harbor": "항", "harbour": "항", "square": "광장",
    "plaza": "광장", "forest": "숲", "pond": "못", "valley": "계곡", "wetland": "습지", "bay": "만", "hill": "언덕",
    "alley": "골목", "skywalk": "스카이워크", "coast": "해안", "river": "강", "zoo": "동물원", "aquarium": "아쿠아리움",
    "memorial": "기념관", "mall": "몰", "hanok": "한옥", "folk": "민속", "mural": "벽화", "cafe": "카페",
}
_PLACE_WORDS_SORTED = sorted(PLACE_WORDS_EN, key=lambda k: -len(k.split()))
# 영어 문장에서 장소 이름이 아닌 흔한 낱말 (자막 "We finally arrived at …" 같은 것)
_STOPWORDS = {
    "we", "i", "you", "he", "she", "they", "it", "this", "that", "these", "those", "the", "a", "an", "today", "lets",
    "let's", "let", "so", "and", "but", "or", "here", "there", "now", "welcome", "to", "in", "at", "on", "of", "my",
    "our", "your", "finally", "first", "next", "then", "wow", "oh", "is", "are", "was", "were", "be", "been", "day",
    "vlog", "part", "episode", "ep", "guys", "hi", "hello", "what", "where", "how", "why", "when", "very", "really",
    "just", "also", "with", "for", "from", "visit", "visiting", "went", "go", "going", "arrived", "came", "come",
    "south", "trip", "travel", "tour", "food", "best", "most", "must", "try", "eat", "love", "can",
}
_CONNECTORS = {"of", "and", "de", "the"}
# 도시 이름 하나만으로는 장소를 정할 수 없다 ("Busan" → 부산광역시 전체)
_CITY_ONLY = {"seoul", "busan", "jeju", "incheon", "daegu", "daejeon", "gwangju", "ulsan", "gyeongju", "jeonju",
              "sokcho", "gangneung", "suwon", "pusan", "korea", "korean", "south korea"}
# 뜻으로 부르는 별명 → 한국어 이름 (로마자로는 비교할 수 없는 유명한 곳만. 카카오가 별명으로 다른 곳을 1위로 낼 때가 있다:
# 실제 "Namsan Tower" → 남산소월타워)
EN_ALIASES = {
    "namsan tower": "N서울타워", "seoul tower": "N서울타워", "n seoul tower": "N서울타워", "blue house": "청와대",
    "cheong wa dae": "청와대", "ddp": "동대문디자인플라자", "coex": "코엑스", "coex mall": "코엑스몰",
    "lotte tower": "롯데월드타워", "63 building": "63빌딩", "jagalchi market": "자갈치시장",
}
# 한국 지명 끝소리 — 문장 맨 앞의 대문자 낱말 하나("Walking …")는 보통 장소가 아니지만, 이런 끝이면 장소로 본다 ("Myeongdong is …")
_KOREAN_NAME_ENDINGS = ("dong", "gil", "ro", "gung", "sa", "dae", "do", "bong", "san", "gang", "cheon", "ri", "eup",
                        "gu", "ga", "mun", "jeong", "ru", "po", "dang", "won", "nam", "gok", "am", "seong")
_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9'’\-&.]*")
_HANGUL = re.compile(r"[가-힣]")


def is_english_text(text: str) -> bool:
    """한글이 없고 영어 낱말(3글자 이상)이 있는 글자인지."""
    return not _HANGUL.search(text) and bool(re.search(r"[A-Za-z]{3,}", text))


_SINGLE_PLACE_WORDS = [k for k in PLACE_WORDS_EN if " " not in k and len(k) >= 5]


def _fix_ocr_word(word: str) -> str:
    """OCR이 조금 틀리게 읽은 장소 낱말 바로잡기: "VVillagel" → village, "Palaces" → palace (5글자 이상, 85점 이상 비슷할 때)."""
    low = word.lower()
    if low in PLACE_WORDS_EN or len(low) < 5:
        return word
    hit = process.extractOne(low, _SINGLE_PLACE_WORDS, scorer=fuzz.ratio, score_cutoff=85)
    if not hit:
        return word
    return hit[0].capitalize() if word[:1].isupper() else hit[0]   # 첫 글자 대문자는 그대로 (고유 이름 판단에 쓰임)


_GLUE_WORDS = sorted((k for k in PLACE_WORDS_EN if " " not in k and len(k) >= 4), key=len, reverse=True)


def _split_glued(word: str) -> list[str]:
    """OCR이 띄어쓰기를 빠뜨려 장소 낱말이 붙은 경우 떼어 낸다: "WORLDMALL" → WORLD, MALL (앞부분이 3글자 이상일 때만)."""
    low = word.lower()
    if low in PLACE_WORDS_EN:
        return [word]
    for g in _GLUE_WORDS:
        if low.endswith(g) and len(low) - len(g) >= 3 and low[:-len(g)].isalpha():
            return [word[:-len(g)], word[-len(g):]]
    return [word]


def _tokens(text: str) -> list[str]:
    out: list[str] = []
    for t in _TOKEN.findall(text):
        t = t.strip(".'’")
        if t:
            out += [_fix_ocr_word(p) for p in _split_glued(t)]
    return out


def english_key(phrase: str) -> tuple[str, str]:
    """영어 이름을 비교용 글자로: (장소 낱말을 한국어 로마자로 바꾼 전체, 고유 이름 부분만).
    예: "Gamcheon Culture Village" → ("gamcheonmunhwamaeul", "gamcheon")"""
    full, proper, _ = _english_parts(phrase)
    return full, proper


def _english_parts(phrase: str) -> tuple[str, str, str]:
    """(전체, 고유 이름, 장소 낱말 부분) — 예: ("gamcheonmunhwamaeul", "gamcheon", "munhwamaeul")"""
    words = [w.lower().replace("-", "").replace("'", "").replace("’", "") for w in _tokens(phrase)]
    full: list[str] = []
    proper: list[str] = []
    generic: list[str] = []
    i = 0
    while i < len(words):
        for key in _PLACE_WORDS_SORTED:
            n = len(key.split())
            if " ".join(words[i:i + n]) == key:
                full.append(romanize(PLACE_WORDS_EN[key]))
                generic.append(full[-1])
                i += n
                break
        else:
            if words[i] not in _CONNECTORS:
                full.append(words[i])
                proper.append(words[i])
            i += 1
    return "".join(full), "".join(proper), "".join(generic)


def _loose(s: str) -> str:
    """외래어 표기 차이를 줄인 비교용 글자: 스타필드(seutapildeu) ↔ Starfield, 롯데월드(rotdewoldeu) ↔ Lotte World.
    한국어 외래어 표기는 f→ㅍ(p), v→ㅂ(b), l·r→ㄹ, 받침 뒤에 '으(eu)'를 붙이므로 그 차이를 없앤다."""
    s = s.replace("eu", "").replace("th", "s").replace("ph", "p").replace("ie", "i").replace("y", "i")
    s = re.sub(r"r(?=[^aeiouy]|$)", "", s)   # 자음 앞·끝의 r은 한국어 표기에서 빠진다 (star → 스타)
    for a, b in (("f", "p"), ("v", "b"), ("l", "r"), ("z", "j"), ("c", "k"), ("q", "k"), ("x", "ks"), ("w", "")):
        s = s.replace(a, b)
    return re.sub(r"(.)+", r"", s)   # 겹친 글자 하나로 (lotte → rote)


def _similarity_rom(key: str, proper: str, rom: str, generic: str = "") -> float:
    if not key or not rom:
        return 0.0
    coverage = min(len(key), len(rom)) / max(len(key), len(rom))
    if len(key) <= len(rom):   # 영어 이름이 한국어 이름 안에 들어 있음: "Insadong" ⊂ 인사동 문화의거리 → 꽤 맞다
        part = 0.9 if coverage >= 0.5 else 0.8
    else:                      # 한국어 이름이 영어 이름 안에 들어 있음: 사도(sado) ⊂ "Insadong" → 대부분 다른 곳
        part = 0.9 if coverage >= 0.75 else 0.6
    full = max(fuzz.ratio(key, rom), fuzz.partial_ratio(key, rom) * part,
               fuzz.ratio(_loose(key), _loose(rom)) * 0.95)
    if len(proper) >= 3 and proper != key:
        # 고유 이름(감천, 반포, 스타필드…)이 거의 그대로 들어 있어야 같은 곳이다. 없으면 '문화마을'·'대교'만 같은 다른 곳
        # (실제: "Banpo Bridge" ↔ 마포대교가 76점이었다 → 고유 이름 비교 67점으로 낮춘다)
        proper_sim = fuzz.partial_ratio(proper, rom)
        if len(proper) >= 4 and len(_loose(proper)) >= 3:   # 짧은 낱말은 느슨하게 바꾸면 거의 남지 않는다 (war → a)
            proper_sim = max(proper_sim, fuzz.partial_ratio(_loose(proper), _loose(rom)))
        if proper_sim < 85:
            full = min(full, proper_sim) * proper_sim / 100   # 고유 이름이 반만 맞으면 점수도 크게 낮춘다
        elif len(proper) >= 5 and len(rom) > len(key) and (not generic or fuzz.partial_ratio(generic, rom) >= 80):
            # 긴 이름 속에 고유 이름과 장소 낱말이 다 들어 있으면 같은 곳일 가능성이 높다
            # ("Starfield Library" ↔ 별마당도서관 스타필드코엑스몰). 장소 낱말이 없으면 안 된다 ("Boseong Green Tea Field" ↔ 보성 열화정)
            full = max(full, proper_sim * 0.85)
        if generic and fuzz.partial_ratio(generic, rom) < 70:
            # 한국어 이름에 장소 낱말이 이미 들어 있는 경우 ("Udo Island" ↔ 우도, "Hallasan Mountain" ↔ 한라산): 고유 이름만 비교
            full = max(full, fuzz.ratio(proper, rom) * 0.85)
    return full


_REGION_SUFFIX = re.compile(r"(특별자치시|특별자치도|특별시|광역시|도|시|군|구)$")


def search_name(korean_name: str, regions: Optional[set[str]]) -> str:
    """TourAPI 이름 → 카카오에 다시 검색할 이름: 지역 이름·괄호·'&' 뒤를 뗀다.
    예: "대구 서문시장 & 서문시장 야시장" → "서문시장", "우도(서산)" → "우도"
    """
    name = re.split(r"\s*[&,/(]", korean_name)[0].strip() or korean_name
    return strip_region(name, regions)


def strip_region(korean_name: str, regions: Optional[set[str]]) -> str:
    """TourAPI 이름 앞의 지역 이름을 뗀다: "부산 감천문화마을" → "감천문화마을" (지역 이름 목록에 있을 때만)."""
    words = korean_name.split()
    if regions and len(words) >= 2 and (words[0] in regions or _REGION_SUFFIX.sub("", words[0]) in regions):
        return " ".join(words[1:])
    return korean_name


def english_similarity(phrase: str, korean_name: str, regions: Optional[set[str]] = None) -> float:
    """영어 이름과 한국어 장소 이름이 얼마나 같은 곳 같은지 0~100.
    예: ("Gamcheon Culture Village", "감천문화마을") → 100, ("Myeongdong", "남산케이블카") → 낮음
    regions를 주면 이름 앞의 지역 이름("부산 감천문화마을", "경주 황리단길")은 영어 이름에 없을 때 빼고도 비교한다."""
    key, proper, generic = _english_parts(phrase)
    name = re.sub(r"\([^)]*\)", "", korean_name).strip() or korean_name   # "우도(서산)" → 우도
    score = _similarity_rom(key, proper, romanize(name), generic)
    bare = strip_region(name, regions)
    if bare != name and romanize(name.split()[0]) not in key:
        score = max(score, _similarity_rom(key, proper, romanize(bare), generic))
    return round(score, 1)


def alias_for(phrase: str) -> Optional[str]:
    """별명 사전에 있는 영어 이름이면 한국어 이름."""
    return EN_ALIASES.get(" ".join(w.lower() for w in _tokens(phrase)))


def english_place_phrases(text: str, limit: int = 3) -> list[str]:
    """영어 자막·간판 한 줄에서 장소 이름 같은 부분을 골라낸다.
    - 짧은 간판·제목(6낱말 이하, 거의 대문자로 시작)이면 통째로: "GAMCHEON CULTURE VILLAGE"
    - 문장이면 대문자로 시작하는 낱말 묶음: "We finally arrived at Gamcheon Culture Village!" → "Gamcheon Culture Village"
    장소 낱말(Palace, Beach…)이 들어 있는 묶음을 앞에 둔다."""
    toks = _tokens(text)
    if not toks:
        return []
    found: list[str] = []
    content = [t for t in toks if t.lower() not in _STOPWORDS]
    titled = all(t[0].isupper() or t[0].isdigit() or t.lower() in _CONNECTORS for t in toks)
    if 1 <= len(toks) <= 6 and titled and content and toks[0].lower() not in _STOPWORDS:
        found.append(" ".join(toks))
    run: list[str] = []
    start = [0]

    def flush(i: int) -> None:
        while run and run[-1].lower() in _CONNECTORS:
            run.pop()
        sentence_start_word = (len(run) == 1 and start[0] == 0 and len(toks) > 1
                               and not run[0].lower().endswith(_KOREAN_NAME_ENDINGS))
        if run and not all(w.lower() in _STOPWORDS for w in run) and not sentence_start_word:
            found.append(" ".join(run))
        run.clear()
        start[0] = i + 1

    for i, t in enumerate(toks):
        low = t.lower()
        named = (t[0].isupper() or t[0].isdigit()) and low not in _STOPWORDS
        if named or (run and (low in PLACE_WORDS_EN or low in _CONNECTORS or "-" in t)):
            run.append(t)
        else:
            flush(i)
    flush(len(toks))

    out: list[str] = []
    for p in found:
        if p.lower() in _CITY_ONLY or len(p.replace(" ", "")) < 3 or p in out:
            continue
        if not english_key(p)[1]:
            continue   # 고유 이름 없이 장소 낱말만 있으면("GATE", "MARKET") 어디인지 알 수 없다 (실제: 'GATE' → 청계광장 경사로)
        out.append(p)
    has_place_word = lambda p: any(w.lower() in PLACE_WORDS_EN for w in _tokens(p))  # noqa: E731
    out.sort(key=lambda p: (not has_place_word(p), -len(p)))
    return out[:limit]


# ---------------------------------------------------------------
# 3. TourAPI 국문 장소 이름 목록 (로마자로 찾기)
# ---------------------------------------------------------------
@dataclass
class NameEntry:
    name: str
    coord: Coord
    address: str
    content_type: str


class PlaceNameIndex:
    """전국 관광지·문화시설·레포츠·쇼핑 이름 목록. 이름을 로마자로 바꿔 두고 영어 이름과 비교한다.
    파일은 data/place_names/names.json (커밋하지 않음, scripts/build_place_names.py로 만든다)."""

    def __init__(self, entries: list[NameEntry]):
        self.entries = entries
        self.roms = [romanize(e.name) for e in entries]
        # 주소에서 지역 이름 모으기 ("부산광역시 사하구 …" → 부산광역시, 부산, 사하구, 사하)
        self.regions: set[str] = set()
        for e in entries:
            for w in e.address.split()[:2]:
                self.regions |= {w, _REGION_SUFFIX.sub("", w)}
        self.regions.discard("")

    def __len__(self) -> int:
        return len(self.entries)

    @classmethod
    def load(cls, path: Path = NAME_INDEX_PATH) -> Optional["PlaceNameIndex"]:
        try:
            rows = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return cls([NameEntry(r[0], Coord(r[1], r[2]), r[3], r[4]) for r in rows])

    def save(self, path: Path = NAME_INDEX_PATH) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        rows = [[e.name, e.coord.lat, e.coord.lng, e.address, e.content_type] for e in self.entries]
        path.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")

    @classmethod
    def build(cls, tour, path: Path = NAME_INDEX_PATH,
              progress: Callable[[str], None] = lambda m: None) -> "PlaceNameIndex":
        """TourAPI(KorService2 areaBasedList2, 전국)에서 이름·좌표를 받아 만든다. 약 33회 호출 (페이지마다 디스크 캐시)."""
        entries: list[NameEntry] = []
        seen: set[str] = set()
        for ct in NAME_INDEX_TYPES:
            progress(f"TourAPI 목록 받는 중 (관광 타입 {ct})")
            for it in tour.area_list(None, None, ct, photo_only=False, page_size=NAME_INDEX_ROWS, max_pages=40):
                try:
                    coord = Coord(float(it["mapy"]), float(it["mapx"]))
                except (KeyError, TypeError, ValueError):
                    continue
                name = (it.get("title") or "").strip()
                if not name or it.get("contentid") in seen or not coord.lat:
                    continue
                seen.add(it.get("contentid"))
                entries.append(NameEntry(name, coord, it.get("addr1", ""), ct))
        idx = cls(entries)
        idx.save(path)
        return idx

    def search(self, phrase: str, limit: int = 3, min_score: float = 80,
               within: Optional[tuple[Coord, float]] = None) -> list[tuple[NameEntry, float]]:
        """영어 이름과 가장 비슷한 장소들 [(장소, 유사도)]. within=(중심, km)이면 그 범위 안에서만."""
        key, proper = english_key(phrase)
        if len(key) < 3:
            return []
        picks: set[int] = set()
        for q, scorer in ((key, fuzz.ratio), (proper or key, fuzz.partial_ratio)):
            for _, _, i in process.extract(q, self.roms, scorer=scorer, limit=40):
                picks.add(i)
        scored: list[tuple[NameEntry, float]] = []
        for i in picks:
            e = self.entries[i]
            if within and e.coord.distance_km(within[0]) > within[1]:
                continue
            s = english_similarity(phrase, e.name, self.regions)
            if e.content_type == "38" and re.search(r"\S+점$", e.name):
                s -= 15   # 쇼핑의 '…점'은 가게 지점이라 장소 이름으로는 덜 맞다
            if s >= min_score:
                scored.append((e, s))
        # 같은 점수면 이름이 짧은(본 장소에 가까운) 쪽
        scored.sort(key=lambda x: (-x[1], len(x[0].name)))
        return scored[:limit]


def best_english_match(phrase: str, names: Iterable[str]) -> tuple[Optional[str], float]:
    """이름 목록 중 영어 이름과 가장 비슷한 것과 그 점수."""
    best, score = None, 0.0
    for n in names:
        s = english_similarity(phrase, n)
        if s > score:
            best, score = n, s
    return best, score
