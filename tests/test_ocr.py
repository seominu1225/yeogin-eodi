"""OCR 정제 규칙 테스트. 실제 EasyOCR 대신 가짜 엔진 결과(RawOcr)를 넣는다."""
from PIL import Image

from locate import ocr
from locate.ocr import RawOcr


def test_filters_low_confidence_short_and_digits():
    raws = [
        RawOcr("경복궁", 0.9, (0, 0, 300, 100)),
        RawOcr("흐림", 0.2, (0, 200, 100, 230)),      # 신뢰도 낮음
        RawOcr("가", 0.99, (0, 300, 30, 330)),        # 1글자
        RawOcr("02-123-4567", 0.95, (0, 400, 200, 430)),  # 숫자·기호만
    ]
    texts = ocr.clean_ocr_results(raws, (1000, 800))
    assert [t.text for t in texts] == ["경복궁"]


def test_big_box_sign_ranks_first():
    raws = [
        RawOcr("영업시간 안내", 0.95, (10, 700, 110, 720)),
        RawOcr("LOTTE WORLD MALL", 0.8, (100, 50, 900, 250)),
    ]
    texts = ocr.clean_ocr_results(raws, (1000, 800))
    assert texts[0].text == "LOTTE WORLD MALL"
    assert texts[0].kind == "sign"


def test_instagram_location_tag_and_ui_removal():
    # 세로로 긴 인스타 캡처 (1080 x 2000)
    raws = [
        RawOcr("travel_minu", 0.95, (120, 120, 330, 150)),   # 게시자 이름
        RawOcr("감천문화마을", 0.9, (120, 160, 330, 190)),     # 위치 태그 (이름 바로 아래)
        RawOcr("팔로우", 0.95, (900, 120, 1000, 150)),
        RawOcr("좋아요 1,234개", 0.9, (20, 1500, 300, 1530)),
        RawOcr("3시간 전", 0.9, (20, 1800, 200, 1830)),
        RawOcr("#부산여행", 0.9, (20, 1600, 250, 1630)),
        RawOcr("댓글", 0.9, (400, 1450, 460, 1480)),
    ]
    texts = ocr.clean_ocr_results(raws, (1080, 2000))
    names = [t.text for t in texts]
    assert names[0] == "감천문화마을"
    assert texts[0].kind == "insta_location"
    assert "부산여행" in names                       # 해시태그의 #이 떼어짐
    for ui in ["팔로우", "좋아요 1,234개", "3시간 전", "댓글"]:
        assert ui not in names


def test_not_instagram_keeps_normal_words():
    raws = [RawOcr("공유", 0.9, (0, 0, 400, 200))]  # 간판에 '공유'라고 써 있을 수도 있다
    texts = ocr.clean_ocr_results(raws, (1000, 800))
    assert [t.text for t in texts] == ["공유"]


def test_duplicate_texts_merged():
    raws = [
        RawOcr("롯데월드", 0.9, (0, 0, 500, 200)),
        RawOcr("롯데 월드", 0.7, (0, 500, 50, 520)),
    ]
    texts = ocr.clean_ocr_results(raws, (1000, 800))
    assert len(texts) == 1 and texts[0].confidence == 0.9


def test_merge_sign_lines_joins_words_on_same_row():
    raws = [
        RawOcr("LOTTE", 0.9, (100, 100, 300, 200)),
        RawOcr("WORLD", 0.9, (320, 102, 520, 200)),
        RawOcr("MALL", 0.9, (540, 101, 700, 199)),
    ]
    texts = ocr.clean_ocr_results(raws, (1000, 800))
    queries = ocr.merge_sign_lines(texts)
    assert queries[0] == "LOTTE WORLD MALL"


def test_prepare_image_resizes_long_side():
    img = Image.new("RGB", (4000, 3000))
    out = ocr.prepare_image(img)
    assert max(out.size) == 1600
    small = ocr.prepare_image(Image.new("RGB", (800, 600)))
    assert small.size == (800, 600)


def test_run_ocr_with_fake_engine():
    class FakeEngine(ocr.OcrEngine):
        def read(self, img):
            return [RawOcr("GYRO SWING", 0.85, (10, 10, 800, 200))]

    texts = ocr.run_ocr(FakeEngine(), Image.new("RGB", (1000, 800)))
    assert texts[0].text == "GYRO SWING"


def test_hashtags_inside_body_line_are_split():
    raws = [
        RawOcr("travel_diary", 0.95, (130, 130, 400, 170)),
        RawOcr("경복궁", 0.9, (130, 185, 260, 220)),
        RawOcr("팔로우", 0.95, (880, 140, 990, 175)),
        RawOcr("좋아요 1,234개", 0.9, (30, 1400, 300, 1440)),
        RawOcr("가을 나들이 #서울여행 #고궁", 0.9, (30, 1460, 600, 1500)),
    ]
    texts = ocr.clean_ocr_results(raws, (1080, 1920))
    by_text = {t.text: t for t in texts}
    assert by_text["고궁"].kind == "hashtag"
    assert by_text["서울여행"].kind == "hashtag_generic"          # 흔한 해시태그는 뒤로
    assert by_text["고궁"].priority > by_text["서울여행"].priority
    assert texts[0].text == "경복궁"


# --- 인스타 게시물: 위치 태그·본문·해시태그에서 장소 이름 찾기 --------------------------

def insta(body_lines, top=None):
    """1080x1920 인스타 캡처 가짜: 위쪽 게시자·위치, 가운데 좋아요, 아래 본문."""
    raws = top if top is not None else [RawOcr("cafe_lover", 0.95, (130, 130, 380, 170)),
                                        RawOcr("팔로우", 0.95, (880, 140, 990, 175))]
    raws = raws + [RawOcr("좋아요 1,234개", 0.9, (30, 1400, 300, 1440))]
    for i, line in enumerate(body_lines):
        raws.append(RawOcr(line, 0.9, (30, 1460 + i * 50, 900, 1500 + i * 50)))
    return ocr.clean_ocr_results(raws, (1080, 1920))


def test_pin_marker_in_caption_is_top_candidate():
    texts = insta(["cafe_lover 주말 산책 기록 📍카페 어니언 성수 #성수카페 #카페스타그램"])
    assert texts[0].text == "카페 어니언 성수" and texts[0].kind == "insta_pin"
    by_text = {t.text: t for t in texts}
    assert by_text["카페스타그램"].kind == "hashtag_generic"


def test_location_word_label_in_caption():
    texts = insta(["위치: 감천문화마을 (부산 사하구)"])
    assert texts[0].kind == "insta_pin" and texts[0].text.startswith("감천문화마을")


def test_place_word_inside_caption_sentence():
    texts = insta(["cafe_lover 오늘은 경복궁 야간개장 다녀왔어요 너무 예뻤다"])
    top = texts[0]
    assert top.text == "경복궁" and top.kind == "caption_place"


def test_specific_hashtag_beats_generic_ones():
    texts = insta(["#서울여행 #데일리 #해운대해수욕장 #부산맛집"])
    order = [t.text for t in texts if t.kind.startswith("hashtag")]
    assert order[0] == "해운대해수욕장"
    assert {"서울여행", "데일리", "부산맛집"} <= {t.text for t in texts if t.kind == "hashtag_generic"}


def test_username_is_low_priority_and_location_tag_found_past_ui():
    top = [RawOcr("seoul_walker", 0.95, (130, 130, 400, 170)),
           RawOcr("Sponsored", 0.9, (130, 172, 300, 195)),                 # UI 글자는 건너뛴다
           RawOcr("롯데월드타워", 0.9, (130, 200, 380, 235))]
    texts = insta(["멋진 하루"], top=top)
    by_text = {t.text: t for t in texts}
    assert texts[0].text == "롯데월드타워" and texts[0].kind == "insta_location"
    assert by_text["seoul_walker"].kind == "insta_user" and by_text["seoul_walker"].priority < 20


def test_helpers():
    assert ocr.is_generic_tag("#부산여행") and ocr.is_generic_tag("카페스타그램") and not ocr.is_generic_tag("경복궁")
    assert ocr.has_place_suffix("남산타워") and not ocr.has_place_suffix("맛있다")


def test_photo_credit_watermark_is_ignored():
    raws = [RawOcr("한국관광공사", 0.95, (900, 950, 1000, 980)), RawOcr("ⓒ 한국관광공사", 0.9, (850, 900, 1000, 930)),
            RawOcr("정관온천", 0.8, (300, 500, 600, 560))]
    names = [t.text for t in ocr.clean_ocr_results(raws, (1000, 1000))]
    assert names == ["정관온천"]
