""".env·Streamlit Secrets 읽기와 공용 설정값.

API 키는 내 PC에서는 .env 파일에, Streamlit Community Cloud에서는 앱의 Secrets 설정에 둔다.
코드에서는 어느 쪽이든 get_key()로 읽는다 (Secrets → 환경변수(.env) 순서).
API 코드값(카테고리 코드 등)은 공식 문서에서 확인한 값만 상수로 둔다.
"""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

from core.models import Coord

# 프로젝트 최상위 폴더 (이 파일의 부모의 부모)
ROOT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(ROOT_DIR / ".env")

# 로컬 캐시 폴더 (.gitignore에 들어 있음)
CACHE_DIR = ROOT_DIR / ".cache"
DEMO_DIR = ROOT_DIR / "demo"
# 데모 모드: 미리 분석한 결과와 API 응답 캐시 (scripts/build_demo.py가 만든다)
def demo_trip_path() -> Path:
    """데모 결과 파일 위치. 환경변수 YEOGIN_DEMO_TRIP으로 바꿀 수 있다 (테스트·화면 확인용)."""
    return Path(os.getenv("YEOGIN_DEMO_TRIP") or DEMO_DIR / "cache" / "demo_trip.json")


DEMO_API_CACHE = DEMO_DIR / "cache" / "api"
ASSETS_DIR = ROOT_DIR / "assets"

# .env 키 이름 → 화면에 보여줄 이름
API_KEY_NAMES = {
    "KAKAO_REST_API_KEY": "카카오 REST API 키",
    "TOUR_API_KEY": "한국관광공사 TourAPI 인증키",
    "ODSAY_API_KEY": "ODsay API 키",
}


def _from_secrets(name: str) -> str:
    """Streamlit Secrets(.streamlit/secrets.toml 또는 Community Cloud의 Secrets 설정)에서 값을 읽는다.
    Secrets 파일이 없거나 Streamlit 밖(스크립트)에서 부르면 빈 문자열."""
    try:
        import streamlit as st

        value = st.secrets.get(name)
    except Exception:  # Secrets 파일 없음(StreamlitSecretNotFoundError), 형식 오류 등
        return ""
    return str(value).strip() if value is not None else ""


def get_setting(name: str, default: str = "") -> str:
    """설정값: Streamlit Secrets에 있으면 그것을, 없으면 환경변수(.env 포함)를 쓴다."""
    return _from_secrets(name) or os.getenv(name, default).strip()


def get_key(name: str) -> str:
    """API 키를 읽는다 (Secrets → 환경변수). 없으면 빈 문자열."""
    return get_setting(name)


def is_public_deploy() -> bool:
    """누구나 들어오는 공개 사이트(Streamlit Community Cloud)에서 실행 중인지.

    설정 PUBLIC_DEPLOY가 있으면 그 값(1/true/yes)을 따르고, 없으면 Community Cloud의 앱 폴더(/mount/src/)인지로 판단한다.
    공개 사이트에서는 정답지 만들기 버튼을 숨기고, 사용자 입력이 든 API 응답을 디스크에 남기지 않는다.
    """
    flag = get_setting("PUBLIC_DEPLOY").lower()
    if flag:
        return flag in ("1", "true", "yes", "on")
    return ROOT_DIR.as_posix().startswith("/mount/src/")


# ---------------------------------------------------------------
# 카카오 로컬 API (공식 문서: developers.kakao.com/docs/ko/local/dev-guide)
# ---------------------------------------------------------------
KAKAO_LOCAL_BASE = "https://dapi.kakao.com/v2/local"
KAKAO_MAX_RADIUS_M = 20000   # 반경 검색 최대 20km
KAKAO_MAX_SIZE = 15          # 한 페이지 최대 15건

# 카테고리 그룹 코드 (공식 문서 표 그대로)
KAKAO_CAT_TOURIST = "AT4"    # 관광명소
KAKAO_CAT_CULTURE = "CT1"    # 문화시설
KAKAO_CAT_FOOD = "FD6"       # 음식점
KAKAO_CAT_CAFE = "CE7"       # 카페
KAKAO_CAT_STAY = "AD5"       # 숙박

# ---------------------------------------------------------------
# 한국관광공사 TourAPI (공공데이터포털 15101578, 국문 관광정보 서비스 KorService2)
# 위치기반 관광정보조회: mapX(경도), mapY(위도), radius(최대 20000m), arrange E=거리순
# ---------------------------------------------------------------
TOUR_API_BASE = "https://apis.data.go.kr/B551011/KorService2"
TOUR_LOCATION_OP = "locationBasedList2"   # 주변 추천에서는 지역을 알 수 없을 때만 쓰는 대체 방법 (2026-11-28)
TOUR_APP_NAME = "yeogin-eodi"
# 관광 타입(contentTypeId) — 공공데이터포털 문서 표 그대로
TOUR_TYPE_SPOT = "12"       # 관광지
TOUR_TYPE_CULTURE = "14"    # 문화시설
TOUR_TYPE_FESTIVAL = "15"   # 축제공연행사
TOUR_TYPE_LEPORTS = "28"    # 레포츠
TOUR_TYPE_STAY = "32"       # 숙박
TOUR_TYPE_SHOPPING = "38"   # 쇼핑
TOUR_TYPE_FOOD = "39"       # 음식점

# 추천 카테고리(내부 코드) → 화면 이름, TourAPI 관광 타입, 카카오 카테고리 (CLAUDE.md 8-3장)
REC_CATEGORY_INFO = {
    "see": ("볼거리", [TOUR_TYPE_SPOT, TOUR_TYPE_CULTURE], ["AT4", "CT1"]),
    "play": ("놀거리", [TOUR_TYPE_LEPORTS, TOUR_TYPE_FESTIVAL, TOUR_TYPE_SHOPPING], []),
    "eat": ("먹을거리", [TOUR_TYPE_FOOD], ["FD6", "CE7"]),
    "stay": ("잘 곳", [TOUR_TYPE_STAY], ["AD5"]),
}
TOUR_TYPE_NAMES = {
    "12": "관광지", "14": "문화시설", "15": "축제·공연·행사", "28": "레포츠",
    "32": "숙박", "38": "쇼핑", "39": "음식점",
}
REC_DEFAULT_RADIUS_KM = 1.0
REC_MAX_PER_CATEGORY = 5
WALK_KMH = 4.0               # 도보 평균 속도 (추정값 계산용)

# ---------------------------------------------------------------
# 이동 정보
# ---------------------------------------------------------------
# 카카오모빌리티 자동차 길찾기 (developers.kakaomobility.com/guide/navi-api/directions.html)
KAKAO_NAVI_URL = "https://apis-navi.kakaomobility.com/v1/directions"
# ODsay 대중교통 길찾기 (lab.odsay.com/guide/releaseReference)
ODSAY_TRANSIT_URL = "https://api.odsay.com/v1/api/searchPubTransPathT"
# 하루 사용 한도 (공개 사이트에서 키가 남용되지 않게). 넘으면 API를 부르지 않고 안내 문구 + 추정값·캐시로 대체한다
# - ODsay: 무료(Basic) 하루 30회 중 25회만 쓴다 (항상 적용, 스크립트 포함)
# - 나머지: 앱 화면에서만 적용 (build_demo·정답지 만들기 스크립트는 따로 확인받고 부른다)
#   카카오 로컬은 사진 1장에 검색 5~15회, TourAPI는 주변 정보 한 곳에 10~20회 정도 쓴다 (2026-12-06 데모 만들기 실측)
DAILY_LIMITS = {
    "odsay": 25,          # 대중교통 길찾기
    "kakao_local": 3000,  # 장소 검색 (카카오 무료 쿼터보다 훨씬 작게)
    "kakao_navi": 300,    # 자동차 길찾기
    "tourapi": 600,       # 주변 관광정보 (개발 계정 하루 1,000회보다 작게)
}
ODSAY_DAILY_LIMIT = DAILY_LIMITS["odsay"]
ODSAY_SAFETY_MARGIN = 0      # 한도를 25회로 낮췄으므로 여유분은 따로 두지 않는다 (실제 제한 30회까지 5회 여유)
DATA_DIR = ROOT_DIR / "data"
USAGE_DIR = DATA_DIR / "usage"
NEAR_KM = 1.0                # 이보다 가까우면 도보만 추천하고 다른 API는 부르지 않는다
DETOUR = 1.3                 # 직선거리 → 실제 길 거리 보정 배수
SPEED_KMH = {"walk": 4.0, "transit": 15.0, "car": 40.0}  # 추정값 평균 속도

# ---------------------------------------------------------------
# 위치 찾기 설정
# ---------------------------------------------------------------
OCR_MAX_SIDE = 1600          # OCR 전에 사진 긴 변을 이 크기로 줄인다
OCR_PUBLIC_MAX_PIXELS = 1_000_000  # 공개 사이트(메모리 2.7GB)에서는 사진을 100만 화소 이하로 줄여 읽는다 (locate/ocr.py)
OCR_MIN_CONFIDENCE = 0.4     # 이보다 낮은 신뢰도의 글자는 버린다
OCR_MIN_LENGTH = 2           # 2글자 미만은 버린다
MATCH_CONFIRM_SCORE = 70     # 사용자 입력과 검색 결과 이름의 유사도가 이 이상이면 확정
OCR_CONFIRM_SCORE = 60       # OCR 후보 점수가 이 이상이면 1순위를 확정
GPS_SEARCH_RADIUS_M = 50     # GPS 좌표 주변 장소 검색 반경
GPS_CONFLICT_KM = 5.0        # 사용자 입력과 GPS가 이만큼 다르면 경고
GPS_SCOPE_RADIUS_KM = 2.0    # GPS가 있을 때 OCR 검색 범위

# 여행 도시 목록: 이름 → (중심 좌표(시청 근처), 검색 반경 km)
# 반경은 카카오 최대 20km 안에서 도시 크기에 맞춰 정했다.
CITIES: dict[str, tuple[Coord, float]] = {
    "서울": (Coord(37.5665, 126.9780), 20),
    "부산": (Coord(35.1796, 129.0756), 20),
    "인천": (Coord(37.4563, 126.7052), 20),
    "대구": (Coord(35.8714, 128.6014), 15),
    "대전": (Coord(36.3504, 127.3845), 15),
    "광주": (Coord(35.1595, 126.8526), 15),
    "울산": (Coord(35.5384, 129.3114), 20),
    "세종": (Coord(36.4800, 127.2890), 15),
    "수원": (Coord(37.2636, 127.0286), 10),
    "춘천": (Coord(37.8813, 127.7298), 12),
    "강릉": (Coord(37.7519, 128.8761), 15),
    "속초": (Coord(38.2070, 128.5918), 10),
    "전주": (Coord(35.8242, 127.1480), 10),
    "여수": (Coord(34.7604, 127.6622), 15),
    "경주": (Coord(35.8562, 129.2247), 15),
    "포항": (Coord(36.0190, 129.3435), 15),
    "통영": (Coord(34.8544, 128.4331), 12),
    "제주": (Coord(33.4996, 126.5312), 20),
    "서귀포": (Coord(33.2541, 126.5601), 20),
}
CITY_NONE = "선택 안 함"
