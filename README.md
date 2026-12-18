<p align="center"><img src="assets/logo.svg" alt="여긴어디" width="220"></p>

<h1 align="center">여긴어디 — 사진으로 찾는 여행지</h1>

<p align="center">가고 싶은 곳의 사진만 올리면 어디인지 찾아 주고,<br>주변 즐길 거리와 장소 사이 이동 방법까지 지도 위에 보여주는 웹 서비스</p>

<p align="center">
  <a href="https://yeogin-eodi.streamlit.app/"><img src="https://static.streamlit.io/badges/streamlit_badge_black_white.svg" alt="Open in Streamlit"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue.svg" alt="MIT License"></a>
</p>

<p align="center"><b><a href="https://yeogin-eodi.streamlit.app/">👉 바로 체험하기</a></b> — 설치 없이 브라우저에서 열고, 첫 화면의 <b>데모 모드로 체험하기</b>를 누르면 사진 없이 모든 기능을 볼 수 있어요.</p>

<p align="center"><img src="docs/images/screenshots/location.png" alt="위치 결과 화면 (데모 모드)" width="860"></p>

> "오픈소스 SW를 활용한 응용 프로그램 개발" 과제로 만들었습니다 (Python · Streamlit). 화면 캡처는 데모 모드 화면입니다.

**목차** · [한눈에 보기](#한눈에-보기) · [1. 문제](#1-해결하려는-문제) · [2. 차별점](#2-차별점) · [3. 주요 기능](#3-주요-기능) · [4. 사용 흐름](#4-사용-흐름) · [5. 시스템 구조](#5-시스템-구조) · [6. 오픈소스·API](#6-사용한-오픈소스api) · [7. 설치·실행](#7-설치실행) · [8. 폴더 구조](#8-폴더-구조) · [9. 실험 결과](#9-실험-결과) · [10. 한계와 향후 계획](#10-한계와-향후-계획) · [11. 팀원](#11-팀원) · [라이선스](#라이선스)

## 한눈에 보기
| 이런 사진을 넣으면 | 이렇게 찾아요 |
| --- | --- |
| 휴대폰으로 찍은 원본 사진 | 사진 속 **위치 정보(GPS)** 로 바로 찾기 |
| 간판·건물 이름이 보이는 사진, 인스타 게시물 캡처, 여행 영상 장면 캡처 | 사진 속 **글자(한국어·영어)를 읽어서**(OCR) 장소 검색 |
| 글자도 GPS도 없는 랜드마크 사진 | 전국 관광지 대표 사진과 **모양을 비교**해서 추정 |
| 무엇으로도 못 찾은 사진 | 아는 장소·동네 이름을 적거나 직접 검색해서 지정 |

찾은 장소마다 주변의 볼거리·놀거리·먹을거리·잘 곳을 추천하고, 내가 정한 순서대로 장소 사이의 도보·대중교통·자동차 이동 방법을 비교해 보여줍니다. 결과는 HTML 파일 하나로 저장해 공유할 수 있습니다.

**빠르게 써 보기**: 공개 사이트 [yeogin-eodi.streamlit.app](https://yeogin-eodi.streamlit.app/)에서 바로 열 수 있습니다. 공개 사이트에서는 대중교통 시간이 추정값으로 나오고, 하루 조회 횟수에 제한이 있습니다. 내 PC에서 API 키 없이 돌리려면: `pip install -r requirements.txt` → `streamlit run app.py` → 사이드바의 **데모 모드로 체험하기**. 자세한 방법은 [7. 설치·실행](#7-설치실행)에 있습니다.

## 1. 해결하려는 문제
인스타그램에서 본 멋진 장소, 여행 영상 속 거리, 저장해 둔 사진… 막상 여행을 가려면 **"여기가 어디지?"** 부터 막힙니다.
캡처한 사진은 위치 정보(GPS)가 지워져 있어 지도 앱으로도 찾기 어렵고, 장소를 찾은 뒤에도
주변에 뭐가 있는지, 장소끼리 어떻게 이동하는지 앱을 여러 개 오가며 찾아야 합니다.

## 2. 차별점
- **글자로 찾기** — 위치 정보가 지워진 캡처도 **간판 글자, 인스타 게시물의 위치 태그, 영상 자막의 장소 이름을 OCR로 읽어** 실제 장소를 찾습니다.
  - 인스타 화면의 "좋아요"·"팔로우" 같은 화면 글자와 #서울여행 같은 흔한 해시태그는 걸러 내고, 위치 태그·본문의 📍 장소·장소 이름 같은 낱말에 높은 점수를 줍니다.
  - "Gamcheon Culture Village"처럼 **영어 장소 이름**도 한국어 이름으로 바꿔 찾습니다.
- **아는 만큼만 알려주면 됨** — 사용자가 아는 정보는 믿고 쓰고, 모르는 부분만 기술이 채웁니다. "해운대"처럼 지역 이름만 알아도 검색 범위를 좁혀 정확도를 높입니다.
- **사진 모양으로 찾기** (기본 기능 이후에 더한 확장 기능) — 글자도 GPS도 없는 랜드마크 사진은 관광지 대표 사진(한국관광공사 TourAPI)과의
  **이미지 유사도**(open_clip + FAISS)로 위치를 추정합니다. 도시를 골랐으면 그 도시 안에서 먼저, 도시를 모르면 **전국 관광지 14,501곳**과 비교합니다.
  확실하지 않으면 엉뚱한 답 대신 "직접 입력해 주세요"라고 안내합니다 (기준값은 실험으로 정함 → [9. 실험 결과](#9-실험-결과)).
- **한 장씩 늘려 가기** — 사진 1장으로 결과를 보고, 다음 사진을 더해도 처음부터 다시 하지 않습니다 (새 사진만 분석). 캡처는 **Ctrl+V**로 바로 붙여넣습니다.
- **API 키 없이 체험** — 데모 모드는 미리 분석해 둔 결과로 인터넷 없이도 모든 탭을 보여줍니다.

## 3. 주요 기능
| 사진 올리기 | 위치 결과 |
| --- | --- |
| <img src="docs/images/screenshots/upload.png" width="420"> | <img src="docs/images/screenshots/location.png" width="420"> |
| 여러 장 업로드(최대 10장씩), **캡처 이미지 Ctrl+V 붙여넣기**, 이어서 추가, 같은 사진 중복 확인, 사진마다 장소 이름·메모 입력 | 무엇으로 찾았는지 근거 배지(직접 입력 / GPS / OCR / 이미지 / 직접 지정), 읽은 글자·비교한 관광지 사진 표시, "위치가 달라요"로 후보 선택·직접 검색 |
| **주변 정보** | **장소 목록** |
| <img src="docs/images/screenshots/nearby.png" width="420"> | <img src="docs/images/screenshots/places.png" width="420"> |
| 볼거리·놀거리·먹을거리·잘 곳, 반경 조절(0.3~3km), 가까운 순, "내 장소에 추가" | 위·아래 버튼·순서 번호로 순서 변경, 지도에 번호 마커와 순서 점선 |
| **이동 정보** | **다크 모드** |
| <img src="docs/images/screenshots/travel.png" width="420"> | <img src="docs/images/screenshots/dark.png" width="420"> |
| 이웃한 두 장소 사이 도보·대중교통·자동차 비교, 가장 빠른 수단 "추천", 1km 미만은 도보 추천, 결과 HTML 저장 | 기기 설정을 따라 라이트·다크 자동 전환 (오른쪽 위 ⋮ 메뉴 > Settings에서 변경) |

## 4. 사용 흐름
1. **사이드바**에서 여행 도시(모르면 "선택 안 함")와 보고 싶은 이동수단을 고릅니다.
2. **사진 올리기**: 사진을 올리거나 캡처한 이미지를 **Ctrl+V**로 붙여넣고, 아는 정보가 있으면 "정보 입력"에 적은 뒤 **여기가 어딘지 찾기**를 누릅니다.
3. **위치 결과**: 찾은 장소와 근거를 확인합니다. 틀리면 **위치가 달라요**로 고칩니다.
4. **주변 정보**: 카테고리별 주변 장소를 보고 마음에 들면 **내 장소에 추가**합니다.
5. **장소 목록**: 갈 순서를 정합니다. (자동으로 순서를 바꾸지 않습니다 — 순서는 내가 정해요)
6. **이동 정보**: 구간별 이동 방법을 보고 **결과 저장하기(HTML)** 로 파일 하나에 담아 공유합니다. (사진이 2장 이상일 때 열립니다)

**위치를 찾는 순서**: 직접 입력 → 사진의 GPS → 사진 속 글자(OCR) → 사진 모양(이미지 유사도) → 직접 지정.
앞 단계에서 확실하게 찾으면 뒤 단계는 건너뜁니다. 올린 사진과 입력한 내용은 분석에만 쓰고 저장하지 않습니다.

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
- 화면 상태는 `TripState` 하나에 모아, Streamlit이 화면을 다시 그려도 결과를 다시 계산하지 않습니다.
- 모든 API 응답은 디스크에 캐시해 같은 요청을 다시 보내지 않습니다 (ODsay는 하루 30회 제한).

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
| [PyTorch](https://github.com/pytorch/pytorch) | 2.x (CPU) | EasyOCR·OpenCLIP 실행 | BSD 계열 (패키지 메타데이터 참고) |
| [RapidFuzz](https://github.com/rapidfuzz/RapidFuzz) | 3.14 | 글자 유사도(검색 결과 점수, 중복 제거) | MIT |
| [requests](https://github.com/psf/requests) | 2.34 | API 호출 | Apache-2.0 |
| [python-dotenv](https://github.com/theskumar/python-dotenv) | 1.2 | .env의 API 키 읽기 | BSD-3-Clause |
| [OpenCLIP](https://github.com/mlfoundations/open_clip) (`open_clip_torch`) | 4.2 | (확장) 사진 임베딩, 모델 ViT-B-32 `laion2b_s34b_b79k`(가중치 MIT) | MIT |
| [FAISS](https://github.com/facebookresearch/faiss) (`faiss-cpu`) | 1.16 | (확장) 비슷한 사진 찾기 (없으면 NumPy로 대신) | MIT |
| [pytest](https://github.com/pytest-dev/pytest) | 9.2 | 테스트 | MIT |

선택 이유와 비교한 대안(예: OCR 엔진 EasyOCR·PaddleOCR·Tesseract, 이미지 모델 후보)은 [docs/oss_choices.md](docs/oss_choices.md)에 있습니다.

### 외부 API와 데이터 출처
| API | 용도 | 출처 표기 |
| --- | --- | --- |
| 카카오 로컬 | 키워드·카테고리 장소 검색, 좌표→주소 | 화면 하단 "카카오" |
| 카카오모빌리티 길찾기 | 자동차 거리·시간·통행료·택시 요금 | 화면 하단 "카카오" |
| 한국관광공사 TourAPI (공공데이터포털) | 주변 관광지·문화시설·레포츠·축제·쇼핑·음식점·숙박, 관광지 대표 사진, 영문 관광 정보 | 주변 정보 카드 "출처: 한국관광공사", 하단. 이미지는 공공누리 1·3유형(3유형은 변경 금지) → 원본 그대로 표시 |
| ODsay LAB | 대중교통 경로·시간·요금·환승 (무료, 하루 30회) | "powered by www.ODsay.com" (ODsay 운영정책 상표 사용 가이드) |
| OpenStreetMap | 지도 타일 | © OpenStreetMap contributors (Folium 기본 표기) |

## 7. 설치·실행
Windows 11 + Python 3.11에서 확인했습니다.
```bash
# 1) 가상환경 (Python 3.11)
py -3.11 -m venv .venv
.venv\Scripts\activate            # macOS/Linux: source .venv/bin/activate

# 2) 라이브러리 (EasyOCR이 PyTorch를 함께 설치합니다. 처음엔 몇 분 걸려요)
pip install -r requirements.txt

# 3) API 키 (.env) — 데모 모드만 쓸 거면 건너뛰어도 됩니다
copy .env.example .env            # macOS/Linux: cp .env.example .env
#   .env를 열어 KAKAO_REST_API_KEY, TOUR_API_KEY, ODSAY_API_KEY를 채워 넣기

# 4) 실행 → 브라우저에서 http://localhost:8501
streamlit run app.py
```

### API 키 없이 체험하기 (데모 모드)
사이드바의 **데모 모드로 체험하기**를 누르거나 `http://localhost:8501/?demo=1`로 엽니다.
직접 찍은 잠실 사진 3장(놀이공원 → 쇼핑 → 야경)과 사진 없이 이름으로 넣은 경복궁, 네 곳을 미리 실제로 분석해 둔 결과(`demo/cache/`)를 보여줍니다.
API 키 없이, 인터넷이 없어도 모든 탭이 동작합니다 (지도 그림만 인터넷이 필요합니다).

| 장소 | 찾은 방법 |
| --- | --- |
| ① 롯데월드 어드벤처 | 직접 입력 "롯데월드" + 사진 속 글자 |
| ② 롯데월드몰 | 간판 글자 "LOTTE WORLD MALL" (OCR) |
| ③ 롯데월드타워 | 직접 입력 (타워에서 본 야경이라 사진 모양으로는 확정하지 못함) |
| ④ 경복궁 | 사진 없이 장소 이름으로 추가 |

①~③은 1km 안이라 도보만, ④와 잇는 구간은 대중교통·자동차를 비교해 보여줍니다. 순서를 바꿔도 되도록 모든 두 장소 조합의 이동 정보가 저장되어 있습니다.

### 어떤 키가 무엇에 필요한가요?
| 키 | 발급처 | 없으면 |
| --- | --- | --- |
| `KAKAO_REST_API_KEY` | [카카오 디벨로퍼스](https://developers.kakao.com) > 내 애플리케이션 > REST API 키 | 장소 검색이 안 돼 위치 찾기가 어려움 (데모 모드 권장). 자동차 길찾기도 같은 키를 씀 |
| `TOUR_API_KEY` | [공공데이터포털](https://www.data.go.kr) > 한국관광공사_국문 관광정보 서비스 활용 신청 | 주변 정보가 카카오 결과만 나오고, 사진 모양 찾기·영어 이름 변환이 꺼짐 |
| `ODSAY_API_KEY` | [ODsay LAB](https://lab.odsay.com) > **Server 플랫폼 키** + 이 컴퓨터의 공인 IP 등록 | 대중교통은 직선거리 추정값으로 표시 ("추정" 배지) |

### 처음 실행할 때 알아 둘 것
- 처음 OCR을 쓸 때 EasyOCR 모델(약 100MB)을, 처음 사진 모양 찾기를 쓸 때 OpenCLIP 모델(약 600MB)을 내려받습니다.
- 사진 모양 찾기의 서울·전국 정답지(`data/image_index/`, 38MB)와 영어 장소 이름 목록(`data/place_names/`, 4MB)은 저장소에 들어 있습니다 (TourAPI 공개 정보로 만든 장소 정보와 사진 모양 숫자뿐, 사진 파일은 없음). 다시 만들려면 `python scripts/build_image_index.py`, `python scripts/build_place_names.py` (TourAPI 키 필요)
- `requirements.txt`는 PyTorch를 CPU 전용 판으로 받습니다 (`--extra-index-url`).

### 문제가 생기면
| 증상 | 확인할 것 |
| --- | --- |
| "○○ 키가 설정되어 있지 않아요" | `.env` 파일 이름(앞에 점), 키 이름 철자, 저장 후 앱 다시 실행 |
| 대중교통만 "추정"으로 나옴 | ODsay에 등록한 IP와 지금 인터넷의 공인 IP가 같은지, 오늘 25회를 다 썼는지 (사이드바·이동 정보 탭에 남은 횟수 표시) |
| 사진을 넣어도 위치를 못 찾음 | 간판·장소 이름이 보이게 캡처했는지, 인스타는 게시물 전체를 캡처했는지. 아는 동네 이름을 "정보 입력"에 적으면 범위를 좁혀 다시 찾아요 |
| Ctrl+V가 안 됨 | 이미지가 클립보드에 있는지(글자 복사는 사진으로 받지 않음), 입력 칸 밖을 한 번 클릭한 뒤 다시 Ctrl+V |

### 공개 배포 (Streamlit Community Cloud)
- 메인 파일 `app.py`, Python **3.11**. API 키는 앱 설정의 **Secrets**에 TOML로 넣습니다 (`.env`와 `.streamlit/secrets.toml`은 커밋하지 않음). 코드는 Secrets → 환경변수(.env) 순서로 키를 읽습니다:
  ```toml
  KAKAO_REST_API_KEY = ""
  TOUR_API_KEY = ""
  ODSAY_API_KEY = ""
  ```
- Community Cloud에서 실행되면 공개 사이트 설정이 자동으로 켜집니다 (`/mount/src/` 폴더로 판단, Secrets에 `PUBLIC_DEPLOY = "1"` 또는 `"0"`을 넣어 직접 정할 수도 있음):
  - **하루 사용 한도**: ODsay 25회, 카카오 로컬 3,000회, 카카오모빌리티 300회, TourAPI 600회 (`core/config.py`의 `DAILY_LIMITS`). 넘으면 API를 부르지 않고 안내 문구를 띄우며, 이동 정보는 추정값으로 보여줍니다. 앱을 다시 시작하면 횟수 기록이 지워질 수 있습니다
  - **ODsay**는 등록한 IP에서만 동작하는데 Community Cloud의 IP는 정해져 있지 않습니다. 인증에 실패하면 1시간 동안 다시 부르지 않고, 대중교통은 "추정" 배지와 안내 문구로 보여줍니다. 데모 모드는 저장된 실제 결과를 그대로 보여줍니다
  - **메모리(2.7GB)**: OCR은 사진을 100만 화소 이하로 줄여 한 번에 한 장씩 읽습니다. 모든 모델과 정답지를 불러온 상태의 최대 메모리는 약 2.4GB입니다 (2026-12-18, Windows에서 측정). 해상도를 줄였기 때문에 작은 간판 글자는 내 PC보다 덜 읽힐 수 있습니다. 메모리가 모자라면 Secrets에 `IMAGE_MATCH = "off"`를 넣어 사진 모양 찾기 모델(약 600MB)을 끕니다
  - 방문자가 입력한 장소 이름이나 사진 위치가 든 검색 응답은 디스크에 저장하지 않고 메모리에만 둡니다. 올린 사진도 디스크에 저장하지 않습니다 (세션 메모리에만 있고, 탭을 닫으면 사라짐)
  - 정답지 만들기 버튼은 숨깁니다

### 개발자용
- 테스트: `pytest` (외부 API는 모두 가짜 응답으로 대체 — 실제 호출은 막혀 있습니다)
- 데모 데이터 다시 만들기(키 필요, 실행 전 ODsay 호출 수를 보여주고 확인): `python scripts/build_demo.py`
- 발표용 사진 결과 표 만들기: `python scripts/eval_presentation_photos.py` (`demo/presentation_photos/`의 사진마다 어떤 방법으로 찾았는지)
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
         ocr.py            # 글자 인식 + 정제 (간판, 인스타 위치 태그·본문·해시태그)
         place_search.py   # PlaceSearcher 인터페이스 + 카카오 구현
         english_names.py  # 영어 장소 이름 → 한국어 이름 (로마자 비교 + TourAPI 국문 이름 목록)
         locator.py        # 사용자 입력 → GPS → OCR → 이미지 순서로 위치 찾기
         image_match.py    # (확장) 관광지 대표 사진과의 이미지 유사도 (open_clip + FAISS)
recommend/nearby.py        # 카테고리별 주변 추천 (TourAPI + 카카오)
travel/  travel.py         # TravelProvider: 카카오모빌리티·ODsay·추정값, 가까운 구간 규칙
view/    map_view.py       # Folium 지도
         style.py          # 카드·배지·칩 CSS (라이트·다크 변수)
         export.py         # HTML 내보내기
         paste_box.py      # 클립보드 붙여넣기 컴포넌트 (Ctrl+V / 버튼)
scripts/ build_demo.py     # 데모 데이터 만들기
         build_image_index.py        # (확장) 사진 모양 정답지 만들기 (전국/도시, 이어받기)
         build_place_names.py        # 영어 이름 찾기용 관광지 이름 목록 만들기
         eval_presentation_photos.py # 발표용 사진별 찾기 결과 표
experiments/               # OCR 엔진 비교, 이미지 유사도 정확도, 영어 이름 찾기 실험
demo/                      # 데모 사진·미리 분석한 결과 (presentation_photos/는 커밋하지 않음)
tests/                     # pytest
docs/                      # 오픈소스 선택 기록, 개발 기록, 발표 노트, 진행 상황, 화면 콘티
LICENSE                    # MIT 라이선스 (코드)
```

## 9. 실험 결과
### 사진 모양 찾기 — "확실할 때만 답하기" 기준값 (자세히: [docs/dev_log.md](docs/dev_log.md))
같은 관광지의 **다른 사진**을 넣어 1위가 맞는지, 랜드마크가 없는 **음식점 사진**을 넣었을 때 엉뚱한 답을 내지 않는지 쟀습니다.

| 정답지 | 기준값 | 보여준 비율 | 보여준 것 중 정답 | 음식점 사진을 잘못 보여준 비율 |
| --- | --- | --- | --- | --- |
| 서울 1,299곳 | 0.84 (후보) / 0.88 (확정) | 18% / 11% | 71% / 100% | 5% / 0% |
| 전국 14,501곳 | 0.84 | 15% | 55% | 5% |
| 전국 14,501곳 | **0.88 (후보) / 0.90 (확정)** | 9% / 5% | **86% / 100%** | **0%** |

비교 대상이 많아지면 비슷하게 생긴 곳(향교·서원 같은 전통 건물)이 늘어나므로, 전국은 기준값을 높였습니다.
대신 찾아내는 비율은 낮습니다 — 틀린 답을 자신 있게 보여주는 것보다 "모르면 모른다"가 낫다고 판단했습니다.

### 영어 장소 이름으로 찾기 (외국인 여행 영상 캡처)
영어 이름 115곳을 카카오 실제 검색으로 찾아 봤습니다. "처음 보는 35곳"은 규칙을 다 정한 뒤 한 번만 잰 목록입니다 (`experiments/english_names/`).

| 방법 | 맞음 | 틀림 | 보류 | 처음 보는 35곳 맞음 |
| --- | --- | --- | --- | --- |
| 카카오 결과 그대로 | 97 | 12 | 6 | 28 |
| **+ 한국어 이름을 로마자로 바꿔 비교 + 관광지 이름 목록** | **109** | **4** | 2 | **31** |

- 예: "Myeongdong" → 카카오 1위 남산케이블카 ✗ → 명동거리 ✓, "Garosu-gil" → 카카오 결과 없음 → 이름 목록에서 '가로수길' ✓
- 영상 자막처럼 테두리 있는 영어 문장은 영어 전용 OCR로 한 번 더 읽어, 직접 그린 자막 장면 8개 중 1개 → **8개**를 찾았습니다.
- 방법과 선택 이유(번역 API·TourAPI 영문 서비스를 쓰지 않은 이유): [docs/oss_choices.md](docs/oss_choices.md)

### OCR 엔진 비교
`experiments/ocr_compare/compare.py`로 EasyOCR·PaddleOCR·Tesseract의 글자 인식 성공률과 속도를 비교합니다.

| 엔진 | 사진 종류 | 장수 | 글자 인식 성공률 | 평균 시간(초) |
| --- | --- | --- | --- | --- |
| EasyOCR | 합성 간판 | 3 | 67% | 0.80 |
| EasyOCR | 합성 인스타 화면 | 1 | 100% | 1.35 |

- 예비 실험(합성 이미지)에서 굵은 한글 "롯데월드몰"을 "룻데월드올"로 읽는 오류가 있었습니다 →
  정확히 같은 글자 대신 **유사도 점수 + 카카오 검색의 오타 허용**으로 장소를 찾도록 설계했습니다.
- 🚧 실제 사진 비교와 **사진 종류별 위치 인식 성공률**은 발표용 사진으로 채울 예정입니다.

## 10. 한계와 향후 계획
**한계**
- **카페 내부·음식 사진처럼 랜드마크도 글자도 없는 사진은 맞히기 어렵습니다.** 이때는 아는 이름을 적거나 직접 검색해 지정합니다.
- 사진 모양 찾기는 전국에서 **확실할 때(유사도 0.88 이상)만** 답해서, 랜드마크 사진이라도 못 찾는 경우가 많습니다. TourAPI에 대표 사진이 없는 곳(예: 남산서울타워)은 찾을 수 없습니다.
- OCR이 글자를 잘못 읽으면(예: '감천'→'감전', 굵은 글씨 '롯데월드몰'→'룻데월드올') 다른 장소가 나오거나 못 찾을 수 있습니다. '위치가 달라요'로 고칩니다.
- 도보 시간은 직선거리 × 1.3 ÷ 4km/h로 계산한 **추정값**입니다. API가 실패한 구간도 추정값으로 보여주고 "추정" 배지를 붙입니다.
- ODsay 무료 요금제는 하루 30회라, 같은 구간은 캐시를 쓰고 25회에서 미리 멈춥니다 (5회 여유).
- 다크 모드 지도는 무료 타일에 색 반전 필터를 써서 만든 것이라 색감이 실제 어두운 지도와 다를 수 있습니다.

**향후 계획**
- 해외 지원 (PlaceSearcher·TravelProvider의 해외 구현 추가)
- 여행 일수별 일정 짜기, 방문 순서 자동 최적화, 도보 실제 경로

## 11. 팀원
| 이름 | 역할 |
| --- | --- |
|정종훈  | 프로젝트 총괄 · 발표 자료 제작 |
|서민우  | 기능 구현 코드 · 발표 |
|이윤구  | 기능 구현 보조 및 데이터·시연 검증 |
|나은호  | 프로젝트 아이디어 기획 |
|우현서  | 화면(UI/UX) 구성 및 로고 디자인 |

## 라이선스
- **코드는 [MIT 라이선스](LICENSE)** 입니다. 자유롭게 쓰고 고칠 수 있으며, 저작권 표시와 라이선스 문구만 남겨 주세요.
- **관광 데이터와 사진은 각 출처의 이용 조건을 따릅니다.** 한국관광공사 TourAPI 정보·대표 사진(공공누리 유형 표시 따름), 카카오·ODsay 응답, OpenStreetMap 지도는 MIT 라이선스에 포함되지 않습니다. 자세한 표기는 [6. 외부 API와 데이터 출처](#외부-api와-데이터-출처)에 있습니다.
- **데모 사진(`demo/photos/`)의 저작권은 여긴어디 팀에 있습니다.** 팀원이 직접 찍은 사진입니다.


---
개발 과정은 [docs/dev_log.md](docs/dev_log.md), 발표 자료는 [docs/presentation_notes.md](docs/presentation_notes.md), 진행 상황은 [docs/progress.md](docs/progress.md)에 있습니다.
