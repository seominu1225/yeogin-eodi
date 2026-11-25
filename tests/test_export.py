"""HTML 내보내기 테스트."""
import io

from PIL import Image

from core.models import Coord, Place
from locate import exif_reader as er
from travel.travel import TravelPlanner
from view.export import build_html, format_minutes, tiny_thumb

A = Place("photo:a", "롯데월드타워", Coord(37.5126, 127.1025), "서울 송파구", memo="야경 <보기>", photo_id="a")
B = Place("photo:b", "롯데월드몰", Coord(37.5134, 127.1040), "서울 송파구", photo_id="b")
C = Place("kakao:1", "경복궁", Coord(37.5796, 126.9770), "서울 종로구", source="recommend")


def jpeg_with_gps() -> bytes:
    img = Image.new("RGB", (800, 600), "red")
    exif = Image.Exif()
    exif[er.TAG_GPS_IFD] = {1: "N", 2: (37.0, 30.0, 0.0), 3: "E", 4: (127.0, 0.0, 0.0)}
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif.tobytes())
    return buf.getvalue()


def test_tiny_thumb_strips_metadata():
    uri = tiny_thumb(jpeg_with_gps())
    import base64

    data = base64.b64decode(uri.split(",", 1)[1])
    img = er.open_image(data)
    assert max(img.size) <= 120 and er.read_gps(img) is None


def test_build_html_contents():
    planner = TravelPlanner({})
    segs = [(A, B, planner.segment(A, B, ["walk", "transit"])), (B, C, None)]
    out = build_html([A, B, C], segs, {"a": jpeg_with_gps()})
    assert out.startswith("<!doctype html>")
    assert "<svg" in out                                   # 로고
    assert "롯데월드타워" in out and "야경 &lt;보기&gt;" in out  # 메모는 HTML 이스케이프
    assert "가까워서 걸어가는 걸 추천해요" in out and "추천" in out
    assert "아직 조회하지 않은 구간" in out
    assert "data:image/jpeg;base64," in out               # 썸네일 파일 안에
    assert "OpenStreetMap" in out and "TourAPI" in out     # 출처
    assert "iframe" in out                                 # 지도


def test_format_minutes():
    assert format_minutes(45) == "45분"
    assert format_minutes(125) == "2시간 5분"
