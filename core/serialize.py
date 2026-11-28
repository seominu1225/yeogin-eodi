"""TripState와 공용 dataclass를 JSON으로 저장·불러오기.

데모 모드는 미리 분석한 결과(demo/cache/demo_trip.json)를 불러와 외부 API 없이 동작한다.
dataclass마다 "__type__" 이름을 적어 두고, 불러올 때 그 이름으로 다시 만든다.
bytes(썸네일)는 base64 글자로, datetime은 ISO 글자로 바꾼다.
"""
from __future__ import annotations

import base64
import dataclasses
import json
from datetime import datetime
from pathlib import Path
from typing import Any

from core import models
from core.trip import TripState

# 저장·불러오기를 허용하는 dataclass 목록 (이름 → 클래스)
_TYPES = {
    cls.__name__: cls
    for cls in (
        models.Coord, models.TripArea, models.UserHint, models.PhotoInput, models.OcrText, models.SearchHit,
        models.PlaceCandidate, models.Place, models.LocatedPhoto, models.Recommendation, models.TravelLeg,
        models.TripResult, TripState,
    )
}


def to_jsonable(obj: Any) -> Any:
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        data = {f.name: to_jsonable(getattr(obj, f.name)) for f in dataclasses.fields(obj)}
        return {"__type__": type(obj).__name__, **data}
    if isinstance(obj, bytes):
        return {"__bytes__": base64.b64encode(obj).decode()}
    if isinstance(obj, datetime):
        return {"__datetime__": obj.isoformat()}
    if isinstance(obj, dict):
        # 이동 정보 캐시처럼 키가 튜플이면 "a|b|mode" 글자로 바꾼다
        if any(isinstance(k, tuple) for k in obj):
            return {"__tuple_keys__": [[list(k), to_jsonable(v)] for k, v in obj.items()]}
        return {str(k): to_jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [to_jsonable(x) for x in obj]
    return obj


def from_jsonable(data: Any) -> Any:
    if isinstance(data, list):
        return [from_jsonable(x) for x in data]
    if not isinstance(data, dict):
        return data
    if "__bytes__" in data:
        return base64.b64decode(data["__bytes__"])
    if "__datetime__" in data:
        return datetime.fromisoformat(data["__datetime__"])
    if "__tuple_keys__" in data:
        return {tuple(k): from_jsonable(v) for k, v in data["__tuple_keys__"]}
    if "__type__" in data:
        cls = _TYPES[data["__type__"]]
        kwargs = {k: from_jsonable(v) for k, v in data.items() if k != "__type__"}
        if cls is models.OcrText and isinstance(kwargs.get("box"), list):
            kwargs["box"] = tuple(kwargs["box"])
        return cls(**kwargs)
    return {k: from_jsonable(v) for k, v in data.items()}


def save_trip(trip: TripState, path: Path, keep_originals: bool = False) -> None:
    """TripState를 JSON 파일로 저장. 원본 사진(GPS 등 메타데이터 포함)은 기본적으로 넣지 않는다."""
    data = to_jsonable(trip)
    if not keep_originals:
        data["photo_bytes"] = {}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def load_trip(path: Path) -> TripState:
    return from_jsonable(json.loads(Path(path).read_text(encoding="utf-8")))
