<p align="center"><img src="assets/logo.svg" alt="여긴어디" width="220"></p>

<h1 align="center">여긴어디 — 사진으로 찾는 여행지</h1>

<p align="center">가고 싶은 곳의 사진만 올리면, 어디인지 찾아 주고<br>주변 즐길 거리와 장소 사이 이동 방법까지 지도 위에 보여주는 웹 서비스</p>

<p align="center"><img src="docs/images/screenshots/location.png" alt="위치 결과 화면" width="860"></p>

> 오픈소스 SW를 활용한 응용 프로그램 개발 과제 (1인 개발). 화면 캡처는 개발 중 예시 데이터로 찍은 것입니다.

## 1. 해결하려는 문제
인스타그램에서 본 멋진 장소, 저장해 둔 사진… 막상 여행을 가려면 **"여기가 어디지?"** 부터 막힙니다.
캡처한 사진은 위치 정보(GPS)가 지워져 있어 지도 앱으로도 찾기 어렵고, 장소를 찾은 뒤에도
주변에 뭐가 있는지, 장소끼리 어떻게 이동하는지 앱을 여러 개 오가며 찾아야 합니다.

## 2. 차별점
- **글자로 찾기** — 위치 정보가 지워진 캡처도 **간판 글자나 인스타 게시물의 위치 태그를 OCR로 읽어** 실제 장소를 찾습니다.
  인스타 화면의 "좋아요", "팔로우" 같은 UI 글자는 걸러내고, 게시자 이름 아래 위치 태그와 해시태그에 높은 점수를 줍니다.
- **아는 만큼만 알려주면 됨** — 사용자가 아는 정보는 믿고 쓰고, 모르는 부분만 기술이 채웁니다.
  "해운대"처럼 지역 이름만 알아도 검색 범위를 좁혀 정확도를 높입니다.
- **(확장) 사진 모양으로 찾기** — 글자도 GPS도 없는 랜드마크 사진은 관광지 대표 사진(TourAPI)과의
  **이미지 유사도**(open_clip + FAISS)로 위치를 추정합니다. 도시를 골랐으면 그 도시 안에서 먼저, **도시를 모르면 전국 관광지 14,501곳**과 비교합니다.
  OCR까지 실패한 사진에만 쓰고, 확실하지 않으면 엉뚱한 후보 대신 직접 입력을 안내합니다.
- **인스타 게시물 캡처** — 위치 태그, 본문의 📍·"위치:" 장소, 장소 이름 같은 낱말, 해시태그를 읽고 #서울여행 같은 흔한 태그와 화면 글자는 걸러 냅니다.
- **한 장씩 늘려 가기** — 사진 1장으로 결과를 보고, 다음 사진을 더해도 처음부터 다시 하지 않습니다(새 사진만 분석).
- **API 키 없이 체험** — 데모 모드는 인터넷 없이도 모든 기능을 보여줍니다.

## 3. 주요 기능
| 사진 올리기 | 위치 결과 |
| --- | --- |
| <img src="docs/images/screenshots/upload.png" width="420"> | <img src="docs/images/screenshots/location.png" width="420"> |
| 여러 장 업로드, **캡처 이미지 Ctrl+V 붙여넣기**, 이어서 추가, 같은 사진 중복 확인, 사진마다 장소 이름·메모 입력 | 근거 배지(직접 입력 / GPS / OCR / 이미지 / 직접 지정), 읽은 글자·비교한 관광지 사진 표시, "위치가 달라요"로 후보 선택·직접 검색 |
| **주변 정보** | **장소 목록** |
| <img src="docs/images/screenshots/nearby.png" width="420"> | <img src="docs/images/screenshots/places.png" width="420"> |
| 볼거리·놀거리·먹을거리·잘 곳, 반경 조절, 가까운 순, "내 장소에 추가" | 위·아래 버튼·순서 번호로 순서 변경, 지도에 번호 마커와 순서 점선 |
| **이동 정보** | **다크 모드** |
| <img src="docs/images/screenshots/travel.png" width="420"> | <img src="docs/images/screenshots/dark.png" width="420"> |
| 이웃한 두 장소 사이 도보·대중교통·자동차 비교, 가장 빠른 수단 "추천", 1km 미만은 도보 추천, 결과 HTML 저장 | 기기 설정을 따라 라이트·다크 자동 전환 (오른쪽 위 메뉴 > Settings에서 변경) |

## 4. 사용 흐름
1. **사이드바**에서 여행 도시(선택)와 보고 싶은 이동수단을 고릅니다.
2. **사진 올리기**: 사진을 올리거나 캡처한 이미지를 **Ctrl+V**로 붙여넣고, 아는 정보가 있으면 "정보 입력"에 적은 뒤 **여기가 어딘지 찾기**를 누릅니다.
3. **위치 결과**: 찾은 장소와 근거를 확인합니다. 틀리면 **위치가 달라요**로 고칩니다.
4. **주변 정보**: 카테고리별 주변 장소를 보고 마음에 들면 **내 장소에 추가**합니다.
5. **장소 목록**: 갈 순서를 정합니다. (자동 최적화는 하지 않습니다 — 순서는 내가 정해요)
6. **이동 정보**: 구간별 이동 방법을 보고 **결과 저장하기(HTML)** 로 파일 하나에 담아 공유합니다.

## 5. 시스템 구조
```mermaid
flowchart LR
    subgraph UI["화면 (app.py, Streamlit)"]
        U1[사진 올리기] --> U2[위치 결과] --> U3[주변 정보] --> U4[장소 목록] --> U5[이동 정보]
    end
    subgraph Core["core/"]
        TS[(TripState<br>session_state)]
        M[models.py<br>공용 dataclass]
        C[cache.py<br>API 응답 디스크 캐시]
    end
    subgraph Locate["locate/"]
        EX[exif_reader<br>GPS·시간·썸네일]
        OCR[ocr<br>EasyOCR + 정제]
        LOC[locator<br>입력→GPS→OCR→이미지]
        IMG[image_match<br>open_clip + FAISS]
        PS[place_search<br>PlaceSearcher]
    end
    subgraph Rec["recommend/"]
        NB[nearby<br>TourAPI + 카카오]
    end
    subgraph Travel["travel/"]
        TP[TravelPlanner<br>가까운 구간 규칙]
        TV[TravelProvider<br>카카오모빌리티 / ODsay / 추정]
    end
    subgraph View["view/"]
        MAP[map_view<br>Folium]
        EXP[export<br>HTML]
    end
    U1 --> EX --> LOC
    LOC --> OCR
    LOC --> IMG --> TOUR
    LOC --> PS --> KAKAO[(카카오 로컬 API)]
    U3 --> NB --> TOUR[(TourAPI)]
    NB --> PS
    U5 --> TP --> TV --> NAVI[(카카오모빌리티)]
    TV --> ODSAY[(ODsay)]
    UI <--> TS
    U2 & U3 & U4 & U5 --> MAP
    U5 --> EXP
    PS & NB & TV -.-> C
```
- 모듈끼리는 `core/models.py`의 dataclass(PhotoInput, Place, TravelLeg …)로만 데이터를 주고받습니다.
- 장소 검색(`PlaceSearcher`)과 이동 정보(`TravelProvider`)는 인터페이스로 나눠, 해외 지원 시 구현만 바꾸면 됩니다.
- 화면 상태는 `TripState` 하나에 모아 Streamlit이 다시 실행되어도 결과를 다시 계산하지 않습니다.

## 6. 사용한 오픈소스·API
### 오픈소스 라이브러리
| 라이브러리 | 버전 | 용도 | 라이선스 |
| --- | --- | --- | --- |
| [Streamlit](https://github.com/streamlit/streamlit) | 1.67 | 웹 화면, 상태 관리, 라이트·다크 테마 | Apache-2.0 |
| [streamlit-folium](https://github.com/randyzwitch/streamlit-folium) | 0.28 | Streamlit 안에 Folium 지도 표시 | MIT |
| [Folium](https://github.com/python-visualization/folium) | 1.0 | 지도, 번호 마커, 점선, 반경 원 | MIT |
| [Pillow](https://github.com/python-pillow/Pillow) | 13.0 | 사진 열기, EXIF(GPS) 읽기, 썸네일 | MIT-CMU |
| [pillow-heif](https://github.com/bigcat88/pillow_heif) | 1.9 | 아이폰 HEIC 사진 열기 | BSD-3-Clause |
| [EasyOCR](https://github.com/JaidedAI/EasyOCR) | 1.7 | 한국어·영어 글자 인식 | Apache-2.0 |
| [PyTorch](https://github.com/pytorch/pytorch) | 2.x (CPU) | EasyOCR 실행 | BSD 계열 (패키지 메타데이터 참고) |
| [RapidFuzz](https://github.com/rapidfuzz/RapidFuzz) | 3.14 | 글자 유사도(검색 결과 점수, 중복 제거) | MIT |
| [requests](https://github.com/psf/requests) | 2.34 | API 호출 | Apache-2.0 |
| [python-dotenv](https://github.com/theskumar/python-dotenv) | 1.2 | .env의 API 키 읽기 | BSD-3-Clause |
| [OpenCLIP](https://github.com/mlfoundations/open_clip) (`open_clip_torch`) | 4.2 | (확장) 사진 임베딩, 모델 ViT-B-32 `laion2b_s34b_b79k`(가중치 MIT) | MIT |
| [FAISS](https://github.com/facebookresearch/faiss) (`faiss-cpu`) | 1.16 | (확장) 비슷한 사진 찾기 (없으면 NumPy로 대신) | MIT |
| [pytest](https://github.com/pytest-dev/pytest) | 9.2 | 테스트 | MIT |

선택 이유와 비교한 대안(예: OCR 엔진 EasyOCR·PaddleOCR·Tesseract)은 [docs/oss_choices.md](docs/oss_choices.md)에 있습니다.

### 외부 API와 데이터 출처
| API | 용도 | 출처 표기 |
| --- | --- | --- |
| 카카오 로컬 | 키워드·카테고리 장소 검색, 좌표→주소 | 화면 하단 "카카오" |
| 카카오모빌리티 길찾기 | 자동차 거리·시간·통행료·택시 요금 | 화면 하단 "카카오" |
| 한국관광공사 TourAPI (공공데이터포털) | 주변 관광지·문화시설·레포츠·축제·쇼핑·음식점·숙박 | 주변 정보 카드 "출처: 한국관광공사", 하단. 이미지는 공공누리 1·3유형(3유형은 변형 금지) → 원본 그대로 표시 |
| ODsay LAB | 대중교통 경로·시간·요금·환승 (무료, 하루 30회) | "powered by www.ODsay.com" (ODsay 운영정책 상표 사용 가이드) |
| OpenStreetMap | 지도 타일 | © OpenStreetMap contributors (Folium 기본 표기) |

## 7. 설치·실행
```bash
# 1) 가상환경 (Python 3.11)
py -3.11 -m venv .venv
.venv\Scripts\activate            # macOS/Linux: source .venv/bin/activate

# 2) 라이브러리
pip install -r requirements.txt   # EasyOCR이 PyTorch를 함께 설치합니다 (CPU만 쓰려면 아래 참고)

# 3) API 키 (.env)
copy .env.example .env            # macOS/Linux: cp .env.example .env
#   KAKAO_REST_API_KEY, TOUR_API_KEY, ODSAY_API_KEY를 채워 넣기

# 4) 실행
streamlit run app.py
```
- **API 키 없이 체험하려면**: 사이드바의 **데모 모드로 체험하기**를 누르거나 `http://localhost:8501/?demo=1`로 엽니다.
  미리 분석해 둔 잠실 사진 3장(놀이공원 → 쇼핑 → 야경)으로 모든 탭을 인터넷 없이 볼 수 있습니다.
- PyTorch를 CPU 전용으로 가볍게 설치하려면: `pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu` 를 먼저 실행합니다.
- 처음 OCR을 쓸 때 EasyOCR 모델(약 100MB)을 내려받습니다.
- ODsay는 [ODsay LAB](https://lab.odsay.com)에서 **Server 플랫폼 키**를 만들고 이 컴퓨터의 공인 IP를 등록해야 합니다.
- 데모 데이터 다시 만들기(키 필요): `python scripts/build_demo.py`
- (확장) 전국 사진 모양 정답지 만들기(TOUR_API_KEY 필요, 약 20분·저장 35MB, 끊기면 이어서): `python scripts/build_image_index.py`
- 테스트: `pytest` (외부 API는 모두 가짜 응답으로 대체 — 실제 호출은 막혀 있습니다)
- OCR 엔진 비교 실험: `python experiments/ocr_compare/compare.py --make-samples`

## 8. 폴더 구조
```
app.py                     # Streamlit 화면 (화면 구성만)
core/    models.py         # 공용 데이터 구조
         trip.py           # 화면 상태(TripState): 이어서 추가, 삭제, 순서 변경
         intake.py         # 사진 받기: 파일 올리기·붙여넣기 공통 (중복 확인, 10장 제한)
         cache.py          # API 응답 디스크 캐시
         config.py         # .env 읽기, API 코드값, 도시 목록
         errors.py         # API 오류 종류 → 알기 쉬운 문장
         serialize.py      # 결과 저장·불러오기 (데모 모드)
locate/  exif_reader.py    # 사진 GPS·시간·썸네일
         ocr.py            # 글자 인식 + 정제 (간판, 인스타 위치 태그)
         place_search.py   # PlaceSearcher 인터페이스 + 카카오 구현
         locator.py        # 사용자 입력 → GPS → OCR → 이미지 순서로 위치 찾기
         image_match.py    # (확장) 관광지 대표 사진과의 이미지 유사도 (open_clip + FAISS)
recommend/nearby.py        # 카테고리별 주변 추천 (TourAPI + 카카오)
travel/  travel.py         # TravelProvider: 카카오모빌리티·ODsay·추정값, 가까운 구간 규칙
view/    map_view.py       # Folium 지도
         style.py          # 카드·배지·칩 CSS (라이트·다크 변수)
         export.py         # HTML 내보내기
         paste_box.py      # 클립보드 붙여넣기 컴포넌트 (Ctrl+V / 버튼)
scripts/build_demo.py      # 데모 데이터 만들기
scripts/build_image_index.py  # (확장) 사진 모양 정답지 만들기 (전국/도시, 이어받기)
experiments/ocr_compare/   # OCR 엔진 비교 실험
demo/                      # 데모 사진·미리 분석한 결과
tests/                     # pytest
docs/                      # 오픈소스 선택 기록, 개발 기록, 진행 상황, 화면 콘티
```

## 9. 실험 결과
### OCR 엔진 비교
`experiments/ocr_compare/compare.py`로 EasyOCR·PaddleOCR·Tesseract의 글자 인식 성공률과 속도를 비교합니다.

| 엔진 | 사진 종류 | 장수 | 글자 인식 성공률 | 평균 시간(초) |
| --- | --- | --- | --- | --- |
| EasyOCR | 합성 간판 | 3 | 67% | 0.80 |
| EasyOCR | 합성 인스타 화면 | 1 | 100% | 1.35 |

- 예비 실험(합성 이미지)에서 굵은 한글 "롯데월드몰"을 "룻데월드올"로 읽는 오류가 있었습니다 →
  정확히 같은 글자 대신 **유사도 점수 + 카카오 검색의 오타 허용**으로 장소를 찾도록 설계했습니다.
- 🚧 실제 사진(간판 10장, 인스타 캡처 10장) 비교와 **사진 종류별 위치 인식 성공률**은 준비 중입니다.

## 10. 한계와 향후 계획
**한계**
- 글자도 GPS도 없는 사진은 (확장) 사진 모양 찾기로 **랜드마크**는 찾을 수 있지만, **카페 내부·음식 사진처럼 랜드마크가 없는 사진은 맞히기 어렵습니다** (직접 검색으로 지정).
  사진 모양 찾기는 도시를 고르지 않으면 전국 정답지가 있어야 동작하고(처음 한 번 약 20분, `python scripts/build_image_index.py`),
  전국에서는 비슷하게 생긴 곳이 많아 **확실할 때(유사도 0.88 이상)만** 답합니다. TourAPI에 대표 사진이 없는 곳(예: 남산서울타워)은 찾을 수 없습니다.
- OCR이 글자를 잘못 읽으면(예: '감천'→'감전') 다른 장소로 찾을 수 있습니다 ('위치가 달라요'로 고치기).
- OCR이 글자를 잘못 읽으면(예: 굵은 글씨 "롯데월드몰" → "룻데월드올") 장소 검색 결과가 없을 수 있습니다. 이때는 후보 없이 직접 검색으로 정합니다.
- 도보 시간은 직선거리 × 1.3 ÷ 4km/h로 계산한 **추정값**입니다. API가 실패한 구간도 추정값으로 보여주고 "추정" 배지를 붙입니다.
- ODsay 무료 요금제는 하루 30회라, 같은 구간은 캐시를 쓰고 28회에서 미리 멈춥니다.
- 다크 모드 지도는 무료 타일에 색 반전 필터를 써서 만든 것이라 색감이 실제 어두운 지도와 다를 수 있습니다.

**향후 계획**
- 해외 지원 (PlaceSearcher·TravelProvider의 해외 구현 추가)
- 여행 일수별 일정 짜기, 방문 순서 자동 최적화, 도보 실제 경로

## 11. 팀원
| 이름 | 역할 |
| --- | --- |
| (이름 입력) | 1인 개발 — 기획, 개발, 테스트, 문서 |

---
개발 과정은 [docs/dev_log.md](docs/dev_log.md), 진행 상황은 [docs/progress.md](docs/progress.md)에 기록하고 있습니다.
