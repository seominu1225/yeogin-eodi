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


# --- TourAPI 지역 목록 방식 (반경 검색이 빠뜨리는 곳 보완) ----------------------------

class AreaTour:
    """지역 목록 방식을 쓰는 가짜 TourAPI. 반경 검색(location_based)은 일부러 비워 둔다."""

    def __init__(self, by_region=None, whole=None):
        self.by_region = by_region or {}   # (regn, sg, type) → items
        self.whole = whole or {}           # (regn, type) → 사진 있는 곳 전체 목록 (이미 캐시된 것)
        self.fetched = []

    def ldong_codes(self, regn=None):
        if regn is None:
            return [{"code": "11", "name": "서울특별시"}, {"code": "36110", "name": "세종특별자치시"},
                    {"code": "12", "name": "전남광주통합특별시"}, {"code": "43", "name": "충청북도"}]
        return {"11": [{"code": "110", "name": "종로구"}, {"code": "710", "name": "송파구"},
                       {"code": "740", "name": "강동구"}],
                "12": [{"code": "110", "name": "광주광역시 동구"}, {"code": "880", "name": "여수시"}],
                "43": [{"code": "111", "name": "청주시 상당구"}]}.get(regn, [])

    def area_list(self, regn, sg, ctype, photo_only=False, cache_only=False, **kw):
        if cache_only:
            return self.whole.get((regn, ctype, photo_only))
        self.fetched.append((regn, sg, ctype))
        return self.by_region.get((regn, sg, ctype), [])

    def location_based(self, *a, **kw):
        raise AssertionError("지역을 알면 반경 검색을 쓰지 않는다")


def geo(region2_by_lng=None, region2="송파구"):
    """좌표 → 주소 가짜: 경도가 기준보다 동쪽이면 강동구로."""
    class S(FakeSearcher):
        def reverse_geocode(self, coord):
            self.calls.append(("reverse", coord))
            r2 = "강동구" if region2_by_lng and coord.lng > region2_by_lng else region2
            return {"region1": "서울", "region2": r2}
    return S()


def test_ldong_code_for_names():
    t = AreaTour()
    assert nearby.ldong_code_for(t, "서울", "종로구") == ("11", "110")
    assert nearby.ldong_code_for(t, "세종특별자치시", "") == ("36", "110")
    assert nearby.ldong_code_for(t, "광주", "동구") == ("12", "110")
    assert nearby.ldong_code_for(t, "충북", "청주시 상당구") == ("43", "111")
    assert nearby.ldong_code_for(t, "서울", "없는구") is None


def test_region_list_filters_by_distance_and_finds_items_radius_search_missed():
    t = AreaTour(by_region={("11", "710", "12"): [tour_item("석촌호수", 0.002, "12", "1"),
                                                  tour_item("먼 관광지", 0.05, "12", "2")],
                            ("11", "710", "39"): [tour_item("송파 식당", 0.004, "39", "3")]})
    recs, warns = recommend_nearby(BASE, geo(), t)
    assert [p.name for p in recs["see"].places] == ["석촌호수"]     # 반경 밖은 거리 계산으로 걸러진다
    assert [p.name for p in recs["eat"].places] == ["송파 식당"]
    assert {f[:2] for f in t.fetched} == {("11", "710")} and warns == []


def test_neighbor_district_included_when_circle_crosses_border():
    t = AreaTour(by_region={("11", "740", "39"): [tour_item("강동 식당", 0.0, "39", "9")]})
    t.by_region[("11", "740", "39")][0]["mapx"] = "127.1100"          # 약 670m 동쪽 (강동구)
    recs, _ = recommend_nearby(BASE, geo(region2_by_lng=127.106), t)
    assert ("11", "740", "39") in t.fetched
    assert [p.name for p in recs["eat"].places] == ["강동 식당"]


def test_reuses_cached_whole_city_list_but_not_photo_only_one():
    # 시·도 전체 목록(모든 항목)이 캐시에 있으면 시·군·구 목록을 새로 받지 않는다
    t = AreaTour(whole={("11", "12", False): [tour_item("경복궁 같은 곳", 0.001, "12", "5")]})
    recs, _ = recommend_nearby(BASE, geo(), t)
    assert recs["see"].places[0].name == "경복궁 같은 곳"
    assert ("11", "710", "12") not in t.fetched and ("11", "710", "39") in t.fetched
    # 이미지 인덱스용(사진 있는 곳만) 목록은 쓰지 않는다 — 사진 없는 관광지가 빠지면 안 되므로
    no_photo = tour_item("사진 없는 관광지", 0.001, "12", "6")
    no_photo["firstimage"] = ""
    t2 = AreaTour(whole={("11", "12", True): [tour_item("사진 있는 곳", 0.002, "12", "7")]},
                  by_region={("11", "710", "12"): [no_photo]})
    recs, _ = recommend_nearby(BASE, geo(), t2)
    assert ("11", "710", "12") in t2.fetched
    assert [p.name for p in recs["see"].places] == ["사진 없는 관광지"] and recs["see"].places[0].thumbnail_url == ""


def test_falls_back_to_radius_search_when_region_unknown():
    class NoAddr(FakeSearcher):
        def reverse_geocode(self, coord):
            return None
    tour = FakeTour({"12": [tour_item("석촌호수", 0.002, "12", "1")]})
    tour.ldong_codes = lambda regn=None: []
    tour.area_list = lambda *a, **k: (_ for _ in ()).throw(AssertionError("부르면 안 됨"))
    recs, _ = recommend_nearby(BASE, NoAddr(), tour)
    assert recs["see"].places[0].name == "석촌호수"


def test_area_list_disk_cache_and_cache_only(tmp_path, monkeypatch):
    calls = []

    def fake_get(url, params, timeout):
        calls.append((url.rsplit("/", 1)[-1], params["pageNo"], params["arrange"]))
        n = 100 if params["pageNo"] == 1 else 20
        return FakeResp(200, {"response": {"header": {"resultCode": "0000"},
                                           "body": {"totalCount": 120, "items": {"item": [{"contentid": i} for i in range(n)]}}}})

    monkeypatch.setattr(nearby.requests, "get", fake_get)
    c = TourApiClient("k", cache=DiskCache(tmp_path))
    assert c.area_list("11", "110", "39", cache_only=True) is None and calls == []   # 캐시만 볼 때는 부르지 않는다
    assert len(c.area_list("11", "110", "39")) == 120 and calls == [("areaBasedList2", 1, "A"), ("areaBasedList2", 2, "A")]
    again = TourApiClient("k", cache=DiskCache(tmp_path))
    assert len(again.area_list("11", "110", "39")) == 120 and len(calls) == 2         # 같은 지역은 다시 부르지 않는다
    assert len(again.area_list("11", "110", "39", cache_only=True)) == 120


def test_same_name_within_500m_is_same_place():
    # 카카오 '경복궁'과 TourAPI '경복궁'은 좌표가 177m 달랐다 (실제 응답) → 기준 장소 자신을 추천하지 않는다
    base = Place("photo:g", "경복궁", Coord(37.5776, 126.9769), source="photo")
    t = AreaTour(by_region={("11", "710", "12"): [tour_item("경복궁", 0.0, "12", "1"), tour_item("광화문", 0.001, "12", "2")]})
    for it in t.by_region[("11", "710", "12")]:
        it["mapy"], it["mapx"] = str(37.5776 - 0.0016 + (0.0 if it["title"] == "경복궁" else 0.0)), "126.9769"
    recs, _ = recommend_nearby(base, geo(), t)
    assert [p.name for p in recs["see"].places] == ["광화문"]
    a = Place("k", "시그니엘 서울", Coord(37.5126, 127.1025))
    assert nearby.same_place(a, Place("t", "시그니엘 서울", Coord(37.5145, 127.1025)))       # 약 210m
    assert not nearby.same_place(a, Place("t2", "시그니엘 서울", Coord(37.5200, 127.1025)))  # 약 820m


def test_duplicate_keeps_tourapi_photo_but_kakao_coord():
    t = AreaTour(by_region={("11", "710", "14"): [tour_item("롯데뮤지엄", 0.0019, "14", "8")]})   # TourAPI 약 210m
    s = geo()
    s.category = {"CT1": [kakao_hit("롯데뮤지엄", 0.00004, "CT1", "문화,예술 > 미술관")]}            # 카카오 약 4m
    recs, _ = recommend_nearby(BASE, s, t)
    p = recs["see"].places[0]
    assert p.name == "롯데뮤지엄" and p.data_source == "tourapi" and p.thumbnail_url
    assert recs["see"].distances_km[0] < 0.01 and len(recs["see"].places) == 1
