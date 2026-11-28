"""1단계: 영어 이름을 카카오 키워드 검색(전국)에 그대로 넣으면 맞는 곳이 1위로 나오는지."""
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]; sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(Path(__file__).parent))
from cases import CASES, HARD
CASES = CASES + HARD if "--all" in sys.argv else (HARD if "--hard" in sys.argv else CASES)
from locate.locator import Locator, NATIONWIDE
from locate.place_search import KakaoPlaceSearcher

lc = Locator(KakaoPlaceSearcher())
ok = 0
for en, ko in CASES:
    hits = lc._search(en, NATIONWIDE)
    top = hits[0].name if hits else "(없음)"
    good = bool(hits) and ko.replace(" ", "") in hits[0].name.replace(" ", "")
    ok += good
    print(f"{'O' if good else 'X'} {en:<28} → {top}  [{', '.join(h.name for h in hits[1:3])}]")
print(f"카카오 그대로: {ok}/{len(CASES)}")
