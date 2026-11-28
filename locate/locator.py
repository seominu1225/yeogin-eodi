"""사진 위치 찾기 총괄.

우선순위: 사용자 입력 → GPS → OCR → (확장) 이미지 유사도 → 직접 지정

"사용자가 아는 정보는 믿고 쓰고, 모르는 부분만 기술이 채운다"
- 사용자가 장소 이름을 적었고 검색 결과와 충분히 비슷하면 그대로 확정한다.
- 지역 이름만 적었다면(예: "해운대") 그 지역을 검색 범위로 삼아 OCR 검색 정확도를 높인다.

검색 범위는 "사용자 입력의 지역 힌트 → GPS 주변 → 선택한 도시 → 전국" 중 가장 좁은 것을 쓴다.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import Callable, Optional

from PIL import Image
from rapidfuzz import fuzz

from core.config import (
    CITIES,
    GPS_CONFLICT_KM,
    GPS_SCOPE_RADIUS_KM,
    GPS_SEARCH_RADIUS_M,
    KAKAO_CAT_CAFE,
    KAKAO_CAT_CULTURE,
    KAKAO_CAT_FOOD,
    KAKAO_CAT_STAY,
    KAKAO_CAT_TOURIST,
    MATCH_CONFIRM_SCORE,
    OCR_CONFIRM_SCORE,
)
from core.errors import ApiError
from core.models import Coord, LocatedPhoto, OcrText, PhotoInput, Place, PlaceCandidate, SearchHit, TripArea
from locate.image_match import (MATCH_CONFIRM_SIMILARITY, MATCH_MIN_SIMILARITY, MSG_INDEX_NOT_READY,
                                MSG_LOW_SIMILARITY, MSG_NEED_CITY_OR_NATION, NATION, NATION_CONFIRM_SIMILARITY,
                                NATION_MIN_SIMILARITY, to_candidates)
from locate.ocr import OcrEngine, merge_sign_lines, run_ocr
from locate.place_search import PlaceSearcher

# 화면에 보여줄 안내 문구
MSG_NOT_FOUND = "이 사진은 위치를 찾지 못했어요"
MSG_PICK_CITY = "도시를 정하면 더 정확해져요"
MSG_OTHER_CITY = "선택한 도시와 다른 지역이에요"
MSG_GPS_CONFLICT = "적어 주신 장소와 사진의 GPS 위치가 {km:.0f}km 떨어져 있어요. 맞는 위치를 골라 주세요"

# GPS 주변 장소를 찾을 때 볼 카테고리 (관광지·문화시설을 먼저)
GPS_CATEGORIES = [KAKAO_CAT_TOURIST, KAKAO_CAT_CULTURE, KAKAO_CAT_STAY, KAKAO_CAT_FOOD, KAKAO_CAT_CAFE]
# 지역 힌트의 행정 단계(1=시·도, 2=시·군·구, 3=읍·면·동) → 검색 반경(km)
REGION_RADIUS_KM = {1: 20, 2: 10, 3: 3}
# OCR 글자 종류별 가중치 (인스타 위치 태그가 가장 믿을 만하다)
OCR_KIND_WEIGHT = {"insta_location": 1.0, "insta_pin": 1.0, "sign": 0.95, "hashtag": 0.85, "caption_place": 0.85,
                   "text": 0.8, "hashtag_generic": 0.6, "insta_user": 0.5}
OCR_MAX_QUERIES = 5     # OCR 글자 중 검색해 볼 개수 (API 호출 절약)
TOP_CANDIDATES = 3


@dataclass
class SearchScope:
    """검색 범위. center가 None이면 전국."""

    center: Optional[Coord]
    radius_km: Optional[float]
    label: str
    kind: str  # "hint" | "gps" | "city" | "nation"

    @property
    def radius_m(self) -> Optional[int]:
        return int(self.radius_km * 1000) if self.radius_km else None


NATIONWIDE = SearchScope(None, None, "전국", "nation")


# ---------------------------------------------------------------
# 점수 계산
# ---------------------------------------------------------------
_HANGUL = re.compile(r"[가-힣]")


def _norm(text: str) -> str:
    return re.sub(r"[\s\W_]+", "", text).lower()


def name_similarity(query: str, name: str) -> float:
    """검색어와 장소 이름이 얼마나 비슷한지 0~100. rapidfuzz 사용.

    - ratio: 전체가 비슷한 정도
    - partial_ratio: 한쪽이 다른 쪽에 들어 있는 정도 ("롯데월드" ⊂ "롯데월드 어드벤처")
    """
    q, n = _norm(query), _norm(name)
    if not q or not n:
        return 0.0
    # 짧은 쪽이 긴 쪽의 절반도 안 되면 부분 일치를 덜 믿는다
    # (실제 검색에서 "WORLD"가 "T world PS&M 을지로점"과 높은 점수를 받은 문제)
    coverage = min(len(q), len(n)) / max(len(q), len(n))
    return max(fuzz.ratio(q, n), fuzz.partial_ratio(q, n) * (0.9 if coverage >= 0.5 else 0.7))


def _cross_script(query: str, name: str) -> bool:
    """영어 검색어 ↔ 한글 장소 이름 (예: "LOTTE WORLD MALL" ↔ "롯데월드몰")이면 글자 비교가 안 된다."""
    return not _HANGUL.search(query) and bool(_HANGUL.search(name)) and not re.search(r"[a-zA-Z]{3,}", name)


def hit_score(query: str, hit: SearchHit, rank: int) -> float:
    """검색 결과 한 건의 점수 0~100 = 이름 유사도 80% + 검색 순위 보너스(최대 20)."""
    rank_bonus = [20, 12, 6, 3][rank] if rank < 4 else 0
    if _cross_script(query, hit.name):
        # 글자 비교 대신 카카오의 정확도 순위를 믿는다 (1위면 70점 수준)
        sim = 70.0 if rank == 0 else 50.0
    else:
        sim = name_similarity(query, hit.name)
    return round(min(sim * 0.8 + rank_bonus, 100.0), 1)


_BRANCH = re.compile(r"\S+점$")  # "잠실점", "롯데월드몰점" 같은 지점·입점 매장 이름


def is_branch(name: str) -> bool:
    """여러 단어 중 마지막이 '…점'이면 지점·입점 매장 (예: '무신사 스탠다드 롯데월드몰 잠실점')."""
    words = name.split()
    return len(words) >= 2 and bool(_BRANCH.fullmatch(words[-1]))


def rank_hits(query: str, hits: list[SearchHit]) -> list[SearchHit]:
    """검색 결과 순서 다듬기: 지점·입점 매장은 뒤로 보낸다.

    실제 카카오 검색에서 "LOTTE WORLD MALL"의 1위가 몰 안의 옷 가게("… 롯데월드몰 잠실점")였다.
    간판은 보통 건물·시설 자체를 가리키므로, 검색어가 '…점'으로 끝나지 않으면 지점을 뒤로 미룬다.
    """
    if is_branch(query) or query.strip().endswith("점"):
        return hits
    return [h for h in hits if not is_branch(h.name)] + [h for h in hits if is_branch(h.name)]


def _region1(address: str) -> str:
    return address.split()[0] if address else ""


def _hit_to_candidate(hit: SearchHit, score: float, basis: str, basis_text: str) -> PlaceCandidate:
    return PlaceCandidate(
        name=hit.name,
        coord=hit.coord,
        address=hit.road_address or hit.address,
        category=hit.category,
        score=score,
        basis=basis,
        basis_text=basis_text,
        place_id=hit.place_id,
    )


def candidate_to_place(c: PlaceCandidate, photo: PhotoInput) -> Place:
    """확정된 후보 → 장소 목록에 넣을 Place."""
    return Place(
        place_id=f"photo:{photo.photo_id}",
        name=c.name,
        coord=c.coord,
        address=c.address,
        category=c.category,
        memo=photo.hint.memo,
        source="photo",
        photo_id=photo.photo_id,
        basis=c.basis,
        basis_text=c.basis_text,
        data_source="tourapi" if c.basis == "image" else "kakao",
        thumbnail_url=c.image_url,
        image_license=c.image_license,
    )


def _dedupe(cands: list[PlaceCandidate]) -> list[PlaceCandidate]:
    """같은 장소(같은 ID 또는 거의 같은 좌표+이름)는 점수가 높은 것 하나만."""
    out: list[PlaceCandidate] = []
    for c in sorted(cands, key=lambda c: c.score, reverse=True):
        dup = any(
            (c.place_id and c.place_id == o.place_id)
            or (c.coord.distance_km(o.coord) < 0.03 and name_similarity(c.name, o.name) > 85)
            for o in out
        )
        if not dup:
            out.append(c)
    return out


# ---------------------------------------------------------------
# 위치 찾기
# ---------------------------------------------------------------
class Locator:
    def __init__(
        self,
        searcher: PlaceSearcher,
        ocr_engine: Optional[OcrEngine] = None,
        area: Optional[TripArea] = None,
        progress: Optional[Callable[[str], None]] = None,
        image_matcher=None,
    ):
        """image_matcher: (확장) locate.image_match.ImageMatcher. 없으면 이미지 유사도 단계를 건너뛴다."""
        self.searcher = searcher
        self.image_matcher = image_matcher
        self.ocr_engine = ocr_engine
        self.area = area or TripArea()
        self.progress = progress or (lambda msg: None)
        self.api_errors: list[ApiError] = []  # 화면에서 "어떤 키가 문제인지" 알려주기 위해 모아 둔다

    # ---------- 검색 범위 ----------
    def city_scope(self) -> SearchScope:
        """선택한 도시 범위. 도시가 없으면 전국."""
        if self.area.city and self.area.city in CITIES:
            center, radius = CITIES[self.area.city]
            return SearchScope(center, radius, self.area.city, "city")
        if self.area.city and self.area.center:
            return SearchScope(self.area.center, self.area.radius_km, self.area.city, "city")
        return NATIONWIDE

    def _safe(self, fn, *args, default=None, **kwargs):
        """API 오류가 나도 위치 찾기를 멈추지 않고 기록만 한다."""
        try:
            return fn(*args, **kwargs)
        except ApiError as e:
            self.api_errors.append(e)
            return default

    def _search(self, query: str, scope: SearchScope, size: int = 5) -> list[SearchHit]:
        # 좌표·반경을 주면 카카오 정확도순에 거리가 섞여, 가까운 비슷한 이름이 정확한 이름보다 앞에 온다
        # (실제: 서울시청 기준 "서울스카이" 검색 → 정확한 '서울스카이'가 6위). 그래서 넉넉히 받아 이름 유사도로 다시 정렬한다.
        want = size
        fetch = max(size, 15) if scope.center is not None else size
        hits = self._safe(
            self.searcher.search_keyword, query, center=scope.center, radius_m=scope.radius_m, size=fetch, default=[]
        )
        if scope.center is not None and hits and not any(_cross_script(query, h.name) for h in hits[:1]):
            hits = sorted(hits, key=lambda h: -name_similarity(query, h.name))  # 같은 점수면 카카오 순서 유지
        return rank_hits(query, hits)[:want]

    # ---------- 1. 사용자 입력 ----------
    def _from_user(self, text: str, scope: SearchScope) -> tuple[list[PlaceCandidate], Optional[SearchScope]]:
        """(후보 목록, 지역 힌트 범위). 후보 1순위 점수가 기준 이상이면 확정 대상."""
        self.progress("적어 주신 장소를 찾는 중")
        # 지역 이름만 적었는지 먼저 확인 (예: "해운대", "성수동")
        region = self._safe(self.searcher.search_region, text)
        if region:
            center, depth = region
            hint_scope = SearchScope(center, REGION_RADIUS_KM.get(depth, 10), text, "hint")
            return [], hint_scope
        hits = self._search(text, scope)
        cands = [_hit_to_candidate(h, hit_score(text, h, i), "user", text) for i, h in enumerate(hits)]
        return _dedupe(cands)[:TOP_CANDIDATES], None

    # ---------- 2. GPS ----------
    def _from_gps(self, gps: Coord) -> list[PlaceCandidate]:
        self.progress("GPS 위치 주변을 확인하는 중")
        cands: list[PlaceCandidate] = []
        for code in GPS_CATEGORIES:
            hits = self._safe(self.searcher.search_category, code, gps, GPS_SEARCH_RADIUS_M, size=5, default=[])
            for h in hits:
                dist = h.distance_m if h.distance_m is not None else gps.distance_km(h.coord) * 1000
                # 가까울수록, 관광지·문화시설일수록 높은 점수
                bonus = {KAKAO_CAT_TOURIST: 10, KAKAO_CAT_CULTURE: 5}.get(code, 0)
                score = max(50.0, 85 + bonus - dist * 0.4)
                cands.append(_hit_to_candidate(h, round(min(score, 100), 1), "gps", "사진의 GPS 정보"))
        # 주변에 등록된 장소가 없으면 주소(건물 이름)를 후보로
        info = self._safe(self.searcher.reverse_geocode, gps)
        if info:
            name = info.get("building_name") or info.get("road_address") or info.get("address") or "사진 촬영 위치"
            cands.append(PlaceCandidate(
                name=name, coord=gps, address=info.get("road_address") or info.get("address", ""),
                score=60.0, basis="gps", basis_text="사진의 GPS 정보", place_id=f"gps:{gps.rounded_key()}",
            ))
        elif not cands:
            cands.append(PlaceCandidate(
                name="사진 촬영 위치", coord=gps, score=55.0, basis="gps",
                basis_text="사진의 GPS 정보", place_id=f"gps:{gps.rounded_key()}",
            ))
        return _dedupe(cands)[:TOP_CANDIDATES]

    # ---------- 3. OCR ----------
    def _read_texts(self, image: Optional[Image.Image]) -> list[OcrText]:
        if image is None or self.ocr_engine is None:
            return []
        self.progress("사진 속 글자를 읽는 중")
        try:
            return run_ocr(self.ocr_engine, image)
        except Exception:  # OCR 실패는 위치 찾기 실패로만 처리하고 앱은 계속
            return []

    def _from_ocr(self, texts: list[OcrText], scope: SearchScope) -> list[PlaceCandidate]:
        if not texts:
            return []
        self.progress("읽은 글자로 장소를 찾는 중")
        kind_of = {t.text: t.kind for t in texts}
        cands: list[PlaceCandidate] = []
        for query in merge_sign_lines(texts)[:OCR_MAX_QUERIES]:
            weight = OCR_KIND_WEIGHT.get(kind_of.get(query, "sign"), 0.8)
            for i, h in enumerate(self._search(query, scope)):
                cands.append(_hit_to_candidate(h, round(hit_score(query, h, i) * weight, 1), "ocr", query))
        return _dedupe(cands)[:TOP_CANDIDATES]

    # ---------- 총괄 ----------
    def locate(self, photo: PhotoInput, image: Optional[Image.Image] = None) -> LocatedPhoto:
        """사진 한 장의 위치를 찾는다. 실패해도 예외 없이 LocatedPhoto를 돌려준다."""
        result = LocatedPhoto(photo=photo)
        self.api_errors = []
        scope = self.city_scope()
        confirmed: Optional[PlaceCandidate] = None
        user_text = photo.hint.place_text.strip()

        # 1. 사용자 입력
        user_cands: list[PlaceCandidate] = []
        if user_text:
            user_cands, hint_scope = self._from_user(user_text, scope)
            if hint_scope:
                scope = hint_scope  # 지역 힌트가 가장 좁은 범위
            elif user_cands and user_cands[0].score >= MATCH_CONFIRM_SCORE:
                confirmed = user_cands[0]

        # 2. GPS
        gps_cands: list[PlaceCandidate] = []
        if photo.gps:
            gps_cands = self._from_gps(photo.gps)
            if scope.kind != "hint":
                scope = SearchScope(photo.gps, GPS_SCOPE_RADIUS_KM, "사진 촬영 위치 주변", "gps")
            if confirmed:
                gap = confirmed.coord.distance_km(photo.gps)
                if gap >= GPS_CONFLICT_KM:
                    # 둘 중 무엇이 맞는지 사용자가 고르게 한다
                    result.warnings.append(MSG_GPS_CONFLICT.format(km=gap))
                    result.candidates = _dedupe(user_cands[:2] + gps_cands[:2])
                    confirmed = None
            elif gps_cands:
                confirmed = gps_cands[0]

        # 3. OCR: 글자는 항상 읽어서 보여주되(근거 표시), 검색은 아직 못 찾았을 때만
        texts = self._read_texts(image)
        result.ocr_texts = [t.text for t in texts[:8]]
        ocr_cands: list[PlaceCandidate] = []
        if confirmed is None and not result.candidates:
            ocr_cands = self._from_ocr(texts, scope)
            wide = False
            if scope.kind == "city" and texts and not (ocr_cands and ocr_cands[0].score >= OCR_CONFIRM_SCORE):
                # 고른 도시 안에서 못 찾으면 전국에서도 찾아본다. 도시를 잘못 골랐거나 다른 도시 사진을 섞어 올린 경우
                # (실제: 도시 '부산' + 간판 '광장시장' → 아무것도 안 나왔다). 찾으면 '선택한 도시와 다른 지역' 경고를 단다 (8-7장)
                nation_cands = self._from_ocr(texts, NATIONWIDE)
                if nation_cands and nation_cands[0].score >= OCR_CONFIRM_SCORE and                         (not ocr_cands or nation_cands[0].score > ocr_cands[0].score):
                    ocr_cands, wide = _dedupe(nation_cands + ocr_cands)[:TOP_CANDIDATES], True
            if ocr_cands and (scope.kind == "nation" or wide):
                # 전국 검색에서 후보가 여러 지역에 흩어져 있으면 믿기 어렵다
                if len({_region1(c.address) for c in ocr_cands}) > 1:
                    ocr_cands = [replace(c, score=round(c.score * 0.85, 1)) for c in ocr_cands]
                    result.warnings.append(MSG_PICK_CITY)
            if ocr_cands and ocr_cands[0].score >= OCR_CONFIRM_SCORE:
                confirmed = ocr_cands[0]

        # 4. (확장) 이미지 유사도 — OCR까지 실패한 사진만 (15장)
        image_cands: list[PlaceCandidate] = []
        if confirmed is None and not result.candidates and image is not None and self.image_matcher is not None:
            image_cands, confirm_at = self._from_image(image, result)
            if image_cands and image_cands[0].score >= confirm_at * 100:
                confirmed = image_cands[0]

        # 후보 목록 정리 ("위치가 달라요"에서 고를 수 있게 모든 경로의 후보를 모은다)
        if not result.candidates:
            others = _dedupe([c for c in user_cands + gps_cands + ocr_cands + image_cands if c is not confirmed])
            if confirmed:  # 확정된 후보를 맨 앞에, 같은 장소는 빼고
                others = [c for c in others if not (c.place_id and c.place_id == confirmed.place_id)]
                others = [confirmed] + others
            result.candidates = others[:5]

        if confirmed:
            result.place = candidate_to_place(confirmed, photo)
            if confirmed.basis != "ocr":  # OCR 후보가 흩어졌다는 안내는 OCR로 정했을 때만 의미가 있다
                result.warnings = [w for w in result.warnings if w != MSG_PICK_CITY]
            city = self.area.city
            if city and city in CITIES and city not in confirmed.address:
                result.warnings.append(MSG_OTHER_CITY)
        else:
            if user_text and not user_cands and scope.kind == "hint" and not ocr_cands:
                result.warnings.append(f"'{user_text}' 지역 안에서 장소를 특정하지 못했어요")
            if not result.candidates:
                result.warnings.append(MSG_NOT_FOUND)

        # API 오류가 있었으면 한 번만 알려준다
        for msg in dict.fromkeys(e.user_message for e in self.api_errors):
            if msg not in result.warnings:
                result.warnings.append(msg)
        return result

    # ---------- 4. (확장) 이미지 유사도 ----------
    def _from_image(self, image: Image.Image, result: LocatedPhoto) -> tuple[list[PlaceCandidate], float]:
        """관광지 대표 사진 중 가장 비슷한 곳. (후보, 확정 기준값).

        - 도시를 골랐고 그 도시 정답지가 있으면 그 안에서 먼저 비교한다 (비교 대상이 적어 더 정확하다)
        - 도시에서 못 찾았거나 도시를 고르지 않았으면 전국 정답지로 비교한다 (정말 모르는 장소)
        - 기준보다 낮으면 후보 없이 '직접 입력' 안내
        """
        city = self.area.city if self.area.city in CITIES else None
        city_idx = self.image_matcher.index_for(city) if city else None
        nation_idx = self.image_matcher.index_for(NATION)
        if city_idx is None and nation_idx is None:
            result.warnings.append(MSG_INDEX_NOT_READY if city else MSG_NEED_CITY_OR_NATION)
            return [], 1.0
        self.progress("사진 모양을 관광지 사진과 비교하는 중")
        try:
            if city_idx is not None:
                cands = to_candidates(self.image_matcher.match(image, city), MATCH_MIN_SIMILARITY, city)
                if cands:
                    return cands, MATCH_CONFIRM_SIMILARITY
            if nation_idx is not None:
                self.progress("전국 관광지 사진과 비교하는 중")
                cands = to_candidates(self.image_matcher.match(image, NATION), NATION_MIN_SIMILARITY, "전국")
                if cands:
                    return cands, NATION_CONFIRM_SIMILARITY
        except Exception:  # 모델 문제 등이 있어도 위치 찾기는 계속
            result.warnings.append("사진 모양 비교 중 문제가 생겨 이 단계를 건너뛰었어요")
            return [], 1.0
        result.warnings.append(MSG_LOW_SIMILARITY)
        return [], 1.0

    # ---------- 5. 직접 지정 ----------
    def search_manual(self, query: str) -> list[PlaceCandidate]:
        """화면의 '직접 검색'. 도시 범위 → 결과가 없으면 전국."""
        hits = self._search(query, self.city_scope(), size=10)
        if not hits and self.city_scope().kind != "nation":
            hits = self._search(query, NATIONWIDE, size=10)
        return [_hit_to_candidate(h, hit_score(query, h, i), "manual", query) for i, h in enumerate(hits)]


def set_manual_place(located: LocatedPhoto, candidate: PlaceCandidate) -> LocatedPhoto:
    """사용자가 후보 중 하나를 고르거나 직접 검색으로 정한 위치를 확정한다.

    후보 목록에서 골랐다면 원래 근거(gps, ocr 등)를 유지하고, 직접 검색이면 "manual".
    """
    located.place = candidate_to_place(candidate, located.photo)
    located.warnings = [w for w in located.warnings if w != MSG_NOT_FOUND and not w.startswith("적어 주신")]
    return located
