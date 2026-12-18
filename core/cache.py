"""API 응답 디스크 캐시.

같은 요청(같은 API, 같은 파라미터)은 다시 보내지 않고 저장된 응답을 쓴다.
- 쿼터(하루 호출 제한)를 아끼고
- 인터넷이 끊겨도 한 번 본 결과는 다시 보여줄 수 있다.

파일 하나에 응답 하나를 JSON으로 저장한다: .cache/<namespace>/<해시>.json
"""
from __future__ import annotations

import hashlib
import json
import threading
from collections import OrderedDict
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


class MemoryCache(DiskCache):
    """디스크에 쓰지 않고 메모리에만 두는 캐시 (공개 사이트용, app.py).

    방문자가 입력한 장소 이름이나 사진 위치가 든 요청이 서버 디스크에 남지 않게 한다.
    메모리가 작은 서버(2.7GB)라 전체 크기(대략 max_mb)를 넘으면 오래된 것부터 버린다.
    """

    def __init__(self, max_mb: float = 30.0):
        super().__init__(root=CACHE_DIR, read_only=False)
        self.max_bytes = int(max_mb * 1024 * 1024)
        self._items: "OrderedDict[str, str]" = OrderedDict()  # 키 → 응답 JSON 글자 (꺼낼 때마다 새 객체로)
        self._size = 0
        self._lock = threading.Lock()  # 여러 방문자가 같이 쓴다

    def get(self, namespace: str, params: dict) -> Optional[Any]:
        key = namespace + ":" + self.make_key(params)
        with self._lock:
            item = self._items.get(key)
            if item is None:
                return None
            self._items.move_to_end(key)  # 최근에 쓴 것은 뒤로 (버릴 때 앞에서부터)
        return json.loads(item)

    def set(self, namespace: str, params: dict, response: Any) -> None:
        key = namespace + ":" + self.make_key(params)
        raw = json.dumps(response, ensure_ascii=False)
        with self._lock:
            if key in self._items:
                self._size -= len(self._items.pop(key))
            self._items[key] = raw
            self._size += len(raw)
            while self._size > self.max_bytes and len(self._items) > 1:
                self._size -= len(self._items.popitem(last=False)[1])
