"""API 응답 디스크 캐시.

같은 요청(같은 API, 같은 파라미터)은 다시 보내지 않고 저장된 응답을 쓴다.
- 쿼터(하루 호출 제한)를 아끼고
- 인터넷이 끊겨도 한 번 본 결과는 다시 보여줄 수 있다.

파일 하나에 응답 하나를 JSON으로 저장한다: .cache/<namespace>/<해시>.json
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Callable, Optional

from core.config import CACHE_DIR


class DiskCache:
    def __init__(self, root: Path | str = CACHE_DIR, read_only: bool = False):
        self.root = Path(root)
        self.read_only = read_only  # 데모 모드에서는 저장하지 않는다

    @staticmethod
    def make_key(params: dict) -> str:
        """파라미터 사전을 정렬된 JSON으로 만들고 해시해 파일 이름으로 쓴다."""
        raw = json.dumps(params, sort_keys=True, ensure_ascii=False)
        return hashlib.sha1(raw.encode("utf-8")).hexdigest()

    def _path(self, namespace: str, key: str) -> Path:
        return self.root / namespace / f"{key}.json"

    def get(self, namespace: str, params: dict) -> Optional[Any]:
        path = self._path(namespace, self.make_key(params))
        if not path.exists():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))["response"]
        except (OSError, ValueError, KeyError):
            return None  # 깨진 캐시 파일은 없는 것으로 친다

    def set(self, namespace: str, params: dict, response: Any) -> None:
        if self.read_only:
            return
        path = self._path(namespace, self.make_key(params))
        path.parent.mkdir(parents=True, exist_ok=True)
        # 사람이 열어 봐도 무슨 요청이었는지 알 수 있게 요청 파라미터도 함께 저장
        data = {"params": params, "response": response}
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def get_or_fetch(self, namespace: str, params: dict, fetch: Callable[[], Any]) -> Any:
        """캐시에 있으면 그것을, 없으면 fetch()로 받아 저장한 뒤 돌려준다."""
        cached = self.get(namespace, params)
        if cached is not None:
            return cached
        response = fetch()
        self.set(namespace, params, response)
        return response
