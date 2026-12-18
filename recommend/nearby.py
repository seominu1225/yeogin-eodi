"""카테고리별 주변 추천.

확정된 장소마다 반경(기본 1km) 안의 장소를 두 출처에서 모은다.
- 한국관광공사 TourAPI: 기준 장소가 속한 시·군·구의 목록(지역기반, 법정동 코드)을 받아 거리를 직접 계산
  관광지·문화시설·레포츠·축제·쇼핑·음식점·숙박. 지역을 알 수 없으면 위치기반(반경) 조회로 대신한다
- 카카오 로컬 카테고리 검색: 관광명소·문화시설·음식점·카페·숙박
두 출처를 합치고 이름·좌표로 중복을 없앤 뒤, 카테고리별로 가까운 순 최대 5개를 보여준다.
"""
from __future__ import annotations

import urllib.parse
from dataclasses import replace
from typing import Optional

import requests
from rapidfuzz import fuzz

from core.cache import DiskCache
from core.config import (
    REC_CATEGORY_INFO,
    REC_DEFAULT_RADIUS_KM,
    REC_MAX_PER_CATEGORY,
    TOUR_API_BASE,
    TOUR_APP_NAME,
    TOUR_LOCATION_OP,
    TOUR_TYPE_NAMES,
    get_key,
)
from core.errors import ApiError
from core.usage import spend
from core.models import Coord, Place, Recommendation
from locate.place_search import PlaceSearcher


class TourApiClient:
    """TourAPI 위치기반 관광정보 조회. 응답은 디스크 캐시에 저장한다."""

    API_NAME = "한국관광공사 TourAPI"

    def __init__(self, service_key: Optional[str] = None, cache: Optional[DiskCache] = None, timeout: float = 10.0,
                 offline: bool = False):
        self.offline = offline  # 데모 모드: 캐시에 있는 응답만 쓴다
        key = service_key if service_key is not None else get_key("TOUR_API_KEY")
        # requests가 params를 자동으로 URL 인코딩하므로 "Decoding 키"를 넘겨야 한다.
        # 사용자가 "Encoding 키"(%2B 같은 글자가 든 키)를 넣었으면 한 번 풀어서 쓴다.
        self.service_key = urllib.parse.unquote(key) if "%" in key else key
        self.cache = cache or DiskCache()
        self.timeout = timeout
        self.last_total: Optional[int] = None  # 마지막 조회의 전체 건수 (totalCount)
        self.calls_made = 0                     # 실제로 API를 부른 횟수 (캐시에서 읽은 것은 빼고)
        self.max_calls: Optional[int] = None    # 이번 실행에서 부를 수 있는 최대 횟수 (전국 정답지를 며칠에 나눠 만들 때)

    def location_based_all(self, center: Coord, radius_m: int, content_type: str, page_size: int = 100,
                           max_pages: int = 50) -> list[dict]:
        """(확장) 반경 안의 항목을 페이지를 넘기며 전부 받는다. 호출 수 = ceil(전체 건수 / page_size)."""
        out: list[dict] = []
        for page in range(1, max_pages + 1):
            items = self.location_based(center, radius_m, content_type, rows=page_size, page=page)
            out.extend(items)
            total = self.last_total if self.last_total is not None else len(out)
            if not items or len(out) >= total:
                break
        return out

    # ---------- (확장) 이미지 유사도용: 지역 코드로 대표 사진이 있는 곳 전부 ----------
    # TourAPI v2(KorService2)는 예전 지역코드(areacode)가 빈 항목이 많고(예: 경복궁), 반경 검색에서도 빠진다
    # (2026-11-28 실제 응답 확인, docs/dev_log.md). 그래서 법정동 코드(lDongRegnCd·lDongSignguCd)로 조회한다.
    def _get_items(self, op: str, params: dict) -> list[dict]:
        cache_params = {"op": op, **params}
        total_key = {"op": op + ":total", **params}
        cached = self.cache.get("tourapi", cache_params)
        if cached is not None:
            self.last_total = self.cache.get("tourapi", total_key)
            return cached
        if self.offline:
            raise ApiError("offline", self.API_NAME)
        if not self.service_key:
            raise ApiError("no_key", self.API_NAME, "TOUR_API_KEY")
        spend("tourapi", self.API_NAME)  # 공개 사이트 하루 한도 (넘으면 안내 문구)
        if self.max_calls is not None and self.calls_made >= self.max_calls:
            raise ApiError("quota", self.API_NAME, f"이번 실행 호출 한도 {self.max_calls}회")
        self.calls_made += 1
        try:
            res = requests.get(f"{TOUR_API_BASE}/{op}", params={"serviceKey": self.service_key, **params},
                               timeout=self.timeout)
        except requests.RequestException as e:
            raise ApiError("network", self.API_NAME, str(e)) from e
        items = self._parse(res)
        self.cache.set("tourapi", cache_params, items)
        self.cache.set("tourapi", total_key, self.last_total)
        return items

    def ldong_codes(self, regn_code: Optional[str] = None) -> list[dict]:
        """법정동 코드 목록 (ldongCode2). regn_code가 없으면 시·도, 있으면 그 안의 시·군·구. [{code, name}]"""
        params = {"MobileOS": "ETC", "MobileApp": TOUR_APP_NAME, "_type": "json", "numOfRows": 300, "pageNo": 1}
        if regn_code:
            params["lDongRegnCd"] = regn_code
        return self._get_items("ldongCode2", params)

    def area_based_all(self, regn_code: Optional[str], signgu_code: Optional[str], content_type: str,
                       page_size: int = 100, max_pages: int = 50) -> list[dict]:
        """지역(법정동 코드) 안의 대표 사진이 있는 항목 전부 (arrange=O: 사진 있는 것만, 제목순). 이미지 인덱스용."""
        return self.area_list(regn_code, signgu_code, content_type, photo_only=True,
                              page_size=page_size, max_pages=max_pages)

    def area_list(self, regn_code: Optional[str], signgu_code: Optional[str], content_type: str, photo_only: bool = False,
                  page_size: int = 100, max_pages: int = 30, cache_only: bool = False) -> Optional[list[dict]]:
        """지역(법정동 코드) 안의 항목을 페이지를 넘기며 전부 받는다. 페이지마다 디스크 캐시.

        regn_code가 None이면 전국. photo_only=True면 대표 사진이 있는 것만(arrange=O), 아니면 전부(arrange=A, 제목순).
        cache_only=True면 API를 부르지 않고, 모든 페이지가 캐시에 있을 때만 목록을, 아니면 None을 돌려준다.
        """
        out: list[dict] = []
        for page in range(1, max_pages + 1):
            params = {"MobileOS": "ETC", "MobileApp": TOUR_APP_NAME, "_type": "json", "contentTypeId": content_type,
                      "lDongRegnCd": regn_code, "arrange": "O" if photo_only else "A",
                      "numOfRows": page_size, "pageNo": page}
            if not regn_code:
                del params["lDongRegnCd"]          # 전국
            if signgu_code:
                params["lDongSignguCd"] = signgu_code
            if cache_only:
                items = self.cache.get("tourapi", {"op": "areaBasedList2", **params})
                if items is None:
                    return None
                self.last_total = self.cache.get("tourapi", {"op": "areaBasedList2:total", **params})
            else:
                items = self._get_items("areaBasedList2", params)
            out.extend(items)
            total = self.last_total if self.last_total is not None else len(out)
            if not items or len(out) >= total:
                break
        return out

    def location_based(self, center: Coord, radius_m: int, content_type: str, rows: int = 10,
                       page: int = 1) -> list[dict]:
        params = {
            "MobileOS": "ETC",
            "MobileApp": TOUR_APP_NAME,
            "_type": "json",
            "mapX": f"{center.lng:.6f}",
            "mapY": f"{center.lat:.6f}",
            "radius": int(min(radius_m, 20000)),
            "contentTypeId": content_type,
            "arrange": "E",  # 거리순
            "numOfRows": rows,
            "pageNo": page,
        }
        cache_params = {"op": TOUR_LOCATION_OP, **params}
        cached = self.cache.get("tourapi", cache_params)
        total_key = {"op": TOUR_LOCATION_OP + ":total", **params}
        if cached is not None:
            self.last_total = self.cache.get("tourapi", total_key)
            return cached
        if self.offline:
            raise ApiError("offline", self.API_NAME)
        if not self.service_key:
            raise ApiError("no_key", self.API_NAME, "TOUR_API_KEY")
        spend("tourapi", self.API_NAME)
        try:
            res = requests.get(
                f"{TOUR_API_BASE}/{TOUR_LOCATION_OP}",
                params={"serviceKey": self.service_key, **params},
                timeout=self.timeout,
            )
        except requests.RequestException as e:
            raise ApiError("network", self.API_NAME, str(e)) from e
        items = self._parse(res)
        self.cache.set("tourapi", cache_params, items)
        self.cache.set("tourapi", total_key, self.last_total)
        return items

    def _parse(self, res: requests.Response) -> list[dict]:
        """응답에서 item 목록을 꺼낸다. 오류는 JSON 대신 XML로 올 수 있어 글자로도 확인한다."""
        text = res.text or ""
        if "SERVICE_KEY_IS_NOT_REGISTERED" in text or res.status_code in (401, 403):
            raise ApiError("invalid_key", self.API_NAME, text[:200])
        if "LIMITED_NUMBER_OF_SERVICE_REQUESTS" in text or res.status_code == 429:
            raise ApiError("quota", self.API_NAME, text[:200])
        try:
            data = res.json()
        except ValueError:
            raise ApiError("unknown", self.API_NAME, f"HTTP {res.status_code}: {text[:200]}")
        header = data.get("response", {}).get("header", {})
        try:  # 전체 건수 (페이지 넘기기용)
            self.last_total = int(data.get("response", {}).get("body", {}).get("totalCount"))
        except (TypeError, ValueError):
            self.last_total = None
        if header.get("resultCode") not in (None, "0000", "00"):
            raise ApiError("unknown", self.API_NAME, f"{header.get('resultCode')} {header.get('resultMsg')}")
        items = data.get("response", {}).get("body", {}).get("items")
        if not items:  # 결과가 없으면 items가 빈 문자열로 온다
            return []
        item = items.get("item", [])
        return item if isinstance(item, list) else [item]  # 1건이면 리스트가 아닐 수 있다


# ---------------------------------------------------------------
# 출처별 결과 → Place
# ---------------------------------------------------------------
def _tour_item_to_place(item: dict) -> Optional[Place]:
    try:
        coord = Coord(float(item["mapy"]), float(item["mapx"]))
    except (KeyError, TypeError, ValueError):
        return None
    type_name = TOUR_TYPE_NAMES.get(str(item.get("contenttypeid", "")), "관광정보")
    return Place(
        place_id=f"tour:{item.get('contentid', '')}",
        name=item.get("title", "").strip(),
        coord=coord,
        address=(item.get("addr1", "") + " " + item.get("addr2", "")).strip(),
        category=type_name,
        source="recommend",
        thumbnail_url=item.get("firstimage2") or item.get("firstimage") or "",
        data_source="tourapi",
    )


def _kakao_hit_to_place(hit) -> Place:
    # "음식점 > 한식 > 냉면" → 세부 분류 "한식 · 냉면"
    parts = [p.strip() for p in hit.category.split(">")]
    return Place(
        place_id=hit.place_id or f"kakao:{hit.name}",
        name=hit.name,
        coord=hit.coord,
        address=hit.road_address or hit.address,
        category=" · ".join(parts[1:3]) if len(parts) > 1 else hit.category,
        source="recommend",
        data_source="kakao",
    )


# ---------------------------------------------------------------
# TourAPI 지역 목록 방식 (2026-11-28)
# 반경 검색(locationBasedList2)은 예전 지역코드가 빈 항목(경복궁 등)을 빠뜨린다.
# 그래서 기준 장소가 속한 시·군·구의 목록을 법정동 코드로 통째로 받아(디스크 캐시) 거리를 직접 계산한다.
# ---------------------------------------------------------------
# 카카오 주소의 시·도 약칭 → TourAPI 법정동 이름에 들어 있는 글자
PROVINCE_ALIASES = {"충북": "충청북도", "충남": "충청남도", "전남": "전라남도", "경북": "경상북도", "경남": "경상남도",
                    "전북": "전북", "강원": "강원", "제주": "제주"}


def _nospace(s: str) -> str:
    return (s or "").replace(" ", "")


def ldong_code_for(tour: "TourApiClient", region1: str, region2: str) -> Optional[tuple[str, Optional[str]]]:
    """카카오 주소의 시·도(region1)·시·군·구(region2) 이름 → (시·도 코드, 시·군·구 코드). 못 찾으면 None.
    법정동 코드 목록(ldongCode2)은 디스크 캐시되므로 처음 한 번만 부른다."""
    if not region1:
        return None
    keys = {region1, PROVINCE_ALIASES.get(region1, region1)}
    provinces = [p for p in tour.ldong_codes() if any(k in str(p.get("name", "")) for k in keys)]
    r2 = _nospace(region2)
    for p in provinces:
        code = str(p.get("code", ""))
        if len(code) == 5:                       # 세종(36110)처럼 시·군·구가 없는 곳
            return code[:2], code[2:]
        if not r2:
            continue
        subs = tour.ldong_codes(code)
        hits = [s for s in subs if _nospace(str(s.get("name", ""))).endswith(r2)]
        # "동구"처럼 여러 시에 같은 이름이 있으면 시·도 약칭이 이름에 든 쪽 (예: 광주광역시 동구)
        hits = [s for s in hits if region1 in str(s.get("name", ""))] or hits
        if hits:
            return code, str(hits[0].get("code"))
    return None


def tour_regions_near(center: Coord, radius_km: float, searcher: Optional[PlaceSearcher],
                      tour: "TourApiClient") -> list[tuple[str, Optional[str]]]:
    """반경 원이 걸치는 시·군·구들의 법정동 코드. 중심과 원 위 8곳을 카카오 좌표→주소로 확인한다 (응답 캐시).
    어느 하나라도 확인하지 못하면 []를 돌려 반경 검색으로 대신하게 한다."""
    import math
    if searcher is None:
        return []
    points = [center]
    r = radius_km * 0.95
    for deg in range(0, 360, 45):
        dlat = r / 111.0 * math.cos(math.radians(deg))
        dlng = r / (111.0 * math.cos(math.radians(center.lat))) * math.sin(math.radians(deg))
        points.append(Coord(round(center.lat + dlat, 4), round(center.lng + dlng, 4)))
    regions: list[tuple[str, Optional[str]]] = []
    for i, pt in enumerate(points):
        addr = searcher.reverse_geocode(pt)
        if not addr:
            if i == 0:
                return []                        # 중심 주소를 모르면 지역 방식을 쓰지 않는다
            continue                             # 바다 위 등 주소가 없는 점은 건너뛴다
        code = ldong_code_for(tour, addr.get("region1", ""), addr.get("region2", ""))
        if code is None:
            return []
        if code not in regions:
            regions.append(code)
    return regions


def tour_items_in_regions(tour: "TourApiClient", regions: list[tuple[str, Optional[str]]],
                          content_type: str) -> list[dict]:
    """여러 시·군·구의 목록을 합친다. 같은 시·도 전체 목록이 이미 캐시에 통째로 있으면 API를 부르지 않고 그것을 쓴다.
    대표 사진이 없는 곳도 추천해야 하므로 '전체 항목' 목록만 다시 쓴다. 이미지 인덱스용 목록(arrange=O)은
    사진이 있는 곳만 들어 있어 쓰지 않는다 (쓰면 사진 없는 관광지·문화시설이 추천에서 빠진다)."""
    out: list[dict] = []
    seen_regn: set[str] = set()
    for regn, sg in regions:
        if regn in seen_regn:
            continue
        whole = tour.area_list(regn, None, content_type, photo_only=False, cache_only=True)
        if whole:
            out += whole
            seen_regn.add(regn)
            continue
        out += tour.area_list(regn, sg, content_type)
    return out


def same_place(a: Place, b: Place) -> bool:
    """같은 장소인지 (두 출처의 중복 제거, 기준 장소 빼기용).
    - 이름이 비슷하고 100m 안
    - 이름이 같고 500m 안: 카카오와 TourAPI는 같은 곳도 좌표가 200m쯤 다를 수 있다 (예: 경복궁, 시그니엘 서울)"""
    if a.place_id == b.place_id:
        return True
    dist = a.coord.distance_km(b.coord)
    na, nb = a.name.replace(" ", "").lower(), b.name.replace(" ", "").lower()
    if dist < 0.5 and na == nb:
        return True
    return dist < 0.1 and fuzz.partial_ratio(na, nb) >= 85


def recommend_nearby(
    base: Place,
    searcher: Optional[PlaceSearcher],
    tour: Optional[TourApiClient],
    radius_km: float = REC_DEFAULT_RADIUS_KM,
    exclude: Optional[list[Place]] = None,
) -> tuple[dict[str, Recommendation], list[str]]:
    """기준 장소 주변을 카테고리별로 추천한다.

    돌려주는 값: ({카테고리: Recommendation}, 경고 문구 목록)
    한 출처가 실패해도 다른 출처 결과는 보여준다.
    """
    exclude = exclude or []
    radius_m = int(radius_km * 1000)
    warnings: list[str] = []
    result: dict[str, Recommendation] = {}

    def safe(fn, *args):
        try:
            return fn(*args)
        except ApiError as e:
            if e.user_message not in warnings:
                warnings.append(e.user_message)
            return []

    # TourAPI: 기준 장소 주변 시·군·구 목록을 받아 거리를 직접 계산한다. 지역을 알 수 없으면 반경 검색으로 대신.
    regions: list[tuple[str, Optional[str]]] = []
    if tour is not None and hasattr(tour, "area_list"):
        try:
            regions = tour_regions_near(base.coord, radius_km, searcher, tour)
        except ApiError:
            regions = []

    for cat, (_, tour_types, kakao_codes) in REC_CATEGORY_INFO.items():
        found: list[Place] = []
        if tour is not None:
            for t in tour_types:
                items = (safe(tour_items_in_regions, tour, regions, t) if regions
                         else safe(tour.location_based, base.coord, radius_m, t))
                found += [p for p in map(_tour_item_to_place, items) if p]
        if searcher is not None:
            for code in kakao_codes:
                found += [_kakao_hit_to_place(h) for h in safe(searcher.search_category, code, base.coord, radius_m)]

        # 중복 제거 (TourAPI를 먼저 넣었으므로 사진이 있는 TourAPI 쪽이 남는다), 반경 밖·이미 목록에 있는 장소 제외
        unique: list[Place] = []
        for p in found:
            if not p.name or base.coord.distance_km(p.coord) > radius_km * 1.05:
                continue
            if same_place(p, base) or any(same_place(p, e) for e in exclude):
                continue
            dup = next((i for i, u in enumerate(unique) if same_place(p, u)), None)
            if dup is not None:
                # 같은 곳이면 TourAPI 쪽(사진·출처)을 남기되, 거리는 카카오 좌표로 잰다.
                # TourAPI는 한 단지 안 여러 곳에 같은 좌표를 쓰기도 한다 (예: 롯데뮤지엄이 롯데월드타워에서 214m로 나옴)
                if p.data_source == "kakao" and unique[dup].data_source == "tourapi":
                    unique[dup] = replace(unique[dup], coord=p.coord)
                continue
            unique.append(p)
        unique.sort(key=lambda p: base.coord.distance_km(p.coord))
        top = unique[:REC_MAX_PER_CATEGORY]
        result[cat] = Recommendation(
            base_place_id=base.place_id,
            category=cat,
            places=top,
            distances_km=[round(base.coord.distance_km(p.coord), 3) for p in top],
        )
    return result, warnings


def walk_minutes(distance_km: float, kmh: float = 4.0) -> int:
    """직선거리 × 1.3(실제 길은 돌아가므로) ÷ 도보 속도 → 분. 최소 1분."""
    return max(1, round(distance_km * 1.3 / kmh * 60))
