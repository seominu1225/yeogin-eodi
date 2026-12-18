"""장소 검색.

PlaceSearcher는 "장소 검색 엔진이 해야 할 일"만 정한 인터페이스다.
지금은 KakaoPlaceSearcher(국내)만 있지만, 해외를 지원하려면
같은 메서드를 가진 다른 구현(예: Google Places)을 만들어 갈아 끼우면 된다.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Optional

import requests

from core.cache import DiskCache
from core.config import KAKAO_LOCAL_BASE, KAKAO_MAX_RADIUS_M, KAKAO_MAX_SIZE, get_key
from core.errors import ApiError
from core.usage import spend
from core.models import Coord, SearchHit


class PlaceSearcher(ABC):
    """장소 검색 엔진 인터페이스."""

    @abstractmethod
    def search_keyword(
        self,
        query: str,
        center: Optional[Coord] = None,
        radius_m: Optional[int] = None,
        size: int = 5,
        category_code: str = "",
    ) -> list[SearchHit]:
        """키워드로 장소 검색. center·radius_m을 주면 그 범위 안에서만 찾는다."""

    @abstractmethod
    def search_category(
        self, category_code: str, center: Coord, radius_m: int, size: int = 15
    ) -> list[SearchHit]:
        """좌표 주변의 특정 카테고리 장소를 가까운 순으로 검색."""

    @abstractmethod
    def reverse_geocode(self, coord: Coord) -> Optional[dict]:
        """좌표 → 주소. {"address", "road_address", "building_name", "region1", "region2", "region3"}"""

    @abstractmethod
    def search_region(self, query: str) -> Optional[tuple[Coord, int]]:
        """지역 이름(예: "해운대구", "성수동")이면 (중심 좌표, 행정 단계 1~3)을, 아니면 None."""


class KakaoPlaceSearcher(PlaceSearcher):
    """카카오 로컬 API 구현. 모든 응답은 디스크 캐시에 저장해 같은 요청을 다시 보내지 않는다."""

    API_NAME = "카카오 로컬"

    def __init__(self, api_key: Optional[str] = None, cache: Optional[DiskCache] = None, timeout: float = 8.0,
                 offline: bool = False):
        self.api_key = api_key if api_key is not None else get_key("KAKAO_REST_API_KEY")
        self.cache = cache or DiskCache()
        self.timeout = timeout
        self.offline = offline  # 데모 모드: 캐시에 있는 응답만 쓰고 API는 부르지 않는다

    # ---------- 공통 요청 ----------
    def _get(self, path: str, params: dict) -> dict:
        """GET 요청 + 캐시 + 오류 분류."""
        namespace = "kakao_local"
        cache_params = {"path": path, **params}  # 캐시 키에는 API 키를 넣지 않는다
        cached = self.cache.get(namespace, cache_params)
        if cached is not None:
            return cached
        if self.offline:
            raise ApiError("offline", self.API_NAME)
        if not self.api_key:
            raise ApiError("no_key", self.API_NAME, "KAKAO_REST_API_KEY")
        spend("kakao_local", self.API_NAME)  # 공개 사이트 하루 한도 (넘으면 안내 문구)
        try:
            res = requests.get(
                f"{KAKAO_LOCAL_BASE}/{path}",
                headers={"Authorization": f"KakaoAK {self.api_key}"},
                params=params,
                timeout=self.timeout,
            )
        except requests.RequestException as e:
            raise ApiError("network", self.API_NAME, str(e)) from e
        if res.status_code != 200:
            raise self._classify_error(res)
        data = res.json()
        self.cache.set(namespace, cache_params, data)
        return data

    def _classify_error(self, res: requests.Response) -> ApiError:
        """카카오 오류 코드(공식 문서)를 우리 오류 종류로 바꾼다.
        -401(401): 키 오류, -10(400): 쿼터 초과, -3/-5(403): 권한·앱 설정 문제"""
        try:
            code = int(res.json().get("code", 0))
        except (ValueError, AttributeError):
            code = 0
        if res.status_code == 401 or code == -401:
            kind = "invalid_key"
        elif code == -10 or res.status_code == 429:
            kind = "quota"
        elif res.status_code == 403 or code in (-3, -5):
            kind = "invalid_key"  # 앱에서 API가 꺼져 있는 경우도 키 설정 문제로 안내
        else:
            kind = "unknown"
        return ApiError(kind, self.API_NAME, f"HTTP {res.status_code}, code {code}")

    @staticmethod
    def _to_hit(doc: dict) -> SearchHit:
        dist = doc.get("distance")
        return SearchHit(
            name=doc.get("place_name", ""),
            coord=Coord(float(doc["y"]), float(doc["x"])),  # 카카오: y=위도, x=경도
            address=doc.get("address_name", ""),
            road_address=doc.get("road_address_name", ""),
            category=doc.get("category_name", ""),
            category_code=doc.get("category_group_code", ""),
            place_id=f"kakao:{doc.get('id', '')}",
            place_url=doc.get("place_url", ""),
            phone=doc.get("phone", ""),
            distance_m=float(dist) if dist not in (None, "") else None,
        )

    # ---------- 인터페이스 구현 ----------
    def search_keyword(self, query, center=None, radius_m=None, size=5, category_code=""):
        query = query.strip()
        if not query:
            return []
        params: dict = {"query": query, "size": max(1, min(size, KAKAO_MAX_SIZE))}
        if center is not None:
            params["x"] = f"{center.lng:.6f}"
            params["y"] = f"{center.lat:.6f}"
            if radius_m:
                params["radius"] = int(min(radius_m, KAKAO_MAX_RADIUS_M))
        if category_code:
            params["category_group_code"] = category_code
        data = self._get("search/keyword.json", params)
        return [self._to_hit(d) for d in data.get("documents", [])]

    def search_category(self, category_code, center, radius_m, size=15):
        params = {
            "category_group_code": category_code,
            "x": f"{center.lng:.6f}",
            "y": f"{center.lat:.6f}",
            "radius": int(min(radius_m, KAKAO_MAX_RADIUS_M)),
            "sort": "distance",
            "size": max(1, min(size, KAKAO_MAX_SIZE)),
        }
        data = self._get("search/category.json", params)
        return [self._to_hit(d) for d in data.get("documents", [])]

    def reverse_geocode(self, coord):
        data = self._get("geo/coord2address.json", {"x": f"{coord.lng:.6f}", "y": f"{coord.lat:.6f}"})
        docs = data.get("documents") or []
        if not docs:
            return None
        addr = docs[0].get("address") or {}
        road = docs[0].get("road_address") or {}  # 도로명 주소는 없을 수 있다
        return {
            "address": addr.get("address_name", ""),
            "road_address": road.get("address_name", ""),
            "building_name": road.get("building_name", ""),
            "region1": addr.get("region_1depth_name", ""),
            "region2": addr.get("region_2depth_name", ""),
            "region3": addr.get("region_3depth_name", ""),
        }

    def search_region(self, query):
        query = query.strip()
        if not query:
            return None
        data = self._get("search/address.json", {"query": query, "size": 1})
        docs = data.get("documents") or []
        # address_type이 REGION이면 "지역명"(번지 없는 주소)이다
        if not docs or docs[0].get("address_type") != "REGION":
            return None
        doc = docs[0]
        addr = doc.get("address") or {}
        # "부산 감천문화마을"을 검색하면 "부산"만 지역으로 잡힐 수 있으므로,
        # 입력의 모든 단어가 지역 이름에 들어 있을 때만 지역명으로 인정한다.
        # (예: "해운대" → "부산 해운대구"의 "해운대구"로 시작하므로 인정)
        region_words = (doc.get("address_name") or "").split()
        if not region_words or not all(
            any(rw.startswith(qw) for rw in region_words) for qw in query.split()
        ):
            return None
        depth = 3 if addr.get("region_3depth_name") else 2 if addr.get("region_2depth_name") else 1
        return Coord(float(doc["y"]), float(doc["x"])), depth
