"""KakaoPlaceSearcher 테스트. 실제 카카오 API는 부르지 않고 requests.get을 가짜로 바꾼다."""
import pytest
import requests

from core.cache import DiskCache
from core.errors import ApiError
from core.models import Coord
from locate import place_search
from locate.place_search import KakaoPlaceSearcher


class FakeResponse:
    def __init__(self, status, data):
        self.status_code = status
        self._data = data

    def json(self):
        return self._data


KEYWORD_RESPONSE = {
    "meta": {"total_count": 1, "pageable_count": 1, "is_end": True},
    "documents": [
        {
            "id": "123", "place_name": "롯데월드 어드벤처", "category_name": "여행 > 관광,명소 > 테마파크",
            "category_group_code": "AT4", "category_group_name": "관광명소", "phone": "1661-2000",
            "address_name": "서울 송파구 잠실동 40-1", "road_address_name": "서울 송파구 올림픽로 240",
            "x": "127.098", "y": "37.511", "place_url": "http://place.map.kakao.com/123", "distance": "120",
        }
    ],
}


@pytest.fixture
def searcher(tmp_path):
    return KakaoPlaceSearcher(api_key="test-key", cache=DiskCache(tmp_path))


def test_keyword_search_parses_and_sends_params(searcher, monkeypatch):
    sent = {}

    def fake_get(url, headers, params, timeout):
        sent.update(url=url, headers=headers, params=params)
        return FakeResponse(200, KEYWORD_RESPONSE)

    monkeypatch.setattr(place_search.requests, "get", fake_get)
    hits = searcher.search_keyword("롯데월드", center=Coord(37.5, 127.1), radius_m=50000)
    assert sent["url"].endswith("/search/keyword.json")
    assert sent["headers"]["Authorization"] == "KakaoAK test-key"
    assert sent["params"]["radius"] == 20000          # 최대 20km로 잘림
    assert sent["params"]["x"].startswith("127.1")    # x = 경도
    hit = hits[0]
    assert hit.name == "롯데월드 어드벤처"
    assert hit.coord == Coord(37.511, 127.098)
    assert hit.category_code == "AT4" and hit.distance_m == 120


def test_second_call_uses_cache(searcher, monkeypatch):
    calls = []

    def fake_get(*a, **k):
        calls.append(1)
        return FakeResponse(200, KEYWORD_RESPONSE)

    monkeypatch.setattr(place_search.requests, "get", fake_get)
    searcher.search_keyword("롯데월드")
    searcher.search_keyword("롯데월드")
    assert len(calls) == 1


@pytest.mark.parametrize(
    "status,code,kind",
    [(401, -401, "invalid_key"), (400, -10, "quota"), (403, -3, "invalid_key"), (500, -1, "unknown")],
)
def test_error_classification(searcher, monkeypatch, status, code, kind):
    monkeypatch.setattr(place_search.requests, "get", lambda *a, **k: FakeResponse(status, {"code": code, "msg": "x"}))
    with pytest.raises(ApiError) as e:
        searcher.search_keyword("아무거나")
    assert e.value.kind == kind


def test_network_error(searcher, monkeypatch):
    def boom(*a, **k):
        raise requests.ConnectionError("no internet")

    monkeypatch.setattr(place_search.requests, "get", boom)
    with pytest.raises(ApiError) as e:
        searcher.search_keyword("아무거나")
    assert e.value.kind == "network"


def test_missing_key(tmp_path):
    s = KakaoPlaceSearcher(api_key="", cache=DiskCache(tmp_path))
    with pytest.raises(ApiError) as e:
        s.search_keyword("롯데월드")
    assert e.value.kind == "no_key"


def test_reverse_geocode_without_road_address(searcher, monkeypatch):
    data = {"meta": {"total_count": 1}, "documents": [{
        "address": {"address_name": "서울 송파구 신천동 29", "region_1depth_name": "서울",
                    "region_2depth_name": "송파구", "region_3depth_name": "신천동"},
        "road_address": None,
    }]}
    monkeypatch.setattr(place_search.requests, "get", lambda *a, **k: FakeResponse(200, data))
    info = searcher.reverse_geocode(Coord(37.5126, 127.1025))
    assert info["address"] == "서울 송파구 신천동 29"
    assert info["road_address"] == "" and info["region2"] == "송파구"


def test_search_region(searcher, monkeypatch):
    region = {"documents": [{"address_type": "REGION", "x": "129.16", "y": "35.16",
                             "address_name": "부산 해운대구",
                             "address": {"region_1depth_name": "부산", "region_2depth_name": "해운대구",
                                         "region_3depth_name": ""}}]}
    monkeypatch.setattr(place_search.requests, "get", lambda *a, **k: FakeResponse(200, region))
    center, depth = searcher.search_region("해운대구")
    assert depth == 2 and center.lat == pytest.approx(35.16)


def test_search_region_rejects_partial_region_match(searcher, monkeypatch):
    # "부산 감천문화마을"은 장소 이름이 섞여 있으므로 지역명이 아니다
    region = {"documents": [{"address_type": "REGION", "x": "129.07", "y": "35.17",
                             "address_name": "부산", "address": {"region_1depth_name": "부산"}}]}
    monkeypatch.setattr(place_search.requests, "get", lambda *a, **k: FakeResponse(200, region))
    assert searcher.search_region("부산 감천문화마을") is None


def test_search_region_not_region(searcher, monkeypatch):
    road = {"documents": [{"address_type": "ROAD_ADDR", "x": "1", "y": "1", "address": {}}]}
    monkeypatch.setattr(place_search.requests, "get", lambda *a, **k: FakeResponse(200, road))
    assert searcher.search_region("올림픽로 240") is None


def test_offline_mode_uses_cache_only(tmp_path, monkeypatch):
    cache = DiskCache(tmp_path)
    online = KakaoPlaceSearcher(api_key="k", cache=cache)
    monkeypatch.setattr(place_search.requests, "get", lambda *a, **k: FakeResponse(200, KEYWORD_RESPONSE))
    online.search_keyword("롯데월드")                       # 캐시에 저장됨

    def no_network(*a, **k):
        raise AssertionError("데모 모드에서 API를 부르면 안 된다")

    monkeypatch.setattr(place_search.requests, "get", no_network)
    offline = KakaoPlaceSearcher(api_key="", cache=DiskCache(tmp_path, read_only=True), offline=True)
    assert offline.search_keyword("롯데월드")[0].name == "롯데월드 어드벤처"
    with pytest.raises(ApiError) as e:
        offline.search_keyword("캐시에 없는 검색어")
    assert e.value.kind == "offline"
