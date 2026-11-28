"""클립보드 붙여넣기 (Ctrl+V / 붙여넣기 버튼).

왜 따로 만들었나 (docs/oss_choices.md 참고)
- 설치된 Streamlit 1.67의 st.file_uploader는 클립보드 붙여넣기를 지원하지 않는다 (공식 문서에 언급 없음).
- streamlit-paste-button 패키지는 버튼만 있고 Ctrl+V는 안 되며, 2024-01 이후 갱신이 없다.
- 그래서 Streamlit 공식 API인 st.components.v2.component로 HTML·JS 몇 줄짜리 컴포넌트를 만든다.
  (빌드 과정·추가 설치 없음)

동작
- listen=True인 컴포넌트는 화면 전체의 붙여넣기(Ctrl+V) 이벤트를 듣는다. 사이드바에 두어서
  어느 탭에 있든 Ctrl+V가 동작한다. 글자를 붙여넣을 때(입력 칸)는 건드리지 않고, 이미지일 때만 가져온다.
- 버튼은 브라우저 Clipboard API(navigator.clipboard.read)로 읽는다. 브라우저가 권한을 물어볼 수 있다.
- 이미지는 data URL(base64)로 Python에 보내고, core/intake.py의 decode_pasted → intake가
  파일 올리기와 똑같이 '내 사진 목록'에 넣는다 (중복 확인, 10장 제한 포함).
"""
from __future__ import annotations

from typing import Optional

import streamlit as st

_HTML = """
<div class="box">
  <button type="button" class="btn">📋 붙여넣기</button>
  <span class="hint">캡처·복사한 이미지는 <b>Ctrl+V</b>로 바로 올릴 수 있어요</span>
</div>
<div class="msg" hidden></div>
"""

# 색은 앱의 CSS 변수(--card, --border, --text, --sub, --accent)를 그대로 물려받는다 (라이트·다크 자동)
_CSS = """
.box { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.btn { font: inherit; font-size: .9rem; padding: 6px 14px; border-radius: 10px; cursor: pointer;
  background: var(--card, #fff); color: var(--text, #14213D); border: 1px solid var(--border, #EDF0F3); }
.btn.wide { width: 100%; padding: 8px 14px; }
.btn:hover { border-color: var(--accent, #FF6B4A); color: var(--accent, #FF6B4A); }
.hint { color: var(--sub, #728094); font-size: .82rem; }
.hint b { color: var(--text, #14213D); }
.msg { margin-top: 6px; font-size: .82rem; color: var(--warn-text, #8A5A00); }
"""

_JS = """
export default function (component) {
  const { setTriggerValue, parentElement, data } = component;
  const listen = !data || data.listen !== false;
  const btn = parentElement.querySelector('.btn');
  const msg = parentElement.querySelector('.msg');
  if (data && data.compact) {   // 사이드바: 설명 대신 버튼 이름에 Ctrl+V를 넣고 가로로 꽉 채운다
    parentElement.querySelector('.hint').hidden = true;
    btn.textContent = '📋 붙여넣기 (Ctrl+V)';
    btn.classList.add('wide');
  }

  function say(text) { msg.textContent = text; msg.hidden = !text; }

  // Blob(이미지) 여러 개 → data URL로 읽어 Python에 한 번에 보낸다
  function send(blobs) {
    say('');
    return Promise.all(blobs.map((b) => new Promise((resolve, reject) => {
      const r = new FileReader();
      r.onload = () => resolve({ type: b.type || 'image/png', data: r.result });
      r.onerror = reject;
      r.readAsDataURL(b);
    }))).then((items) => {
      // at(시각)을 넣어 같은 이미지를 다시 붙여넣어도 Python이 알아채게 한다 (중복 안내는 Python이)
      setTriggerValue('pasted', JSON.stringify({ items: items, at: Date.now() }));
    }).catch(() => say('이미지를 읽지 못했어요. 다시 복사해서 붙여넣어 주세요.'));
  }

  // Ctrl+V: 클립보드에 이미지 파일이 있을 때만 가져온다 (글자 붙여넣기는 그대로 둔다)
  function onPaste(e) {
    const cd = e.clipboardData;
    if (!cd) return;
    let files = Array.from(cd.files || []);
    if (!files.length) {
      files = Array.from(cd.items || []).filter((i) => i.kind === 'file')
        .map((i) => i.getAsFile()).filter(Boolean);
    }
    if (!files.length) return;
    e.preventDefault();
    const images = files.filter((f) => (f.type || '').startsWith('image/'));
    if (!images.length) { say('이미지만 붙여넣을 수 있어요.'); return; }
    send(images);
  }

  // 붙여넣기 버튼: Clipboard API로 읽는다
  btn.onclick = async () => {
    if (!navigator.clipboard || !navigator.clipboard.read) {
      say('이 브라우저는 버튼으로 붙여넣기를 지원하지 않아요. Ctrl+V를 눌러 주세요.');
      return;
    }
    try {
      const entries = await navigator.clipboard.read();
      const blobs = [];
      for (const it of entries) {
        const t = it.types.find((x) => x.startsWith('image/'));
        if (t) blobs.push(await it.getType(t));
      }
      if (!blobs.length) { say('클립보드에 이미지가 없어요. 사진을 복사하거나 캡처한 뒤 눌러 주세요.'); return; }
      send(blobs);
    } catch (err) {
      say('클립보드를 읽지 못했어요. 브라우저의 클립보드 권한을 허용하거나 Ctrl+V를 눌러 주세요.');
    }
  };

  if (listen) {
    // 화면 전체에서 하나만 듣도록: 이전에 붙인 듣기를 떼고 새로 붙인다
    if (window.__yeoginPasteOff) window.__yeoginPasteOff();
    document.addEventListener('paste', onPaste);
    const off = () => document.removeEventListener('paste', onPaste);
    window.__yeoginPasteOff = off;
    return () => { off(); if (window.__yeoginPasteOff === off) window.__yeoginPasteOff = null; };
  }
}
"""

# 컴포넌트 등록은 한 번만 (같은 이름을 여러 번 등록하면 경고가 난다)
_paste_component = st.components.v2.component("yeogin_paste", html=_HTML, css=_CSS, js=_JS)


def paste_box(key: str, listen: bool = True, compact: bool = False) -> Optional[str]:
    """붙여넣기 버튼(+ Ctrl+V 듣기)을 그리고, 이번 실행에서 붙여넣은 내용(JSON 문자열)이 있으면 돌려준다.
    listen=False면 버튼만 (Ctrl+V는 다른 곳에 둔 컴포넌트 하나가 맡는다)."""
    try:
        res = _paste_component(key=key, data={"listen": listen, "compact": compact},
                               on_pasted_change=lambda: None)
    except Exception:  # 컴포넌트를 못 그려도 앱은 계속 (파일 올리기는 그대로 된다)
        return None
    return getattr(res, "pasted", None)
