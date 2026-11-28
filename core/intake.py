"""사진 받기: 파일 올리기와 클립보드 붙여넣기를 같은 길로 '내 사진 목록'에 넣는다.

화면(app.py)과 떼어 두어 pytest로 바로 확인할 수 있다.
- 한 번에 최대 10장 (넘으면 앞의 10장만)
- 내용 해시로 중복 확인 ("이미 올린 사진이에요")
- 열 수 없는 파일은 그 사진만 건너뛴다
- 붙여넣은 이미지는 보통 위치 정보(GPS)가 없으므로 안내 문구를 남긴다
"""
from __future__ import annotations

import base64
import binascii
import json
from dataclasses import dataclass, field

from core.models import PhotoInput, UserHint
from core.trip import MAX_PHOTOS_PER_UPLOAD, TripState
from locate.exif_reader import PhotoOpenError, file_hash, make_thumbnail, open_image, read_gps, read_taken_at

MSG_PASTE_NO_GPS = ("붙여넣은 이미지는 위치 정보(GPS)가 없어요. 사진 속 글자(OCR)나 "
                    "직접 적은 장소 이름으로 찾아요. 아는 장소라면 '정보 입력'에 적어 주세요.")


@dataclass
class IntakeItem:
    """받은 파일 한 개 (이름, 내용, 어디서 왔는지)."""
    name: str
    data: bytes
    source: str = "upload"   # "upload" | "paste"


@dataclass
class IntakeReport:
    added: list[str] = field(default_factory=list)              # 새로 넣은 사진 ID
    messages: list[tuple[str, str]] = field(default_factory=list)  # (종류, 문장) — 화면 알림용


def intake(trip: TripState, items: list[IntakeItem]) -> IntakeReport:
    """파일들을 '내 사진 목록' 끝에 추가한다. 이미 분석한 사진과 결과는 건드리지 않는다."""
    rep = IntakeReport()
    if not items:
        return rep
    if len(items) > MAX_PHOTOS_PER_UPLOAD:
        rep.messages.append(("warning", f"한 번에 최대 {MAX_PHOTOS_PER_UPLOAD}장까지 올릴 수 있어요. "
                                        f"앞의 {MAX_PHOTOS_PER_UPLOAD}장만 받았어요."))
        items = items[:MAX_PHOTOS_PER_UPLOAD]
    pasted_no_gps = 0
    for it in items:
        pid = file_hash(it.data)
        if trip.has_photo(pid) or pid in rep.added:
            rep.messages.append(("info", f"'{it.name}'은(는) 이미 올린 사진이에요."))
            continue
        try:
            img = open_image(it.data)
            photo = PhotoInput(
                photo_id=pid, file_path="", thumbnail=make_thumbnail(img, 320),
                taken_at=read_taken_at(img), gps=read_gps(img), hint=UserHint(),
                file_name=it.name, source=it.source,
            )
            preview = make_thumbnail(img, 900)
        except PhotoOpenError:
            rep.messages.append(("warning", f"'{it.name}'은(는) 열 수 없는 사진이라 건너뛰었어요. "
                                            "(손상되었거나 지원하지 않는 형식)"))
            continue
        trip.add_photo(photo, it.data, preview)
        rep.added.append(pid)
        if it.source == "paste" and photo.gps is None:
            pasted_no_gps += 1
    if rep.added:
        how = "붙여넣었어요" if all(i.source == "paste" for i in items) else "추가했어요"
        rep.messages.append(("success", f"사진 {len(rep.added)}장을 {how}. "
                                        "'여기가 어딘지 찾기'를 누르면 새 사진만 분석해요."))
    if pasted_no_gps:
        rep.messages.append(("info", MSG_PASTE_NO_GPS))
    return rep


_EXT = {"image/png": "png", "image/jpeg": "jpg", "image/gif": "gif", "image/webp": "webp",
        "image/bmp": "bmp", "image/heic": "heic", "image/heif": "heif"}


def decode_pasted(payload: str | None) -> tuple[list[IntakeItem], list[tuple[str, str]]]:
    """붙여넣기 컴포넌트가 보낸 JSON → IntakeItem 목록.
    형식: {"items": [{"type": "image/png", "data": "data:image/png;base64,...."}], "at": 시각}
    잘못된 항목은 건너뛰고 안내 문구를 돌려준다."""
    items: list[IntakeItem] = []
    msgs: list[tuple[str, str]] = []
    if not payload:
        return items, msgs
    try:
        raw = json.loads(payload).get("items", [])
    except (ValueError, AttributeError):
        return items, [("warning", "붙여넣은 내용을 읽지 못했어요. 다시 복사해서 붙여넣어 주세요.")]
    for i, entry in enumerate(raw, start=1):
        mime = str(entry.get("type", "")) if isinstance(entry, dict) else ""
        url = str(entry.get("data", "")) if isinstance(entry, dict) else ""
        if not mime.startswith("image/") or ";base64," not in url:
            msgs.append(("warning", "이미지가 아닌 내용은 붙여넣을 수 없어요. 사진을 복사하거나 캡처해 주세요."))
            continue
        try:
            data = base64.b64decode(url.split(";base64,", 1)[1], validate=True)
        except (binascii.Error, ValueError):
            msgs.append(("warning", "붙여넣은 이미지가 손상되어 건너뛰었어요."))
            continue
        name = "붙여넣은 이미지" + (f" {i}" if len(raw) > 1 else "") + "." + _EXT.get(mime, "png")
        items.append(IntakeItem(name, data, "paste"))
    return items, msgs
