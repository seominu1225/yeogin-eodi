"""Streamlit 화면 동작 확인 (AppTest: 브라우저 없이 app.py를 실행해 본다).

외부 API는 부르지 않는다: 위치 결과는 세션 상태에 직접 넣어 둔다.
"""
import io
from pathlib import Path

import pytest
from PIL import Image
from streamlit.testing.v1 import AppTest

from core.models import Coord, LocatedPhoto, PhotoInput, Place, PlaceCandidate, Recommendation, UserHint
from core.trip import TripState

APP = Path(__file__).resolve().parent.parent / "app.py"


def _thumb() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (40, 30), "gray").save(buf, format="JPEG")
    return buf.getvalue()


def sample_trip() -> TripState:
    t = TripState()
    names = [("a", "롯데월드 어드벤처", 37.5111, 127.0982, "user"), ("b", "롯데월드몰", 37.5134, 127.1040, "ocr"),
             ("c", None, 0, 0, "")]
    for pid, name, lat, lng, basis in names:
        photo = PhotoInput(pid, "", thumbnail=_thumb(), hint=UserHint("롯데월드" if pid == "a" else "", ""))
        t.add_photo(photo, _thumb())
        if name:
            place = Place(f"photo:{pid}", name, Coord(lat, lng), "서울 송파구", "여행 > 관광,명소 > 테마파크",
                          photo_id=pid, basis=basis, basis_text="LOTTE WORLD MALL" if basis == "ocr" else "롯데월드")
            t.apply_located(LocatedPhoto(photo, place, [PlaceCandidate(name, Coord(lat, lng), basis=basis)],
                                         ocr_texts=["GYRO SWING"]))
        else:
            t.apply_located(LocatedPhoto(photo, None, [], ["이 사진은 위치를 찾지 못했어요"]))
    near = Place("kakao:9", "석촌호수", Coord(37.509, 127.100), category="관광,명소 · 호수", source="recommend")
    t.recs["photo:a"] = {c: Recommendation("photo:a", c, [near] if c == "see" else [], [0.3] if c == "see" else [])
                         for c in ("see", "play", "eat", "stay")}
    t.rec_radius["photo:a"] = 1.0
    return t


def run_app(tab=None, trip=None) -> AppTest:
    at = AppTest.from_file(str(APP), default_timeout=60)
    if trip is not None:
        at.session_state["trip"] = trip
    if tab:
        at.session_state["goto_tab"] = tab
    return at.run()


def test_first_screen_renders_without_error():
    at = run_app()
    assert not at.exception
    assert any("사진 한 장이면" in m.value for m in at.markdown)
    # 사이드바: 도시 선택, 이동수단 3개 (자전거 없음), 기본값 도보·대중교통
    assert at.sidebar.selectbox(key="city").value == "선택 안 함"
    assert at.sidebar.checkbox(key="mode_walk").value and at.sidebar.checkbox(key="mode_transit").value
    assert not at.sidebar.checkbox(key="mode_car").value


@pytest.mark.parametrize("tab", ["사진 올리기", "위치 결과", "주변 정보", "장소 목록", "이동 정보"])
def test_every_tab_renders_with_data(tab):
    at = run_app(tab, sample_trip())
    assert not at.exception
    assert not at.error, [e.value for e in at.error]


def test_location_tab_shows_result_and_not_found():
    at = run_app("위치 결과", sample_trip())
    text = " ".join(m.value for m in at.markdown)
    assert "롯데월드 어드벤처" in text and "GYRO SWING" in " ".join(c.value for c in at.caption)
    at.session_state["sel_photo"] = "c"
    at.run()
    assert any("위치를 찾지 못했어요" in m.value for m in at.markdown)


def test_location_title_when_only_candidates():
    """후보만 있고 확정하지 못한 사진은 '못 찾았어요'가 아니라 '확실하지 않아요'라고 한다."""
    t = sample_trip()
    photo = t.photos[-1]
    t.apply_located(LocatedPhoto(photo, None, [PlaceCandidate("N서울타워", Coord(37.55, 126.99), basis="user")]))
    at = run_app("위치 결과", t)
    at.session_state["sel_photo"] = photo.photo_id
    at.run()
    text = " ".join(m.value for m in at.markdown)
    assert "확실하지 않아요" in text and "위치를 찾지 못했어요" not in text


def test_add_recommended_place_goes_to_list():
    at = run_app("주변 정보", sample_trip())
    at.button(key="add_kakao:9").click().run()
    trip = at.session_state["trip"]
    assert [p.name for p in trip.places][-1] == "석촌호수"


def test_browse_nearby_button_switches_tab():
    at = run_app("위치 결과", sample_trip())
    at.button(key="near_a").click().run()
    assert at.session_state["main_tab"] == "주변 정보"
    assert any("근처에는 이런 곳이 있어요" in m.value for m in at.markdown)


def test_delete_photo():
    at = run_app("사진 올리기", sample_trip())
    at.button(key="del_b").click().run()
    trip = at.session_state["trip"]
    assert [p.photo_id for p in trip.photos] == ["a", "c"]
    assert [p.name for p in trip.places] == ["롯데월드 어드벤처"]


def test_travel_tab_needs_two_places():
    t = sample_trip()
    t.remove_photo("b")
    at = run_app("이동 정보", t)
    assert any("2장 이상" in i.value for i in at.info)


def far_trip() -> TripState:
    """1km 넘게 떨어진 장소가 있는 여행 (롯데월드 → 경복궁)."""
    t = sample_trip()
    t.add_recommended(Place("kakao:gb", "경복궁", Coord(37.5796, 126.9770), "서울 종로구", source="recommend"))
    return t


def test_places_reorder_buttons():
    at = run_app("장소 목록", sample_trip())
    assert not at.exception
    at.button(key="down_photo_a").click().run()
    assert [p.name for p in at.session_state["trip"].places] == ["롯데월드몰", "롯데월드 어드벤처"]


def test_travel_near_segment_walk_only():
    at = run_app("이동 정보", sample_trip())
    text = " ".join(m.value for m in at.markdown)
    assert "가까워서 걸어가는 걸 추천해요" in text
    modes = {k[2] for k in at.session_state["trip"].legs}
    assert modes == {"walk"}  # 1km 미만: 도보만 조회 (대중교통·자동차 API는 부르지 않음)


def test_travel_far_segment_without_keys_uses_estimates():
    t = far_trip()
    at = run_app("이동 정보", t)
    at.session_state["sel_seg"] = "photo:b|kakao:gb"
    at.run()
    assert not at.exception and not at.error
    text = " ".join(m.value for m in at.markdown)
    assert "대중교통" in text and "추정" in text and "ODsay" in text   # 키 없음 안내 + 추정값
    leg = at.session_state["trip"].get_leg("photo:b", "kakao:gb", "transit")
    assert leg.estimated


def test_export_button_present():
    at = run_app("이동 정보", far_trip())
    assert not at.exception
    assert len(at.get("download_button")) == 1  # "결과 저장하기(HTML)" 버튼


def test_add_place_by_name_without_photo():
    """사진 없이 장소 이름으로 추가 → 목록 끝에 '이름으로 추가' 장소가 들어가고, 뺄 수도 있다."""
    at = run_app("장소 목록", sample_trip())
    at.session_state["named_results"] = [PlaceCandidate("경복궁", Coord(37.5796, 126.9770), "서울 종로구 사직로 161",
                                                       basis="manual", basis_text="경복궁", place_id="kakao:gb")]
    at.run()
    at.button(key="named_0").click().run()
    places = at.session_state["trip"].places
    assert places[-1].name == "경복궁" and places[-1].source == "manual" and places[-1].photo_id is None
    assert any("이름으로 추가" in m.value for m in at.markdown)
    at.button(key="rm_manual_kakao_gb").click().run()
    assert "경복궁" not in [p.name for p in at.session_state["trip"].places]
