"""영어 장소 이름 → 한국어 장소 찾기 테스트 (외부 API 없음)."""
from PIL import Image

from core.models import Coord, PhotoInput, SearchHit
from locate.english_names import (NameEntry, PlaceNameIndex, english_place_phrases, english_similarity,
                                  is_english_text, romanize, search_name)
from locate.locator import Locator
from locate.ocr import RawOcr, merge_english_pass, needs_english_pass, clean_ocr_results
from tests.fakes import FakeOcr, FakeSearcher

IMG = Image.new("RGB", (1000, 800))


def hit(name, lat=37.5, lng=127.0, addr="서울 중구", cat="여행 > 관광,명소", pid=None):
    return SearchHit(name, Coord(lat, lng), addr, addr, cat, "AT4", pid or f"kakao:{name}")


def test_romanize_follows_rr_basics():
    assert romanize("경복궁") == "gyeongbokgung"
    assert romanize("감천문화마을") == "gamcheonmunhwamaeul"
    assert romanize("광안리") == "gwangalli"          # ㄴ+ㄹ → ll, ㅇ 받침은 넘어가지 않음
    assert romanize("국립중앙박물관") == "gungnipjungangbangmulgwan"
    assert romanize("정관온천") == "jeonggwanoncheon"  # 받침이 다음 'ㅇ'으로 넘어감
    assert romanize("BIFF광장") == "biffgwangjang"


def test_english_similarity_prefers_the_right_place():
    assert english_similarity("Gamcheon Culture Village", "감천문화마을") >= 95
    assert english_similarity("Myeongdong", "명동거리") > english_similarity("Myeongdong", "남산케이블카") + 50
    assert english_similarity("Busan Tower", "부산타워") >= 95
    assert english_similarity("Banpo Bridge", "마포대교") < 60       # 고유 이름이 다르면 낮게
    assert english_similarity("Udo Island", "우도") >= 80           # 한국어 이름에 '섬(도)'이 이미 들어 있음
    assert english_similarity("Starfield Library", "별마당도서관 스타필드코엑스몰") >= 80  # 외래어
    assert english_similarity("Insadong", "사도") < 70               # 짧은 이름이 영어 안에 우연히 들어 있는 경우


def test_phrases_from_subtitles():
    assert english_place_phrases("We finally arrived at Gamcheon Culture Village!") == ["Gamcheon Culture Village"]
    assert english_place_phrases("Walking around Ikseon-dong Hanok Street") == ["Ikseon-dong Hanok Street"]
    assert english_place_phrases("Myeongdong is crowded") == ["Myeongdong"]
    assert english_place_phrases("So delicious") == []
    assert english_place_phrases("Today we are in Busan") == []      # 도시 이름 하나로는 장소를 못 정한다
    # OCR이 조금 틀리게 읽은 장소 낱말도 알아본다
    assert english_place_phrases("made it to Gamcheon Culture VVillagel")[0].lower() == "gamcheon culture village"
    assert is_english_text("Gwangjang Market") and not is_english_text("광장시장 Market")


def test_name_index_search_and_region_prefix():
    idx = PlaceNameIndex([
        NameEntry("경주 황리단길", Coord(35.83, 129.21), "경상북도 경주시 포석로", "12"),
        NameEntry("행리단길", Coord(37.28, 127.01), "경기도 수원시 팔달구", "12"),
        NameEntry("세터하우스 서울숲", Coord(37.54, 127.04), "서울특별시 성동구", "38"),
        NameEntry("서울숲", Coord(37.544, 127.037), "서울특별시 성동구", "12"),
        NameEntry("대구 서문시장 & 서문시장 야시장", Coord(35.87, 128.58), "대구광역시 중구", "38"),
    ])
    assert idx.search("Hwangnidan-gil")[0][0].name == "경주 황리단길"   # 앞의 지역 이름은 빼고 비교
    assert idx.search("Seoul Forest")[0][0].name == "서울숲"           # 지역이 아닌 앞 낱말은 빼지 않는다
    assert search_name("대구 서문시장 & 서문시장 야시장", idx.regions) == "서문시장"
    # 범위 안에서만
    assert idx.search("Hwangnidan-gil", within=(Coord(33.5, 126.5), 30)) == []   # 제주 범위 안에는 없다


def test_locator_picks_romanized_match_over_wrong_top1():
    # 실제: "Myeongdong" 카카오 1위가 남산케이블카였다
    s = FakeSearcher(keyword={"Myeongdong": [hit("남산케이블카"), hit("명동거리", 37.563, 126.985)]})
    r = Locator(s, FakeOcr([RawOcr("Myeongdong", 0.9, (100, 100, 900, 300))])).locate(PhotoInput("p", ""), IMG)
    assert r.place.name == "명동거리"


def test_locator_uses_name_index_when_kakao_fails():
    # 실제: 카카오는 "Garosu-gil"을 못 찾는다 → 이름 목록의 한국어 이름으로 다시 검색
    idx = PlaceNameIndex([NameEntry("청주 가로수길", Coord(36.6, 127.4), "충청북도 청주시", "12")])
    s = FakeSearcher(keyword={"가로수길": [hit("가로수길", 37.521, 127.023, "서울 강남구")]})
    r = Locator(s, FakeOcr([RawOcr("Garosu-gil", 0.9, (100, 100, 900, 300))]), name_index=idx).locate(
        PhotoInput("p", ""), IMG)
    assert r.place.name == "가로수길" and "가로수길" in r.place.basis_text


def test_locator_trusts_kakao_for_translated_names():
    # "War Memorial of Korea" → 전쟁기념관: 뜻으로 옮긴 이름은 로마자로 비교할 수 없다 → 카카오 1위를 믿는다
    s = FakeSearcher(keyword={"War Memorial of Korea": [hit("전쟁기념관", 37.536, 126.977, "서울 용산구")]})
    r = Locator(s, FakeOcr([RawOcr("War Memorial of Korea", 0.9, (100, 100, 900, 300))])).locate(
        PhotoInput("p", ""), IMG)
    assert r.place.name == "전쟁기념관"


def test_parking_lot_is_not_preferred():
    s = FakeSearcher(keyword={"Seongsan Ilchulbong": [hit("성산일출봉 주차장"), hit("성산일출봉", 33.458, 126.942)]})
    r = Locator(s, FakeOcr([RawOcr("Seongsan Ilchulbong", 0.9, (100, 100, 900, 300))])).locate(PhotoInput("p", ""), IMG)
    assert r.place.name == "성산일출봉"


def test_english_ocr_pass_merge_and_short_latin_filter():
    base = [RawOcr("Weffinally mmadefftoGamcheon", 0.25, (100, 600, 1100, 670)), RawOcr("감천문화마을", 0.9, (100, 100, 500, 200))]
    en = [RawOcr("We finally made it to Gamcheon Culture Village", 0.86, (105, 605, 1095, 668)),
          RawOcr("GamcheonMunhwa", 0.5, (110, 110, 490, 190))]
    assert needs_english_pass(base[0]) and not needs_english_pass(base[1])
    merged = [r.text for r in merge_english_pass(base, en)]
    assert "We finally made it to Gamcheon Culture Village" in merged
    assert "감천문화마을" in merged and "GamcheonMunhwa" not in merged   # 한글 간판 자리는 한국어 모델 결과 유지
    texts = [t.text for t in clean_ocr_results([RawOcr("SO", 0.9, (0, 0, 300, 100))], (1000, 800))]
    assert texts == []   # 영어 1~2글자는 버린다


def test_low_confidence_hangul_noise_is_replaced_by_english():
    # 실제: 데모 사진 1의 'GYRO'를 한국어 모델은 'E;Yi_뼈'(신뢰도 0.02)로, 영어 모델은 'GYRRO'(0.61)로 읽었다
    base = [RawOcr("E;Yi_뼈", 0.02, (638, 1060, 1113, 1180))]
    merged = merge_english_pass(base, [RawOcr("GYRRO", 0.61, (638, 1060, 1113, 1180))])
    assert [r.text for r in merged] == ["GYRRO"]


def test_color_masks_pick_out_red_sign_letters():
    from PIL import ImageDraw, ImageFont
    from locate.ocr import color_masks, color_retry_targets

    img = Image.new("RGB", (600, 120), (150, 160, 170))      # 회색 유리 배경
    d = ImageDraw.Draw(img)
    d.text((20, 20), "LOTTE WORLD MALL", fill=(200, 30, 40), font=ImageFont.load_default(size=60))
    masks = color_masks(img)
    assert len(masks) == 1                                    # 빨강만 글자로 남는다
    px = masks[0].getpixel((5, 5))
    assert px == (255, 255, 255)                              # 바탕은 흰색
    raws = [RawOcr("{교 - 트 -", 0.03, (100, 0, 700, 80)), RawOcr("GATE", 0.49, (0, 0, 40, 20))]
    assert [r.text for r in color_retry_targets(raws, 1600)] == ["{교 - 트 -"]   # 넓고 거의 못 읽은 상자만


def test_glued_place_word_and_generic_only_phrase():
    # 실제: 데모 사진 2에서 OCR이 'LOTTE WORLDMALL'로 붙여 읽음, 'GATE'(출입구 번호판)로 청계광장 경사로를 찾음
    assert english_place_phrases("LOTTE WORLDMALL") == ["LOTTE WORLD MALL"]
    assert english_place_phrases("GATE") == []
    assert english_place_phrases("MARKET") == []
