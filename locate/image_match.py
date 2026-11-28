"""(확장, CLAUDE.md 15장) 이미지 유사도로 글자 없는 사진의 위치 추정.

흐름
1. 여행 도시가 정해지면 TourAPI(위치기반 관광정보)로 그 도시의 관광지·문화시설 대표 사진 URL과 좌표를 받는다.
2. 대표 사진을 내려받아 open_clip으로 "사진 모양 숫자(임베딩)"를 계산하고, 도시별 인덱스로 저장한다 (한 번만).
   - 저장하는 것은 임베딩 숫자와 장소 정보(이름·좌표·사진 URL·공공누리 유형)뿐이다.
   - TourAPI 사진 파일 자체는 디스크에 저장하지 않는다 (메모리에서 계산 후 버림, CLAUDE.md 11장).
3. OCR까지 실패한 사진만 임베딩해 가장 비슷한 관광지 상위 3개를 찾는다 (근거 "image").
4. 가장 높은 유사도가 기준값보다 낮으면 후보를 보여주지 않는다 (엉뚱한 후보보다 "직접 입력" 안내가 낫다).

모델: open_clip ViT-B-32 / laion2b_s34b_b79k (CPU에서 동작, 선택 이유는 docs/oss_choices.md).
유사도: 임베딩을 길이 1로 맞춘 뒤 내적(= 코사인 유사도). FAISS IndexFlatIP로 찾고,
faiss가 설치되어 있지 않으면 NumPy로 같은 계산을 한다.
"""
from __future__ import annotations

import io
import json
import re
from concurrent.futures import ThreadPoolExecutor
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable, Optional

import numpy as np
import requests
from PIL import Image

from core.config import CITIES, DATA_DIR
from core.models import Coord, PlaceCandidate

MODEL_NAME = "ViT-B-32"
MODEL_PRETRAINED = "laion2b_s34b_b79k"
MODEL_DOWNLOAD_MB = 605              # Hugging Face laion/CLIP-ViT-B-32-laion2B-s34B-b79K 가중치 파일 크기

INDEX_DIR = DATA_DIR / "image_index"  # .gitignore (임베딩 캐시)
REF_CONTENT_TYPES = ("12", "14")      # TourAPI 관광지, 문화시설 (랜드마크가 있는 곳)
REF_ROWS_PER_CALL = 100              # TourAPI 한 번에 받는 건수 (페이지를 넘기며 전부 받는다)
MAX_REF_PHOTOS = 2000                 # 안전 상한: 대표 사진이 있는 관광지·문화시설은 전부 쓰되, 이 이상은 자른다
MATCH_TOP_K = 3
# 코사인 유사도 기준값 — 서울 1,299곳 인덱스로 실제 측정해 정했다 (2026-11-28, docs/dev_log.md)
#   0.84 이상만 보여주면: 보여준 것 중 1위 정답 71%, 3위 안 86%, 다른 도시 사진(음성)을 잘못 보여준 비율 5%
#   0.88 이상: 1위 정답 100%, 음성 0% (표본이 작아 여유를 둔 값)
#   0.80으로 낮추면 1위 정답 50%로 떨어져 엉뚱한 후보가 많아진다
MATCH_MIN_SIMILARITY = 0.84           # 이보다 낮으면 후보를 보여주지 않고 직접 입력을 안내
MATCH_CONFIRM_SIMILARITY = 0.88       # 이 이상이면 1위를 확정, 그 사이면 후보로만 보여주고 고르게 한다

MSG_NEED_CITY = "도시를 고르면 사진 모양으로도 찾아볼 수 있어요"
MSG_INDEX_NOT_READY = ("사이드바의 '사진 모양 찾기 준비'를 누르면 글자가 없는 사진도 "
                       "비슷한 관광지 사진으로 찾아볼 수 있어요")
MSG_LOW_SIMILARITY = ("비슷한 관광지 사진을 찾지 못했어요. 장소 이름을 '정보 입력'에 직접 적거나 "
                      "'위치가 달라요'에서 검색해 주세요")
MSG_HARD_PHOTOS = "카페 내부·음식 사진처럼 랜드마크가 없는 사진은 사진 모양으로 찾기 어려워요"

# 공공누리 유형 → 화면 표기 (www.kogl.or.kr 확인, docs/oss_choices.md)
KOGL_TEXT = {
    "Type1": "공공누리 제1유형(출처표시)",
    "Type3": "공공누리 제3유형(출처표시+변경금지)",
}


def kogl_text(code: str) -> str:
    return KOGL_TEXT.get(code, "공공누리 이용 조건 확인 필요")


@dataclass
class RefPlace:
    """비교 대상 관광지 한 곳 (TourAPI 항목에서 필요한 것만)."""
    content_id: str
    name: str
    lat: float
    lng: float
    address: str
    image_url: str
    license: str = ""        # cpyrhtDivCd: "Type1" | "Type3"
    content_type: str = ""

    @property
    def coord(self) -> Coord:
        return Coord(self.lat, self.lng)


def ref_from_tour_item(item: dict) -> Optional[RefPlace]:
    """TourAPI 항목 → RefPlace. 대표 사진이나 좌표가 없으면 None."""
    url = (item.get("firstimage") or "").strip()
    if not url:
        return None
    try:
        lat, lng = float(item["mapy"]), float(item["mapx"])
    except (KeyError, TypeError, ValueError):
        return None
    if url.startswith("http://"):  # 같은 주소가 https로도 열린다 (혼합 콘텐츠 경고 방지)
        url = "https://" + url[len("http://"):]
    return RefPlace(
        content_id=str(item.get("contentid", "")), name=str(item.get("title", "")).strip(),
        lat=lat, lng=lng, address=str(item.get("addr1", "")).strip(), image_url=url,
        license=str(item.get("cpyrhtDivCd", "")), content_type=str(item.get("contenttypeid", "")),
    )


# ---------------------------------------------------------------
# 임베딩 (사진 → 숫자 벡터)
# ---------------------------------------------------------------
class ImageEmbedder(ABC):
    """사진 → 길이 1인 벡터. 테스트에서는 가짜 구현으로 바꾼다."""

    name = "embedder"

    @abstractmethod
    def embed(self, images: list[Image.Image]) -> np.ndarray:
        """(사진 수, 차원) float32, 각 행의 길이는 1"""


class OpenClipEmbedder(ImageEmbedder):
    """open_clip 모델. 처음 쓸 때 한 번만 불러온다 (app.py에서는 st.cache_resource로 감싼다)."""

    def __init__(self, model_name: str = MODEL_NAME, pretrained: str = MODEL_PRETRAINED, batch_size: int = 16):
        self.model_name, self.pretrained, self.batch_size = model_name, pretrained, batch_size
        self.name = f"{model_name}/{pretrained}"
        self._model = None
        self._preprocess = None

    def _load(self):
        if self._model is None:
            import open_clip  # 무거워서 필요할 때만 불러온다
            import torch
            torch.set_grad_enabled(False)
            model, _, preprocess = open_clip.create_model_and_transforms(self.model_name, pretrained=self.pretrained)
            model.eval()
            self._model, self._preprocess = model, preprocess
        return self._model, self._preprocess

    def embed(self, images: list[Image.Image]) -> np.ndarray:
        import torch
        model, preprocess = self._load()
        out = []
        for i in range(0, len(images), self.batch_size):
            batch = torch.stack([preprocess(im.convert("RGB")) for im in images[i:i + self.batch_size]])
            with torch.no_grad():
                feats = model.encode_image(batch)
            out.append(feats.float().cpu().numpy())
        return normalize(np.concatenate(out) if out else np.zeros((0, 512), "float32"))


def normalize(vecs: np.ndarray) -> np.ndarray:
    vecs = np.asarray(vecs, dtype="float32")
    if vecs.ndim == 1:
        vecs = vecs[None, :]
    norms = np.linalg.norm(vecs, axis=1, keepdims=True)
    return vecs / np.maximum(norms, 1e-12)


# ---------------------------------------------------------------
# 도시별 인덱스 (임베딩 + 장소 정보)
# ---------------------------------------------------------------
def _slug(text: str) -> str:
    return re.sub(r"[^0-9A-Za-z가-힣_-]+", "_", text).strip("_") or "city"


class CityIndex:
    """한 도시의 대표 사진 임베딩. 비슷한 사진 찾기는 FAISS(있으면) 또는 NumPy."""

    def __init__(self, refs: list[RefPlace], vectors: np.ndarray, model: str = ""):
        self.refs = refs
        self.vectors = normalize(vectors) if len(refs) else np.zeros((0, 1), "float32")
        self.model = model
        self._faiss = None
        try:
            import faiss  # 선택 사항: 없으면 NumPy로 같은 계산
            if len(refs):
                idx = faiss.IndexFlatIP(self.vectors.shape[1])  # 길이 1 벡터의 내적 = 코사인 유사도
                idx.add(self.vectors)
                self._faiss = idx
        except ImportError:
            pass

    def __len__(self) -> int:
        return len(self.refs)

    def search(self, query: np.ndarray, k: int = MATCH_TOP_K) -> list[tuple[RefPlace, float]]:
        if not len(self.refs):
            return []
        q = normalize(query)
        k = min(k, len(self.refs))
        if self._faiss is not None:
            scores, ids = self._faiss.search(q, k)
            pairs = zip(ids[0].tolist(), scores[0].tolist())
        else:
            sims = self.vectors @ q[0]
            order = np.argsort(-sims)[:k]
            pairs = ((int(i), float(sims[i])) for i in order)
        return [(self.refs[i], float(s)) for i, s in pairs if i >= 0]

    # --- 저장·불러오기 (임베딩과 장소 정보만, 사진 파일은 저장하지 않는다) ---
    @staticmethod
    def folder(city: str, root: Path = INDEX_DIR) -> Path:
        return root / _slug(city)

    def save(self, city: str, root: Path = INDEX_DIR) -> Path:
        d = self.folder(city, root)
        d.mkdir(parents=True, exist_ok=True)
        np.save(d / "vectors.npy", self.vectors)
        meta = {"city": city, "model": self.model, "refs": [asdict(r) for r in self.refs]}
        (d / "refs.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
        return d

    @classmethod
    def load(cls, city: str, root: Path = INDEX_DIR, model: str = "") -> Optional["CityIndex"]:
        d = cls.folder(city, root)
        try:
            meta = json.loads((d / "refs.json").read_text(encoding="utf-8"))
            vectors = np.load(d / "vectors.npy")
        except (OSError, ValueError):
            return None
        if model and meta.get("model") and meta["model"] != model:
            return None  # 다른 모델로 만든 인덱스는 섞어 쓰지 않는다
        refs = [RefPlace(**r) for r in meta.get("refs", [])]
        if len(refs) != len(vectors):
            return None
        return cls(refs, vectors, meta.get("model", ""))


# ---------------------------------------------------------------
# 인덱스 만들기 + 사진 맞추기
# ---------------------------------------------------------------
def fetch_image(url: str, timeout: float = 15.0) -> Image.Image:
    """대표 사진을 메모리로만 받는다 (디스크에 저장하지 않음)."""
    res = requests.get(url, timeout=timeout)
    res.raise_for_status()
    img = Image.open(io.BytesIO(res.content))
    img.load()
    return img.convert("RGB")


class ImageMatcher:
    """도시별 인덱스를 만들고(한 번만), 사진과 가장 비슷한 관광지를 찾는다."""

    def __init__(self, embedder: ImageEmbedder, tour=None, root: Path = INDEX_DIR,
                 image_loader: Callable[[str], Image.Image] = fetch_image):
        self.embedder = embedder
        self.tour = tour                     # recommend.nearby.TourApiClient (location_based 사용)
        self.root = root
        self.image_loader = image_loader
        self._indexes: dict[str, CityIndex] = {}

    def index_for(self, city: Optional[str]) -> Optional[CityIndex]:
        """이미 만들어 둔 인덱스 (없으면 None). 인덱스를 새로 만들지는 않는다."""
        if not city:
            return None
        if city not in self._indexes:
            idx = CityIndex.load(city, self.root, self.embedder.name)
            if idx is None:
                return None
            self._indexes[city] = idx
        return self._indexes[city]

    def collect_refs(self, city: str, limit: int = MAX_REF_PHOTOS) -> list[RefPlace]:
        """TourAPI에서 그 도시의 관광지·문화시설 중 대표 사진이 있는 곳을 모두 모은다 (상한 limit)."""
        if city not in CITIES:
            raise ValueError(f"알 수 없는 도시: {city}")
        codes = resolve_city_codes(self.tour, city)
        refs: dict[str, RefPlace] = {}
        for ctype in REF_CONTENT_TYPES:
            if codes:
                items = [it for regn, sg in codes
                         for it in self.tour.area_based_all(regn, sg, ctype, page_size=REF_ROWS_PER_CALL)]
            else:  # 코드를 못 찾은 도시는 반경 검색으로 (빠지는 곳이 있을 수 있다)
                center, radius_km = CITIES[city]
                items = self.tour.location_based_all(center, int(radius_km * 1000), ctype, page_size=REF_ROWS_PER_CALL)
            for item in items:
                ref = ref_from_tour_item(item)
                if ref and ref.content_id not in refs:
                    refs[ref.content_id] = ref
        # 관광지·문화시설을 번갈아 넣어, 상한에 걸려도 한쪽으로 치우치지 않게 한다
        by_type = [[r for r in refs.values() if r.content_type == t] for t in REF_CONTENT_TYPES]
        mixed = [r for group in _interleave(by_type) for r in group]
        others = [r for r in refs.values() if r.content_type not in REF_CONTENT_TYPES]
        return (mixed + others)[:limit]

    def _safe_load(self, ref: RefPlace) -> Optional[Image.Image]:
        """대표 사진 한 장을 메모리로 받아 작게 줄인다 (모델 입력은 224px라 충분). 실패하면 None."""
        try:
            img = self.image_loader(ref.image_url)
            img.thumbnail((448, 448))
            return img
        except Exception:  # 끊긴 링크 등은 그 사진만 건너뛴다
            return None

    def build_index(self, city: str, progress: Callable[[float, str], None] = lambda f, m: None,
                    limit: int = MAX_REF_PHOTOS, workers: int = 8, batch: int = 32) -> tuple[CityIndex, list[str]]:
        """도시 인덱스를 처음 만든다. (인덱스, 사진을 못 받은 곳) 반환.
        사진은 batch장씩 받아(동시에 workers개) 바로 임베딩하고 버린다 — 수천 장도 메모리에 쌓이지 않는다."""
        progress(0.0, "관광지 목록을 불러오는 중")
        refs = self.collect_refs(city, limit)
        kept: list[RefPlace] = []
        vecs: list[np.ndarray] = []
        skipped: list[str] = []
        total = max(len(refs), 1)
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for start in range(0, len(refs), batch):
                chunk = refs[start:start + batch]
                imgs = list(pool.map(self._safe_load, chunk))
                ok = [(r, img) for r, img in zip(chunk, imgs) if img is not None]
                skipped += [r.name for r, img in zip(chunk, imgs) if img is None]
                if ok:
                    vecs.append(self.embedder.embed([img for _, img in ok]))
                    kept += [r for r, _ in ok]
                done = start + len(chunk)
                progress(0.03 + 0.95 * done / total, f"사진 모양 계산 중 (대표 사진 {done}/{len(refs)})")
        vectors = np.concatenate(vecs) if vecs else np.zeros((0, 1), "float32")
        idx = CityIndex(kept, vectors, self.embedder.name)
        idx.save(city, self.root)
        self._indexes[city] = idx
        progress(1.0, f"준비 완료 ({len(kept)}곳)")
        return idx, skipped

    def match(self, image: Image.Image, city: str, k: int = MATCH_TOP_K) -> list[tuple[RefPlace, float]]:
        idx = self.index_for(city)
        if idx is None or not len(idx):
            return []
        return idx.search(self.embedder.embed([image]), k)


# 법정동 코드표(ldongCode2)에서 시·도 이름으로 바로 안 찾아지는 도시는 이 시·도 안의 시·군·구에서 찾는다.
# 코드는 2026-11-28 ldongCode2 실제 응답으로 확인 (광주·전남은 "전남광주통합특별시" 12로 바뀌어 있었다)
CITY_PROVINCE_HINT = {
    "광주": ("12",), "여수": ("12", "46"), "수원": ("41",), "춘천": ("51",), "강릉": ("51",), "속초": ("51",),
    "전주": ("52",), "경주": ("47",), "포항": ("47",), "통영": ("48",), "제주": ("50",), "서귀포": ("50",),
}


def resolve_city_codes(tour, city: str) -> list[tuple[str, Optional[str]]]:
    """도시 이름 → [(시·도 코드, 시·군·구 코드 또는 None)]. 못 찾으면 []."""
    try:
        provinces = tour.ldong_codes()
    except Exception:
        return []
    for p in provinces:
        code, name = str(p.get("code", "")), str(p.get("name", ""))
        if name.startswith(city):
            return [(code[:2], code[2:])] if len(code) == 5 else [(code, None)]  # 세종은 5자리(36110)
    for regn in CITY_PROVINCE_HINT.get(city, ()):
        try:
            subs = tour.ldong_codes(regn)
        except Exception:
            continue
        found = [str(s.get("code")) for s in subs if str(s.get("name", "")).replace(" ", "").startswith(city)]
        if found:
            return [(regn, c) for c in found]
    return []


def _interleave(groups: list[list[RefPlace]]) -> list[list[RefPlace]]:
    out = []
    for i in range(max((len(g) for g in groups), default=0)):
        out.append([g[i] for g in groups if i < len(g)])
    return out


def to_candidates(matches: list[tuple[RefPlace, float]],
                  min_similarity: float = MATCH_MIN_SIMILARITY) -> list[PlaceCandidate]:
    """유사도 결과 → 위치 후보. 1위가 기준보다 낮으면 아무 후보도 보여주지 않는다."""
    if not matches or matches[0][1] < min_similarity:
        return []
    out = []
    for ref, sim in matches:
        if sim < min_similarity:
            continue
        out.append(PlaceCandidate(
            name=ref.name, coord=ref.coord, address=ref.address, category="관광지" if ref.content_type == "12" else "문화시설",
            score=round(sim * 100, 1), basis="image", basis_text=f"비슷한 관광지 사진 · 유사도 {sim * 100:.0f}%",
            place_id=f"tour:{ref.content_id}", image_url=ref.image_url, image_license=ref.license,
        ))
    return out

