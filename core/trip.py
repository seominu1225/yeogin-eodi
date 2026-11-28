"""여행 상태(내 사진 목록, 위치 결과, 장소 목록, 추천, 이동 정보) 관리.

Streamlit과 상관없는 순수 파이썬 코드로 두어 pytest로 확인할 수 있게 했다.
app.py는 TripState 하나를 st.session_state에 넣어 두고, 아래 함수로만 바꾼다.
(Streamlit은 화면이 바뀔 때마다 app.py 전체를 다시 실행하므로, 상태를 한곳에 모아 두는 것이 중요하다)
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from core.models import LocatedPhoto, PhotoInput, Place, PlaceCandidate, Recommendation, TravelLeg
from locate.locator import set_manual_place

MAX_PHOTOS_PER_UPLOAD = 10


@dataclass
class TripState:
    photos: list[PhotoInput] = field(default_factory=list)            # 올린 순서
    photo_bytes: dict[str, bytes] = field(default_factory=dict)       # 사진 원본 (세션 메모리에만, OCR용)
    previews: dict[str, bytes] = field(default_factory=dict)          # 화면 표시용 중간 크기 JPEG
    located: dict[str, LocatedPhoto] = field(default_factory=dict)    # 분석한 사진만
    places: list[Place] = field(default_factory=list)                 # 사용자가 정한 순서
    recs: dict[str, dict[str, Recommendation]] = field(default_factory=dict)  # 장소 ID → 카테고리 → 추천
    rec_radius: dict[str, float] = field(default_factory=dict)        # 장소 ID → 추천을 조회한 반경(km)
    rec_warnings: dict[str, list[str]] = field(default_factory=dict)
    legs: dict[tuple[str, str, str], TravelLeg] = field(default_factory=dict)  # (출발, 도착, 수단) → 이동 정보

    # ---------- 사진 ----------
    def has_photo(self, photo_id: str) -> bool:
        return any(p.photo_id == photo_id for p in self.photos)

    def add_photo(self, photo: PhotoInput, data: bytes, preview: Optional[bytes] = None) -> bool:
        """새 사진을 목록 끝에 추가. 이미 올린 사진이면 False."""
        if self.has_photo(photo.photo_id):
            return False
        self.photos.append(photo)
        self.photo_bytes[photo.photo_id] = data
        if preview:
            self.previews[photo.photo_id] = preview
        return True

    def get_photo(self, photo_id: str) -> Optional[PhotoInput]:
        return next((p for p in self.photos if p.photo_id == photo_id), None)

    def pending_photos(self) -> list[PhotoInput]:
        """아직 분석하지 않은 사진만 (이어서 추가하기)."""
        return [p for p in self.photos if p.photo_id not in self.located]

    def photo_number(self, photo_id: str) -> int:
        """사진 번호 (1부터)."""
        for i, p in enumerate(self.photos):
            if p.photo_id == photo_id:
                return i + 1
        return 0

    def remove_photo(self, photo_id: str) -> None:
        """사진 삭제: 연결된 장소와 그 장소의 추천도 빠진다. 앞뒤 장소는 새 구간으로 이어진다."""
        self.photos = [p for p in self.photos if p.photo_id != photo_id]
        self.photo_bytes.pop(photo_id, None)
        self.previews.pop(photo_id, None)
        self.located.pop(photo_id, None)
        for place in [p for p in self.places if p.photo_id == photo_id]:
            self.remove_place(place.place_id)

    # ---------- 위치 결과 ----------
    def apply_located(self, located: LocatedPhoto) -> None:
        """위치 찾기 결과 저장. 확정되었으면 장소 목록 끝에 붙인다."""
        self.located[located.photo.photo_id] = located
        if located.place:
            self._upsert_photo_place(located.place)

    def confirm_candidate(self, photo_id: str, candidate: PlaceCandidate) -> Optional[Place]:
        """'위치가 달라요'에서 고른 후보로 위치를 바꾼다. 장소 목록 안의 순서는 유지."""
        located = self.located.get(photo_id)
        if located is None:
            return None
        set_manual_place(located, candidate)
        self._upsert_photo_place(located.place)
        return located.place

    def _upsert_photo_place(self, place: Place) -> None:
        for i, p in enumerate(self.places):
            if p.place_id == place.place_id:
                if p.coord != place.coord:   # 위치가 바뀌면 그 장소의 추천·이동 정보는 다시 조회
                    self._forget_place_data(place.place_id)
                place.memo = p.memo or place.memo
                self.places[i] = place
                return
        self.places.append(place)

    def update_memo(self, photo_id: str, memo: str) -> None:
        photo = self.get_photo(photo_id)
        if photo:
            photo.hint.memo = memo
        for p in self.places:
            if p.photo_id == photo_id:
                p.memo = memo

    # ---------- 장소 목록 ----------
    def place_index(self, place_id: str) -> int:
        return next((i for i, p in enumerate(self.places) if p.place_id == place_id), -1)

    def get_place(self, place_id: str) -> Optional[Place]:
        i = self.place_index(place_id)
        return self.places[i] if i >= 0 else None

    def add_recommended(self, place: Place) -> bool:
        """추천 장소를 목록 끝에 추가. 이미 있으면 False."""
        if self.place_index(place.place_id) >= 0:
            return False
        self.places.append(place)
        return True

    def remove_place(self, place_id: str) -> None:
        self.places = [p for p in self.places if p.place_id != place_id]
        self._forget_place_data(place_id)

    def _forget_place_data(self, place_id: str) -> None:
        self.recs.pop(place_id, None)
        self.rec_radius.pop(place_id, None)
        self.rec_warnings.pop(place_id, None)
        for key in [k for k in self.legs if place_id in k[:2]]:
            del self.legs[key]

    def move_place(self, place_id: str, delta: int) -> None:
        """위(-1)·아래(+1)로 한 칸 이동. 이동 정보는 바뀐 구간만 새로 조회된다(캐시 키가 출발·도착 ID라서)."""
        i = self.place_index(place_id)
        j = i + delta
        if i < 0 or not (0 <= j < len(self.places)):
            return
        self.places[i], self.places[j] = self.places[j], self.places[i]

    def set_position(self, place_id: str, new_pos: int) -> None:
        """순서 번호(1부터)로 위치를 바꾼다."""
        i = self.place_index(place_id)
        if i < 0:
            return
        new_pos = max(1, min(new_pos, len(self.places))) - 1
        place = self.places.pop(i)
        self.places.insert(new_pos, place)

    def duplicate_pairs(self) -> list[tuple[Place, Place]]:
        """두 사진이 같은 장소로 확정된 경우 (30m 안 + 같은 이름)."""
        pairs = []
        for i, a in enumerate(self.places):
            for b in self.places[i + 1:]:
                if a.source == b.source == "photo" and a.name == b.name and a.coord.distance_km(b.coord) < 0.03:
                    pairs.append((a, b))
        return pairs

    # ---------- 이동 정보 ----------
    def segments(self) -> list[tuple[Place, Place]]:
        """이웃한 두 장소 쌍 (장소 N개 → N-1개 구간)."""
        return list(zip(self.places, self.places[1:]))

    def get_leg(self, a: str, b: str, mode: str) -> Optional[TravelLeg]:
        return self.legs.get((a, b, mode))

    def set_leg(self, leg: TravelLeg) -> None:
        self.legs[(leg.from_place_id, leg.to_place_id, leg.mode)] = leg
