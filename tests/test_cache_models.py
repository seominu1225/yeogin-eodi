"""cache, models 기본 동작 테스트."""
import pytest

from core.cache import DiskCache
from core.errors import ApiError
from core.models import Coord


def test_cache_set_get(tmp_path):
    cache = DiskCache(tmp_path)
    assert cache.get("ns", {"q": "롯데월드"}) is None
    cache.set("ns", {"q": "롯데월드"}, {"documents": [1, 2]})
    assert cache.get("ns", {"q": "롯데월드"}) == {"documents": [1, 2]}


def test_cache_key_ignores_param_order(tmp_path):
    cache = DiskCache(tmp_path)
    cache.set("ns", {"a": 1, "b": 2}, "x")
    assert cache.get("ns", {"b": 2, "a": 1}) == "x"


def test_get_or_fetch_calls_once(tmp_path):
    cache = DiskCache(tmp_path)
    calls = []

    def fetch():
        calls.append(1)
        return {"ok": True}

    assert cache.get_or_fetch("ns", {"q": 1}, fetch) == {"ok": True}
    assert cache.get_or_fetch("ns", {"q": 1}, fetch) == {"ok": True}
    assert len(calls) == 1


def test_read_only_cache_does_not_write(tmp_path):
    cache = DiskCache(tmp_path, read_only=True)
    cache.set("ns", {"q": 1}, "x")
    assert cache.get("ns", {"q": 1}) is None


def test_distance_km():
    # 롯데월드타워 ↔ 경복궁 약 13km
    tower = Coord(37.5126, 127.1025)
    palace = Coord(37.5796, 126.9770)
    assert tower.distance_km(palace) == pytest.approx(13.4, abs=0.5)
    assert tower.distance_km(tower) == 0


def test_rounded_key():
    assert Coord(37.512345, 127.10256).rounded_key() == "37.5123,127.1026"


def test_api_error_message():
    err = ApiError("invalid_key", "카카오 로컬")
    assert "카카오 로컬" in err.user_message and "데모 모드" in err.user_message
