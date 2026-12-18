"""이동 정보 테스트. ODsay·카카오모빌리티는 절대 실제로 부르지 않는다 (requests.get을 가짜로)."""
from datetime import date

import pytest

from core.cache import DiskCache
from core.errors import ApiError
from core.models import Coord, Place
from travel import travel as tv
from travel.travel import (EstimateProvider, KakaoCarProvider, OdsayTransitProvider, OdsayUsage, TravelPlanner,
                           summarize_odsay_path)

TOWER = Place("a", "롯데월드타워", Coord(37.5126, 127.1025))
MALL = Place("b", "롯데월드몰", Coord(37.5134, 127.1040))           # 약 0.15km
PALACE = Place("c", "경복궁", Coord(37.5796, 126.9770))             # 약 13km


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("테스트에서 실제 API를 부르면 안 된다")

    monkeypatch.setattr(tv.requests, "get", boom)


class Resp:
    def __init__(self, status, data):
        self.status_code, self._data = status, data

    def json(self):
        return self._data


ODSAY_OK = {"result": {"path": [
    {"pathType": 1, "info": {"totalTime": 45, "payment": 1500, "busTransitCount": 0, "subwayTransitCount": 2,
                             "totalDistance": 15000, "totalWalk": 600},
     "subPath": [{"trafficType": 3, "sectionTime": 5},
                 {"trafficType": 1, "sectionTime": 20, "lane": [{"name": "수도권 2호선"}], "startName": "잠실", "endName": "을지로3가"},
                 {"trafficType": 1, "sectionTime": 12, "lane": [{"name": "수도권 3호선"}], "startName": "을지로3가", "endName": "경복궁"},
                 {"trafficType": 3, "sectionTime": 8}]},
    {"pathType": 2, "info": {"totalTime": 60, "payment": 1500, "busTransitCount": 1, "subwayTransitCount": 0,
                             "totalDistance": 14000}, "subPath": []},
]}}
KAKAO_OK = {"trans_id": "x", "routes": [{"result_code": 0, "result_msg": "길찾기 성공",
                                         "summary": {"distance": 16500, "duration": 2400, "fare": {"taxi": 18000, "toll": 0}}}]}


def test_estimate_values():
    leg = EstimateProvider("walk").get_leg(TOWER, PALACE)
    straight = TOWER.coord.distance_km(PALACE.coord)
    assert leg.distance_km == pytest.approx(straight * 1.3, abs=0.01)
    assert leg.duration_min == pytest.approx(straight * 1.3 / 4 * 60, abs=1)
    assert leg.estimated


def test_odsay_summary_text():
    assert summarize_odsay_path(ODSAY_OK["result"]["path"][0]) == \
        "도보 5분 → 수도권 2호선 잠실→을지로3가 → 수도권 3호선 을지로3가→경복궁 → 도보 8분"


def test_odsay_transfer_walk_and_bus_label():
    # 실제 응답(2026-11-26) 모양: 두 노선 사이 걷기는 거리 0m로 오고, 버스는 lane[].busNo
    transfer = {"subPath": [
        {"trafficType": 3, "sectionTime": 3},
        {"trafficType": 1, "sectionTime": 24, "lane": [{"name": "수도권 2호선"}], "startName": "잠실", "endName": "을지로3가"},
        {"trafficType": 3, "sectionTime": 3, "distance": 0},
        {"trafficType": 2, "sectionTime": 10, "lane": [{"busNo": "01A"}], "startName": "북창동", "endName": "영추문"},
        {"trafficType": 3, "sectionTime": 8}]}
    expected = "도보 3분 → 수도권 2호선 잠실→을지로3가 → 환승 도보 3분 → 01A번 버스 북창동→영추문 → 도보 8분"
    assert summarize_odsay_path(transfer) == expected


def test_odsay_parses_fastest_path_and_caches(tmp_path, monkeypatch):
    calls = []

    def fake_get(url, params, timeout):
        calls.append(params)
        return Resp(200, ODSAY_OK)

    monkeypatch.setattr(tv.requests, "get", fake_get)
    usage = OdsayUsage(tmp_path / "usage")
    p = OdsayTransitProvider("a/b+c", DiskCache(tmp_path), usage)
    leg = p.get_leg(TOWER, PALACE)
    assert leg.duration_min == 45 and leg.fare_won == 1500 and leg.transfers == 1
    assert calls[0]["apiKey"] == "a/b+c"            # 키는 params로 (requests가 인코딩)
    assert calls[0]["SX"].startswith("127.10")      # SX = 경도
    p.get_leg(TOWER, PALACE)                        # 두 번째는 디스크 캐시
    assert len(calls) == 1 and usage.used() == 1


def test_odsay_cache_survives_new_day(tmp_path, monkeypatch):
    monkeypatch.setattr(tv.requests, "get", lambda url, params, timeout: Resp(200, ODSAY_OK))
    OdsayTransitProvider("k", DiskCache(tmp_path), OdsayUsage(tmp_path / "u", today=date(2026, 11, 1))).get_leg(TOWER, PALACE)
    monkeypatch.setattr(tv.requests, "get", lambda *a, **k: (_ for _ in ()).throw(AssertionError("다시 부름")))
    tomorrow = OdsayUsage(tmp_path / "u", today=date(2026, 11, 2))
    leg = OdsayTransitProvider("k", DiskCache(tmp_path), tomorrow).get_leg(TOWER, PALACE)
    assert leg.duration_min == 45 and tomorrow.used() == 0


def test_odsay_stops_near_limit(tmp_path):
    usage = OdsayUsage(tmp_path, limit=30, margin=2)
    for _ in range(28):
        usage.record()
    assert usage.remaining() == 2 and not usage.can_call()
    with pytest.raises(ApiError) as e:
        OdsayTransitProvider("k", DiskCache(tmp_path), usage).get_leg(TOWER, PALACE)
    assert e.value.kind == "daily_limit" and "데모 모드" in e.value.user_message


@pytest.mark.parametrize("err,kind", [
    ([{"code": "500", "message": "[ApiKeyAuthFailed] ApiKey authentication failed."}], "key_or_ip"),
    ({"code": "-99", "msg": "검색결과가 없습니다."}, "unknown"),
])
def test_odsay_errors(tmp_path, monkeypatch, err, kind):
    monkeypatch.setattr(tv.requests, "get", lambda url, params, timeout: Resp(200, {"error": err}))
    with pytest.raises(ApiError) as e:
        OdsayTransitProvider("k", DiskCache(tmp_path), OdsayUsage(tmp_path / "u")).get_leg(TOWER, PALACE)
    assert e.value.kind == kind


def test_kakao_car(tmp_path, monkeypatch):
    sent = {}

    def fake_get(url, headers, params, timeout):
        sent.update(headers=headers, params=params)
        return Resp(200, KAKAO_OK)

    monkeypatch.setattr(tv.requests, "get", fake_get)
    leg = KakaoCarProvider("key", DiskCache(tmp_path)).get_leg(TOWER, PALACE)
    assert sent["headers"]["Authorization"] == "KakaoAK key"
    assert sent["params"]["origin"].startswith("127.10")
    assert leg.distance_km == 16.5 and leg.duration_min == 40
    assert leg.extra == {"toll": 0, "taxi": 18000} and not leg.estimated


def test_kakao_car_invalid_key(tmp_path, monkeypatch):
    monkeypatch.setattr(tv.requests, "get", lambda *a, **k: Resp(401, {"code": -401, "msg": "invalid"}))
    with pytest.raises(ApiError) as e:
        KakaoCarProvider("bad", DiskCache(tmp_path)).get_leg(TOWER, PALACE)
    assert e.value.kind == "invalid_key"


class CountingProvider(tv.TravelProvider):
    def __init__(self, mode, minutes, fail=None):
        self.mode, self.minutes, self.fail, self.calls = mode, minutes, fail, 0

    def get_leg(self, a, b):
        self.calls += 1
        if self.fail:
            raise self.fail
        return tv.TravelLeg(a.place_id, b.place_id, self.mode, 10, self.minutes)


def test_near_segment_only_walk_and_no_api_calls():
    transit, car = CountingProvider("transit", 5), CountingProvider("car", 3)
    planner = TravelPlanner({"transit": transit, "car": car})
    res = planner.segment(TOWER, MALL, ["transit", "car"])  # 도보가 꺼져 있어도
    assert res.near and [l.mode for l in res.legs] == ["walk"] and res.recommended == "walk"
    assert transit.calls == 0 and car.calls == 0


def test_far_segment_compares_and_recommends_fastest():
    planner = TravelPlanner({"transit": CountingProvider("transit", 45), "car": CountingProvider("car", 40)})
    res = planner.segment(TOWER, PALACE, ["walk", "transit", "car"])
    assert [l.mode for l in res.legs] == ["walk", "transit", "car"]
    assert res.recommended == "car" and not res.near


def test_only_enabled_modes_and_cache_reuse():
    transit, car = CountingProvider("transit", 45), CountingProvider("car", 40)
    planner = TravelPlanner({"transit": transit, "car": car})
    cache = {}
    planner.segment(TOWER, PALACE, ["transit"], cache)
    res = planner.segment(TOWER, PALACE, ["transit", "car"], cache)  # 자동차를 새로 켬
    assert transit.calls == 1 and car.calls == 1                     # 대중교통은 캐시
    assert [l.mode for l in res.legs] == ["transit", "car"]


def test_api_failure_falls_back_to_estimate_with_warning():
    planner = TravelPlanner({"transit": CountingProvider("transit", 0, ApiError("no_key", "ODsay"))})
    res = planner.segment(TOWER, PALACE, ["transit"])
    assert res.legs[0].estimated and res.legs[0].mode == "transit"
    assert any("ODsay" in w for w in res.warnings)


def test_odsay_real_error_format_too_close(tmp_path, monkeypatch):
    # 실제 응답(2026-11-26): {"error": {"msg": "출, 도착지가 700m이내입니다.", "code": "-98"}}
    err = {"error": {"msg": "출, 도착지가 700m이내입니다.", "code": "-98"}}
    monkeypatch.setattr(tv.requests, "get", lambda url, params, timeout: Resp(200, err))
    planner = TravelPlanner({"transit": OdsayTransitProvider("k", DiskCache(tmp_path), OdsayUsage(tmp_path / "u"))})
    # 1km 이상으로 보이는 구간에서 -98이 와도(좌표 오차 등) 추정값으로 대신하고 멈추지 않는다
    res = planner._fetch(TOWER, PALACE, "transit", [])
    assert res.estimated
