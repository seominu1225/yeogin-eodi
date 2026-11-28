"""TripState 저장·불러오기 테스트 (데모 모드 바탕)."""
from datetime import datetime

from core.models import Coord, LocatedPhoto, OcrText, PhotoInput, Place, Recommendation, TravelLeg, UserHint
from core.serialize import from_jsonable, load_trip, save_trip, to_jsonable
from core.trip import TripState


def make_trip() -> TripState:
    t = TripState()
    photo = PhotoInput("a", "", thumbnail=b"\xff\xd8jpeg", taken_at=datetime(2026, 11, 1, 19, 30),
                       gps=Coord(37.5, 127.1), hint=UserHint("롯데월드", "메모"))
    t.add_photo(photo, b"original-bytes", b"preview")
    place = Place("photo:a", "롯데월드", Coord(37.511, 127.098), photo_id="a", basis="user")
    t.apply_located(LocatedPhoto(photo, place, [], ["경고"], ["GYRO SWING"]))
    t.recs["photo:a"] = {"see": Recommendation("photo:a", "see", [place], [0.1])}
    t.set_leg(TravelLeg("photo:a", "photo:b", "walk", 0.5, 8.0, estimated=True))
    return t


def test_roundtrip(tmp_path):
    t = make_trip()
    path = tmp_path / "trip.json"
    save_trip(t, path)
    loaded = load_trip(path)
    assert loaded.photos[0].taken_at == datetime(2026, 11, 1, 19, 30)
    assert loaded.photos[0].thumbnail == b"\xff\xd8jpeg"
    assert loaded.located["a"].place.coord == Coord(37.511, 127.098)
    assert loaded.recs["photo:a"]["see"].places[0].name == "롯데월드"
    assert loaded.get_leg("photo:a", "photo:b", "walk").estimated is True
    assert loaded.previews["a"] == b"preview"
    assert loaded.photo_bytes == {}  # 원본 사진은 저장하지 않는다


def test_ocr_box_tuple():
    t = OcrText("x", 0.9, (1.0, 2.0, 3.0, 4.0))
    assert from_jsonable(to_jsonable(t)).box == (1.0, 2.0, 3.0, 4.0)
