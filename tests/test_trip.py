"""여행 상태 관리 테스트: 이어서 추가하기, 삭제, 순서 변경, 추천 추가."""
from core.models import Coord, LocatedPhoto, PhotoInput, Place, PlaceCandidate, TravelLeg, UserHint
from core.trip import TripState


def photo(pid, memo=""):
    return PhotoInput(photo_id=pid, file_path="", hint=UserHint("", memo))


def located(pid, name, lat=37.5, memo=""):
    p = photo(pid, memo)
    place = Place(f"photo:{pid}", name, Coord(lat, 127.0), memo=memo, photo_id=pid)
    return LocatedPhoto(photo=p, place=place)


def test_add_duplicate_photo_is_rejected():
    s = TripState()
    assert s.add_photo(photo("a"), b"1")
    assert not s.add_photo(photo("a"), b"1")
    assert len(s.photos) == 1


def test_continue_adding_only_analyzes_new_photos():
    s = TripState()
    s.add_photo(photo("a"), b"1")
    s.apply_located(located("a", "롯데월드"))
    s.add_photo(photo("b"), b"2")
    assert [p.photo_id for p in s.pending_photos()] == ["b"]
    s.apply_located(located("b", "롯데월드몰", lat=37.51))
    assert [p.name for p in s.places] == ["롯데월드", "롯데월드몰"]


def test_not_found_photo_is_not_in_places_until_set():
    s = TripState()
    s.add_photo(photo("a"), b"1")
    s.apply_located(LocatedPhoto(photo=s.photos[0]))
    assert s.places == []
    cand = PlaceCandidate("롯데월드타워", Coord(37.51, 127.1), basis="manual")
    s.confirm_candidate("a", cand)
    assert s.places[0].name == "롯데월드타워" and s.places[0].basis == "manual"


def test_change_location_keeps_position_and_memo_and_drops_old_legs():
    s = TripState()
    for pid, name in [("a", "A"), ("b", "B"), ("c", "C")]:
        s.add_photo(photo(pid), b"x" + pid.encode())
        s.apply_located(located(pid, name))
    s.update_memo("b", "야경 보기")
    s.set_leg(TravelLeg("photo:a", "photo:b", "walk", 1, 10))
    s.confirm_candidate("b", PlaceCandidate("B2", Coord(37.6, 127.0)))
    assert [p.name for p in s.places] == ["A", "B2", "C"]
    assert s.places[1].memo == "야경 보기"
    assert s.legs == {}


def test_remove_photo_removes_place_and_legs():
    s = TripState()
    for pid in "abc":
        s.add_photo(photo(pid), pid.encode())
        s.apply_located(located(pid, pid.upper()))
    s.set_leg(TravelLeg("photo:a", "photo:b", "walk", 1, 10))
    s.set_leg(TravelLeg("photo:b", "photo:c", "walk", 1, 10))
    s.remove_photo("b")
    assert [p.name for p in s.places] == ["A", "C"]
    assert s.legs == {}
    assert [(a.name, b.name) for a, b in s.segments()] == [("A", "C")]


def test_move_and_set_position():
    s = TripState()
    for pid in "abc":
        s.apply_located(located(pid, pid.upper()))
    s.move_place("photo:c", -1)
    assert [p.name for p in s.places] == ["A", "C", "B"]
    s.move_place("photo:a", -1)  # 맨 위에서 위로: 그대로
    assert [p.name for p in s.places] == ["A", "C", "B"]
    s.set_position("photo:b", 1)
    assert [p.name for p in s.places] == ["B", "A", "C"]


def test_add_recommended_once():
    s = TripState()
    r = Place("kakao:1", "석촌호수", Coord(37.5, 127.1), source="recommend")
    assert s.add_recommended(r)
    assert not s.add_recommended(r)
    assert len(s.places) == 1


def test_duplicate_pairs():
    s = TripState()
    s.apply_located(located("a", "롯데월드타워"))
    s.apply_located(located("b", "롯데월드타워"))
    assert len(s.duplicate_pairs()) == 1
