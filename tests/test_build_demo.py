"""데모 데이터 만들기(build_demo) 테스트: 가짜 API로 만들고, 저장 → 데모 모드 화면이 열리는지."""
import importlib.util
import io
from pathlib import Path

from PIL import Image
from streamlit.testing.v1 import AppTest

from core.models import Coord, SearchHit
from core.serialize import load_trip, save_trip
from core.trip import TripState
from locate.ocr import RawOcr
from tests.fakes import LOTTE_MALL, LOTTE_TOWER, LOTTE_WORLD, FakeOcr, FakeSearcher
from tests.test_nearby import FakeTour, kakao_hit
from travel.travel import TravelPlanner

GYEONGBOKGUNG = SearchHit("경복궁", Coord(37.5796, 126.9770), "서울 종로구 세종로 1-1", "서울 종로구 사직로 161",
                          "여행 > 관광,명소 > 고궁", "AT4", "kakao:gb")
ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("build_demo", ROOT / "scripts" / "build_demo.py")
build_demo = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build_demo)


def make_photos(folder: Path) -> None:
    folder.mkdir(parents=True)
    for i, (name, _, _) in enumerate(build_demo.DEMO_PHOTOS):
        buf = io.BytesIO()
        Image.new("RGB", (400, 300), (40 * i, 80, 120)).save(buf, format="JPEG")
        (folder / name).write_bytes(buf.getvalue())


def test_build_demo_with_fakes_then_open_demo_mode(tmp_path, monkeypatch):
    make_photos(tmp_path / "photos")
    trip = TripState()
    photos = build_demo.load_photos(tmp_path / "photos", trip)
    assert photos[0].hint.place_text == "롯데월드"            # 데모 사진 1 입력 칸 미리 채움
    assert photos[2].hint.place_text == ""                    # 3번은 사진 모양 비교를 먼저 해 본다

    searcher = FakeSearcher(
        keyword={"롯데월드": [LOTTE_WORLD], "LOTTE WORLD MALL": [LOTTE_MALL], "롯데월드타워": [LOTTE_TOWER],
                 "경복궁": [GYEONGBOKGUNG]},
        category={"FD6": [kakao_hit("잠실 칼국수", 0.001, "FD6")]},
    )

    class PerPhotoOcr(FakeOcr):
        """사진 2만 간판 글자가 보인다고 가정"""
        def read(self, img):
            if 25 <= img.getpixel((5, 5))[0] <= 55:  # JPEG 압축으로 색이 조금 달라질 수 있다
                return [RawOcr("LOTTE WORLD MALL", 0.9, (10, 10, 390, 100))]
            return []

    build_demo.build(trip, photos, searcher, FakeTour(), TravelPlanner({}), PerPhotoOcr([]))
    # 사진 모양 정답지가 없으면 3번은 직접 입력 '롯데월드타워'로, 4번 경복궁은 사진 없이 이름으로
    assert [p.name for p in trip.places] == ["롯데월드 어드벤처", "롯데월드몰", "롯데월드타워", "경복궁"]
    assert [p.basis for p in trip.places] == ["user", "ocr", "user", "user"]
    assert trip.places[3].source == "manual" and trip.places[3].photo_id is None
    assert photos[2].hint.place_text == "롯데월드타워"
    # 4곳의 모든 두 장소 조합(12방향): 잠실 3곳끼리 6방향은 도보만, 경복궁과 잇는 6방향은 도보·대중교통·자동차
    assert len(trip.legs) == 6 + 6 * 3
    assert build_demo.expected_odsay_calls(trip) == 6
    far = [k for k in trip.legs if "manual:kakao:gb" in k[:2]]
    assert {k[2] for k in far} == {"walk", "transit", "car"}
    assert {k[2] for k in trip.legs if k not in far} == {"walk"}
    assert all(trip.legs[k].estimated for k in far)            # API 없이(가짜 planner) 추정값

    out = tmp_path / "demo_trip.json"
    save_trip(trip, out)
    assert load_trip(out).photo_bytes == {}

    # 저장한 데모 데이터로 데모 모드를 열어 모든 탭이 동작하는지 (인터넷·키 없이)
    monkeypatch.setenv("YEOGIN_DEMO_TRIP", str(out))
    for tab in ["사진 올리기", "위치 결과", "주변 정보", "장소 목록", "이동 정보"]:
        at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)
        at.query_params["demo"] = "1"
        at.query_params["main_tab"] = tab
        at.run()
        assert not at.exception, tab
        assert not at.error, (tab, [e.value for e in at.error])
        assert at.session_state["demo"] is True
