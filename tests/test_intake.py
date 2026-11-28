"""사진 받기(파일 올리기 + 클립보드 붙여넣기) 테스트.
붙여넣은 이미지도 업로드한 사진과 똑같이 '내 사진 목록'에 들어가는지 확인한다."""
import base64
import io
import json

from PIL import Image

from core.intake import MSG_PASTE_NO_GPS, IntakeItem, decode_pasted, intake
from core.models import Coord, LocatedPhoto, Place
from core.trip import TripState
from locate import exif_reader as er


def _png(color=(200, 100, 50), size=(64, 48)) -> bytes:
    """캡처 화면처럼 EXIF가 없는 PNG."""
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "PNG")
    return buf.getvalue()


def _jpeg_with_gps() -> bytes:
    buf = io.BytesIO()
    exif = Image.Exif()
    exif[er.TAG_GPS_IFD] = {1: "N", 2: (37.0, 30.0, 45.0), 3: "E", 4: (127.0, 6.0, 9.0)}
    Image.new("RGB", (64, 48), (10, 120, 200)).save(buf, "JPEG", exif=exif)
    return buf.getvalue()


def _payload(*pngs: bytes, mime="image/png") -> str:
    items = [{"type": mime, "data": f"data:{mime};base64," + base64.b64encode(b).decode()} for b in pngs]
    return json.dumps({"items": items, "at": 1})


# --- 붙여넣기 내용 풀기 ---------------------------------------------------------

def test_decode_pasted_image():
    data = _png()
    items, msgs = decode_pasted(_payload(data))
    assert msgs == []
    assert len(items) == 1 and items[0].data == data
    assert items[0].source == "paste" and items[0].name == "붙여넣은 이미지.png"


def test_decode_pasted_several_get_numbered_names():
    items, _ = decode_pasted(_payload(_png((1, 2, 3)), _png((4, 5, 6))))
    assert [i.name for i in items] == ["붙여넣은 이미지 1.png", "붙여넣은 이미지 2.png"]


def test_decode_pasted_rejects_non_image_and_garbage():
    assert decode_pasted(None) == ([], [])
    items, msgs = decode_pasted("이건 JSON이 아님")
    assert items == [] and msgs and msgs[0][0] == "warning"
    items, msgs = decode_pasted(json.dumps({"items": [{"type": "text/plain", "data": "data:text/plain;base64,aGk="}]}))
    assert items == [] and "이미지가 아닌" in msgs[0][1]
    items, msgs = decode_pasted(json.dumps({"items": [{"type": "image/png", "data": "data:image/png;base64,@@@"}]}))
    assert items == [] and "손상" in msgs[0][1]


# --- 내 사진 목록에 넣기 ---------------------------------------------------------

def test_pasted_image_joins_same_photo_list_with_notice():
    trip = TripState()
    rep = intake(trip, [IntakeItem("a.jpg", _jpeg_with_gps(), "upload")])
    assert len(rep.added) == 1
    items, _ = decode_pasted(_payload(_png()))
    rep = intake(trip, items)
    assert len(trip.photos) == 2                      # 목록 끝에 이어서 추가
    pasted = trip.photos[1]
    assert pasted.source == "paste" and pasted.gps is None
    assert pasted.thumbnail and trip.photo_bytes[pasted.photo_id] == items[0].data
    kinds = dict((m, k) for k, m in rep.messages)
    assert MSG_PASTE_NO_GPS in kinds                  # "붙여넣은 이미지는 위치 정보가 없어요"
    assert any("붙여넣었어요" in m for _, m in rep.messages)


def test_uploaded_photo_has_no_paste_notice():
    rep = intake(TripState(), [IntakeItem("a.png", _png(), "upload")])
    assert all(m != MSG_PASTE_NO_GPS for _, m in rep.messages)


def test_duplicate_detected_between_upload_and_paste():
    trip = TripState()
    data = _png()
    intake(trip, [IntakeItem("capture.png", data, "upload")])
    items, _ = decode_pasted(_payload(data))         # 같은 이미지를 다시 붙여넣음
    rep = intake(trip, items)
    assert rep.added == [] and len(trip.photos) == 1
    assert any("이미 올린 사진" in m for _, m in rep.messages)


def test_same_image_twice_in_one_paste_added_once():
    data = _png()
    items, _ = decode_pasted(_payload(data, data))
    rep = intake(TripState(), items)
    assert len(rep.added) == 1


def test_ten_photo_limit_applies_to_paste():
    pngs = [_png((i, i, i)) for i in range(12)]
    items, _ = decode_pasted(_payload(*pngs))
    trip = TripState()
    rep = intake(trip, items)
    assert len(trip.photos) == 10
    assert any("최대 10장" in m for _, m in rep.messages)


def test_broken_pasted_image_skipped():
    items = [IntakeItem("붙여넣은 이미지.png", b"not an image", "paste"), IntakeItem("ok.png", _png(), "paste")]
    trip = TripState()
    rep = intake(trip, items)
    assert len(trip.photos) == 1
    assert any("열 수 없는" in m for _, m in rep.messages)


def test_paste_after_analysis_keeps_existing_results():
    # 1장 분석 후 1장 더 붙여넣으면 새 사진만 '분석 전'이고 기존 결과·메모는 그대로
    trip = TripState()
    intake(trip, [IntakeItem("a.jpg", _jpeg_with_gps(), "upload")])
    first = trip.photos[0]
    place = Place("p1", "롯데월드", Coord(37.51, 127.10), memo="첫 장소", photo_id=first.photo_id)
    trip.apply_located(LocatedPhoto(first, place, [], []))
    items, _ = decode_pasted(_payload(_png()))
    intake(trip, items)
    assert [p.photo_id for p in trip.pending_photos()] == [trip.photos[1].photo_id]
    assert trip.located[first.photo_id].place.memo == "첫 장소"
    assert [p.name for p in trip.places] == ["롯데월드"]
