"""테스트용 가짜 장소 검색 엔진과 OCR 엔진. 외부 API를 전혀 부르지 않는다."""
from __future__ import annotations

from core.models import Coord, SearchHit
from locate.ocr import OcrEngine, RawOcr
from locate.place_search import PlaceSearcher

# 잠실 데모 장소 (좌표는 대략값)
LOTTE_WORLD = SearchHit("롯데월드 어드벤처", Coord(37.5111, 127.0982), "서울 송파구 잠실동 40-1",
                        "서울 송파구 올림픽로 240", "여행 > 관광,명소 > 테마파크", "AT4", "kakao:1")
LOTTE_MALL = SearchHit("롯데월드몰", Coord(37.5134, 127.1040), "서울 송파구 신천동 29",
                       "서울 송파구 올림픽로 300", "가정,생활 > 쇼핑몰", "", "kakao:2")
LOTTE_TOWER = SearchHit("롯데월드타워", Coord(37.5126, 127.1025), "서울 송파구 신천동 29",
                        "서울 송파구 올림픽로 300", "여행 > 관광,명소 > 전망대", "AT4", "kakao:3")
GAMCHEON = SearchHit("감천문화마을", Coord(35.0975, 129.0106), "부산 사하구 감천동 10-13",
                     "부산 사하구 감내2로 203", "여행 > 관광,명소 > 문화마을", "AT4", "kakao:4")
GAMCHEON_CAFE = SearchHit("감천문화마을 카페", Coord(37.40, 127.10), "경기 성남시 분당구 1",
                          "", "음식점 > 카페", "CE7", "kakao:5")


class FakeSearcher(PlaceSearcher):
    def __init__(self, keyword=None, regions=None, category=None, reverse=None):
        self.keyword = keyword or {}     # 검색어 → SearchHit 목록
        self.regions = regions or {}     # 지역명 → (Coord, depth)
        self.category = category or {}   # 카테고리 코드 → SearchHit 목록
        self.reverse = reverse
        self.calls: list[tuple] = []

    def search_keyword(self, query, center=None, radius_m=None, size=5, category_code=""):
        self.calls.append(("keyword", query, center, radius_m))
        hits = self.keyword.get(query, [])
        if center is not None and radius_m:
            hits = [h for h in hits if center.distance_km(h.coord) * 1000 <= radius_m]
        return hits[:size]

    def search_category(self, category_code, center, radius_m, size=15):
        self.calls.append(("category", category_code, center, radius_m))
        return self.category.get(category_code, [])[:size]

    def reverse_geocode(self, coord):
        self.calls.append(("reverse", coord))
        return self.reverse

    def search_region(self, query):
        self.calls.append(("region", query))
        return self.regions.get(query)


class FakeOcr(OcrEngine):
    name = "fake"

    def __init__(self, raws: list[RawOcr]):
        self.raws = raws
        self.count = 0

    def read(self, img):
        self.count += 1
        return self.raws
