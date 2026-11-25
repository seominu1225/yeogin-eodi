"""사진에서 GPS 좌표와 촬영 시간을 꺼내고, 썸네일을 만든다.

- Pillow의 getexif()로 EXIF를 읽는다.
- HEIC(아이폰 사진)는 pillow-heif를 Pillow에 등록해 같은 방법으로 연다.
"""
from __future__ import annotations

import hashlib
import io
from datetime import datetime
from pathlib import Path
from typing import Optional

from PIL import Image, ImageOps

from core.models import Coord

try:  # HEIC 지원 (설치되어 있지 않아도 앱은 동작)
    from pillow_heif import register_heif_opener

    register_heif_opener()
except ImportError:  # pragma: no cover
    pass

# EXIF 태그 번호 (EXIF 표준)
TAG_EXIF_IFD = 0x8769          # 세부 EXIF 정보 묶음
TAG_GPS_IFD = 0x8825           # GPS 정보 묶음
TAG_DATETIME = 0x0132          # 파일 수정 시간
TAG_DATETIME_ORIGINAL = 0x9003  # 촬영 시간
# GPS 묶음 안의 태그 번호
GPS_LAT_REF, GPS_LAT, GPS_LNG_REF, GPS_LNG = 1, 2, 3, 4


class PhotoOpenError(Exception):
    """열 수 없는 사진 파일 (손상, 지원하지 않는 형식, HEIC 변환 실패 등)."""


def file_hash(data: bytes) -> str:
    """사진 내용으로 만든 ID. 같은 사진을 다시 올리면 같은 값이 나온다."""
    return hashlib.sha1(data).hexdigest()[:16]


def open_image(source: str | Path | bytes) -> Image.Image:
    """파일 경로나 바이트에서 사진을 연다. 실패하면 PhotoOpenError."""
    try:
        img = Image.open(io.BytesIO(source) if isinstance(source, bytes) else source)
        img.load()
        return img
    except Exception as e:  # Pillow는 여러 종류의 예외를 던진다
        raise PhotoOpenError(str(e)) from e


def _to_degrees(dms) -> float:
    """(도, 분, 초) 값을 십진수 도로 바꾼다. 예: (37, 30, 0) → 37.5"""
    d, m, s = (float(x) for x in dms)
    return d + m / 60 + s / 3600


def read_gps(img: Image.Image) -> Optional[Coord]:
    """사진의 GPS 좌표. 없거나 이상한 값이면 None."""
    try:
        gps = img.getexif().get_ifd(TAG_GPS_IFD)
        if not gps or GPS_LAT not in gps or GPS_LNG not in gps:
            return None
        lat = _to_degrees(gps[GPS_LAT])
        lng = _to_degrees(gps[GPS_LNG])
        if str(gps.get(GPS_LAT_REF, "N")).upper().startswith("S"):
            lat = -lat
        if str(gps.get(GPS_LNG_REF, "E")).upper().startswith("W"):
            lng = -lng
        if lat == 0 and lng == 0:  # 일부 기기는 GPS가 없을 때 0,0을 저장한다
            return None
        if not (-90 <= lat <= 90 and -180 <= lng <= 180):
            return None
        return Coord(lat, lng)
    except Exception:
        return None


def read_taken_at(img: Image.Image) -> Optional[datetime]:
    """촬영 시간. 없으면 None."""
    try:
        exif = img.getexif()
        raw = exif.get_ifd(TAG_EXIF_IFD).get(TAG_DATETIME_ORIGINAL) or exif.get(TAG_DATETIME)
        if not raw:
            return None
        return datetime.strptime(str(raw).strip("\x00 "), "%Y:%m:%d %H:%M:%S")
    except Exception:
        return None


def make_thumbnail(img: Image.Image, size: int = 320) -> bytes:
    """화면·HTML 내보내기용 작은 JPEG. EXIF(GPS 포함)는 담지 않는다."""
    thumb = ImageOps.exif_transpose(img.copy())  # 세로 사진 회전 바로잡기
    thumb = thumb.convert("RGB")
    thumb.thumbnail((size, size))
    buf = io.BytesIO()
    thumb.save(buf, format="JPEG", quality=80)
    return buf.getvalue()
