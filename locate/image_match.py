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
import shutil
import threading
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
MAX_REF_PHOTOS = 2000                 # 도시 정답지 안전 상한: 대표 사진이 있는 관광지·문화시설은 전부 쓰되, 이 이상은 자른다
NATION = "전국"                       # 전국 정답지 이름 (도시를 고르지 않았을 때 비교 대상)
MAX_NATION_PHOTOS = 20000             # 전국 정답지 안전 상한 (2026-11-28 기준 관광지 12,573 + 문화시설 2,807곳)
CHECKPOINT_EVERY = 8                  # 이만큼의 묶음(batch)마다 중간 결과를 저장 → 끊겨도 이어서 만든다
MATCH_TOP_K = 3
# 코사인 유사도 기준값 — 서울 1,299곳 인덱스로 실제 측정해 정했다 (2026-11-28, docs/dev_log.md)
#   0.84 이상만 보여주면: 보여준 것 중 1위 정답 71%, 3위 안 86%, 다른 도시 사진(음성)을 잘못 보여준 비율 5%
#   0.88 이상: 1위 정답 100%, 음성 0% (표본이 작아 여유를 둔 값)
#   0.80으로 낮추면 1위 정답 50%로 떨어져 엉뚱한 후보가 많아진다
MATCH_MIN_SIMILARITY = 0.84           # 이보다 낮으면 후보를 보여주지 않고 직접 입력을 안내
MATCH_CONFIRM_SIMILARITY = 0.88       # 이 이상이면 1위를 확정, 그 사이면 후보로만 보여주고 고르게 한다
# 전국 정답지 기준값 — 전국 14,501곳으로 서울·부산 시험 사진(양성 75, 음식점 음성 40)을 재서 정했다 (2026-11-29, dev_log)
#   비교 대상이 11배 많아 비슷하게 생긴 곳(향교·서원·성당 등 전통 건물)이 많다. 도시 기준값 0.84를 그대로 쓰면
#   보여준 것 중 1위 정답이 55%뿐이라 올렸다.
#   0.88 이상만 보여주면: 1위 정답 86%, 음식점 사진을 잘못 보여준 비율 0% / 0.90 이상: 1위 정답 100%
NATION_MIN_SIMILARITY = 0.88          # 전국에서는 이 이상만 후보로
NATION_CONFIRM_SIMILARITY = 0.90      # 이 이상이면 1위를 확정

MSG_NEED_CITY = "도시를 고르면 사진 모양으로도 찾아볼 수 있어요"
MSG_NEED_CITY_OR_NATION = ("도시를 고르거나, 사이드바에서 '전국 정답지'를 만들어 두면 "
                           "모르는 장소도 사진 모양으로 찾아볼 수 있어요")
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
    thumb_url: str = ""      # 작은 대표 사진(firstimage2, 약 300px) — 정답지를 작은 사진으로 만들 때만 쓴다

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
    def https(u: str) -> str:  # 같은 주소가 https로도 열린다 (혼합 콘텐츠 경고 방지)
        return "https://" + u[len("http://"):] if u.startswith("http://") else u

    return RefPlace(
        content_id=str(item.get("contentid", "")), name=str(item.get("title", "")).strip(),
        lat=lat, lng=lng, address=str(item.get("addr1", "")).strip(), image_url=https(url),
        license=str(item.get("cpyrhtDivCd", "")), content_type=str(item.get("contenttypeid", "")),
        thumb_url=https((item.get("firstimage2") or "").strip()),
    )


def _ref_from_dict(d: dict) -> RefPlace:
    """저장된 정답지의 장소 정보 → RefPlace (예전에 만든 정답지에 없던 필드는 기본값)."""
    return RefPlace(**{k: v for k, v in d.items() if k in RefPlace.__dataclass_fields__})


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
        self._lock = threading.Lock()  # 앱에서는 모든 방문자가 같이 쓰므로 한 번에 하나씩 (메모리 절약)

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
        with self._lock:
            return self._embed(images)

    def _embed(self, images: list[Image.Image]) -> np.ndarray:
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
        refs = [_ref_from_dict(r) for r in meta.get("refs", [])]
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


class BuildPaused(Exception):
    """정답지를 만들다 멈춤 (이번 실행 사진 수 한도, TourAPI 하루 한도 등). 중간 결과는 저장돼 있어 이어서 만들 수 있다."""

    def __init__(self, done: int, total: int, reason: str):
        super().__init__(reason)
        self.done, self.total, self.reason = done, total, reason


class ImageMatcher:
    """도시별(또는 전국) 정답지를 만들고(한 번만), 사진과 가장 비슷한 관광지를 찾는다."""

    def __init__(self, embedder: ImageEmbedder, tour=None, root: Path = INDEX_DIR,
                 image_loader: Callable[[str], Image.Image] = fetch_image, small_images: bool = False):
        self.embedder = embedder
        self.tour = tour                     # recommend.nearby.TourApiClient
        self.root = root
        self.image_loader = image_loader
        self.small_images = small_images     # True면 작은 대표 사진(firstimage2)으로 계산 (내려받는 양이 약 1/60)
        self._indexes: dict[str, CityIndex] = {}

    def index_for(self, city: Optional[str]) -> Optional[CityIndex]:
        """이미 만들어 둔 정답지 (없으면 None). 정답지를 새로 만들지는 않는다."""
        if not city:
            return None
        if city not in self._indexes:
            idx = CityIndex.load(city, self.root, self.embedder.name)
            if idx is None:
                return None
            self._indexes[city] = idx
        return self._indexes[city]

    def collect_refs(self, city: str, limit: Optional[int] = None) -> list[RefPlace]:
        """TourAPI에서 그 도시(또는 전국)의 관광지·문화시설 중 대표 사진이 있는 곳을 모두 모은다.
        목록은 페이지마다 디스크 캐시되므로, 중간에 끊겨도 다시 부르면 받아 둔 페이지는 건너뛴다."""
        if city == NATION:
            limit = limit or MAX_NATION_PHOTOS
            codes: list[tuple[Optional[str], Optional[str]]] = [(None, None)]
        elif city in CITIES:
            limit = limit or MAX_REF_PHOTOS
            codes = resolve_city_codes(self.tour, city)
        else:
            raise ValueError(f"알 수 없는 도시: {city}")
        refs: dict[str, RefPlace] = {}
        for ctype in REF_CONTENT_TYPES:
            if codes:
                # 페이지 상한: 상한 사진 수를 다 받을 만큼 (전국 관광지는 1만 2천 곳이 넘어 50쪽으로는 모자랐다)
                pages = limit // REF_ROWS_PER_CALL + 1
                items = [it for regn, sg in codes
                         for it in self.tour.area_based_all(regn, sg, ctype, page_size=REF_ROWS_PER_CALL,
                                                            max_pages=pages)]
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
        url = ref.thumb_url if self.small_images and ref.thumb_url else ref.image_url
        try:
            img = self.image_loader(url)
            img.thumbnail((448, 448))
            return img
        except Exception:  # 끊긴 링크 등은 그 사진만 건너뛴다
            return None

    # --- 이어받기: 중간 결과(임베딩 조각)를 정답지 폴더의 _partial 에 저장한다 ---
    def _partial_dir(self, city: str) -> Path:
        return CityIndex.folder(city, self.root) / "_partial"

    def partial_status(self, city: str) -> Optional[tuple[int, int]]:
        """만들다 멈춘 정답지가 있으면 (끝낸 사진 수, 전체 사진 수), 없으면 None."""
        try:
            meta = json.loads((self._partial_dir(city) / "status.json").read_text(encoding="utf-8"))
            return int(meta["done"]), int(meta["total"])
        except (OSError, ValueError, KeyError):
            return None

    def _load_parts(self, city: str) -> tuple[list[RefPlace], list[np.ndarray], list[str], set[str]]:
        kept: list[RefPlace] = []
        vecs: list[np.ndarray] = []
        skipped: list[str] = []
        done_ids: set[str] = set()
        for meta_path in sorted(self._partial_dir(city).glob("part_*.json")):
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                v = np.load(meta_path.with_suffix(".npy"))
            except (OSError, ValueError):
                continue  # 저장 중에 끊긴 조각은 버리고 다시 계산한다
            if meta.get("model") != self.embedder.name or len(meta["refs"]) != len(v):
                continue
            kept += [_ref_from_dict(r) for r in meta["refs"]]
            if len(v):
                vecs.append(v)
            skipped += meta.get("skipped", [])
            done_ids |= {r["content_id"] for r in meta["refs"]} | set(meta.get("skipped_ids", []))
        return kept, vecs, skipped, done_ids

    def _save_part(self, city: str, refs: list[RefPlace], vecs: list[np.ndarray], skipped: list[RefPlace],
                   done: int, total: int) -> None:
        d = self._partial_dir(city)
        d.mkdir(parents=True, exist_ok=True)
        name = f"part_{len(list(d.glob('part_*.json'))):05d}"
        np.save(d / f"{name}.npy", np.concatenate(vecs) if vecs else np.zeros((0, 1), "float32"))
        meta = {"model": self.embedder.name, "refs": [asdict(r) for r in refs],
                "skipped": [r.name for r in skipped], "skipped_ids": [r.content_id for r in skipped]}
        # 조각(.npy)을 먼저 쓰고 설명(.json)을 나중에 써서, 중간에 끊겨도 반쪽 조각을 쓰지 않게 한다
        (d / f"{name}.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
        (d / "status.json").write_text(json.dumps({"done": done, "total": total}), encoding="utf-8")

    def build_index(self, city: str, progress: Callable[[float, str], None] = lambda f, m: None,
                    limit: Optional[int] = None, workers: int = 8, batch: int = 32,
                    max_photos: Optional[int] = None) -> tuple[CityIndex, list[str]]:
        """정답지를 만든다 (멈췄던 것이 있으면 이어서). (정답지, 사진을 못 받은 곳) 반환.

        - 사진은 batch장씩 받아(동시에 workers개) 바로 임베딩하고 버린다 — 수만 장도 메모리에 쌓이지 않는다.
        - CHECKPOINT_EVERY 묶음마다 중간 결과를 저장한다. 앱을 닫거나 끊겨도 다음에 이어서 만든다.
        - max_photos장을 새로 계산하면 BuildPaused로 멈춘다 (며칠에 나눠 만들기).
        - TourAPI 한도(ApiError)로 목록을 다 못 받으면 그대로 오류를 올린다. 받은 페이지는 캐시돼 있다."""
        progress(0.0, "관광지 목록을 불러오는 중")
        refs = self.collect_refs(city, limit)
        kept, vecs, skipped, done_ids = self._load_parts(city)
        todo = [r for r in refs if r.content_id not in done_ids]
        total = len(refs)
        done = total - len(todo)
        new_refs: list[RefPlace] = []
        new_vecs: list[np.ndarray] = []
        new_skipped: list[RefPlace] = []
        processed = 0

        def flush() -> None:
            nonlocal new_refs, new_vecs, new_skipped
            if new_refs or new_skipped:
                self._save_part(city, new_refs, new_vecs, new_skipped, done, total)
                kept.extend(new_refs)
                vecs.extend(new_vecs)
                skipped.extend(r.name for r in new_skipped)
                new_refs, new_vecs, new_skipped = [], [], []

        label = "전국" if city == NATION else city
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for n, start in enumerate(range(0, len(todo), batch), 1):
                if max_photos is not None and processed >= max_photos:
                    flush()
                    raise BuildPaused(done, total, f"이번 실행에서 {processed}장을 계산했어요")
                chunk = todo[start:start + batch]
                imgs = list(pool.map(self._safe_load, chunk))
                ok = [(r, img) for r, img in zip(chunk, imgs) if img is not None]
                new_skipped += [r for r, img in zip(chunk, imgs) if img is None]
                if ok:
                    new_vecs.append(self.embedder.embed([img for _, img in ok]))
                    new_refs += [r for r, _ in ok]
                done += len(chunk)
                processed += len(chunk)
                if n % CHECKPOINT_EVERY == 0:
                    flush()
                progress(0.03 + 0.95 * done / max(total, 1), f"{label} 사진 모양 계산 중 (대표 사진 {done}/{total})")
        flush()
        vectors = np.concatenate(vecs) if vecs else np.zeros((0, 1), "float32")
        idx = CityIndex(kept, vectors, self.embedder.name)
        idx.save(city, self.root)
        shutil.rmtree(self._partial_dir(city), ignore_errors=True)   # 다 만들었으면 중간 조각은 지운다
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
                  min_similarity: float = MATCH_MIN_SIMILARITY, scope: str = "") -> list[PlaceCandidate]:
    """유사도 결과 → 위치 후보. 1위가 기준보다 낮으면 아무 후보도 보여주지 않는다."""
    if not matches or matches[0][1] < min_similarity:
        return []
    out = []
    for ref, sim in matches:
        if sim < min_similarity:
            continue
        out.append(PlaceCandidate(
            name=ref.name, coord=ref.coord, address=ref.address, category="관광지" if ref.content_type == "12" else "문화시설",
            score=round(sim * 100, 1), basis="image", basis_text=f"비슷한 {scope + ' ' if scope else ''}관광지 사진 · 유사도 {sim * 100:.0f}%",
            place_id=f"tour:{ref.content_id}", image_url=ref.image_url, image_license=ref.license,
        ))
    return out

