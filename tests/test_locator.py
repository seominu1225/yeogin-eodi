"""위치 찾기 총괄(Locator) 테스트: 사용자 입력 → GPS → OCR 순서와 예외 상황."""
from dataclasses import replace

from PIL import Image

from core.errors import ApiError
from core.models import Coord, PhotoInput, SearchHit, TripArea, UserHint
from locate import locator as loc
from locate.locator import Locator, name_similarity, set_manual_place
from locate.ocr import RawOcr
from tests.fakes import GAMCHEON, GAMCHEON_CAFE, LOTTE_MALL, LOTTE_TOWER, LOTTE_WORLD, FakeOcr, FakeSearcher

IMG = Image.new("RGB", (1000, 800))


def photo(text="", memo="", gps=None, pid="p1"):
    return PhotoInput(photo_id=pid, file_path="", gps=gps, hint=UserHint(text, memo))


def test_similarity_basics():
    assert name_similarity("롯데월드", "롯데월드 어드벤처") >= 85
    assert name_similarity("경복궁", "롯데월드몰") < 40


def test_user_input_confirms_with_user_basis():
    s = FakeSearcher(keyword={"롯데월드": [LOTTE_WORLD, LOTTE_MALL]})
    r = Locator(s).locate(photo("롯데월드", memo="자이로스윙 꼭 타기"))
    assert r.place is not None
    assert r.place.name == "롯데월드 어드벤처"
    assert r.place.basis == "user"
    assert r.place.memo == "자이로스윙 꼭 타기"
    assert r.place.place_id == "photo:p1"


def test_user_input_also_shows_ocr_text():
    # 데모 사진 1: 직접 입력 "롯데월드" + OCR이 읽은 "GYRO SWING"도 함께 표시
    s = FakeSearcher(keyword={"롯데월드": [LOTTE_WORLD]})
    ocr = FakeOcr([RawOcr("GYRO SWING", 0.9, (100, 100, 900, 300))])
    r = Locator(s, ocr).locate(photo("롯데월드"), IMG)
    assert r.place.basis == "user"
    assert "GYRO SWING" in r.ocr_texts
    # 이미 확정됐으므로 OCR 글자로는 검색하지 않는다 (API 절약)
    assert not any(c[0] == "keyword" and c[1] == "GYRO SWING" for c in s.calls)


def test_region_hint_narrows_ocr_search():
    # 사용자는 "부산"만 알고, 간판에 "감천문화마을"이 보인다
    busan = Coord(35.1796, 129.0756)
    s = FakeSearcher(keyword={"감천문화마을": [GAMCHEON_CAFE, GAMCHEON]}, regions={"부산": (busan, 1)})
    ocr = FakeOcr([RawOcr("감천문화마을", 0.9, (100, 100, 900, 300))])
    r = Locator(s, ocr).locate(photo("부산"), IMG)
    assert r.place.name == "감천문화마을"     # 성남의 비슷한 이름 카페는 범위 밖이라 빠짐
    assert r.place.basis == "ocr"
    kw_call = [c for c in s.calls if c[0] == "keyword"][0]
    assert kw_call[2] == busan and kw_call[3] == 20000


def test_gps_confirms_tourist_spot_first():
    gps = Coord(37.5126, 127.1025)
    tower = replace(LOTTE_TOWER, distance_m=10)
    cafe = SearchHit("스타벅스 롯데월드타워점", gps, "서울 송파구", category_code="CE7", place_id="kakao:9", distance_m=5)
    s = FakeSearcher(category={"AT4": [tower], "CE7": [cafe]},
                     reverse={"address": "서울 송파구 신천동 29", "road_address": "서울 송파구 올림픽로 300",
                              "building_name": "롯데월드타워"})
    r = Locator(s).locate(photo(gps=gps))
    assert r.place.name == "롯데월드타워"
    assert r.place.basis == "gps"


def test_gps_without_nearby_places_uses_address():
    gps = Coord(37.0, 127.0)
    s = FakeSearcher(reverse={"address": "경기 평택시 어딘가 1", "road_address": "", "building_name": ""})
    r = Locator(s).locate(photo(gps=gps))
    assert r.place.name == "경기 평택시 어딘가 1"
    assert r.place.coord == gps


def test_user_and_gps_conflict_lets_user_choose():
    gps = Coord(35.0975, 129.0106)  # 부산인데 사용자는 롯데월드(서울)라고 적음
    s = FakeSearcher(keyword={"롯데월드": [LOTTE_WORLD]}, category={"AT4": [replace(GAMCHEON, distance_m=20)]})
    r = Locator(s).locate(photo("롯데월드", gps=gps))
    assert r.place is None
    assert any("GPS" in w for w in r.warnings)
    names = {c.name for c in r.candidates}
    assert {"롯데월드 어드벤처", "감천문화마을"} <= names


def test_ocr_english_sign_matches_korean_name():
    s = FakeSearcher(keyword={"LOTTE WORLD MALL": [LOTTE_MALL]})
    ocr = FakeOcr([
        RawOcr("LOTTE", 0.9, (100, 100, 300, 200)),
        RawOcr("WORLD", 0.9, (320, 100, 520, 200)),
        RawOcr("MALL", 0.9, (540, 100, 700, 200)),
    ])
    r = Locator(s, ocr, TripArea(city="서울")).locate(photo(), IMG)
    assert r.place.name == "롯데월드몰"
    assert r.place.basis == "ocr"
    assert r.place.basis_text == "LOTTE WORLD MALL"


def test_ocr_scattered_nationwide_results_lower_score_and_hint():
    s = FakeSearcher(keyword={"감천문화마을": [GAMCHEON_CAFE, GAMCHEON]})
    ocr = FakeOcr([RawOcr("감천문화마을", 0.9, (100, 100, 900, 300))])
    r = Locator(s, ocr).locate(photo(), IMG)
    assert loc.MSG_PICK_CITY in r.warnings
    assert len(r.candidates) == 2


def test_other_city_warning():
    s = FakeSearcher(keyword={"감천문화마을": [GAMCHEON]})
    # 서울을 골랐는데 부산 장소가 나오는 경우 (반경 밖이면 검색에서 빠지므로 도시 정보만 남은 상황 가정)
    area = TripArea(city="서울")
    lc = Locator(s, area=area)
    lc.city_scope = lambda: loc.NATIONWIDE  # 범위 제한 없이 검색되었다고 가정
    r = lc.locate(photo("감천문화마을"))
    assert r.place is not None
    assert loc.MSG_OTHER_CITY in r.warnings


def test_ocr_outside_selected_city_searches_nationwide_with_warning():
    # 도시는 '서울'인데 간판은 부산 감천문화마을 → 서울 반경 안에는 없다 → 전국에서 찾고 경고
    s = FakeSearcher(keyword={"감천문화마을": [GAMCHEON]})
    ocr = FakeOcr([RawOcr("감천문화마을", 0.9, (100, 100, 900, 300))])
    r = Locator(s, ocr, area=TripArea(city="서울")).locate(photo(), IMG)
    assert r.place is not None and r.place.name == "감천문화마을"
    assert loc.MSG_OTHER_CITY in r.warnings
    radii = [c[3] for c in s.calls if c[0] == "keyword"]
    assert radii[0] and radii[-1] is None   # 도시 범위 먼저, 그다음 전국


def test_ocr_inside_selected_city_does_not_search_nationwide():
    s = FakeSearcher(keyword={"감천문화마을": [GAMCHEON]})
    ocr = FakeOcr([RawOcr("감천문화마을", 0.9, (100, 100, 900, 300))])
    r = Locator(s, ocr, area=TripArea(city="부산")).locate(photo(), IMG)
    assert r.place.name == "감천문화마을" and loc.MSG_OTHER_CITY not in r.warnings
    assert all(c[3] for c in s.calls if c[0] == "keyword")


def test_not_found():
    r = Locator(FakeSearcher(), FakeOcr([])).locate(photo(), IMG)
    assert r.place is None and r.candidates == []
    assert loc.MSG_NOT_FOUND in r.warnings


def test_api_error_does_not_crash_and_explains():
    class Broken(FakeSearcher):
        def search_keyword(self, *a, **k):
            raise ApiError("no_key", "카카오 로컬")

        def search_region(self, q):
            raise ApiError("no_key", "카카오 로컬")

    r = Locator(Broken()).locate(photo("롯데월드"))
    assert r.place is None
    assert any("카카오 로컬" in w and "데모 모드" in w for w in r.warnings)


def test_ocr_engine_exception_is_handled():
    class Crash(FakeOcr):
        def read(self, img):
            raise RuntimeError("model missing")

    r = Locator(FakeSearcher(), Crash([])).locate(photo(), IMG)
    assert loc.MSG_NOT_FOUND in r.warnings


def test_manual_search_and_set():
    s = FakeSearcher(keyword={"롯데월드타워": [LOTTE_TOWER]})
    lc = Locator(s)
    r = lc.locate(photo())
    cands = lc.search_manual("롯데월드타워")
    assert cands[0].basis == "manual"
    set_manual_place(r, cands[0])
    assert r.place.name == "롯데월드타워" and r.place.basis == "manual"
    assert loc.MSG_NOT_FOUND not in r.warnings


def test_branch_store_is_not_chosen_for_building_sign():
    # 실제 카카오 응답(2026-11-26): "LOTTE WORLD MALL" 1위가 몰 안의 매장이었다
    store = SearchHit("무신사 스탠다드 롯데월드몰 잠실점", Coord(37.5137, 127.1042), "서울 송파구 신천동 29",
                      category="가정,생활 > 패션 > 의류판매", place_id="kakao:3020864")
    mall = SearchHit("롯데월드타워&롯데월드몰", Coord(37.5134, 127.1040), "서울 송파구 신천동 29",
                     category="가정,생활 > 복합쇼핑몰", place_id="kakao:2")
    s = FakeSearcher(keyword={"LOTTE WORLD MALL": [store, mall], "롯데월드몰": [store, mall]})
    ocr = FakeOcr([RawOcr("LOTTE WORLD MALL", 0.9, (100, 100, 900, 300))])
    assert Locator(s, ocr).locate(photo(), IMG).place.name == "롯데월드타워&롯데월드몰"
    assert Locator(s).locate(photo("롯데월드몰", pid="p2")).place.name == "롯데월드타워&롯데월드몰"


def test_branch_query_keeps_branch():
    assert loc.is_branch("스타벅스 강남R점") and not loc.is_branch("롯데월드몰")
    hits = [SearchHit("스타벅스 강남R점", Coord(37.5, 127.0)), SearchHit("스타벅스 리저브", Coord(37.5, 127.0))]
    assert loc.rank_hits("스타벅스 강남R점", hits)[0].name == "스타벅스 강남R점"


def test_scoped_search_reorders_by_name_similarity():
    # 실제 카카오 응답(2026-11-26): 서울시청 기준 반경 검색에서 정확한 '서울스카이'가 6위
    near_similar = [SearchHit(n, Coord(37.566, 126.978), place_id=f"k{i}") for i, n in enumerate(
        ["서울특별시청 하늘광장갤러리", "로얄호텔서울 클럽스카이라운지", "서울하늘에치과의원", "서울스카이치과의원", "서울하늘치과의원"])]
    exact = SearchHit("서울스카이", Coord(37.5126, 127.1025), "서울 송파구 신천동 29", place_id="kakao:680691609")
    s = FakeSearcher(keyword={"서울스카이": near_similar + [exact]})
    cands = Locator(s, area=TripArea(city="서울")).search_manual("서울스카이")
    assert cands[0].name == "서울스카이"
    kw = [c for c in s.calls if c[0] == "keyword"][0]
    assert kw[2] is not None  # 도시 범위로 검색했고


def test_generic_word_does_not_beat_merged_sign():
    # 실제: "WORLD" 단독 검색이 'T world PS&M 을지로점'을 1위로 올렸다
    tworld = SearchHit("T world PS&M 을지로점", Coord(37.5636, 126.9850), "서울 중구", place_id="kakao:t")
    mall = SearchHit("롯데월드타워&롯데월드몰", Coord(37.5134, 127.1040), "서울 송파구 신천동 29", place_id="kakao:2")
    s = FakeSearcher(keyword={"WORLD": [tworld], "LOTTE WORLD MALL": [mall]})
    ocr = FakeOcr([RawOcr("WORLD", 0.98, (320, 100, 520, 200)), RawOcr("LOTTE", 0.99, (100, 100, 300, 200)),
                   RawOcr("MALL", 0.9, (540, 100, 700, 200))])
    r = Locator(s, ocr, TripArea(city="서울")).locate(photo(), IMG)
    assert r.place.name == "롯데월드타워&롯데월드몰"
    assert not any(c[0] == "keyword" and c[1] == "WORLD" for c in s.calls)


def test_gps_prefers_tourist_spot_over_culture():
    gps = Coord(37.5126, 127.1025)
    museum = SearchHit("롯데뮤지엄", gps, "서울 송파구", category_code="CT1", place_id="m", distance_m=7)
    sky = SearchHit("서울스카이", gps, "서울 송파구", category_code="AT4", place_id="s", distance_m=12)
    s = FakeSearcher(category={"AT4": [sky], "CT1": [museum]})
    assert Locator(s).locate(photo(gps=gps)).place.name == "서울스카이"
