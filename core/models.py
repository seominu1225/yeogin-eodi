"""공용 데이터 구조.

모듈끼리는 여기 정의된 dataclass로만 데이터를 주고받는다.
각 모듈을 따로 만들고 테스트해도 나중에 연결이 깨지지 않게 하기 위함이다.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, Optional

# 이동수단, 근거, 출처, 추천 카테고리에 쓸 수 있는 값을 미리 정해 둔다.
TravelMode = Literal["walk", "transit", "car"]
Basis = Literal["user", "gps", "ocr", "image", "manual"]
PlaceSource = Literal["photo", "recommend", "manual"]   # manual: 사진 없이 장소 이름으로 추가
RecCategory = Literal["see", "play", "eat", "stay"]

TRAVEL_MODES: tuple[str, ...] = ("walk", "transit", "car")
REC_CATEGORIES: tuple[str, ...] = ("see", "play", "eat", "stay")


@dataclass(frozen=True)
class Coord:
    """위도(lat)·경도(lng) 좌표. 카카오 API의 y=위도, x=경도와 같다."""

    lat: float
    lng: float

    def distance_km(self, other: "Coord") -> float:
        """두 좌표 사이의 직선거리(km). 지구를 구로 보는 하버사인 공식."""
        r = 6371.0
        p1, p2 = math.radians(self.lat), math.radians(other.lat)
        dp = p2 - p1
        dl = math.radians(other.lng - self.lng)
        a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
        return 2 * r * math.asin(math.sqrt(a))

    def rounded_key(self, digits: int = 4) -> str:
        """캐시 키로 쓰기 위해 소수점 digits자리로 반올림한 문자열."""
        return f"{round(self.lat, digits):.{digits}f},{round(self.lng, digits):.{digits}f}"


@dataclass
class TripArea:
    """여행 지역과 보여줄 이동수단. 도시는 선택 사항(없으면 전국)."""

    city: Optional[str] = None
    center: Optional[Coord] = None
    radius_km: float = 20.0
    modes: list[str] = field(default_factory=lambda: ["walk", "transit"])


@dataclass
class UserHint:
    """사용자가 사진마다 적는 정보. 모두 선택."""

    place_text: str = ""
    memo: str = ""


@dataclass
class PhotoInput:
    """올린 사진 한 장."""

    photo_id: str                      # 파일 내용 해시 (같은 사진 중복 확인용)
    file_path: str                     # 임시 파일 경로
    thumbnail: Optional[bytes] = None  # 작은 JPEG 썸네일
    taken_at: Optional[datetime] = None
    gps: Optional[Coord] = None
    hint: UserHint = field(default_factory=UserHint)
    file_name: str = ""
    source: str = "upload"             # "upload"(파일 올리기) | "paste"(클립보드 붙여넣기)


@dataclass
class OcrText:
    """사진에서 읽은 글자 한 덩어리 (정제 후)."""

    text: str
    confidence: float
    box: tuple[float, float, float, float]  # x0, y0, x1, y1 (픽셀)
    kind: str = "text"                      # "sign" | "insta_location" | "hashtag" | "text"
    priority: float = 0.0                   # 클수록 장소 이름일 가능성이 높다


@dataclass
class SearchHit:
    """장소 검색 API 결과 한 건 (검색 엔진에 상관없는 공통 형태)."""

    name: str
    coord: Coord
    address: str = ""
    road_address: str = ""
    category: str = ""          # 예: "여행 > 관광,명소 > 테마파크"
    category_code: str = ""     # 예: "AT4"
    place_id: str = ""          # 검색 엔진의 장소 ID
    place_url: str = ""
    phone: str = ""
    distance_m: Optional[float] = None


@dataclass
class PlaceCandidate:
    """사진 위치 후보."""

    name: str
    coord: Coord
    address: str = ""
    category: str = ""
    score: float = 0.0             # 0~100
    basis: str = "manual"          # Basis 값
    basis_text: str = ""           # 근거 원문 (OCR 글자, 사용자 입력 등)
    place_id: str = ""             # 검색 엔진의 장소 ID (중복 판단용)
    image_url: str = ""            # (근거 "image") 비교한 관광지 대표 사진 URL
    image_license: str = ""        # (근거 "image") 그 사진의 공공누리 유형 "Type1" | "Type3"


@dataclass
class Place:
    """장소 목록에 들어가는 확정 장소."""

    place_id: str
    name: str
    coord: Coord
    address: str = ""
    category: str = ""
    memo: str = ""
    source: str = "photo"          # PlaceSource 값
    photo_id: Optional[str] = None
    basis: str = ""                # 사진 장소라면 어떤 근거로 찾았는지
    basis_text: str = ""
    thumbnail_url: str = ""        # 추천 장소 대표 이미지 (있으면)
    data_source: str = ""          # "kakao" | "tourapi" (출처 표기용)
    image_license: str = ""        # thumbnail_url 사진의 공공누리 유형 (TourAPI 사진일 때)


@dataclass
class LocatedPhoto:
    """위치 찾기 결과."""

    photo: PhotoInput
    place: Optional[Place] = None
    candidates: list[PlaceCandidate] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    ocr_texts: list[str] = field(default_factory=list)  # 화면 표시용 OCR 글자


@dataclass
class Recommendation:
    """기준 장소 주변 추천 (카테고리 하나)."""

    base_place_id: str
    category: str                  # RecCategory 값
    places: list[Place] = field(default_factory=list)
    distances_km: list[float] = field(default_factory=list)  # places와 같은 순서


@dataclass
class TravelLeg:
    """이웃한 두 장소 사이의 이동 정보 (이동수단 하나)."""

    from_place_id: str
    to_place_id: str
    mode: str                      # TravelMode 값
    distance_km: float
    duration_min: float
    fare_won: Optional[int] = None
    transfers: Optional[int] = None
    summary: str = ""
    estimated: bool = False
    extra: dict = field(default_factory=dict)  # 통행료, 택시 요금 등 수단별 추가 정보


@dataclass
class TripResult:
    """최종 결과 (HTML 내보내기 등에 사용)."""

    area: TripArea
    places: list[Place] = field(default_factory=list)
    legs: list[TravelLeg] = field(default_factory=list)
