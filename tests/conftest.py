"""모든 테스트 공통 설정.

pytest는 절대 실제 외부 API(특히 하루 30회 제한인 ODsay)를 부르지 않는다 (CLAUDE.md 9-2장).
- .env에 키가 있어도 테스트 동안에는 키를 비운다
- requests.get을 막아 두어, 테스트가 직접 가짜 응답을 넣지 않은 호출은 바로 실패하게 한다
- ODsay 호출 횟수 기록·API 캐시도 임시 폴더를 쓴다
"""
import pytest
import requests

from core.config import API_KEY_NAMES


@pytest.fixture(autouse=True)
def block_external_api(monkeypatch, tmp_path):
    for name in API_KEY_NAMES:
        monkeypatch.setenv(name, "")

    def blocked(*args, **kwargs):
        raise AssertionError(f"테스트에서 실제 외부 API를 부르려고 했어요: {args[:1]}")

    monkeypatch.setattr(requests, "get", blocked)
    # 기본 캐시·호출 기록 위치를 임시 폴더로 (진짜 .cache, data/usage를 건드리지 않게)
    import core.cache

    monkeypatch.setattr(core.cache, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(core.cache.DiskCache.__init__, "__defaults__", (tmp_path / "cache", False))
    import core.config
    import core.usage

    monkeypatch.setattr(core.usage, "USAGE_DIR", tmp_path / "usage")
    # 하루 사용 한도는 테스트마다 꺼진 상태에서 시작한다 (켜는 테스트는 직접 켠다)
    monkeypatch.setattr(core.usage, "_limits_on", False)
    monkeypatch.setattr(core.usage, "_memory_counts", {})
    # 내 PC에 .streamlit/secrets.toml이 있어도 테스트에서는 읽지 않고, 공개 사이트 설정도 끈다
    monkeypatch.setattr(core.config, "_from_secrets", lambda name: "")
    monkeypatch.setenv("PUBLIC_DEPLOY", "0")
