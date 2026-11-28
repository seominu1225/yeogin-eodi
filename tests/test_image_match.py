"""(확장) 이미지 유사도 위치 추정 테스트.
실제 open_clip 모델·TourAPI·사진 다운로드는 쓰지 않는다 — 사진의 평균 색을 벡터로 쓰는 가짜 임베더로 대신한다."""
import numpy as np
import pytest
from PIL import Image

from core.models import Coord, PhotoInput, TripArea, UserHint
from locate import image_match as im
from locate.image_match import (MSG_INDEX_NOT_READY, MSG_LOW_SIMILARITY, MSG_NEED_CITY, CityIndex, ImageMatcher,
                                RefPlace, kogl_text, ref_from_tour_item, to_candidates)
from locate.locator import MSG_NOT_FOUND, Locator
from tests.fakes import FakeOcr, FakeSearcher
from locate.image_match import NATION, BuildPaused

RED, BLUE, GREEN = (220, 30, 30), (30, 30, 220), (30, 200, 30)


def color_img(rgb, size=(64, 48)) -> Image.Image:
    return Image.new("RGB", size, rgb)


class ColorEmbedder(im.ImageEmbedder):
    """가짜 임베더: 평균 색(중심을 뺀 값)을 벡터로. 같은 색이면 유사도 1, 다른 색이면 낮다."""
    name = "fake-color"

    def __init__(self):
        self.calls = 0

    def embed(self, images):
        self.calls += 1
        rows = [np.asarray(i.convert("RGB"), "float32").reshape(-1, 3).mean(0) - 127.5 for i in images]
        return im.normalize(np.stack(rows))


def tour_item(cid, title, rgb_name, ctype="12", lic="Type3", image=True):
    return {"contentid": cid, "title": title, "mapy": "37.5796", "mapx": "126.9770", "addr1": "서울 종로구",
            "firstimage": f"http://tong.visitkorea.or.kr/{rgb_name}.jpg" if image else "",
            "cpyrhtDivCd": lic, "contenttypeid": ctype}


class FakeTour:
    """TourApiClient 대신. 관광지(12)·문화시설(14) 목록을 돌려주고 호출 수를 센다."""

    def __init__(self):
        self.calls = []
        self.items = {
            "12": [tour_item("1", "경복궁", "red"), tour_item("2", "사진 없는 곳", "none", image=False)],
            "14": [tour_item("3", "국립중앙박물관", "blue", ctype="14", lic="Type1"),
                   tour_item("4", "끊긴 링크", "broken", ctype="14")],
        }
        self.nation_extra = {"12": [tour_item("9", "해운대", "green")]}   # 서울 밖 (전국 정답지에만)

    def ldong_codes(self, regn=None):
        return [{"code": "11", "name": "서울특별시"}] if regn is None else []

    def area_based_all(self, regn, signgu, content_type, page_size=100, max_pages=50):
        self.calls.append((content_type, page_size))
        self.max_pages = max_pages
        if regn is None:                                             # 전국
            return self.items.get(content_type, []) + self.nation_extra.get(content_type, [])
        return self.items.get(content_type, []) if regn == "11" else []


def loader(url):
    colors = {"red": RED, "blue": BLUE, "green": GREEN}
    for key, rgb in colors.items():
        if url.endswith(f"/{key}.jpg"):
            return color_img(rgb)
    raise OSError("404")


@pytest.fixture
def matcher(tmp_path):
    return ImageMatcher(ColorEmbedder(), FakeTour(), root=tmp_path, image_loader=loader)


# --- TourAPI 항목 → 비교 대상 ---------------------------------------------------

def test_ref_from_tour_item_keeps_license_and_uses_https():
    ref = ref_from_tour_item(tour_item("1", "경복궁", "red"))
    assert ref.image_url.startswith("https://") and ref.license == "Type3"
    assert ref.coord == Coord(37.5796, 126.9770)
    assert ref_from_tour_item(tour_item("2", "사진 없음", "x", image=False)) is None


def test_kogl_text():
    assert "제3유형" in kogl_text("Type3") and "변경금지" in kogl_text("Type3")
    assert "제1유형" in kogl_text("Type1")
    assert "확인" in kogl_text("")


# --- 인덱스 만들기: 한 번만, 사진 파일은 저장하지 않음 ----------------------------

def test_build_index_once_and_saves_only_vectors(matcher, tmp_path):
    steps = []
    idx, skipped = matcher.build_index("서울", progress=lambda f, m: steps.append((f, m)))
    assert [r.name for r in idx.refs] == ["경복궁", "국립중앙박물관"]   # 사진 없는 곳·끊긴 링크는 빠짐
    assert skipped == ["끊긴 링크"]
    assert matcher.tour.calls == [("12", 100), ("14", 100)]           # TourAPI 2회
    assert steps[-1][0] == 1.0 and any("사진 모양 계산" in m for _, m in steps)  # 진행률 표시
    files = sorted(p.name for p in (tmp_path / "서울").iterdir())
    assert files == ["refs.json", "vectors.npy"]                     # 사진 파일은 없다


def test_index_reloaded_from_disk_without_new_calls(matcher, tmp_path):
    matcher.build_index("서울")
    fresh = ImageMatcher(ColorEmbedder(), FakeTour(), root=tmp_path, image_loader=loader)
    idx = fresh.index_for("서울")
    assert idx is not None and len(idx) == 2
    assert fresh.tour.calls == []                                    # 다시 만들지 않는다
    assert fresh.index_for("부산") is None and fresh.index_for(None) is None


def test_index_from_other_model_is_not_used(matcher, tmp_path):
    matcher.build_index("서울")
    other = ColorEmbedder()
    other.name = "other-model"
    assert ImageMatcher(other, root=tmp_path).index_for("서울") is None


def test_numpy_and_faiss_paths_agree():
    refs = [RefPlace(str(i), f"곳{i}", 37.5, 127.0, "", "u") for i in range(3)]
    vecs = im.normalize(np.array([[1, 0, 0], [0, 1, 0], [0.7, 0.7, 0]], "float32"))
    idx = CityIndex(refs, vecs)
    q = np.array([[1, 0.1, 0]], "float32")
    with_lib = [(r.name, round(s, 4)) for r, s in idx.search(q)]
    idx._faiss = None                                                # NumPy 경로 강제
    assert [(r.name, round(s, 4)) for r, s in idx.search(q)] == with_lib
    assert with_lib[0][0] == "곳0"


# --- 기준값: 낮으면 후보를 보여주지 않는다 ---------------------------------------

def test_to_candidates_threshold():
    ref = RefPlace("1", "경복궁", 37.57, 126.97, "서울 종로구", "https://x/red.jpg", "Type3", "12")
    assert to_candidates([(ref, 0.5)]) == []
    cands = to_candidates([(ref, 0.93)])
    assert cands[0].basis == "image" and cands[0].score == 93.0
    assert cands[0].image_url == "https://x/red.jpg" and cands[0].image_license == "Type3"
    assert "유사도 93%" in cands[0].basis_text


# --- 위치 찾기 순서에 들어간 모습 -------------------------------------------------

def photo(text=""):
    return PhotoInput("p1", "", hint=UserHint(text))


def test_locator_uses_image_when_ocr_fails(matcher):
    matcher.build_index("서울")
    loc = Locator(FakeSearcher(), FakeOcr([]), TripArea(city="서울"), image_matcher=matcher)
    r = loc.locate(photo(), color_img(RED))
    assert r.place is not None and r.place.name == "경복궁"
    assert r.place.basis == "image" and r.place.data_source == "tourapi"
    assert r.place.thumbnail_url.endswith("red.jpg") and r.place.image_license == "Type3"


def test_locator_low_similarity_shows_no_candidates(matcher):
    matcher.build_index("서울")
    loc = Locator(FakeSearcher(), FakeOcr([]), TripArea(city="서울"), image_matcher=matcher)
    r = loc.locate(photo(), color_img((200, 200, 30)))               # 비슷한 사진 없음 (노랑)
    assert r.place is None and r.candidates == []
    assert MSG_LOW_SIMILARITY in r.warnings and MSG_NOT_FOUND in r.warnings


def test_locator_without_city_and_no_nation_index_skips_with_notice(matcher):
    matcher.build_index("서울")
    emb = matcher.embedder
    r = Locator(FakeSearcher(), FakeOcr([]), TripArea(), image_matcher=matcher).locate(photo(), color_img(RED))
    assert r.place is None and im.MSG_NEED_CITY_OR_NATION in r.warnings
    assert emb.calls == 1                                            # 인덱스 만들 때 1번뿐, 사진 비교는 안 함


def test_locator_index_not_ready_notice(matcher):
    r = Locator(FakeSearcher(), FakeOcr([]), TripArea(city="서울"), image_matcher=matcher).locate(photo(), color_img(RED))
    assert r.place is None and MSG_INDEX_NOT_READY in r.warnings
    assert matcher.tour.calls == []                                  # 위치 찾기 중에 몰래 만들지 않는다


def test_image_step_not_used_when_earlier_step_succeeds(matcher):
    from tests.fakes import LOTTE_WORLD
    matcher.build_index("서울")
    before = matcher.embedder.calls
    s = FakeSearcher(keyword={"롯데월드": [LOTTE_WORLD]})
    r = Locator(s, FakeOcr([]), TripArea(city="서울"), image_matcher=matcher).locate(photo("롯데월드"), color_img(RED))
    assert r.place.basis == "user" and matcher.embedder.calls == before


class CodeTour:
    def __init__(self):
        self.asked = []

    def ldong_codes(self, regn=None):
        self.asked.append(regn)
        if regn is None:
            return [{"code": "11", "name": "서울특별시"}, {"code": "36110", "name": "세종특별자치시"},
                    {"code": "12", "name": "전남광주통합특별시"}, {"code": "41", "name": "경기도"}]
        return {"41": [{"code": "110", "name": "수원시"}, {"code": "111", "name": "수원시 장안구"},
                       {"code": "130", "name": "성남시"}],
                "12": [{"code": "140", "name": "광주광역시 동구"}]}.get(regn, [])


def test_resolve_city_codes():
    tour = CodeTour()
    assert im.resolve_city_codes(tour, "서울") == [("11", None)]
    assert im.resolve_city_codes(tour, "세종") == [("36", "110")]
    assert im.resolve_city_codes(tour, "수원") == [("41", "110"), ("41", "111")]
    assert im.resolve_city_codes(tour, "광주") == [("12", "140")]
    assert im.resolve_city_codes(tour, "통영") == []


def test_build_streams_in_batches(tmp_path):
    # 사진은 batch장씩 받아 바로 임베딩 (한꺼번에 메모리에 쌓지 않는다)
    tour = FakeTour()
    tour.items["12"] = [tour_item(f"r{i}", f"곳{i}", "red") for i in range(10)]
    emb = ColorEmbedder()
    sizes = []
    orig = emb.embed
    emb.embed = lambda imgs: (sizes.append(len(imgs)), orig(imgs))[1]
    m = ImageMatcher(emb, tour, root=tmp_path, image_loader=loader)
    idx, _ = m.build_index("서울", batch=4)
    assert max(sizes) <= 4 and len(idx) == 11


class StubMatcher:
    """유사도를 정해 두고 돌려주는 가짜 매처 (기준값 구간 확인용)."""

    def __init__(self, sims):
        self.sims = sims

    def index_for(self, city):
        return object()

    def match(self, image, city, k=3):
        return [(RefPlace(str(i), f"후보{i}", 37.5, 127.0 + i / 100, "서울", f"https://x/{i}.jpg", "Type1", "12"), s)
                for i, s in enumerate(self.sims)]


@pytest.mark.parametrize("sims,confirmed,n_cands", [
    ([0.90, 0.85], True, 2),    # 0.88 이상: 1위 확정 (나머지는 '위치가 달라요' 후보)
    ([0.86, 0.85], False, 2),   # 0.84~0.88: 확정하지 않고 후보로만
    ([0.83, 0.80], False, 0),   # 0.84 미만: 후보도 보여주지 않는다
])
def test_similarity_bands(sims, confirmed, n_cands):
    r = Locator(FakeSearcher(), FakeOcr([]), TripArea(city="서울"), image_matcher=StubMatcher(sims)).locate(
        photo(), color_img(RED))
    assert (r.place is not None) == confirmed
    assert len(r.candidates) == n_cands
    if n_cands == 0:
        assert MSG_LOW_SIMILARITY in r.warnings


# --- 전국 정답지 ----------------------------------------------------------------

def test_nation_index_used_when_no_city(matcher):
    idx, _ = matcher.build_index(NATION)
    assert {r.name for r in idx.refs} == {"경복궁", "국립중앙박물관", "해운대"}
    r = Locator(FakeSearcher(), FakeOcr([]), TripArea(), image_matcher=matcher).locate(photo(), color_img(GREEN))
    assert r.place is not None and r.place.name == "해운대" and r.place.basis == "image"
    assert "전국" in r.place.basis_text


def test_city_first_then_nation_fallback(matcher):
    matcher.build_index("서울")
    matcher.build_index(NATION)
    loc = Locator(FakeSearcher(), FakeOcr([]), TripArea(city="서울"), image_matcher=matcher)
    r = loc.locate(photo(), color_img(RED))                          # 서울 안에서 먼저 찾는다
    assert r.place.name == "경복궁" and "서울" in r.place.basis_text
    r = loc.locate(photo(), color_img(GREEN))                        # 서울에 없으면 전국에서
    assert r.place.name == "해운대" and "전국" in r.place.basis_text


def test_nation_build_resumes_without_recomputing(tmp_path):
    tour = FakeTour()
    tour.items["12"] = [tour_item(f"r{i}", f"곳{i}", "red") for i in range(20)]
    emb = ColorEmbedder()
    seen = []
    orig = emb.embed
    emb.embed = lambda imgs: (seen.append(len(imgs)), orig(imgs))[1]
    m = ImageMatcher(emb, tour, root=tmp_path, image_loader=loader)
    with pytest.raises(BuildPaused) as e:
        m.build_index(NATION, batch=4, max_photos=8)                 # 오늘은 8장까지만
    assert e.value.done == 8 and m.partial_status(NATION) == (8, e.value.total)
    assert m.index_for(NATION) is None                               # 다 만들기 전에는 쓰지 않는다
    first = sum(seen)
    m2 = ImageMatcher(emb, tour, root=tmp_path, image_loader=loader)
    idx, skipped = m2.build_index(NATION, batch=4)                   # 다음 날: 이어서
    assert len(idx) == e.value.total - len(skipped)
    assert sum(seen) - first == e.value.total - 8                    # 끝낸 8장은 다시 받거나 계산하지 않는다
    assert m2.partial_status(NATION) is None                         # 중간 조각은 정리됨
    assert len({r.content_id for r in idx.refs}) == len(idx)


def test_small_images_option_uses_firstimage2(tmp_path):
    item = tour_item("1", "경복궁", "red")
    item["firstimage2"] = "http://tong.visitkorea.or.kr/blue.jpg"
    ref = ref_from_tour_item(item)
    assert ref.thumb_url == "https://tong.visitkorea.or.kr/blue.jpg"
    asked = []
    m = ImageMatcher(ColorEmbedder(), FakeTour(), root=tmp_path, small_images=True,
                     image_loader=lambda u: (asked.append(u), loader(u))[1])
    m._safe_load(ref)
    assert asked == ["https://tong.visitkorea.or.kr/blue.jpg"]


def test_old_index_without_thumb_field_still_loads(tmp_path):
    import json as _json
    d = tmp_path / "서울"
    d.mkdir()
    np.save(d / "vectors.npy", np.eye(1, 3, dtype="float32"))
    (d / "refs.json").write_text(_json.dumps({"model": "fake-color", "refs": [
        {"content_id": "1", "name": "a", "lat": 1, "lng": 2, "address": "", "image_url": "u"}]}), encoding="utf-8")
    assert len(CityIndex.load("서울", tmp_path, "fake-color")) == 1


def test_nation_list_page_cap_is_large_enough(matcher):
    matcher.collect_refs(NATION)
    assert matcher.tour.max_pages * 100 >= im.MAX_NATION_PHOTOS       # 50쪽(5,000곳)에서 잘리지 않는다


class NationStub(StubMatcher):
    """도시 정답지는 없고 전국 정답지만 있는 매처."""

    def index_for(self, city):
        return object() if city == NATION else None


@pytest.mark.parametrize("sims,confirmed,n_cands", [
    ([0.91, 0.89], True, 2),    # 전국: 0.90 이상이면 확정
    ([0.89, 0.85], False, 1),   # 0.88~0.90: 후보로만 (0.85는 전국 기준 미달이라 빠짐)
    ([0.87, 0.86], False, 0),   # 도시 기준(0.84)은 넘지만 전국 기준(0.88) 미달 → 보여주지 않는다
])
def test_nation_similarity_bands(sims, confirmed, n_cands):
    r = Locator(FakeSearcher(), FakeOcr([]), TripArea(), image_matcher=NationStub(sims)).locate(photo(), color_img(RED))
    assert (r.place is not None) == confirmed
    assert len(r.candidates) == n_cands
