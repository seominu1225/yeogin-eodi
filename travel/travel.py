"""장소 사이 이동 정보.

TravelProvider는 "두 장소 사이 이동 정보를 알려주는 것"의 인터페이스다.
- KakaoCarProvider: 카카오모빌리티 자동차 길찾기 (거리, 시간, 통행료, 택시 요금)
- OdsayTransitProvider: ODsay 대중교통 길찾기 (시간, 요금, 환승, 경로 요약) — 하루 30회 제한
- EstimateProvider: 직선거리 × 1.3 ÷ 평균 속도 (API가 없거나 실패할 때, 그리고 도보)

TravelPlanner가 규칙을 적용한다.
- 직선거리 1km 미만: 도보 카드만 "추천", 다른 API는 부르지 않는다 (가까운 구간 규칙)
- 1km 이상: 켠 이동수단을 모두 조회하고 가장 빠른 것을 추천
- API 실패: 추정값 + "추정" 배지. 앱은 멈추지 않는다
"""
from __future__ import annotations

import json
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Optional

import requests

from core.cache import DiskCache
from core.config import (
    DETOUR,
    KAKAO_NAVI_URL,
    NEAR_KM,
    ODSAY_DAILY_LIMIT,
    ODSAY_SAFETY_MARGIN,
    ODSAY_TRANSIT_URL,
    SPEED_KMH,
    USAGE_DIR,
    get_key,
)
from core.errors import ApiError
from core.models import Place, TravelLeg

MODE_ORDER = ("walk", "transit", "car")


class TravelProvider(ABC):
    """이동 정보 제공자 인터페이스. 실패하면 ApiError를 던진다."""

    mode: str = ""

    @abstractmethod
    def get_leg(self, a: Place, b: Place) -> TravelLeg: ...


# ---------------------------------------------------------------
# 추정값
# ---------------------------------------------------------------
class EstimateProvider(TravelProvider):
    """직선거리 × 1.3 ÷ 평균 속도(도보 4, 대중교통 15, 자동차 40km/h). 인터넷 없이도 항상 된다."""

    def __init__(self, mode: str):
        self.mode = mode

    def get_leg(self, a: Place, b: Place, note: str = "") -> TravelLeg:
        road_km = a.coord.distance_km(b.coord) * DETOUR
        minutes = road_km / SPEED_KMH[self.mode] * 60
        extra = {"note": note} if note else {}
        return TravelLeg(a.place_id, b.place_id, self.mode, round(road_km, 2), max(1.0, round(minutes)),
                         summary="직선거리 기준 추정", estimated=True, extra=extra)


# ---------------------------------------------------------------
# 카카오모빌리티 자동차
# ---------------------------------------------------------------
class KakaoCarProvider(TravelProvider):
    mode = "car"
    API_NAME = "카카오모빌리티"

    def __init__(self, api_key: Optional[str] = None, cache: Optional[DiskCache] = None, offline: bool = False,
                 timeout: float = 8.0):
        self.api_key = api_key if api_key is not None else get_key("KAKAO_REST_API_KEY")
        self.cache = cache or DiskCache()
        self.offline = offline
        self.timeout = timeout

    def get_leg(self, a: Place, b: Place) -> TravelLeg:
        # 캐시 키: 좌표를 소수점 4자리로 반올림 (같은 구간은 다시 부르지 않는다)
        params = {"origin": f"{a.coord.lng:.6f},{a.coord.lat:.6f}", "destination": f"{b.coord.lng:.6f},{b.coord.lat:.6f}",
                  "priority": "RECOMMEND", "summary": "true"}
        key = {"from": a.coord.rounded_key(), "to": b.coord.rounded_key()}
        data = self.cache.get("kakao_navi", key)
        if data is None:
            data = self._request(params)
            self.cache.set("kakao_navi", key, data)
        route = (data.get("routes") or [{}])[0]
        if route.get("result_code") != 0:
            # 1: 경로 없음, 102/103: 주변 도로 없음, 104: 5m 이내 등 → 추정값으로 대체
            raise ApiError("unknown", self.API_NAME, f"result_code {route.get('result_code')} {route.get('result_msg')}")
        s = route["summary"]
        fare = s.get("fare") or {}
        return TravelLeg(
            a.place_id, b.place_id, "car", round(s["distance"] / 1000, 2), max(1.0, round(s["duration"] / 60)),
            fare_won=None, summary="자동차 추천 경로",
            extra={"toll": fare.get("toll"), "taxi": fare.get("taxi")},
        )

    def _request(self, params: dict) -> dict:
        if self.offline:
            raise ApiError("offline", self.API_NAME)
        if not self.api_key:
            raise ApiError("no_key", self.API_NAME, "KAKAO_REST_API_KEY")
        try:
            res = requests.get(KAKAO_NAVI_URL, headers={"Authorization": f"KakaoAK {self.api_key}"},
                               params=params, timeout=self.timeout)
        except requests.RequestException as e:
            raise ApiError("network", self.API_NAME, str(e)) from e
        if res.status_code != 200:
            try:
                code = int(res.json().get("code", 0))
            except (ValueError, AttributeError):
                code = 0
            # 공식 문서: 401/-401 인증 오류, 429 또는 -10 쿼터 초과, 403/-3/-5 권한 문제
            if res.status_code == 401 or code == -401:
                kind = "invalid_key"
            elif res.status_code == 429 or code == -10:
                kind = "quota"
            elif res.status_code == 403:
                kind = "invalid_key"
            else:
                kind = "unknown"
            raise ApiError(kind, self.API_NAME, f"HTTP {res.status_code}, code {code}")
        return res.json()


# ---------------------------------------------------------------
# ODsay 대중교통 (하루 30회)
# ---------------------------------------------------------------
class OdsayUsage:
    """오늘 ODsay 호출 횟수를 로컬 파일에 기록한다. 날짜가 바뀌면 0부터."""

    def __init__(self, folder: Path = USAGE_DIR, limit: int = ODSAY_DAILY_LIMIT, margin: int = ODSAY_SAFETY_MARGIN,
                 today: Optional[date] = None):
        self.folder = Path(folder)
        self.limit = limit
        self.margin = margin
        self.today = today or date.today()

    @property
    def path(self) -> Path:
        return self.folder / f"odsay_{self.today:%Y%m%d}.json"

    def used(self) -> int:
        try:
            return int(json.loads(self.path.read_text(encoding="utf-8")).get("count", 0))
        except (OSError, ValueError):
            return 0

    def remaining(self) -> int:
        return max(0, self.limit - self.used())

    def can_call(self) -> bool:
        """제한에 가까워지면(남은 횟수가 여유분 이하) 미리 멈춘다."""
        return self.remaining() > self.margin

    def record(self) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({"count": self.used() + 1}), encoding="utf-8")

    def exhaust(self) -> None:
        """제한 오류를 받으면 오늘은 더 부르지 않는다."""
        self.folder.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({"count": self.limit}), encoding="utf-8")


TRAFFIC_WALK, TRAFFIC_SUBWAY, TRAFFIC_BUS = 3, 1, 2


def summarize_odsay_path(path: dict) -> str:
    """ODsay 경로 하나를 '도보 5분 → 2호선 강남→잠실 → 도보 3분' 같은 글자로."""
    parts = []
    subs = path.get("subPath", [])
    for i, sub in enumerate(subs):
        t = sub.get("trafficType")
        minutes = sub.get("sectionTime", 0)
        if t == TRAFFIC_WALK:
            # 두 교통수단 사이의 걷기는 갈아타기 (실제 응답에서 거리 0m, 3분처럼 온다)
            between = 0 < i < len(subs) - 1
            if minutes:
                parts.append(f"{'환승 ' if between else ''}도보 {minutes}분")
        else:
            lane = (sub.get("lane") or [{}])[0]
            name = lane.get("name") if t == TRAFFIC_SUBWAY else f"{lane.get('busNo', '')}번 버스"
            parts.append(f"{name} {sub.get('startName', '')}→{sub.get('endName', '')}")
    return " → ".join(parts)


class OdsayTransitProvider(TravelProvider):
    mode = "transit"
    API_NAME = "ODsay"

    def __init__(self, api_key: Optional[str] = None, cache: Optional[DiskCache] = None,
                 usage: Optional[OdsayUsage] = None, offline: bool = False, timeout: float = 10.0):
        self.api_key = api_key if api_key is not None else get_key("ODSAY_API_KEY")
        self.cache = cache or DiskCache()  # 디스크 캐시: 날이 바뀌어도 같은 구간은 다시 부르지 않는다
        self.usage = usage or OdsayUsage()
        self.offline = offline
        self.timeout = timeout

    def get_leg(self, a: Place, b: Place) -> TravelLeg:
        key = {"from": a.coord.rounded_key(), "to": b.coord.rounded_key()}  # 좌표 소수점 4자리
        data = self.cache.get("odsay", key)
        if data is None:
            data = self._request(a, b)
            self.cache.set("odsay", key, data)
        paths = (data.get("result") or {}).get("path") or []
        if not paths:
            raise ApiError("unknown", self.API_NAME, "경로 없음")
        best = min(paths, key=lambda p: p.get("info", {}).get("totalTime", 1e9))
        info = best["info"]
        transfers = max(0, info.get("busTransitCount", 0) + info.get("subwayTransitCount", 0) - 1)
        return TravelLeg(
            a.place_id, b.place_id, "transit", round(info.get("totalDistance", 0) / 1000, 2),
            float(info.get("totalTime", 0)), fare_won=info.get("payment"), transfers=transfers,
            summary=summarize_odsay_path(best), extra={"walk_m": info.get("totalWalk")},
        )

    def _request(self, a: Place, b: Place) -> dict:
        if self.offline:
            raise ApiError("offline", self.API_NAME)
        if not self.api_key:
            raise ApiError("no_key", self.API_NAME, "ODSAY_API_KEY")
        if not self.usage.can_call():
            raise ApiError("quota", self.API_NAME, f"오늘 남은 횟수 {self.usage.remaining()}")
        params = {"SX": f"{a.coord.lng:.6f}", "SY": f"{a.coord.lat:.6f}", "EX": f"{b.coord.lng:.6f}",
                  "EY": f"{b.coord.lat:.6f}", "OPT": 0,
                  "apiKey": self.api_key}  # 키에 '/' 등이 있어 URL에 직접 붙이지 않고 params로 넘긴다
        try:
            self.usage.record()  # 실제로 보낸 요청은 실패해도 횟수에 넣는다
            res = requests.get(ODSAY_TRANSIT_URL, params=params, timeout=self.timeout)
            data = res.json()
        except requests.RequestException as e:
            raise ApiError("network", self.API_NAME, str(e)) from e
        except ValueError:
            raise ApiError("unknown", self.API_NAME, f"HTTP {res.status_code}")
        if "error" in data:
            raise self._classify(data["error"])
        return data

    def _classify(self, err) -> ApiError:
        """ODsay 오류는 {"code","msg"} 또는 [{"code","message"}] 형태로 온다."""
        if isinstance(err, list):
            err = err[0] if err else {}
        code = str(err.get("code", ""))
        msg = str(err.get("msg") or err.get("message") or "")
        if "ApiKeyAuthFailed" in msg or "auth" in msg.lower():
            kind = "key_or_ip"
        elif "limit" in msg.lower() or code == "429":
            kind = "quota"
            self.usage.exhaust()
        else:
            kind = "unknown"  # -98(700m 이내), -99(결과 없음), 3~6(정류장 없음·서비스 지역 밖) 등
        return ApiError(kind, self.API_NAME, f"{code} {msg}")


# ---------------------------------------------------------------
# 규칙 적용
# ---------------------------------------------------------------
@dataclass
class SegmentResult:
    """한 구간(이웃한 두 장소)의 이동수단별 결과."""

    legs: list[TravelLeg] = field(default_factory=list)
    recommended: str = ""
    near: bool = False                       # 1km 미만 구간 (도보만)
    straight_km: float = 0.0
    warnings: list[str] = field(default_factory=list)


class TravelPlanner:
    def __init__(self, providers: dict[str, TravelProvider]):
        """providers: 이동수단 → 제공자. 없는 수단은 추정값으로 계산한다."""
        self.providers = providers

    def segment(self, a: Place, b: Place, modes: list[str], cache: Optional[dict] = None) -> SegmentResult:
        """구간 하나의 이동 정보. cache({(출발,도착,수단): TravelLeg})에 있으면 다시 조회하지 않는다."""
        cache = cache if cache is not None else {}
        straight = a.coord.distance_km(b.coord)
        result = SegmentResult(straight_km=round(straight, 3))
        if straight < NEAR_KM:
            # 가까운 구간: 도보가 꺼져 있어도 도보만 보여준다
            result.near = True
            modes = ["walk"]
        for mode in [m for m in MODE_ORDER if m in modes]:
            key = (a.place_id, b.place_id, mode)
            leg = cache.get(key)
            if leg is None:
                leg = self._fetch(a, b, mode, result.warnings)
                cache[key] = leg
            result.legs.append(leg)
        if result.legs:
            result.recommended = min(result.legs, key=lambda l: l.duration_min).mode
        return result

    def _fetch(self, a: Place, b: Place, mode: str, warnings: list[str]) -> TravelLeg:
        provider = self.providers.get(mode)
        estimate = EstimateProvider(mode)
        if mode == "walk" or provider is None:
            return estimate.get_leg(a, b)
        try:
            return provider.get_leg(a, b)
        except ApiError as e:
            if e.kind not in ("unknown",) and e.user_message not in warnings:
                warnings.append(e.user_message)
            return estimate.get_leg(a, b, note="API 대신 추정값")
