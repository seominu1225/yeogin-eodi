"""주변 추천 테스트 (TourAPI·카카오 모두 가짜)."""
import pytest

from core.cache import DiskCache
from core.errors import ApiError
from core.models import Coord, Place, SearchHit
from recommend import nearby
from recommend.nearby import TourApiClient, recommend_nearby, walk_minutes
from tests.fakes import FakeSearcher

BASE = Place("photo:p1", "롯데월드타워", Coord(37.5126, 127.1025), source="photo")


def kakao_hit(name, dlat, code, cat="음식점 > 한식 > 냉면", pid=None):
    return SearchHit(name, Coord(37.5126 + dlat, 127.1025), "서울 송파구", category=cat,
                     category_code=code, place_id=pid or f"kakao:{name}")


class FakeTour:
    def __init__(self, by_type=None, error=None):
        self.by_type = by_type or {}
        self.error = error

    def location_based(self, center, radius_m, content_type, rows=10):
        if self.error:
            raise self.error
        return self.by_type.get(content_type, [])


def tour_item(title, dlat, ctype, cid):
    return {"title": title, "mapy": str(37.5126 + dlat), "mapx": "127.1025", "contenttypeid": ctype,
            "contentid": cid, "addr1": "서울 송파구", "firstimage": "http://img/1.jpg"}


def test_merge_dedupe_sort_and_limit():
    searcher = FakeSearcher(category={
        "FD6": [kakao_hit(f"식당{i}", 0.001 * i, "FD6") for i in range(1, 8)],
        "CE7": [kakao_hit("석촌호수 카페", 0.0005, "CE7", "음식점 > 카페")],
    })
    tour = FakeTour({"39": [tour_item("식당 3", 0.003, "39", "100")]})  # 카카오 '식당3'과 같은 곳
    recs, warns = recommend_nearby(BASE, searcher, tour)
    eat = recs["eat"]
    assert len(eat.places) == 5
    assert eat.places[0].name == "석촌호수 카페"                  # 가장 가까운 곳이 먼저
    assert eat.distances_km == sorted(eat.distances_km)
    names = [p.name for p in eat.places]
    assert not ("식당3" in names and "식당 3" in names)             # 중복 제거
    assert any(p.data_source == "tourapi" for p in eat.places)
    assert warns == []


def test_all_categories_present_even_if_empty():
    recs, _ = recommend_nearby(BASE, FakeSearcher(), FakeTour())
    assert set(recs) == {"see", "play", "eat", "stay"}
    assert all(r.places == [] for r in recs.values())


def test_exclude_existing_and_base_and_far():
    existing = Place("recommend:x", "식당1", Coord(37.5136, 127.1025))
    searcher = FakeSearcher(category={"FD6": [
        kakao_hit("식당1", 0.001, "FD6"),
        kakao_hit("롯데월드타워", 0.0, "FD6"),          # 기준 장소 자체
        kakao_hit("먼 식당", 0.05, "FD6"),               # 약 5.5km, 반경 밖
        kakao_hit("식당2", 0.002, "FD6"),
    ]})
    recs, _ = recommend_nearby(BASE, searcher, None, exclude=[existing])
    assert [p.name for p in recs["eat"].places] == ["식당2"]


def test_one_source_failing_keeps_other_and_warns():
    searcher = FakeSearcher(category={"AT4": [kakao_hit("석촌호수", 0.002, "AT4", "여행 > 관광,명소 > 호수")]})
    tour = FakeTour(error=ApiError("no_key", "한국관광공사 TourAPI"))
    recs, warns = recommend_nearby(BASE, searcher, tour)
    assert recs["see"].places[0].name == "석촌호수"
    assert recs["see"].places[0].category == "관광,명소 · 호수"
    assert len(warns) == 1 and "TourAPI" in warns[0]


def test_walk_minutes():
    assert walk_minutes(1.0) == 20  # 1km × 1.3 ÷ 4km/h = 19.5분
    assert walk_minutes(0.0) == 1


class FakeResp:
    def __init__(self, status, data=None, text=""):
        self.status_code, self._data, self.text = status, data, text or str(data)

    def json(self):
        if self._data is None:
            raise ValueError
        return self._data


def test_tour_client_parses_single_item_and_empty(tmp_path, monkeypatch):
    client = TourApiClient("abc%2Bdef", cache=DiskCache(tmp_path))
    assert client.service_key == "abc+def"  # Encoding 키를 넣어도 풀어서 쓴다
    single = {"response": {"header": {"resultCode": "0000"}, "body": {"items": {"item": tour_item("석촌호수", 0, "12", "1")}}}}
    sent = {}

    def fake_get(url, params, timeout):
        sent.update(url=url, params=params)
        return FakeResp(200, single)

    monkeypatch.setattr(nearby.requests, "get", fake_get)
    items = client.location_based(Coord(37.5, 127.1), 1000, "12")
    assert sent["url"].endswith("/locationBasedList2")
    assert sent["params"]["serviceKey"] == "abc+def" and sent["params"]["_type"] == "json"
    assert len(items) == 1 and items[0]["title"] == "석촌호수"

    empty = {"response": {"header": {"resultCode": "0000"}, "body": {"items": "", "totalCount": 0}}}
    monkeypatch.setattr(nearby.requests, "get", lambda url, params, timeout: FakeResp(200, empty))
    assert client.location_based(Coord(37.5, 127.1), 1000, "39") == []


def test_tour_client_xml_key_error(tmp_path, monkeypatch):
    xml = "<OpenAPI_ServiceResponse><returnAuthMsg>SERVICE_KEY_IS_NOT_REGISTERED_ERROR</returnAuthMsg></OpenAPI_ServiceResponse>"
    monkeypatch.setattr(nearby.requests, "get", lambda url, params, timeout: FakeResp(200, None, xml))
    with pytest.raises(ApiError) as e:
        TourApiClient("k", cache=DiskCache(tmp_path)).location_based(Coord(37.5, 127.1), 1000, "12")
    assert e.value.kind == "invalid_key"


def test_location_based_all_pages_until_total(tmp_path, monkeypatch):
    # (확장) 대표 사진 모으기: totalCount만큼 페이지를 넘기며 받는다
    from core.cache import DiskCache
    from recommend import nearby as nb

    pages = []

    class R:
        status_code, text = 200, "ok"

        def __init__(self, page):
            self.page = page

        def json(self):
            n = 100 if self.page < 3 else 30
            items = [{"contentid": f"{self.page}-{i}"} for i in range(n)]
            return {"response": {"header": {"resultCode": "0000"},
                                 "body": {"totalCount": 230, "items": {"item": items}}}}

    def fake_get(url, params, timeout):
        pages.append(params["pageNo"])
        return R(params["pageNo"])

    monkeypatch.setattr(nb.requests, "get", fake_get)
    client = nb.TourApiClient(service_key="k", cache=DiskCache(tmp_path))
    items = client.location_based_all(nb.Coord(37.5, 127.0), 20000, "12", page_size=100)
    assert len(items) == 230 and pages == [1, 2, 3]
    again = nb.TourApiClient(service_key="k", cache=DiskCache(tmp_path)).location_based_all(nb.Coord(37.5, 127.0), 20000, "12")
    assert len(again) == 230 and pages == [1, 2, 3]          # 두 번째는 캐시 (총 건수도 캐시)
