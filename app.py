"""여긴어디 — 사진으로 찾는 여행지 (Streamlit 진입점)

이 파일은 화면 구성만 담당한다. 실제 로직은 아래 모듈에 있다.
- 상태 관리: core/trip.py (TripState)
- 위치 찾기: locate/  · 주변 추천: recommend/  · 지도·스타일: view/

Streamlit은 버튼을 누르거나 입력이 바뀔 때마다 이 파일 전체를 처음부터 다시 실행한다.
그래서 모든 결과를 st.session_state에 넣어 두고, 무거운 작업(OCR, API 조회)은 버튼을 눌렀을 때만 한다.
"""
from __future__ import annotations

import re

import streamlit as st
from streamlit_folium import st_folium

from core.cache import DiskCache
from core.config import (API_KEY_NAMES, CITIES, CITY_NONE, DEMO_API_CACHE, OCR_PUBLIC_MAX_PIXELS, REC_CATEGORY_INFO,
                         NEAR_KM, REC_DEFAULT_RADIUS_KM, demo_trip_path, get_key, get_setting, is_public_deploy)
from core.cache import MemoryCache
from core.usage import enable_daily_limits
from core.models import PhotoInput, Place, TravelLeg, TripArea
from core.intake import IntakeItem, decode_pasted, intake
from core.serialize import load_trip
from core.trip import TripState
from locate.exif_reader import PhotoOpenError, open_image
from locate.english_names import PlaceNameIndex
from core.errors import ApiError
from locate.image_match import (MODEL_DOWNLOAD_MB, MSG_HARD_PHOTOS, MSG_NEED_CITY_OR_NATION, NATION, BuildPaused,
                                ImageMatcher, OpenClipEmbedder, kogl_text)
from locate.locator import MSG_NOT_FOUND, Locator, named_place
from locate.ocr import EasyOcrEngine
from locate.place_search import KakaoPlaceSearcher
from recommend.nearby import TourApiClient, recommend_nearby, walk_minutes
from travel.travel import EstimateProvider, KakaoCarProvider, OdsayTransitProvider, OdsayUsage, TravelPlanner
from view import map_view
from view.paste_box import paste_box
from view.export import build_html, format_minutes, leg_detail
from view.style import (BASIS_TEXT, HARD_PHOTO_HELP_HTML, INSTA_TIP_HTML, THEME_JS, badge, css, esc, josa, josa_ieyo,
                        logo_html, note, num_badge, title)

st.set_page_config(layout="wide", page_title="여긴어디", page_icon=None)
# 화면에서 부르는 API는 하루 사용 한도를 지킨다 (core/usage.py, 한도는 core/config.py DAILY_LIMITS)
enable_daily_limits()
PUBLIC = is_public_deploy()  # 공개 사이트(Streamlit Community Cloud)인지

TABS = ["사진 올리기", "위치 결과", "주변 정보", "장소 목록", "이동 정보"]
MODE_LABELS = {"walk": "도보", "transit": "대중교통", "car": "자동차"}
UPLOAD_TYPES = ["jpg", "jpeg", "png", "heic", "heif"]


# ---------------------------------------------------------------
# 상태 준비
# ---------------------------------------------------------------
def init_state() -> None:
    ss = st.session_state
    ss.setdefault("trip", TripState())
    ss.setdefault("uploader_key", 0)        # 업로드 위젯을 비울 때마다 1씩 올린다
    ss.setdefault("flash", [])              # 다시 실행된 뒤에 보여줄 안내 문구
    ss.setdefault("sel_photo", None)        # 위치 결과 탭에서 고른 사진
    ss.setdefault("nearby_place", None)     # 주변 정보 탭의 기준 장소
    ss.setdefault("fix_open", {})           # 사진별 "위치가 달라요" 열림 여부
    ss.setdefault("manual_results", {})     # 사진별 직접 검색 결과
    ss.setdefault("named_results", [])      # '장소 이름으로 추가' 검색 결과
    ss.setdefault("merge_ignored", set())   # "따로 두기"를 고른 중복 장소 쌍
    # 다른 탭으로 보내는 버튼은 goto_tab에 적어 두고, 탭 위젯을 만들기 전에 반영한다
    if ss.get("goto_tab"):
        ss["main_tab"] = ss.pop("goto_tab")


def trip() -> TripState:
    return st.session_state["trip"]


def flash(msg: str, kind: str = "info") -> None:
    st.session_state["flash"].append((kind, msg))


def show_flash() -> None:
    for kind, msg in st.session_state["flash"]:
        {"success": st.success, "warning": st.warning, "error": st.error}.get(kind, st.info)(msg)
    st.session_state["flash"] = []


def current_theme() -> str:
    try:
        return st.context.theme.type or "light"
    except Exception:
        return "light"


# ---------------------------------------------------------------
# 무거운 객체·외부 서비스
# ---------------------------------------------------------------
@st.cache_resource(show_spinner="글자 인식 모델을 불러오는 중이에요 (처음 한 번만)")
def get_ocr_engine() -> EasyOcrEngine:
    """EasyOCR Reader는 무거워서 앱 전체에서 한 번만 만든다 (모델은 처음 사진을 읽을 때 불러온다).
    공개 사이트는 메모리가 2.7GB뿐이라 사진을 100만 화소 이하로 줄여 읽는다."""
    return EasyOcrEngine(max_pixels=OCR_PUBLIC_MAX_PIXELS if PUBLIC else None)


@st.cache_resource(show_spinner=False)
def _public_cache() -> MemoryCache:
    """공개 사이트용 API 응답 캐시: 방문자가 입력한 장소 이름·사진 위치가 든 요청을 디스크에 남기지 않고
    메모리에만 둔다 (앱이 다시 시작되면 사라진다). 같은 검색은 다시 부르지 않아 하루 한도도 아낀다."""
    return MemoryCache()


def live_cache():
    """데모가 아닐 때 장소 검색·길찾기 응답을 둘 캐시. 내 PC에서는 디스크(.cache/), 공개 사이트에서는 메모리."""
    return _public_cache() if PUBLIC else None


def is_demo() -> bool:
    return st.session_state.get("demo", False)


def get_searcher() -> KakaoPlaceSearcher:
    """장소 검색. 데모 모드에서는 저장된 응답만 쓰고 API를 부르지 않는다."""
    if is_demo():
        return KakaoPlaceSearcher(api_key="", cache=DiskCache(DEMO_API_CACHE, read_only=True), offline=True)
    return KakaoPlaceSearcher(cache=live_cache())


def get_tour() -> TourApiClient:
    if is_demo():
        return TourApiClient(service_key="", cache=DiskCache(DEMO_API_CACHE, read_only=True), offline=True)
    return TourApiClient()


@st.cache_resource(show_spinner=False)
def _image_matcher_resource():
    """(확장) 이미지 유사도. open_clip이 설치되어 있지 않으면 None (기능만 빠지고 앱은 그대로).
    설정 IMAGE_MATCH = "off"(Secrets 또는 환경변수)면 끈다: 공개 사이트에서 메모리가 모자랄 때 모델(약 600MB)을 안 불러오게."""
    if get_setting("IMAGE_MATCH").lower() in ("0", "off", "false", "no"):
        return None
    try:
        import open_clip  # noqa: F401  설치 여부만 확인 (모델은 실제로 쓸 때 불러온다)
    except ImportError:
        return None
    return ImageMatcher(OpenClipEmbedder(), TourApiClient())


@st.cache_resource(show_spinner=False)
def _name_index_resource():
    """영어 장소 이름 찾기용 TourAPI 국문 이름 목록 (scripts/build_place_names.py로 만든 파일). 없으면 None."""
    return PlaceNameIndex.load()


def get_name_index():
    return None if is_demo() else _name_index_resource()


def get_image_matcher():
    if is_demo():  # 데모 모드는 저장된 결과만 쓴다
        return None
    return _image_matcher_resource()


def build_image_index(city: str) -> None:
    """사이드바 버튼을 눌렀을 때만: 도시 대표 사진 임베딩을 처음 계산한다 (진행률 표시)."""
    matcher = get_image_matcher()
    if matcher is None:
        return
    missing = missing_keys(["TOUR_API_KEY"])
    if missing:
        flash("TOUR_API_KEY가 설정되어 있지 않아(.env 또는 Streamlit Secrets) 관광지 대표 사진을 받을 수 없어요.", "warning")
        return
    bar = st.progress(0.0, text="사진 모양 찾기 준비 중")
    try:
        idx, skipped = matcher.build_index(city, progress=lambda f, m: bar.progress(min(f, 1.0), text=m))
    except ApiError as e:
        flash(e.user_message + " 받은 만큼은 저장돼 있어 다음에 이어서 만들어요.", "warning")
        return
    except BuildPaused as p:
        flash(f"{p.done:,}/{p.total:,}장까지 만들었어요. 다음에 이어서 만들어요.", "info")
        return
    except Exception as e:  # 모델 다운로드 실패 등
        flash(f"사진 모양 찾기를 준비하지 못했어요: {e}", "warning")
        return
    finally:
        bar.empty()
    msg = f"{city} 관광지 {len(idx):,}곳의 사진 모양을 준비했어요. 글자가 없는 사진도 찾아볼 수 있어요."
    if skipped:
        msg += f" (사진을 받지 못한 {len(skipped)}곳은 건너뛰었어요)"
    flash(msg, "success")


def trip_area() -> TripArea:
    city = st.session_state.get("city", CITY_NONE)
    city = None if city == CITY_NONE else city
    center, radius = CITIES.get(city, (None, 20)) if city else (None, 20)
    modes = [m for m in MODE_LABELS if st.session_state.get(f"mode_{m}", m in ("walk", "transit"))]
    return TripArea(city=city, center=center, radius_km=radius, modes=modes)


def missing_keys(names: list[str]) -> list[str]:
    return [API_KEY_NAMES[n] for n in names if not get_key(n)]


# ---------------------------------------------------------------
# 사진 받기 (이어서 추가하기)
# ---------------------------------------------------------------
def ingest(files) -> None:
    """업로드 위젯의 사진을 '내 사진 목록'으로 옮긴다. 그 뒤 위젯은 key를 바꿔 비운다."""
    if not files:
        return
    apply_intake([IntakeItem(f.name, f.getvalue(), "upload") for f in files])
    st.session_state["uploader_key"] += 1  # 위젯 비우기
    st.rerun()


def ingest_pasted(payload) -> None:
    """붙여넣기(Ctrl+V·버튼)로 받은 이미지를 업로드와 똑같이 '내 사진 목록'에 넣는다."""
    if not payload:
        return
    items, msgs = decode_pasted(payload)
    for kind, msg in msgs:
        flash(msg, kind)
    if items:
        apply_intake(items)
    st.rerun()


def apply_intake(items: list[IntakeItem]) -> None:
    rep = intake(trip(), items)  # 10장 제한, 중복 확인, 열 수 없는 파일 건너뛰기 (core/intake.py)
    for kind, msg in rep.messages:
        flash(msg, kind)


def uploader(where: str, label: str, compact: bool = False) -> None:
    files = st.file_uploader(
        label, type=UPLOAD_TYPES, accept_multiple_files=True,
        key=f"up_{where}_{st.session_state['uploader_key']}",
        label_visibility="collapsed" if compact else "visible",
    )
    ingest(files)


# ---------------------------------------------------------------
# 작업 (버튼을 눌렀을 때만 실행)
# ---------------------------------------------------------------
def run_locate() -> None:
    pending = trip().pending_photos()
    if not pending:
        return
    missing = [] if is_demo() else missing_keys(["KAKAO_REST_API_KEY"])
    if missing:
        flash(f"{', '.join(missing)}가 설정되어 있지 않아요. 장소 검색 없이는 위치를 찾기 어려워요. "
              "사이드바의 '데모 모드로 체험하기'를 눌러 보세요.", "warning")
    bar = st.progress(0.0, text="준비 중")
    area = trip_area()
    engine = None
    if not is_demo():  # 데모 모드에서는 OCR도 돌리지 않는다
        try:
            engine = get_ocr_engine()
        except Exception:
            flash("글자 인식 모델을 불러오지 못해 OCR 없이 찾았어요. (인터넷 연결 확인 후 다시 시도)", "warning")
    for i, photo in enumerate(pending):
        num = trip().photo_number(photo.photo_id)

        def progress(step: str, i=i, num=num):
            bar.progress(i / len(pending), text=f"사진 {num} · {step}")

        locator = Locator(get_searcher(), engine, area, progress, image_matcher=get_image_matcher(),
                          name_index=get_name_index())
        try:
            image = open_image(trip().photo_bytes[photo.photo_id])
        except PhotoOpenError:
            image = None
        located = locator.locate(photo, image)
        trip().apply_located(located)
    bar.progress(1.0, text="완료")
    found = sum(1 for p in pending if trip().located[p.photo_id].place)
    flash(f"사진 {len(pending)}장 중 {found}장의 위치를 찾았어요.", "success" if found else "warning")
    st.session_state["sel_photo"] = pending[0].photo_id
    st.session_state["goto_tab"] = "위치 결과"
    st.rerun()


def load_recommendations(place: Place, radius_km: float) -> None:
    missing = [] if is_demo() else missing_keys(["KAKAO_REST_API_KEY", "TOUR_API_KEY"])
    with st.spinner(f"{place.name} 주변을 찾는 중이에요"):
        recs, warns = recommend_nearby(place, get_searcher(), get_tour(), radius_km, exclude=trip().places)
    if missing and not warns:
        warns = [f"{', '.join(missing)}가 없어 일부 결과만 보여요."]
    t = trip()
    t.recs[place.place_id] = recs
    t.rec_radius[place.place_id] = radius_km
    t.rec_warnings[place.place_id] = warns


# ---------------------------------------------------------------
# 버튼 콜백 (위젯 값을 바꾸는 일은 콜백에서 해야 한다)
# ---------------------------------------------------------------
def go_nearby(place_id: str) -> None:
    st.session_state["nearby_place"] = place_id
    st.session_state["goto_tab"] = "주변 정보"


def go_tab(name: str) -> None:
    st.session_state["goto_tab"] = name


def toggle_fix(photo_id: str) -> None:
    st.session_state["fix_open"][photo_id] = not st.session_state["fix_open"].get(photo_id, False)


def delete_photo(photo_id: str) -> None:
    num = trip().photo_number(photo_id)
    trip().remove_photo(photo_id)
    if st.session_state.get("sel_photo") == photo_id:
        st.session_state["sel_photo"] = None
    flash(f"{josa(f'사진 {num}', '을를')} 지웠어요.", "info")


def choose_candidate(photo_id: str, cand) -> None:
    place = trip().confirm_candidate(photo_id, cand)
    st.session_state["fix_open"][photo_id] = False
    st.session_state["manual_results"].pop(photo_id, None)
    if place:
        flash("위치를 " + josa(f"'{place.name}'", "으로") + " 정했어요.", "success")


def add_recommended(place: Place) -> None:
    if trip().add_recommended(place):
        flash(josa(f"'{place.name}'", "을를") + " 내 장소 목록 끝에 추가했어요.", "success")


def add_named_place(cand) -> None:
    """'장소 이름으로 추가'에서 고른 곳을 장소 목록 끝에 넣는다."""
    st.session_state["named_results"] = []
    place = named_place(cand)
    if trip().add_recommended(place):
        flash(josa(f"'{place.name}'", "을를") + " 내 장소 목록 끝에 추가했어요.", "success")
    else:
        flash("이미 목록에 있는 장소예요.", "info")


def named_place_form() -> None:
    """사진 없이 장소 이름으로 추가하기 (예: 사진은 없지만 꼭 가고 싶은 곳)."""
    with st.expander("➕ 사진 없이 장소 이름으로 추가", expanded=False):
        with st.form("named_form", border=False):
            q = st.text_input("장소 이름이나 주소", key="named_q", placeholder="예: 경복궁", label_visibility="collapsed")
            if st.form_submit_button("검색"):
                locator = Locator(get_searcher(), None, trip_area())
                st.session_state["named_results"] = locator.search_manual(q) if q.strip() else []
                if locator.api_errors:
                    st.warning(locator.api_errors[0].user_message)
                elif not st.session_state["named_results"]:
                    st.info("검색 결과가 없어요. 다른 이름으로 검색해 보세요." if not is_demo()
                            else "데모 모드에서는 미리 저장한 장소만 검색돼요 (예: 경복궁).")
        for i, c in enumerate(st.session_state.get("named_results", [])[:6]):
            col1, col2 = st.columns([4, 1])
            col1.markdown(f"**{esc(c.name)}**<br><span class='ye-muted'>{esc(c.address)}</span>", unsafe_allow_html=True)
            col2.button("추가", key=f"named_{i}", on_click=add_named_place, args=(c,))


def merge_places(keep_id: str, drop_id: str) -> None:
    trip().remove_place(drop_id)
    flash("같은 장소를 하나로 합쳤어요.", "success")


def reset_all() -> None:
    keep = {"city", "mode_walk", "mode_transit", "mode_car"}
    for k in list(st.session_state.keys()):
        if k not in keep:
            del st.session_state[k]


def start_demo() -> None:
    """미리 분석해 둔 데모 결과(잠실 사진 3장)를 불러온다. 외부 API·OCR은 부르지 않는다."""
    reset_all()
    try:
        st.session_state["trip"] = load_trip(demo_trip_path())
    except Exception:
        flash("데모 데이터를 불러오지 못했어요. (demo/cache/demo_trip.json 확인)", "error")
        return
    st.session_state["demo"] = True
    st.session_state["city"] = "서울"
    st.session_state["goto_tab"] = "위치 결과"


def stop_demo() -> None:
    reset_all()
    st.session_state["city"] = CITY_NONE
    st.session_state["goto_tab"] = "사진 올리기"


# ---------------------------------------------------------------
# 사이드바
# ---------------------------------------------------------------
def image_match_panel() -> None:
    """(확장) 사진 모양 찾기 상태와 준비 버튼. 무거운 작업이라 버튼을 눌렀을 때만 실행한다.
    도시를 골랐으면 그 도시 정답지, 안 골랐으면 전국 정답지 (도시에서 못 찾으면 전국으로도 비교한다)."""
    matcher = get_image_matcher()
    if matcher is None:
        return
    city = trip_area().city
    nation = matcher.index_for(NATION)
    if city:
        idx = matcher.index_for(city)
        if idx is not None:
            extra = " · 못 찾으면 전국에서도" if nation is not None else ""
            st.caption(f"📷 사진 모양 찾기 준비됨 · {city} 관광지 {len(idx):,}곳{extra}")
            return
        if PUBLIC:  # 공개 사이트에서는 정답지를 새로 만들지 않는다 (수십 분, TourAPI 호출이 많고 메모리도 많이 쓴다)
            if nation is not None:
                st.caption(f"📷 사진 모양 찾기 준비됨 · 전국 관광지 {len(nation):,}곳과 비교")
            return
        with st.popover("📷 사진 모양 찾기 준비", width="stretch"):
            st.markdown(f"**{city}** 관광지 대표 사진과 비교해 글자가 없는 사진의 위치도 찾아봐요.")
            st.caption(f"처음 한 번만: 모델 내려받기 약 {MODEL_DOWNLOAD_MB}MB(이미 받았으면 생략) · "
                       "관광지·문화시설 중 대표 사진이 있는 곳 전부(서울 약 1,300곳 · TourAPI 100건마다 1회 조회) · "
                       "사진은 비교 계산에만 쓰고 저장하지 않아요 · 몇 분 걸려요")
            st.caption(MSG_HARD_PHOTOS)
            if st.button("준비 시작", type="primary", key=f"img_index_{city}"):
                build_image_index(city)
                st.rerun()
        return
    # 도시를 고르지 않았을 때: 전국 정답지
    if nation is not None:
        st.caption(f"📷 사진 모양 찾기 준비됨 · 전국 관광지 {len(nation):,}곳")
        return
    if PUBLIC:
        return
    status = matcher.partial_status(NATION)
    label = (f"📷 전국 정답지 이어서 만들기 ({status[0]:,}/{status[1]:,})" if status
             else "📷 전국 정답지 만들기")
    st.caption("📷 " + MSG_NEED_CITY_OR_NATION)
    with st.popover(label, width="stretch"):
        st.markdown("**전국** 관광지·문화시설 대표 사진(약 1만 5천 곳)과 비교해, 도시를 모르는 사진도 찾아봐요.")
        st.caption("오래 걸려요(수십 분). 중간에 멈추거나 창을 닫아도 다음에 **이어서** 만들어요. "
                   "터미널에서 `python scripts/build_image_index.py`로 만드는 것을 권해요 (예상 호출 수·용량을 먼저 보여줘요). "
                   "사진은 비교 계산에만 쓰고 저장하지 않아요.")
        st.caption(MSG_HARD_PHOTOS)
        if st.button("여기서 만들기", key="img_index_nation"):
            build_image_index(NATION)
            st.rerun()


def sidebar(theme: str) -> None:
    with st.sidebar:
        st.markdown(logo_html(theme, 150), unsafe_allow_html=True)
        st.caption("사진으로 찾는 여행지")
        st.selectbox("여행 도시", [CITY_NONE, *CITIES.keys()], key="city")
        st.caption("도시를 정하면 인식이 더 정확해져요")
        image_match_panel()
        st.markdown("**이동수단**")
        for m, label in MODE_LABELS.items():
            st.checkbox(label, value=m in ("walk", "transit"), key=f"mode_{m}")
        with st.popover("＋ 사진 추가", width="stretch"):
            uploader("side", "사진을 더 올리면 목록 끝에 이어서 추가돼요")
        # 붙여넣기: 사이드바는 어느 탭에서나 그려지므로 여기서 Ctrl+V를 듣는다 (listen=True는 화면에 하나만)
        ingest_pasted(paste_box("paste_side", listen=True, compact=True))
        st.divider()
        has_demo = demo_trip_path().exists()
        st.button("데모 모드로 체험하기", width="stretch", key="demo_btn", on_click=start_demo,
                  disabled=not has_demo)
        st.caption("예시 사진 3장과 장소 4곳으로 모든 기능을 바로 볼 수 있어요" if has_demo
                   else "데모 데이터가 아직 없어요 (scripts/build_demo.py로 만들어요)")
        if trip().photos:
            with st.popover("처음부터 다시", width="stretch"):
                st.write("올린 사진과 결과를 모두 지울까요?")
                st.button("네, 모두 지우기", type="primary", on_click=reset_all, key="reset_yes")


# ---------------------------------------------------------------
# 제목 (상황에 맞게 바뀐다)
# ---------------------------------------------------------------
def header(tab: str) -> None:
    """tab: 지금 열린 탭 이름"""
    t = trip()
    n_photos, n_places = len(t.photos), len(t.places)
    sel = st.session_state.get("sel_photo")
    if sel not in t.located:  # 아직 고른 사진이 없으면 첫 번째 분석 결과
        sel = next((p.photo_id for p in t.photos if p.photo_id in t.located), None)
    if tab == "위치 결과" and sel:
        lp = t.located[sel]
        if lp.place:
            main = f"여기는 {josa_ieyo(lp.place.name)}"
            sub = "사진 속 정보로 찾은 위치예요. 다르면 '위치가 달라요'로 고칠 수 있어요"
        elif lp.candidates:  # 후보는 있지만 확정하지 못함 — '못 찾았다'고 하면 아래 후보 목록과 어긋난다
            main, sub = "어디인지 확실하지 않아요", "아래 후보 중 맞는 곳을 고르거나 직접 검색해 주세요"
        else:
            main, sub = "이 사진은 위치를 찾지 못했어요", "아래에서 직접 검색해 위치를 정할 수 있어요"
    elif tab == "주변 정보" and t.places:
        p = t.get_place(st.session_state.get("nearby_place") or "") or t.places[0]
        main, sub = f"{p.name} 근처에는 이런 곳이 있어요", "반경 안의 장소를 가까운 순으로 보여줘요"
    elif tab == "이동 정보" and n_places >= 2:
        main, sub = f"{t.places[0].name}에서 {t.places[-1].name}까지", "이웃한 두 장소 사이의 이동 방법이에요"
    elif t.located:
        main = f"사진 {n_photos}장, 장소 {n_places}곳을 찾았어요"
        sub = "사진을 더 올리면 이어서 분석해요"
    else:
        main = "사진 한 장이면, 여기가 어딘지 알려드려요"
        sub = "2장 이상 올리면 장소 사이의 거리와 이동 방법까지 보여줘요"
    st.markdown(title(main, sub), unsafe_allow_html=True)


# ---------------------------------------------------------------
# ① 사진 올리기
# ---------------------------------------------------------------
def tab_upload() -> None:
    t = trip()
    left, right = st.columns([3, 2], gap="large")
    with left:
        if not t.photos:
            with st.container(key="up_main_box"):
                uploader("main", "사진을 끌어다 놓거나 눌러서 올리세요 · Ctrl+V로 붙여넣기 · JPG, PNG, HEIC · 한 번에 최대 10장")
        else:
            st.markdown(f"**올린 사진 {len(t.photos)}장**")
            cols = st.columns(3)
            for i, photo in enumerate(t.photos):
                with cols[i % 3]:
                    photo_tile(photo, i + 1)
            with cols[len(t.photos) % 3]:
                with st.popover("＋ 추가", width="stretch"):
                    uploader("add", "사진을 더 올리면 목록 끝에 이어서 추가돼요 · Ctrl+V로 붙여넣기도 돼요")
        # 붙여넣기 버튼 (Ctrl+V는 사이드바의 컴포넌트가 화면 전체에서 듣는다)
        with st.container(key="paste_main_box"):
            ingest_pasted(paste_box("paste_main", listen=False))
        st.markdown(INSTA_TIP_HTML, unsafe_allow_html=True)
    with right:
        if not t.photos and not is_demo() and demo_trip_path().exists():
            # 처음 들어온 사람이 데모 모드를 바로 찾게: 사이드바(휴대폰에서는 접혀 있음)뿐 아니라 첫 화면에도 둔다
            with st.container(border=True, key="card-demo"):
                st.markdown("**처음이신가요? 사진 없이 먼저 둘러보세요**")
                st.markdown('<div class="ye-muted">예시 사진 3장과 장소 4곳(롯데월드 → 롯데월드몰 → 롯데월드타워 → 경복궁)으로 '
                            '위치 찾기, 주변 정보, 이동 방법까지 모든 기능을 바로 볼 수 있어요.</div>',
                            unsafe_allow_html=True)
                st.button("데모 모드로 체험하기", type="primary", width="stretch", key="demo_btn_main",
                          on_click=start_demo)
        with st.container(border=True, key="card-howto"):
            st.markdown("**이렇게 알려드려요**")
            st.markdown(
                f'<div class="ye-info-step">{badge("1장")}<div><div class="ye-strong">어디인지와 주변 정보</div>'
                '<div class="ye-muted">장소 이름, 주소, 근처 볼거리·먹을거리·잘 곳</div></div></div>'
                f'<div class="ye-info-step">{badge("2장+", "blue")}<div><div class="ye-strong">거리와 이동 방법</div>'
                '<div class="ye-muted">정한 순서대로 장소를 잇고, 도보·대중교통·자동차로 얼마나 걸리는지</div></div></div>',
                unsafe_allow_html=True,
            )
        with st.container(border=True, key="card-tip"):
            st.markdown("**더 정확하게 찾으려면**")
            st.markdown(
                '<div class="ye-muted">카메라로 찍은 <b>원본 사진</b>을 올리세요. 위치 정보(GPS)가 남아 있으면 바로 찾아요. '
                '<b>간판</b>이나 건물 이름이 보이는 사진도 좋아요. 인스타그램은 위치 태그가 보이게 '
                '<b>게시물 전체</b>를 캡처해 주세요.</div>',
                unsafe_allow_html=True,
            )
        pending = len(t.pending_photos())
        label = "여기가 어딘지 찾기" + (f" ({pending}장)" if pending and t.located else "")
        if st.button(label, type="primary", width="stretch", disabled=pending == 0, key="locate_btn"):
            run_locate()
        if t.photos and pending == 0:
            st.caption("모든 사진을 분석했어요. 사진을 더 올리면 새 사진만 분석해요.")


def retry_with_hint(photo: PhotoInput) -> None:
    """위치를 못 찾은 사진: 아는 정보(장소·동네 이름)를 적으면 그 사진만 바로 다시 찾는다."""
    with st.form(key=f"retry_{photo.photo_id}", border=False):
        text = st.text_input("아는 장소·동네 이름", value=photo.hint.place_text, key=f"retry_text_{photo.photo_id}",
                             placeholder="예: 성수동, 해운대, 카페 어니언")
        if st.form_submit_button("이 정보로 다시 찾기", type="primary", width="stretch") and text.strip():
            photo.hint.place_text = text.strip()
            trip().located.pop(photo.photo_id, None)
            # 이 탭의 위젯(사진 선택 칩 등)이 이미 만들어졌으므로, 다음 실행의 맨 앞에서 찾는다
            st.session_state["locate_now"] = True
            st.rerun()


def photo_tile(photo: PhotoInput, number: int) -> None:
    t = trip()
    lp = t.located.get(photo.photo_id)
    with st.container(border=True, key=f"card-photo-{photo.photo_id}"):
        status = "분석 전" if lp is None else (lp.place.name if lp.place else "위치 미확인")
        st.markdown(f'<div class="ye-row">{num_badge(number, 22)}<span class="ye-muted">{esc(status)}</span></div>',
                    unsafe_allow_html=True)
        st.image(photo.thumbnail, width="stretch")
        if photo.gps:
            st.caption("📍 GPS 있음")
        elif photo.source == "paste":
            st.caption("📋 붙여넣은 이미지 · GPS 없음")
        with st.expander("정보 입력", expanded=False):
            with st.form(key=f"hint_{photo.photo_id}", border=False):
                text = st.text_input("장소 이름·주소 (선택)", value=photo.hint.place_text,
                                     placeholder="예: 롯데월드, 해운대", key=f"hint_text_{photo.photo_id}")
                memo = st.text_input("메모 (선택)", value=photo.hint.memo, key=f"hint_memo_{photo.photo_id}")
                if st.form_submit_button("저장", width="stretch"):
                    changed = text.strip() != photo.hint.place_text
                    photo.hint.place_text = text.strip()
                    t.update_memo(photo.photo_id, memo.strip())
                    if changed and lp is not None:
                        # 장소 정보를 바꾸면 그 사진만 다시 분석한다
                        t.located.pop(photo.photo_id, None)
                        st.session_state["flash"].append(("info", f"{josa(f'사진 {number}', '을를')} 다시 분석할게요. '여기가 어딘지 찾기'를 눌러 주세요."))
                    st.rerun()
        st.button("삭제", key=f"del_{photo.photo_id}", on_click=delete_photo, args=(photo.photo_id,),
                  width="stretch")


# ---------------------------------------------------------------
# ② 위치 결과
# ---------------------------------------------------------------
def tab_location(theme: str) -> None:
    t = trip()
    located_ids = [p.photo_id for p in t.photos if p.photo_id in t.located]
    if not located_ids:
        st.info("사진을 올리고 '여기가 어딘지 찾기'를 누르면 여기에 결과가 나와요.")
        return
    duplicate_question()
    if st.session_state.get("sel_photo") not in located_ids:
        st.session_state["sel_photo"] = located_ids[0]
    left, right = st.columns([2, 3], gap="large")
    with right:
        st.pills("사진 선택", located_ids, key="sel_photo", required=True, label_visibility="collapsed",
                 format_func=lambda pid: f"사진 {t.photo_number(pid)}")
    pid = st.session_state["sel_photo"]
    lp = t.located[pid]
    place_num = t.place_index(lp.place.place_id) + 1 if lp.place else t.photo_number(pid)
    with left:
        st.markdown(num_badge(place_num), unsafe_allow_html=True)
        st.image(t.previews.get(pid) or lp.photo.thumbnail, width="stretch")
        if lp.photo.source == "paste" and lp.photo.gps is None:
            st.markdown(note("붙여넣은 이미지는 위치 정보(GPS)가 없어요. 사진 속 글자나 직접 적은 장소 이름으로 찾았어요."),
                        unsafe_allow_html=True)
        if lp.place:
            result_card(lp)
            b1, b2 = st.columns(2)
            b1.button("주변 둘러보기", type="primary", width="stretch", key=f"near_{pid}",
                      on_click=go_nearby, args=(lp.place.place_id,))
            b2.button("위치가 달라요", width="stretch", key=f"fix_{pid}", on_click=toggle_fix, args=(pid,))
            if st.session_state["fix_open"].get(pid):
                fix_panel(pid)
        else:
            with st.container(border=True, key=f"card-unknown-{pid}"):
                if lp.candidates:  # 확정은 못 했지만 후보가 있다 (예: 비슷한 관광지 사진)
                    st.markdown("**확실하지 않아요. 아래 후보 중 맞는 곳을 골라 주세요**")
                else:
                    st.markdown(f"**{MSG_NOT_FOUND}**")
                for w in lp.warnings:
                    if w != MSG_NOT_FOUND:
                        st.markdown(note(w, "warn"), unsafe_allow_html=True)
                if lp.ocr_texts:
                    st.caption("사진에서 읽은 글자: " + ", ".join(lp.ocr_texts[:6]))
                if not lp.candidates:
                    # 왜 못 찾았는지와 할 수 있는 일을 친절하게 (8-7장)
                    st.markdown(HARD_PHOTO_HELP_HTML, unsafe_allow_html=True)
                    retry_with_hint(lp.photo)
                fix_panel(pid)
    with right:
        focus = lp.place if lp.place else None
        if t.places:
            st_folium(map_view.places_map(t.places, theme, connect=False, focus=focus),
                      height=520, use_container_width=True, returned_objects=[], key="locmap")
        else:
            st.info("아직 지도에 표시할 장소가 없어요.")


def result_card(lp) -> None:
    place = lp.place
    with st.container(border=True, key=f"card-result-{lp.photo.photo_id}"):
        cats = [c.strip() for c in place.category.split(">")][-2:] if place.category else []
        badges = "".join(badge(c, "blue" if i else "") for i, c in enumerate(cats))
        st.markdown(badges, unsafe_allow_html=True)
        st.markdown(f'<div class="ye-place-name">{esc(place.name)}</div>'
                    f'<div class="ye-muted">{esc(place.address)}</div>', unsafe_allow_html=True)
        label, desc = BASIS_TEXT.get(place.basis, ("", ""))
        if place.basis == "ocr" and " → " in place.basis_text:   # 영어 이름 → 한국어 이름으로 바꿔 찾음
            en, ko = place.basis_text.split(" → ", 1)
            desc = f"사진 속 영어 '{en}' → 한국어 이름 " + josa(f"'{ko}'", "으로") + " 바꿔 찾았어요"
        elif place.basis == "ocr" and not re.search(r"[가-힣]", place.basis_text):   # 영어 글자 (조사를 붙이기 어렵다)
            desc = f"사진 속 영어 글자 '{place.basis_text}' 읽고 찾았어요"
        elif place.basis == "ocr":
            desc = "사진 속 글자 " + josa(f"'{place.basis_text}'", "을를") + " 읽어서 찾았어요"
        elif place.basis == "user":
            desc = "적어 주신 " + josa(f"'{place.basis_text}'", "으로") + " 찾았어요"
        elif place.basis == "image":
            desc = place.basis_text or desc
        st.markdown(f'<div class="ye-note ok">✓ {esc(desc)} {badge(label, "ok")}</div>', unsafe_allow_html=True)
        if place.basis == "image" and place.thumbnail_url:
            ref_photo(place.thumbnail_url, place.image_license)
        if lp.ocr_texts and place.basis != "ocr":
            st.caption("사진에서 읽은 글자: " + ", ".join(lp.ocr_texts[:6]))
        if place.memo:
            st.caption(f"📝 {place.memo}")
        for w in lp.warnings:
            st.markdown(note(w, "warn"), unsafe_allow_html=True)


def ref_photo(url: str, license_code: str, width: int = 200) -> None:
    """비교한 TourAPI 대표 사진. 공공누리 조건: 출처 표시, 제3유형은 변경 금지 → 원본 URL을 자르거나 고치지 않고
    그대로 보여준다(브라우저에서 크기만 줄여 표시)."""
    st.image(url, width=width)
    st.caption(f"비교한 관광지 대표 사진 · 출처: 한국관광공사 · {kogl_text(license_code)}")


def fix_panel(pid: str) -> None:
    """후보 목록에서 고르거나 직접 검색해 위치를 정한다."""
    t = trip()
    lp = t.located[pid]
    # 지금 확정된 장소를 뺀 나머지 후보
    others = [c for c in lp.candidates if not (lp.place and c.name == lp.place.name)]
    if others:
        st.markdown("**다른 후보**")
        for i, c in enumerate(others):
            label = BASIS_TEXT.get(c.basis, ("", ""))[0]
            col1, col2 = st.columns([4, 1])
            extra = f" · 유사도 {c.score:.0f}%" if c.basis == "image" else ""
            col1.markdown(f"**{esc(c.name)}** {badge(label, 'gray')}<br><span class='ye-muted'>{esc(c.address)}{extra}</span>",
                          unsafe_allow_html=True)
            if c.basis == "image" and c.image_url:
                with col1:
                    ref_photo(c.image_url, c.image_license, width=120)
            col2.button("선택", key=f"cand_{pid}_{i}", on_click=choose_candidate, args=(pid, c))
    st.markdown("**직접 검색**")
    with st.form(key=f"manual_{pid}", border=False):
        q = st.text_input("장소 이름이나 주소", key=f"manual_q_{pid}", placeholder="예: 롯데월드타워",
                          label_visibility="collapsed")
        if st.form_submit_button("검색"):
            locator = Locator(get_searcher(), None, trip_area())
            res = locator.search_manual(q) if q.strip() else []
            st.session_state["manual_results"][pid] = res
            if locator.api_errors:
                st.warning(locator.api_errors[0].user_message)
            elif not res:
                st.info("검색 결과가 없어요. 다른 이름으로 검색해 보세요.")
    for i, c in enumerate(st.session_state["manual_results"].get(pid, [])[:6]):
        col1, col2 = st.columns([4, 1])
        col1.markdown(f"**{esc(c.name)}**<br><span class='ye-muted'>{esc(c.address)}</span>", unsafe_allow_html=True)
        col2.button("선택", key=f"man_{pid}_{i}", on_click=choose_candidate, args=(pid, c))


def duplicate_question() -> None:
    """두 사진이 같은 장소로 확정되면 하나로 합칠지 묻는다."""
    t = trip()
    for a, b in t.duplicate_pairs():
        key = (a.place_id, b.place_id)
        if key in st.session_state["merge_ignored"]:
            continue
        with st.container(border=True, key=f"card-dup-{a.place_id}-{b.place_id}".replace(":", "_")):
            st.markdown(f"{josa(f'사진 {t.photo_number(a.photo_id)}', '과와')} {josa(f'사진 {t.photo_number(b.photo_id)}', '이가')} "
                        f"같은 장소(**{esc(a.name)}**)로 나왔어요. 하나로 합칠까요?")
            c1, c2, _ = st.columns([1, 1, 3])
            c1.button("하나로 합치기", key=f"merge_{a.place_id}_{b.place_id}", on_click=merge_places,
                      args=(a.place_id, b.place_id))
            if c2.button("따로 두기", key=f"keep_{a.place_id}_{b.place_id}"):
                st.session_state["merge_ignored"].add(key)
                st.rerun()


# ---------------------------------------------------------------
# ③ 주변 정보
# ---------------------------------------------------------------
CAT_CHIPS = {"all": "전체", **{k: v[0] for k, v in REC_CATEGORY_INFO.items()}}


def tab_nearby(theme: str) -> None:
    t = trip()
    if not t.places:
        st.info("위치를 찾은 장소가 생기면 주변의 볼거리·놀거리·먹을거리·잘 곳을 보여드려요.")
        return
    ids = [p.place_id for p in t.places]
    if st.session_state.get("nearby_place") not in ids:
        st.session_state["nearby_place"] = ids[0]
    left, right = st.columns([2, 3], gap="large")
    with left:
        st.selectbox("기준 장소", ids, key="nearby_place",
                     format_func=lambda i: f"{t.place_index(i) + 1}. {t.get_place(i).name}")
        base = t.get_place(st.session_state["nearby_place"])
        radius = st.select_slider("반경", [0.3, 0.5, 1.0, 1.5, 2.0, 3.0], value=REC_DEFAULT_RADIUS_KM,
                                  format_func=lambda r: f"{r:g}km", key="nearby_radius")
        loaded = base.place_id in t.recs and t.rec_radius.get(base.place_id) == radius
        if not loaded:
            if st.button("주변 정보 찾기", type="primary", width="stretch", key="load_recs"):
                load_recommendations(base, radius)
                st.rerun()
            st.caption("버튼을 누르면 한국관광공사 TourAPI와 카카오에서 주변 장소를 찾아요.")
        cat = st.pills("카테고리", list(CAT_CHIPS), key="nearby_cat", default="all", required=True,
                       format_func=lambda c: CAT_CHIPS[c], label_visibility="collapsed")
        shown: list[tuple[Place, float]] = []
        if loaded:
            for w in t.rec_warnings.get(base.place_id, []):
                st.markdown(note(w, "warn"), unsafe_allow_html=True)
            recs = t.recs[base.place_id]
            cats = list(REC_CATEGORY_INFO) if cat == "all" else [cat]
            for c in cats:
                rec = recs.get(c)
                if rec:
                    shown += [(p, d) for p, d in zip(rec.places, rec.distances_km)
                              if t.place_index(p.place_id) < 0]  # 이미 목록에 넣은 장소는 빼기
            shown.sort(key=lambda x: x[1])
            if not shown:
                st.info("주변에 없어요. 반경을 넓혀 보세요.")
            for p, d in shown:
                nearby_card(p, d)
    with right:
        st_folium(map_view.nearby_map(base, t.place_index(base.place_id) + 1, [p for p, _ in shown], radius, theme),
                  height=560, use_container_width=True, returned_objects=[], key="nearmap")


# 대표 사진이 없는 추천 장소에 보여줄 기본 아이콘 (분류 글자로 고른다)
THUMB_ICONS = [("숙박", "🛏️"), ("카페", "☕"), ("음식", "🍽️"), ("쇼핑", "🛍️"), ("축제", "🎉"), ("공연", "🎉"),
               ("레포츠", "🏃"), ("문화", "🏛️"), ("관광", "🏞️"), ("명소", "🏞️")]


def thumb_icon(p: Place) -> str:
    return next((icon for key, icon in THUMB_ICONS if key in p.category), "📍")


def nearby_card(p: Place, dist_km: float) -> None:
    with st.container(border=True, key=f"card-near-{p.place_id}".replace(":", "_")):
        c1, c2, c3 = st.columns([1, 3, 1.3], vertical_alignment="center")
        with c1:
            if p.thumbnail_url:
                st.image(p.thumbnail_url, width="stretch")
            else:  # 대표 사진이 없으면 기본 아이콘
                st.markdown(f'<div class="ye-thumb-empty ye-thumb-icon">{thumb_icon(p)}</div>', unsafe_allow_html=True)
        with c2:
            # TourAPI 데이터에는 제공 기관(한국관광공사)을 표시한다
            src = badge("출처: 한국관광공사", "gray") if p.data_source == "tourapi" else ""
            st.markdown(f'<div class="ye-strong">{esc(p.name)}</div>'
                        f'<div class="ye-muted">{esc(p.category)} {src}</div>', unsafe_allow_html=True)
        with c3:
            dist = f"{dist_km * 1000:.0f}m" if dist_km < 1 else f"{dist_km:.1f}km"
            st.markdown(f'<div class="ye-strong" style="text-align:right">도보 {walk_minutes(dist_km)}분</div>'
                        f'<div class="ye-muted" style="text-align:right">{dist}</div>', unsafe_allow_html=True)
        st.button("내 장소에 추가", key=f"add_{p.place_id}", on_click=add_recommended, args=(p,), width="stretch")


# ---------------------------------------------------------------
# ④ 장소 목록
# ---------------------------------------------------------------
def short_address(address: str) -> str:
    """'서울 송파구 올림픽로 300' → '서울 송파구' (구 단위)"""
    return " ".join(address.split()[:2])


def move_place(place_id: str, delta: int) -> None:
    trip().move_place(place_id, delta)


def set_order(place_id: str, key: str) -> None:
    trip().set_position(place_id, int(st.session_state[key]))


def remove_place(place_id: str) -> None:
    p = trip().get_place(place_id)
    trip().remove_place(place_id)
    if p:
        flash(josa(f"'{p.name}'", "을를") + " 장소 목록에서 뺐어요.", "info")


def place_thumb(p: Place):
    """장소 카드 썸네일: 사진 장소면 사진, 추천 장소면 TourAPI 대표 이미지 주소"""
    if p.photo_id:
        photo = trip().get_photo(p.photo_id)
        return photo.thumbnail if photo else None
    return p.thumbnail_url or None


def tab_places(theme: str) -> None:
    t = trip()
    if not t.places:
        st.info("위치를 찾은 장소가 여기에 순서대로 모여요.")
        named_place_form()
        return
    left, right = st.columns([2, 3], gap="large")
    n = len(t.places)
    with left:
        st.caption("사진을 올린 순서가 기본 여행 순서예요. 위·아래 버튼이나 순서 번호로 바꿀 수 있어요.")
        for i, p in enumerate(t.places, start=1):
            safe = p.place_id.replace(":", "_")
            with st.container(border=True, key=f"card-place-{safe}"):
                c0, c1, c2, c3 = st.columns([0.5, 1.2, 3.6, 1.1], vertical_alignment="center")
                c0.markdown(num_badge(i), unsafe_allow_html=True)
                thumb = place_thumb(p)
                if thumb:
                    c1.image(thumb, width="stretch")
                else:  # 사진 없는 추천 장소는 기본 아이콘
                    c1.markdown(f'<div class="ye-thumb-empty ye-thumb-icon">{thumb_icon(p)}</div>', unsafe_allow_html=True)
                src = {"photo": "", "manual": " " + badge("이름으로 추가", "gray")}.get(
                    p.source, " " + badge("추천에서 추가", "gray"))
                memo = f'<div class="ye-muted">📝 {esc(p.memo)}</div>' if p.memo else ""
                c2.markdown(f'<div class="ye-strong">{esc(p.name)}{src}</div>'
                            f'<div class="ye-muted">{esc(short_address(p.address))}</div>{memo}',
                            unsafe_allow_html=True)
                with c3:
                    st.button("▲", key=f"up_{safe}", on_click=move_place, args=(p.place_id, -1), disabled=i == 1,
                              help="위로", width="stretch")
                    st.button("▼", key=f"down_{safe}", on_click=move_place, args=(p.place_id, 1), disabled=i == n,
                              help="아래로", width="stretch")
                with st.expander("순서 번호로 옮기기", expanded=False):
                    k = f"order_{safe}_{i}"
                    st.number_input("순서 번호", 1, n, i, key=k, on_change=set_order, args=(p.place_id, k))
                    if p.source in ("recommend", "manual"):
                        st.button("목록에서 빼기", key=f"rm_{safe}", on_click=remove_place, args=(p.place_id,))
                    else:
                        st.caption("사진 장소는 '사진 올리기' 탭에서 사진을 지우면 빠져요.")
        # 요약: 총 직선거리, 예상 이동 시간 (조회한 구간의 추천 수단 기준)
        total_km = sum(a.coord.distance_km(b.coord) for a, b in t.segments())
        modes = trip_area().modes
        minutes, known = 0.0, 0
        for a, b in t.segments():
            near = a.coord.distance_km(b.coord) < NEAR_KM
            legs = [t.get_leg(a.place_id, b.place_id, m) for m in (["walk"] if near else modes)]
            legs = [leg for leg in legs if leg]
            if not legs and near:  # 가까운 구간은 API 없이 도보 추정으로 바로 계산할 수 있다
                legs = [EstimateProvider("walk").get_leg(a, b)]
            if legs:
                minutes += min(leg.duration_min for leg in legs)
                known += 1
        s1, s2 = st.columns(2)
        with s1.container(border=True, key="card-sum-km"):
            st.caption("총 직선거리")
            st.markdown(f'<div class="ye-place-name">{total_km:.1f} km</div>', unsafe_allow_html=True)
        with s2.container(border=True, key="card-sum-time"):
            st.caption("예상 이동 시간")
            st.markdown(f'<div class="ye-place-name">{format_minutes(minutes) if known else "-"}</div>',
                        unsafe_allow_html=True)
            if known < len(t.segments()):
                st.caption(f"이동 정보 탭에서 연 {known}/{len(t.segments())}구간 기준")
        named_place_form()
        st.button("이동 방법 보기", type="primary", width="stretch", key="go_travel", on_click=go_tab,
                  args=("이동 정보",), disabled=n < 2)
    with right:
        # 장소가 가까이 모이면 이름표가 겹치므로 번호만 (이름은 마우스를 올리면)
        st_folium(map_view.places_map(t.places, theme, labels=False), height=560, use_container_width=True,
                  returned_objects=[], key="placemap")


# ---------------------------------------------------------------
# ⑤ 이동 정보
# ---------------------------------------------------------------
MODE_ICONS = {"walk": "🚶", "transit": "🚇", "car": "🚗"}


def get_planner() -> TravelPlanner:
    """이동 정보 조회기. 데모 모드에서는 저장된 응답만 쓰고, 없으면 추정값."""
    if is_demo():
        cache = DiskCache(DEMO_API_CACHE, read_only=True)
        return TravelPlanner({"car": KakaoCarProvider(api_key="", cache=cache, offline=True),
                              "transit": OdsayTransitProvider(api_key="", cache=cache, offline=True)})
    return TravelPlanner({"car": KakaoCarProvider(cache=live_cache()), "transit": OdsayTransitProvider(cache=live_cache())})


def leg_card(leg: TravelLeg, recommended: bool) -> str:
    badges = (badge("추천") if recommended else "") + (badge("추정", "gray") if leg.estimated else "")
    lines = []
    if leg.mode == "transit" and leg.summary and not leg.estimated:
        lines.append(esc(leg.summary))
    lines.append(esc(leg_detail(leg)))
    if leg.estimated and leg.mode != "walk":
        lines.append("직선거리로 계산한 추정값이에요")
    border = "2px solid var(--selected-border)" if recommended else "1px solid var(--border)"
    return (f'<div style="background:var(--card);border:{border};border-radius:14px;padding:12px 16px;margin:8px 0">'
            f'<div class="ye-row"><span style="font-size:1.2rem">{MODE_ICONS[leg.mode]}</span>'
            f'<span class="ye-strong">{MODE_LABELS[leg.mode]}</span>{badges}'
            f'<span class="ye-strong" style="margin-left:auto;font-size:1.25rem">'
            f'{format_minutes(leg.duration_min)}</span></div>'
            f'<div class="ye-muted" style="margin:4px 0 0 34px">{"<br>".join(lines)}</div></div>')


def export_html() -> str:
    """HTML 내보내기. 이미 조회한 결과를 쓰고, 조회하지 않은 구간은 추정값으로 채운다 (API 호출 없음)."""
    t = trip()
    estimator = TravelPlanner({})
    segs = [(a, b, estimator.segment(a, b, trip_area().modes or ["walk"], dict(t.legs))) for a, b in t.segments()]
    thumbs = {p.photo_id: p.thumbnail for p in t.photos if p.thumbnail}
    return build_html(t.places, segs, thumbs)


def tab_travel(theme: str) -> None:
    t = trip()
    if len(t.places) < 2:
        st.info("사진을 2장 이상 올리면 장소 사이 이동 방법을 볼 수 있어요.")
        return
    seg_ids = [f"{a.place_id}|{b.place_id}" for a, b in t.segments()]
    if st.session_state.get("sel_seg") not in seg_ids:
        st.session_state["sel_seg"] = seg_ids[0]
    left, right = st.columns([2, 3], gap="large")
    with right:
        st.pills("구간", seg_ids, key="sel_seg", required=True, label_visibility="collapsed",
                 format_func=lambda s: "구간 {} → {}".format(*(t.place_index(x) + 1 for x in s.split("|"))))
    a_id, b_id = st.session_state["sel_seg"].split("|")
    a, b = t.get_place(a_id), t.get_place(b_id)
    ai, bi = t.place_index(a_id) + 1, t.place_index(b_id) + 1
    modes = trip_area().modes
    # 사용자가 이 구간을 열었을 때만 조회한다 (ODsay 하루 30회 절약). 이미 조회한 수단은 캐시를 쓴다
    with st.spinner("이동 정보를 찾는 중이에요"):
        res = get_planner().segment(a, b, modes, t.legs)
    with left:
        st.markdown(
            f'<div style="background:var(--card);border:1px solid var(--border);border-radius:14px;padding:12px 18px">'
            f'<div class="ye-row">{num_badge(ai)}<div style="flex:1;border-top:2px dashed var(--sub)"></div>'
            f'<div style="text-align:center"><div class="ye-muted">직선거리</div>'
            f'<div class="ye-strong" style="font-size:1.3rem">{res.straight_km:.2f} km</div></div>'
            f'<div style="flex:1;border-top:2px dashed var(--sub)"></div>{num_badge(bi)}</div>'
            f'<div class="ye-muted" style="text-align:center;margin-top:4px">{esc(a.name)} → {esc(b.name)}</div></div>',
            unsafe_allow_html=True,
        )
        if not res.legs:
            st.info("사이드바에서 이동수단을 하나 이상 켜 주세요.")
        for leg in res.legs:
            st.markdown(leg_card(leg, leg.mode == res.recommended), unsafe_allow_html=True)
        if res.near:
            st.markdown(note("가까워서 걸어가는 걸 추천해요", "ok"), unsafe_allow_html=True)
        elif len(modes) < 3:
            st.markdown('<div class="ye-note" style="border:1px dashed var(--border);color:var(--sub)">'
                        '다른 이동수단은 사이드바에서 켜면 여기에 나타나요</div>', unsafe_allow_html=True)
        for w in res.warnings:
            st.markdown(note(w, "warn"), unsafe_allow_html=True)
        if any(leg.mode == "transit" and not leg.estimated for leg in res.legs):
            st.caption("대중교통 정보: powered by www.ODsay.com")  # ODsay 운영정책 상표 사용 가이드
        if not is_demo():
            usage = OdsayUsage()
            if usage.blocked():
                # 공개 사이트처럼 ODsay에 등록되지 않은 IP에서는 대중교통을 조회할 수 없다 → 추정값 (이유를 계속 보여준다)
                if not any(w == ApiError("key_or_ip", "ODsay").user_message for w in res.warnings):
                    st.markdown(note(ApiError("key_or_ip", "ODsay").user_message, "warn"), unsafe_allow_html=True)
            else:
                st.caption(f"오늘 남은 대중교통 조회 {usage.remaining()}회")
        st.download_button("결과 저장하기(HTML)", data=export_html(), file_name="yeogin-eodi.html",
                           mime="text/html", type="primary", width="stretch", key="export_btn", on_click="ignore")
    with right:
        st_folium(map_view.leg_map(a, ai, b, bi, theme), height=520, use_container_width=True,
                  returned_objects=[], key="legmap")


# ---------------------------------------------------------------
# 출처 표기 (모든 탭 공통)
# ---------------------------------------------------------------
def footer() -> None:
    st.markdown(
        '<div class="ye-footer">데이터 출처: 카카오(장소 검색·길찾기) · 한국관광공사 TourAPI(주변 관광정보) · '
        "ODsay LAB(대중교통 길찾기, powered by www.ODsay.com) · 지도 © OpenStreetMap contributors</div>",
        unsafe_allow_html=True,
    )


# ---------------------------------------------------------------
# 화면 조립
# ---------------------------------------------------------------
def main() -> None:
    init_state()
    # 주소에 ?demo=1을 붙이면 바로 데모 모드로 시작 (발표·공유용 링크)
    if st.query_params.get("demo") == "1" and not st.session_state.get("demo_started"):
        st.session_state["demo_started"] = True
        if demo_trip_path().exists():
            tab = st.query_params.get("main_tab")
            start_demo()
            if tab:  # 주소로 탭을 지정했으면 그 탭 유지
                st.session_state["goto_tab"] = tab
            st.session_state["demo_started"] = True
            st.rerun()
    # 테마: Python이 아는 값(st.context.theme)은 첫 화면·테마 변경 직후에 틀릴 수 있어서
    # CSS 색·로고·지도는 브라우저가 잰 실제 테마(THEME_JS)를 따라가게 하고("auto"),
    # Python 값은 스크립트가 돌기 전 기본값으로만 쓴다.
    st.markdown(css(current_theme()), unsafe_allow_html=True)
    with st.sidebar:
        st.html(THEME_JS, unsafe_allow_javascript=True)
    theme = "auto"
    if st.session_state.pop("locate_now", False):   # '이 정보로 다시 찾기'를 눌렀을 때
        run_locate()
    sidebar(theme)
    if is_demo():
        c1, c2 = st.columns([5, 1], vertical_alignment="center")
        c1.markdown('<div class="ye-demo-bar">데모 모드 · 저장된 예시 결과예요</div>', unsafe_allow_html=True)
        c2.button("내 사진으로 해보기", on_click=stop_demo, key="stop_demo", width="stretch")
    # 제목은 열린 탭에 따라 바뀌므로, 자리만 먼저 잡아 두고 탭을 만든 뒤에 채운다
    header_slot = st.container()
    show_flash()
    # bind="query-params": 지금 탭이 주소(URL)에 남아, 새로고침해도 같은 탭이 열린다
    tabs = st.tabs(TABS, key="main_tab", on_change="rerun", bind="query-params")
    active = next((name for name, tab in zip(TABS, tabs) if tab.open), TABS[0])
    with header_slot:
        header(active)
    renderers = [tab_upload, lambda: tab_location(theme), lambda: tab_nearby(theme),
                 lambda: tab_places(theme), lambda: tab_travel(theme)]
    for tab, render in zip(tabs, renderers):
        with tab:
            # 선택된 탭만 그린다 (지도·위젯이 많아 모든 탭을 그리면 느리다)
            if tab.open is False:
                continue
            try:
                render()
            except Exception as e:  # 한 탭에 문제가 생겨도 앱 전체가 멈추지 않게
                st.error(f"화면을 그리는 중 문제가 생겼어요: {e}")
    footer()


main()
