"""공개 배포(Streamlit Community Cloud) 준비: 키 읽기, 하루 사용 한도, ODsay IP 제한, 메모리 캐시, 데모 안내.

외부 API는 부르지 않는다 (requests.get은 가짜로 바꾼다).
"""
from datetime import date
from pathlib import Path

import pytest
import streamlit
from PIL import Image
from streamlit.testing.v1 import AppTest

import core.config as config
import core.usage as usage_mod
import locate.place_search as ps
import travel.travel as tv
from core.cache import MemoryCache
from core.config import DAILY_LIMITS
from core.errors import ApiError
from core.models import Coord, Place
from locate.ocr import prepare_image
from locate.place_search import KakaoPlaceSearcher
from travel.travel import KakaoCarProvider, OdsayTransitProvider, OdsayUsage, TravelPlanner

REAL_FROM_SECRETS = config._from_secrets   # conftest가 바꾸기 전의 진짜 함수
TOWER = Place("t", "롯데월드타워", Coord(37.5126, 127.1025))
PALACE = Place("p", "경복궁", Coord(37.5796, 126.9770))
APP = Path(__file__).resolve().parent.parent / "app.py"


class Resp:
    def __init__(self, status, data):
        self.status_code, self._data = status, data

    def json(self):
        return self._data


# ---------- 1. 키: Streamlit Secrets → 환경변수 ----------
def test_key_from_secrets_first_then_env(monkeypatch):
    monkeypatch.setattr(streamlit, "secrets", {"KAKAO_REST_API_KEY": " secret-key "})
    assert REAL_FROM_SECRETS("KAKAO_REST_API_KEY") == "secret-key"
    monkeypatch.setattr(config, "_from_secrets", REAL_FROM_SECRETS)
    monkeypatch.setenv("KAKAO_REST_API_KEY", "env-key")
    monkeypatch.setenv("TOUR_API_KEY", "env-tour")
    assert config.get_key("KAKAO_REST_API_KEY") == "secret-key"   # Secrets가 먼저
    assert config.get_key("TOUR_API_KEY") == "env-tour"            # Secrets에 없으면 환경변수(.env)


def test_missing_secrets_file_is_not_an_error(monkeypatch):
    class NoSecrets:
        def get(self, name):
            raise FileNotFoundError("No secrets found")

    monkeypatch.setattr(streamlit, "secrets", NoSecrets())
    assert REAL_FROM_SECRETS("ODSAY_API_KEY") == ""


@pytest.mark.parametrize("flag,expected", [("1", True), ("true", True), ("0", False)])
def test_public_deploy_flag(monkeypatch, flag, expected):
    monkeypatch.setenv("PUBLIC_DEPLOY", flag)
    assert config.is_public_deploy() is expected


# ---------- 3. ODsay: 공개 사이트 IP 제한 → 추정값 + 안내, 1시간 동안 다시 부르지 않음 ----------
def test_odsay_ip_failure_falls_back_to_estimate(tmp_path, monkeypatch):
    monkeypatch.setenv("PUBLIC_DEPLOY", "1")
    calls = []

    def fake_get(url, params, timeout):
        calls.append(url)
        return Resp(200, {"error": [{"code": "500", "message": "[ApiKeyAuthFailed] ApiKey authentication failed."}]})

    monkeypatch.setattr(tv.requests, "get", fake_get)
    usage = OdsayUsage(tmp_path / "u")
    planner = TravelPlanner({"transit": OdsayTransitProvider("k", MemoryCache(), usage)})
    res = planner.segment(TOWER, PALACE, ["transit"], {})
    leg = res.legs[0]
    assert leg.estimated and leg.mode == "transit"                       # 오류 없이 추정값
    assert any("추정값" in w and "데모 모드" in w for w in res.warnings)   # 방문자용 안내 문구
    assert usage.blocked() == "key_or_ip"
    again = TravelPlanner({"transit": OdsayTransitProvider("k", MemoryCache(), usage)})
    assert again.segment(TOWER, PALACE, ["transit"], {}).legs[0].estimated
    assert len(calls) == 1                                               # 막힌 동안은 다시 부르지 않는다


def test_odsay_daily_limit_is_25(tmp_path):
    usage = OdsayUsage(tmp_path)
    assert usage.limit == DAILY_LIMITS["odsay"] == 25
    for _ in range(24):
        usage.record()
    assert usage.can_call()
    usage.record()
    assert not usage.can_call() and usage.remaining() == 0


def test_demo_providers_never_call_api(monkeypatch):
    """데모 모드(offline): 저장된 응답이 없으면 추정값. 하루 한도·IP 제한과 상관없이 동작한다."""
    monkeypatch.setenv("PUBLIC_DEPLOY", "1")
    usage_mod.enable_daily_limits()
    planner = TravelPlanner({"car": KakaoCarProvider("", MemoryCache(), offline=True),
                             "transit": OdsayTransitProvider("", MemoryCache(), offline=True)})
    res = planner.segment(TOWER, PALACE, ["transit", "car"], {})
    assert all(l.estimated for l in res.legs) and len(res.legs) == 2


# ---------- 4. 하루 사용 한도 ----------
def test_daily_limit_stops_kakao_search(monkeypatch):
    monkeypatch.setitem(DAILY_LIMITS, "kakao_local", 2)
    monkeypatch.setattr(ps.requests, "get", lambda *a, **k: Resp(200, {"documents": []}))
    s = KakaoPlaceSearcher("key", cache=MemoryCache())
    s.search_keyword("경복궁")
    s.search_keyword("창덕궁")
    s.search_keyword("덕수궁")              # 한도가 꺼져 있으면(스크립트·테스트) 세지 않는다
    usage_mod.enable_daily_limits()
    s.search_keyword("남산")
    s.search_keyword("남산타워")
    with pytest.raises(ApiError) as e:
        s.search_keyword("서울숲")
    assert e.value.kind == "daily_limit" and "내일" in e.value.user_message
    assert s.search_keyword("남산") == []    # 이미 받은 응답(캐시)은 한도를 넘어도 보여준다


def test_daily_limit_car_falls_back_to_estimate(monkeypatch):
    monkeypatch.setitem(DAILY_LIMITS, "kakao_navi", 0)
    usage_mod.enable_daily_limits()
    monkeypatch.setattr(tv.requests, "get", lambda *a, **k: (_ for _ in ()).throw(AssertionError("부르면 안 됨")))
    res = TravelPlanner({"car": KakaoCarProvider("key", MemoryCache())}).segment(TOWER, PALACE, ["car"], {})
    assert res.legs[0].estimated and any("횟수를 다 썼어요" in w for w in res.warnings)


def test_usage_resets_next_day(tmp_path):
    usage_mod.DailyUsage("x", 1, folder=tmp_path, today=date(2026, 12, 18)).record()
    assert not usage_mod.DailyUsage("x", 1, folder=tmp_path, today=date(2026, 12, 18)).can_call()
    assert usage_mod.DailyUsage("x", 1, folder=tmp_path, today=date(2026, 12, 19)).can_call()


# ---------- 5. 사진·입력을 디스크에 남기지 않기: 메모리 캐시 ----------
def test_memory_cache_keeps_nothing_on_disk(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    c = MemoryCache(max_mb=0.001)                 # 약 1KB
    c.set("kakao_local", {"query": "우리 집 앞 카페"}, {"documents": [1]})
    got = c.get("kakao_local", {"query": "우리 집 앞 카페"})
    got["documents"].append(2)                    # 꺼낸 것을 바꿔도 캐시는 그대로
    assert c.get("kakao_local", {"query": "우리 집 앞 카페"}) == {"documents": [1]}
    for i in range(50):                           # 크기를 넘으면 오래된 것부터 버린다
        c.set("kakao_local", {"q": i}, {"documents": ["x" * 50]})
    assert c.get("kakao_local", {"query": "우리 집 앞 카페"}) is None
    assert not any(tmp_path.rglob("*.json"))      # 디스크(캐시 폴더 포함)에 아무것도 쓰지 않았다


def test_ocr_image_limited_to_max_pixels():
    big = Image.new("RGB", (4000, 3000))
    assert prepare_image(big).size == (1600, 1200)                      # 내 PC: 긴 변 1600
    w, h = prepare_image(big, max_pixels=1_000_000).size                # 공개 사이트: 100만 화소 이하
    assert w * h <= 1_000_000 and abs(w / h - 4 / 3) < 0.01


# ---------- 7. 처음 들어온 사람에게 데모 모드 안내 ----------
def test_first_screen_shows_demo_card_and_starts_demo():
    at = AppTest.from_file(str(APP), default_timeout=60).run()
    assert not at.exception
    assert any("처음이신가요" in m.value for m in at.markdown)
    at.button(key="demo_btn_main").click().run()
    assert not at.exception and at.session_state["demo"]
    assert any("데모 모드" in m.value for m in at.markdown)
    assert not any(b.key == "demo_btn_main" for b in at.button)          # 데모 중에는 안내 카드를 숨긴다
