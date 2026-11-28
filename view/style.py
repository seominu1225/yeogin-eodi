"""화면 꾸미기(CSS)와 작은 HTML 조각 모음.

기본 위젯으로 안 되는 부분(카드, 배지, 번호 원)만 여기서 꾸민다.
색은 직접 쓰지 않고 CSS 변수(--accent, --bg, --card, --text …)로 쓰며,
라이트·다크 값을 따로 정의한다 (CLAUDE.md 8-5장, 8-5-1장 색표).
"""
from __future__ import annotations

import base64
import html
from functools import lru_cache

from core.config import ASSETS_DIR

LIGHT = {
    "accent": "#FF6B4A", "accent-soft": "#FFE9E3", "text": "#14213D", "sub": "#728094",
    "bg": "#F7F9FB", "card": "#FFFFFF", "border": "#EDF0F3", "empty": "#DCE3EA",
    "blue": "#0077B6", "blue-soft": "#E0EFF8", "amber": "#E8A33D",
    "ok-bg": "#E6F4EA", "ok-text": "#1C6B3A", "warn-bg": "#FFF4E0", "warn-text": "#8A5A00",
    "chip-on-bg": "#14213D", "chip-on-text": "#FFFFFF", "selected-border": "#14213D", "input-bg": "#FFFFFF", "input-bg-side": "#F7F9FB",
    "line": "#14213D",
}
DARK = {
    "accent": "#FF6B4A", "accent-soft": "#3A2220", "text": "#E8EDF5", "sub": "#9FACC0",
    "bg": "#0E1526", "card": "#172036", "border": "#232C45", "empty": "#2A3550",
    "blue": "#0077B6", "blue-soft": "#13324A", "amber": "#E8A33D",
    "ok-bg": "#163A26", "ok-text": "#8FD9A8", "warn-bg": "#3A2F16", "warn-text": "#F2C46B",
    "chip-on-bg": "#E8EDF5", "chip-on-text": "#0E1526", "selected-border": "#E8EDF5", "input-bg": "#0E1526", "input-bg-side": "#0E1526",
    "line": "#E8EDF5",
}

# 장소 번호 원·지도 마커 색 순서: 코랄 → 파랑 → 주황, 이후 반복
MARKER_COLORS = ["#FF6B4A", "#0077B6", "#E8A33D"]


def marker_color(number: int) -> str:
    """장소 번호(1부터) → 색. 목록·지도·이동 정보에서 같은 번호는 같은 색."""
    return MARKER_COLORS[(number - 1) % len(MARKER_COLORS)]


def palette(theme: str) -> dict:
    return DARK if theme == "dark" else LIGHT


def _vars(pal: dict) -> str:
    return "\n".join(f"  --{k}: {v};" for k, v in pal.items())


# 실제로 그려진 테마를 알아내 <html data-ye-theme="light|dark">로 표시하는 작은 스크립트.
# 왜 필요한가: st.context.theme.type은 "처음 열 때"와 "설정 메뉴에서 테마를 바꾼 직후"에
# 틀린 값을 줄 수 있다고 공식 문서에 적혀 있다 (GitHub issue #11920).
# 그래서 Python에서 테마를 골라 CSS를 만들면 라이트 화면에 다크 색이 나올 수 있다.
# 대신 브라우저에서 앱 배경색의 밝기를 직접 재서 속성을 달고, CSS는 그 속성을 따라간다.
# 지도(st_folium)는 같은 출처 iframe이라 그 안 문서에도 같은 속성을 달아 준다.
THEME_JS = r"""
<script>
(function () {
  if (window.__yeThemeWatch) { window.__yeThemeWatch(); return; }
  function detect() {
    var app = document.querySelector('.stApp') || document.body;
    var m = getComputedStyle(app).backgroundColor.match(/\d+(\.\d+)?/g);
    if (!m) return 'light';
    var lum = 0.299 * m[0] + 0.587 * m[1] + 0.114 * m[2];
    return lum < 128 ? 'dark' : 'light';
  }
  function apply() {
    var t = detect();
    if (document.documentElement.getAttribute('data-ye-theme') !== t) {
      document.documentElement.setAttribute('data-ye-theme', t);
    }
    document.querySelectorAll('iframe').forEach(function (f) {
      try {
        var d = f.contentDocument;
        if (d && d.documentElement.getAttribute('data-ye-theme') !== t) {
          d.documentElement.setAttribute('data-ye-theme', t);
        }
      } catch (e) {}
    });
  }
  window.__yeThemeWatch = apply;
  apply();
  setInterval(apply, 400);
})();
</script>
"""


def css(theme: str = "light") -> str:
    """앱 전체에 넣을 <style>.
    라이트·다크 색을 둘 다 넣어 두고, THEME_JS가 단 data-ye-theme 속성에 따라 바뀐다.
    theme(Python이 짐작한 값)은 스크립트가 돌기 전 아주 잠깐만 쓰는 기본값이다."""
    guess = palette(theme)
    return f"""
<style>
/* 글꼴(Pretendard)은 .streamlit/config.toml의 theme.font로 지정한다 (아이콘 글꼴을 건드리지 않도록) */
:root {{
{_vars(guess)}
}}
:root[data-ye-theme="light"] {{
{_vars(LIGHT)}
}}
:root[data-ye-theme="dark"] {{
{_vars(DARK)}
}}
/* 로고: 테마에 맞는 파일 하나만 보이게 (라이트 logo.svg, 다크 logo-dark.svg) */
.ye-logo-dark {{ display: {"inline" if theme == "dark" else "none"}; }}
.ye-logo-light {{ display: {"none" if theme == "dark" else "inline"}; }}
:root[data-ye-theme="light"] .ye-logo-dark, :root[data-ye-theme="dark"] .ye-logo-light {{ display: none; }}
:root[data-ye-theme="light"] .ye-logo-light, :root[data-ye-theme="dark"] .ye-logo-dark {{ display: inline; }}
/* 선택된 칩(st.pills)은 진한 남색 (다크: 밝은 색) */
[data-testid="stButtonGroup"] button[data-selected="true"] {{ background: var(--chip-on-bg) !important;
  color: var(--chip-on-text) !important; border-color: var(--chip-on-bg) !important; }}
[data-testid="stButtonGroup"] button[data-selected="true"] p {{ color: var(--chip-on-text) !important; }}
/* 위쪽 여백 줄이기 (콘티처럼 제목이 위에 붙게) */
[data-testid="stMainBlockContainer"] {{ padding-top: 3.6rem; }}
[data-testid="stSidebarHeader"] {{ height: 1rem; min-height: 1rem; }}
/* 큰 제목 + 회색 부제 */
.ye-title {{ font-size: 2rem; font-weight: 800; color: var(--text); margin: 0 0 .15rem 0; line-height: 1.3; }}
.ye-sub {{ color: var(--sub); font-size: .95rem; margin-bottom: .4rem; }}
/* 탭: 콘티처럼 넉넉한 간격, 선택 탭은 진한 글자 + 굵게 + 코랄 밑줄, 나머지는 보조 글자색 */
.stTabs [role="tablist"] {{ gap: 0; }}
.stTabs [role="tab"] {{ padding: 10px 18px; }}
.stTabs [role="tab"] p {{ font-size: 1rem; color: var(--sub); }}
.stTabs [aria-selected="true"] p {{ font-weight: 700; color: var(--text); }}
/* 사이드바 이동수단 체크박스: 콘티처럼 한 줄씩 옅은 배경 칸 (다크: #0E1526) */
[data-testid="stSidebar"] [data-testid="stCheckbox"] {{ background: var(--input-bg-side); border-radius: 10px;
  padding: 8px 12px; width: 100%; }}
[data-testid="stSidebar"] [data-testid="stElementContainer"]:has([data-testid="stCheckbox"]) {{ width: 100%; }}
/* 지도(st_folium iframe): 둥근 모서리 + 얇은 테두리 */
iframe[title="streamlit_folium.st_folium"] {{ border: 1px solid var(--border) !important; border-radius: 14px; }}
/* 사진 선택·구간 선택 칩은 오른쪽 위에 (콘티 02, 05) */
.st-key-sel_photo, .st-key-sel_seg {{ width: 100% !important; display: flex; justify-content: flex-end; }}
/* 코랄 큰 버튼 */
.stButton button[kind="primary"], .stDownloadButton button[kind="primary"] {{ min-height: 3rem; }}
.stButton button[kind="primary"] p, .stDownloadButton button[kind="primary"] p {{ font-size: 1.05rem; font-weight: 700; }}
/* 카드: st.container(border=True, key="card-...")에 적용 */
[class*="st-key-card"] {{ background: var(--card); border-radius: 14px; }}
/* 배지 */
.ye-badge {{ display: inline-block; padding: 2px 10px; border-radius: 999px; font-size: .78rem;
  font-weight: 600; margin: 0 4px 4px 0; background: var(--accent-soft); color: var(--accent); }}
.ye-badge.blue {{ background: var(--blue-soft); color: var(--blue); }}
.ye-badge.gray {{ background: var(--border); color: var(--sub); }}
.ye-badge.ok {{ background: var(--ok-bg); color: var(--ok-text); }}
.ye-badge.dark {{ background: var(--chip-on-bg); color: var(--chip-on-text); }}
.ye-note {{ border-radius: 10px; padding: 9px 12px; font-size: .88rem; margin: 6px 0; }}
.ye-note.ok {{ background: var(--ok-bg); color: var(--ok-text); }}
.ye-note.warn {{ background: var(--warn-bg); color: var(--warn-text); }}
.ye-note.info {{ background: var(--blue-soft); color: var(--text); }}
/* 인스타 캡처 팁 (눈에 띄게: 강조색 왼쪽 띠 + 연한 강조 배경) */
.ye-tip-insta {{ background: var(--accent-soft); border-left: 4px solid var(--accent); border-radius: 10px;
  padding: 10px 14px; margin: 10px 0 6px; color: var(--text); font-size: .9rem; line-height: 1.5; }}
.ye-tip-insta b.ye-tip-head {{ color: var(--accent); font-size: .98rem; }}
/* 위치를 못 찾았을 때 도움말 */
.ye-help {{ background: var(--bg); border: 1px solid var(--border); border-radius: 12px; padding: 12px 14px; margin: 8px 0; }}
.ye-help-title {{ font-weight: 700; color: var(--text); margin: 2px 0 6px; font-size: .92rem; }}
.ye-help-chips {{ display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 10px; }}
.ye-help-chips span {{ background: var(--card); border: 1px solid var(--border); border-radius: 999px; padding: 3px 10px;
  font-size: .8rem; color: var(--sub); }}
.ye-help ol {{ margin: 0 0 0 1.1rem; padding: 0; color: var(--text); font-size: .86rem; line-height: 1.6; }}
/* 번호 원 */
.ye-num {{ display: inline-flex; align-items: center; justify-content: center; width: 26px; height: 26px;
  border-radius: 50%; color: #fff; font-weight: 700; font-size: .85rem; flex-shrink: 0; }}
.ye-place-name {{ font-size: 1.45rem; font-weight: 800; color: var(--text); margin: 4px 0 2px; }}
.ye-row {{ display: flex; align-items: center; gap: 10px; }}
.ye-muted {{ color: var(--sub); font-size: .85rem; }}
.ye-strong {{ color: var(--text); font-weight: 700; }}
.ye-thumb-empty {{ background: var(--empty); border-radius: 10px; width: 100%; aspect-ratio: 4/3;
  display: flex; align-items: center; justify-content: center; color: var(--sub); font-size: .8rem; }}
.ye-thumb-icon {{ font-size: 1.6rem; }}
.ye-info-step {{ display: flex; gap: 12px; margin: 10px 0; }}
.ye-info-step .ye-badge {{ min-width: 42px; text-align: center; padding: 6px 4px; border-radius: 8px; }}
.ye-footer {{ color: var(--sub); font-size: .75rem; margin-top: 2.5rem; padding-top: .8rem;
  border-top: 1px solid var(--border); }}
.ye-demo-bar {{ background: var(--accent-soft); color: var(--accent); border-radius: 10px; padding: 8px 14px;
  font-weight: 600; font-size: .9rem; }}
/* 업로드 영역 점선 테두리 */
[data-testid="stFileUploaderDropzone"] {{ border: 2px dashed var(--sub); border-radius: 14px;
  background: var(--card); min-height: 150px; }}
/* 사진이 하나도 없을 때의 큰 업로드 영역 (콘티 01): 가운데 정렬 + 넉넉한 높이 */
.st-key-up_main_box [data-testid="stFileUploaderDropzone"] {{ min-height: 300px; display: flex;
  flex-direction: column; align-items: center; justify-content: center; gap: 12px; text-align: center; }}
.st-key-up_main_box [data-testid="stFileUploaderDropzone"] > * {{ flex: 0 0 auto !important; height: auto !important;
  min-height: 0 !important; }}
.st-key-up_main_box [data-testid="stFileUploaderDropzone"]::after {{ content: "또는 캡처·복사한 이미지를 Ctrl+V로 붙여넣기";
  color: var(--sub); font-size: .85rem; }}
.st-key-up_main_box [data-testid="stFileUploaderDropzone"]::before {{ content: "🖼️"; font-size: 1.6rem;
  width: 64px; height: 64px; border-radius: 50%; background: var(--accent-soft); display: flex;
  align-items: center; justify-content: center; }}
/* 코랄 큰 버튼 (type="primary") */
.stButton button[kind="primary"], .stDownloadButton button[kind="primary"] {{ font-weight: 700; border-radius: 10px; }}
.stButton button[kind="secondary"] {{ border-radius: 10px; }}
</style>
"""


def josa_ieyo(word: str) -> str:
    """'이에요/예요' 고르기: 마지막 글자에 받침이 있으면 '이에요', 없으면 '예요'.
    예: 경복궁 → 경복궁이에요, 롯데월드타워 → 롯데월드타워예요"""
    last = word.strip()[-1:] if word.strip() else ""
    if "가" <= last <= "힣":
        return word + ("이에요" if (ord(last) - 0xAC00) % 28 else "예요")
    return word + "이에요"


_DIGIT_BATCHIM = {"0": True, "1": True, "2": False, "3": True, "4": False, "5": False,
                  "6": True, "7": True, "8": True, "9": False}   # 영·일·이·삼·사·오·육·칠·팔·구


def josa(word: str, pair: str) -> str:
    """받침에 맞는 조사를 붙인다. pair: "을를", "이가", "과와" (받침 있을 때, 없을 때 순서) 또는 "으로".
    예: josa("광장시장", "을를") → 광장시장을, josa("사진 2", "이가") → 사진 2가.
    한글·숫자가 아니면(영어 이름 등) '을(를)'처럼 둘 다 적는다."""
    w = str(word).strip().rstrip("'\"’”)]」』 ")   # 따옴표·괄호 안의 마지막 글자로 판단
    last = w[-1:]
    if pair == "으로":  # 받침이 없거나 ㄹ 받침이면 '로'
        if "가" <= last <= "힣":
            jong = (ord(last) - 0xAC00) % 28
            return f"{word}{'으로' if jong not in (0, 8) else '로'}"
        if last in _DIGIT_BATCHIM:
            return f"{word}{'으로' if last in '036' else '로'}"
        return f"{word}(으)로"
    if "가" <= last <= "힣":
        has = (ord(last) - 0xAC00) % 28 != 0
    elif last in _DIGIT_BATCHIM:
        has = _DIGIT_BATCHIM[last]
    else:
        return f"{word}{pair[0]}({pair[1]})"
    return f"{word}{pair[0] if has else pair[1]}"


def esc(text) -> str:
    return html.escape(str(text or ""))


def badge(text: str, kind: str = "") -> str:
    return f'<span class="ye-badge {kind}">{esc(text)}</span>'


def num_badge(number: int, size: int = 26) -> str:
    return (f'<span class="ye-num" style="background:{marker_color(number)};width:{size}px;height:{size}px">'
            f"{number}</span>")


INSTA_TIP_HTML = (
    '<div class="ye-tip-insta"><b class="ye-tip-head">📸 인스타그램은 게시물 전체를 캡처하면 더 잘 찾아요</b><br>'
    '게시자 이름 아래 <b>위치 태그</b>, <b>본문</b>의 📍 장소, <b>해시태그</b>까지 읽어서 장소를 찾아요. '
    '사진만 잘라서 올리면 이 정보가 사라져요.</div>'
)

HARD_PHOTO_HELP_HTML = (
    '<div class="ye-help"><div class="ye-help-title">🔎 이런 사진은 찾기 어려워요</div>'
    '<div class="ye-help-chips"><span>☕ 카페·식당 내부</span><span>🍰 음식·음료</span>'
    '<span>🌊 하늘·바다·숲 풍경</span><span>🏘️ 글자 없는 골목·실내</span><span>✂️ 위치 태그가 잘린 캡처</span></div>'
    '<div class="ye-help-title">이렇게 해 보세요</div><ol>'
    '<li>장소 이름이나 <b>동네 이름</b>만 알아도 아래 칸에 적어 주세요. 그 범위 안에서 다시 찾아요</li>'
    '<li>인스타 게시물이면 <b>위치 태그가 보이게 게시물 전체</b>를 캡처해 다시 올려 주세요</li>'
    '<li>아래 <b>직접 검색</b>으로 위치를 바로 정할 수도 있어요</li></ol></div>'
)


def note(text: str, kind: str = "info") -> str:
    return f'<div class="ye-note {kind}">{esc(text)}</div>'


def title(main: str, sub: str = "") -> str:
    out = f'<div class="ye-title">{esc(main)}</div>'
    if sub:
        out += f'<div class="ye-sub">{esc(sub)}</div>'
    return out


@lru_cache(maxsize=4)
def logo_data_uri(theme: str = "light") -> str:
    """로고 SVG를 data URI로 (파일은 수정하지 않고 크기만 조절)."""
    name = "logo-dark.svg" if theme == "dark" else "logo.svg"
    data = (ASSETS_DIR / name).read_bytes()
    return "data:image/svg+xml;base64," + base64.b64encode(data).decode()


def logo_html(theme: str = "light", width: int = 150) -> str:
    """theme="auto"면 라이트·다크 로고를 둘 다 넣고 CSS가 맞는 것만 보여준다 (앱 화면용).
    "light"/"dark"는 그 파일 하나만 (HTML 내보내기 등)."""
    if theme == "auto":
        return (f'<img class="ye-logo-light" src="{logo_data_uri("light")}" width="{width}" alt="여긴어디">'
                f'<img class="ye-logo-dark" src="{logo_data_uri("dark")}" width="{width}" alt="여긴어디">')
    return f'<img src="{logo_data_uri(theme)}" width="{width}" alt="여긴어디">'


# 근거 → (배지 문구, 설명 문구)
BASIS_TEXT = {
    "user": ("직접 입력", "적어 주신 장소 이름으로 찾았어요"),
    "gps": ("GPS", "사진의 GPS 정보와 일치해요"),
    "ocr": ("OCR", "사진 속 글자를 읽어서 찾았어요"),
    "image": ("이미지", "비슷한 관광지 사진으로 추정했어요"),
    "manual": ("직접 지정", "직접 검색해서 정한 위치예요"),
}
