"""하루 API 사용 횟수 기록과 한도.

공개 사이트(Streamlit Community Cloud)에서는 누구나 버튼을 누를 수 있으므로, API마다 하루에 부를 수 있는
횟수를 정해 두고(core/config.py DAILY_LIMITS) 넘으면 API를 부르지 않는다. 화면에는 안내 문구를 띄우고
캐시·추정값으로 대신 보여준다.

- 횟수는 data/usage/<이름>_<날짜>.json 에 적는다. 날짜가 바뀌면 0부터 다시 센다.
  (Community Cloud는 앱을 다시 시작하면 이 파일이 지워질 수 있다 — 그래도 하루 한도를 크게 넘지는 않게 한 장치)
- 파일에 쓸 수 없는 환경이면 메모리에만 센다 (앱이 멈추지 않게).
- ODsay는 하루 30회 제한이라 항상 센다 (travel.OdsayUsage). 나머지 API는 앱 화면에서만 센다:
  app.py가 enable_daily_limits()를 부른다. 데모·정답지 만들기 스크립트는 실행 전에 따로 확인을 받는다.
"""
from __future__ import annotations

import json
import threading
import time
from datetime import date
from pathlib import Path
from typing import Optional

from core.config import DAILY_LIMITS, USAGE_DIR
from core.errors import ApiError

_lock = threading.Lock()                 # 여러 방문자가 동시에 눌러도 횟수가 꼬이지 않게
_memory_counts: dict[str, int] = {}      # 파일에 쓸 수 없을 때 대신 세는 곳
_limits_on = False                       # 앱 화면에서만 켠다


def enable_daily_limits(on: bool = True) -> None:
    """앱 화면에서 하루 사용 한도를 켠다 (app.py 시작할 때)."""
    global _limits_on
    _limits_on = on


def limits_enabled() -> bool:
    return _limits_on


class DailyUsage:
    """API 하나의 오늘 사용 횟수. 한도(limit)에서 여유분(margin)을 남기고 멈춘다."""

    def __init__(self, name: str, limit: int, margin: int = 0, folder: Optional[Path] = None,
                 today: Optional[date] = None):
        self.name = name
        self.limit = limit
        self.margin = margin
        # folder를 주지 않으면 그때그때 USAGE_DIR을 쓴다 (테스트에서 임시 폴더로 바꿀 수 있게)
        self.folder = Path(folder) if folder is not None else Path(USAGE_DIR)
        self.today = today or date.today()

    @property
    def path(self) -> Path:
        return self.folder / f"{self.name}_{self.today:%Y%m%d}.json"

    def _read(self) -> dict:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _write(self, data: dict) -> None:
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(data), encoding="utf-8")
        except OSError:
            pass  # 쓸 수 없는 폴더면 메모리 기록(_memory_counts)만 쓴다

    def used(self) -> int:
        try:
            on_disk = int(self._read().get("count", 0))
        except (TypeError, ValueError):
            on_disk = 0
        return max(on_disk, _memory_counts.get(str(self.path), 0))

    def remaining(self) -> int:
        return max(0, self.limit - self.used())

    def can_call(self) -> bool:
        """남은 횟수가 여유분보다 많을 때만 부른다."""
        return self.remaining() > self.margin and not self.blocked()

    def record(self) -> None:
        data = self._read()
        count = self.used() + 1
        _memory_counts[str(self.path)] = count
        self._write({**data, "count": count})

    def exhaust(self) -> None:
        """API가 '오늘 한도 초과'라고 답하면 오늘은 더 부르지 않는다."""
        _memory_counts[str(self.path)] = self.limit
        self._write({**self._read(), "count": self.limit})

    # --- 잠깐 멈추기: 키·IP 인증 실패처럼 다시 불러도 실패할 것이 뻔할 때 ---
    def block(self, reason: str, minutes: int = 60) -> None:
        """minutes 동안 부르지 않는다 (예: 공개 사이트의 IP가 ODsay에 등록되지 않음)."""
        self._write({**self._read(), "blocked_until": time.time() + minutes * 60, "blocked_reason": reason})

    def blocked(self) -> Optional[str]:
        """멈춘 상태면 이유(예: "key_or_ip"), 아니면 None."""
        data = self._read()
        try:
            if float(data.get("blocked_until", 0)) > time.time():
                return str(data.get("blocked_reason") or "blocked")
        except (TypeError, ValueError):
            pass
        return None


def spend(name: str, api_name: str) -> None:
    """API를 실제로 부르기 직전에 한 번 부른다. 한도가 켜져 있고 오늘 횟수를 다 썼으면 ApiError("daily_limit")."""
    if not _limits_on or name not in DAILY_LIMITS:
        return
    with _lock:
        usage = DailyUsage(name, DAILY_LIMITS[name])
        if not usage.can_call():
            raise ApiError("daily_limit", api_name, f"하루 {usage.limit}회")
        usage.record()
