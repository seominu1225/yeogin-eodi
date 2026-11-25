"""exif_reader 테스트: 가짜 GPS가 들어간 JPEG를 직접 만들어 읽어 본다."""
import io

import pytest
from PIL import Image

from locate import exif_reader as er


def _jpeg_with_exif(gps: dict | None = None, taken: str | None = None) -> bytes:
    img = Image.new("RGB", (64, 48), "white")
    exif = Image.Exif()
    if gps is not None:
        exif[er.TAG_GPS_IFD] = gps
    if taken is not None:
        exif[er.TAG_EXIF_IFD] = {er.TAG_DATETIME_ORIGINAL: taken}
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif.tobytes())
    return buf.getvalue()


def test_read_gps_north_east():
    # 롯데월드타워 근처: 37°30'45.6"N 127°06'09.6"E
    data = _jpeg_with_exif({1: "N", 2: (37.0, 30.0, 45.6), 3: "E", 4: (127.0, 6.0, 9.6)})
    coord = er.read_gps(er.open_image(data))
    assert coord is not None
    assert coord.lat == pytest.approx(37.5127, abs=1e-4)
    assert coord.lng == pytest.approx(127.1027, abs=1e-4)


def test_read_gps_south_west_is_negative():
    data = _jpeg_with_exif({1: "S", 2: (33.0, 0.0, 0.0), 3: "W", 4: (70.0, 30.0, 0.0)})
    coord = er.read_gps(er.open_image(data))
    assert coord.lat == pytest.approx(-33.0)
    assert coord.lng == pytest.approx(-70.5)


def test_no_gps_returns_none():
    assert er.read_gps(er.open_image(_jpeg_with_exif())) is None


def test_zero_gps_is_treated_as_missing():
    data = _jpeg_with_exif({1: "N", 2: (0.0, 0.0, 0.0), 3: "E", 4: (0.0, 0.0, 0.0)})
    assert er.read_gps(er.open_image(data)) is None


def test_read_taken_at():
    data = _jpeg_with_exif(taken="2026:11:01 19:30:05")
    taken = er.read_taken_at(er.open_image(data))
    assert taken is not None and taken.hour == 19 and taken.minute == 30


def test_broken_file_raises_photo_open_error():
    with pytest.raises(er.PhotoOpenError):
        er.open_image(b"this is not an image")


def test_thumbnail_is_small_and_has_no_gps():
    data = _jpeg_with_exif({1: "N", 2: (37.0, 30.0, 0.0), 3: "E", 4: (127.0, 0.0, 0.0)})
    big = Image.open(io.BytesIO(data)).resize((2000, 1500))
    buf = io.BytesIO()
    big.save(buf, format="JPEG", exif=Image.open(io.BytesIO(data)).getexif().tobytes())
    thumb_bytes = er.make_thumbnail(er.open_image(buf.getvalue()), size=320)
    thumb = Image.open(io.BytesIO(thumb_bytes))
    assert max(thumb.size) <= 320
    assert er.read_gps(thumb) is None  # 썸네일에는 위치 정보가 남지 않아야 한다


def test_file_hash_is_stable():
    assert er.file_hash(b"abc") == er.file_hash(b"abc")
    assert er.file_hash(b"abc") != er.file_hash(b"abd")
