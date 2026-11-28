# 오픈소스·API 선택 기록

라이브러리·API를 추가할 때마다 **무엇을, 왜, 무엇과 비교해서** 골랐는지 적는다. (평가 2번 "오픈소스 활용" 근거)

## 웹 화면
| 선택 | 대안 | 고른 이유 |
| --- | --- | --- |
| Streamlit 1.67 | Flask + HTML/JS, Gradio | 파이썬만으로 화면·상태 관리(session_state)·파일 업로드를 만들 수 있어 1인 4주 개발에 맞다. Gradio는 탭·사이드바 등 여러 화면 구성이 상대적으로 제한적이다. |
| streamlit-folium 0.28 | pydeck(Streamlit 내장), st.map | Folium의 번호 마커, 점선(PolyLine dash), 반경 원, 팝업을 그대로 쓸 수 있다. st.map은 마커 꾸미기가 어렵다. |
| Folium 1.0 | Leaflet 직접 작성 | 파이썬 코드로 Leaflet 지도를 만들고, HTML 내보내기 파일에도 같은 지도를 그대로 넣을 수 있다. |

## 사진 처리
| 선택 | 대안 | 고른 이유 |
| --- | --- | --- |
| Pillow 13 | exifread, piexif | 사진 열기·크기 조절·썸네일·EXIF(GPS) 읽기를 한 라이브러리로 처리. `getexif().get_ifd(0x8825)`로 GPS 묶음을 바로 읽는다. |
| pillow-heif 1.9 | pyheif(유지보수 중단) | 아이폰 HEIC 사진을 Pillow에 등록해 같은 코드로 열 수 있다. Windows 휠을 제공한다. |

## 글자 인식 (OCR)
| 후보 | 장점 | 단점 |
| --- | --- | --- |
| **EasyOCR 1.7 (선택)** | `pip install`만으로 한국어+영어 동시 인식, 글자 박스·신뢰도 제공, CPU 동작 | 첫 실행 때 모델 다운로드(약 100MB), PyTorch 필요 |
| PaddleOCR | 정확도가 높다는 평가, 한국어 모델 있음 | paddlepaddle 설치가 무겁고 버전별 결과 형식이 달라 다루기 번거롭다 |
| Tesseract (pytesseract) | 가볍고 오래된 표준 | 별도 프로그램·한국어 데이터 설치 필요, 간판처럼 배경이 복잡한 사진에 약하다 |

- 비교 실험 스크립트: `experiments/ocr_compare/compare.py` (설치되지 않은 엔진은 자동으로 건너뜀)
- 합성 간판 4장 예비 실험 (2026-11-26, EasyOCR만 설치된 상태)

| 엔진 | 사진 종류 | 장수 | 글자 인식 성공률 | 평균 글자 점수 | 평균 시간(초) |
| --- | --- | --- | --- | --- | --- |
| easyocr | 간판 | 3 | 67% | 88.9 | 0.80 |
| easyocr | 인스타 | 1 | 100% | 100.0 | 1.35 |

  - 관찰: 굵은 한글 "롯데월드몰"을 "룻데월드올"로 잘못 읽음 → 정확히 일치하는 글자 비교 대신 **rapidfuzz 유사도 + 카카오 검색의 오타 허용**으로 보완하는 설계가 필요함을 확인
  - 관찰: 영어 간판은 단어마다 끊겨 인식됨 ("LOTTE" "WORLD" "MALL") → 같은 줄의 큰 글자를 이어 붙인 검색어를 만드는 `merge_sign_lines()` 추가
- **실제 사진(간판 10장 + 인스타 캡처 10장) 실험은 사진 준비 후 진행** → 결과에 따라 엔진 변경 가능

## 글자 유사도
| 선택 | 대안 | 고른 이유 |
| --- | --- | --- |
| rapidfuzz 3.14 | fuzzywuzzy, difflib | fuzzywuzzy와 같은 함수(ratio, partial_ratio)를 C++로 구현해 훨씬 빠르고, MIT 라이선스(fuzzywuzzy는 GPL). difflib은 부분 일치 점수가 없다. |

## 장소 검색: 카카오 로컬 API
| 선택 | 대안 | 고른 이유 |
| --- | --- | --- |
| 카카오 로컬 | 네이버 검색(지역), Google Places | 국내 장소 데이터가 풍부하고, 키워드 검색에 **좌표+반경(최대 20km) 제한**이 있어 "검색 범위 좁히기"를 그대로 구현할 수 있다. 네이버 지역 검색은 결과가 최대 5건이고 반경 제한이 없다. Google은 유료 결제 등록이 필요하다. |

공식 문서에서 확인한 내용 (developers.kakao.com/docs/ko/local/dev-guide, 2026-11-26 확인)
- 인증: `Authorization: KakaoAK {REST API 키}` 헤더
- 키워드 검색 `/v2/local/search/keyword.json`: query, x(경도), y(위도), radius(0~20000m), size(1~15), sort(accuracy|distance)
- 카테고리 검색 `/v2/local/search/category.json`: category_group_code 필수
- 좌표→주소 `/v2/local/geo/coord2address.json`: road_address는 없을 수 있음
- 주소 검색 `/v2/local/search/address.json`: address_type이 REGION이면 지역명 → "지역 힌트" 판단에 사용
- 카테고리 코드: AT4 관광명소, CT1 문화시설, FD6 음식점, CE7 카페, AD5 숙박 (core/config.py에 상수)
- 오류 코드: -401(HTTP 401) 키 오류, -10(HTTP 400) 쿼터 초과, -3/-5(HTTP 403) 앱 설정·권한 문제 → core/errors.py에서 종류별 안내 문구로 변환
- **실제 호출로 확인 (2026-11-26)**: 문서와 같은 구조. 단, 검색 결과 순서에서 두 가지를 발견해 점수 방식을 고침
  1. 좌표·반경을 주면 정확도순에 거리가 섞인다 — 서울시청 기준 "서울스카이" 검색에서 정확한 '서울스카이'가 6위
     → 범위 검색은 15건을 받아 이름 유사도로 다시 정렬
  2. "LOTTE WORLD MALL" 검색 1위가 몰 안의 옷 가게("무신사 스탠다드 롯데월드몰 잠실점")
     → 검색어가 '…점'이 아니면 지점·입점 매장을 뒤로

## 환경변수·테스트
| 선택 | 대안 | 고른 이유 |
| --- | --- | --- |
| python-dotenv | 직접 파싱, OS 환경변수 | .env 파일 하나로 키를 관리하고 저장소에는 .env.example만 올린다. |
| pytest | unittest | 짧은 테스트 코드, `monkeypatch`로 requests.get을 가짜로 바꿔 외부 API 없이 테스트. |

## 주변 추천: 한국관광공사 TourAPI + 카카오 카테고리 검색
| 선택 | 대안 | 고른 이유 |
| --- | --- | --- |
| TourAPI + 카카오 카테고리 검색 (두 출처 합치기) | 카카오만, TourAPI만 | TourAPI는 관광지·축제·레포츠·쇼핑 같은 **여행 정보와 대표 사진**이 강하고, 카카오는 **음식점·카페** 같은 생활 장소가 풍부하다. 두 출처를 합치고 중복을 지운다(이름이 비슷하고 100m 안, 또는 이름이 같고 500m 안 — 두 출처 좌표가 200m쯤 다를 때가 있음). 중복이면 TourAPI 쪽(사진·출처)을 남기고 거리는 카카오 좌표로 잰다. |
| **TourAPI 지역기반 목록(`areaBasedList2`, 법정동 코드) + 거리 직접 계산** (2026-11-28) | 위치기반 반경 검색(`locationBasedList2`) | 반경 검색이 **경복궁·광화문·국립고궁박물관을 빠뜨렸다**(예전 지역코드가 빈 항목이 빠짐, 아래 dev_log). 반경 원이 걸치는 시·군·구(카카오 좌표→주소로 중심과 원 위 8곳 확인)의 목록을 통째로 받아 디스크에 캐시하고, 거리는 직접 계산한다. 같은 구는 다시 부르지 않는다. 지역을 알 수 없으면 반경 검색으로 대신한다. 대표 사진이 없는 곳도 빠지지 않게 `arrange=A`(전체)를 쓰고, 이미지 인덱스용 `arrange=O`(사진 있는 곳만) 목록은 다시 쓰지 않는다 |

공식 문서에서 확인한 내용 (공공데이터포털 data.go.kr/data/15101578, 2026-11-26 확인)
- 서비스: 한국관광공사_국문 관광정보 서비스_GW, 주소 `https://apis.data.go.kr/B551011/KorService2`
- 위치기반 관광정보조회 요청 변수: serviceKey, MobileOS(ETC), MobileApp, _type(json), mapX(경도), mapY(위도), radius(최대 20000m), arrange(E=거리순), contentTypeId, numOfRows, pageNo
- 관광 타입: 12 관광지, 14 문화시설, 15 축제공연행사, 25 여행코스, 28 레포츠, 32 숙박, 38 쇼핑, 39 음식점
- 이용허락범위 제한 없음, 이미지는 공공누리 1유형·3유형 (사진을 비방·명예훼손, 기업 CI/BI로 쓰는 것은 금지)
- **실제 호출로 확인 (2026-11-26)**: 오퍼레이션 `locationBasedList2` 맞음. 응답 `response.header.resultCode="0000"`,
  `response.body.items.item[]` (numOfRows=1이어도 리스트), 결과가 없으면 `items: ""`, 항목 필드 title·addr1·addr2·mapx·mapy·dist·
  contenttypeid·contentid·firstimage·firstimage2·cpyrhtDivCd("Type3" 등)·tel·lDongRegnCd·lclsSystm1~3. 공공데이터포털의 일반 인증키(64자)를 params로 넘겨 정상 동작
- 출처 표시 문구는 공식 문서에서 찾지 못함 (아래 출처 표기 표 참고)
- 인증키: requests의 params가 자동 URL 인코딩하므로 Decoding 키를 넘긴다. Encoding 키(%가 든 키)를 넣으면 코드에서 한 번 풀어서 쓴다

## 화면 관련
| 선택 | 대안 | 고른 이유 |
| --- | --- | --- |
| `st.tabs(key=..., on_change="rerun", bind="query-params")` (Streamlit 1.67) | 사이드바 라디오로 페이지 흉내 | "주변 둘러보기" 버튼으로 탭을 코드에서 바꿀 수 있고, 열린 탭만 그려 빠르다. 주소에 탭이 남아 새로고침해도 그대로다. (설치된 버전의 docstring으로 확인) |
| `st.pills` | 라디오 버튼 | 콘티의 칩 모양과 같다. 선택된 칩 색은 CSS로 남색 처리 |
| `[theme.light]` / `[theme.dark]` (config.toml) | 라이트만 | 설치된 버전이 라이트·다크 구분 설정을 지원 (`streamlit config show`로 확인). 현재 테마는 `st.context.theme.type`이 첫 화면·테마 변경 직후에 틀릴 수 있어(공식 문서, GitHub #11920) 브라우저에서 배경 밝기를 재는 작은 스크립트(`st.html(..., unsafe_allow_javascript=True)`)로 알아내 CSS 변수와 로고를 바꾼다 |
| 다크 지도: OpenStreetMap 타일 + CSS 색 반전 필터 | CartoDB dark_matter, Stadia | folium 1.0에서 CartoDB 타일이 **API 키를 요구**한다는 경고가 나옴(xyzservices 정보 확인). 키 없이 쓰려고 타일 층에만 `filter: invert()`를 걸었다. 마커·점선 색은 그대로 |
| Pretendard 글꼴 (config.toml theme.font) | CSS로 전체 글꼴 덮어쓰기 | CSS로 덮어쓰면 Streamlit 아이콘 글꼴까지 바뀌어 "upload" 같은 글자가 보이는 문제가 있었다 |

## 클립보드 붙여넣기 (Ctrl+V / 붙여넣기 버튼) — 2026-11-28
캡처하거나 복사한 이미지를 파일로 저장하지 않고 바로 올리기 위한 기능.

1. **설치된 Streamlit 1.67의 `st.file_uploader`는 붙여넣기를 지원하지 않는다.** 공식 문서
   (docs.streamlit.io, st.file_uploader, v1.67.0)에 paste·clipboard·Ctrl+V 언급이 없고, 설치된 패키지의
   docstring과 프런트엔드 코드에도 파일 업로더의 붙여넣기 처리가 없다 (붙여넣기 처리는 `st.chat_input` 등에만 있음).
2. 그래서 아래 후보를 비교했다.

| 선택 | 대안 | 고른 이유 |
| --- | --- | --- |
| **`st.components.v2.component`로 만든 작은 붙여넣기 컴포넌트** (`view/paste_box.py`, HTML·CSS·JS 몇 줄) | `streamlit-paste-button` 0.1.2 (MIT) | streamlit-paste-button은 **버튼만** 있고 Ctrl+V 키 입력은 처리하지 않으며, 2024-01 이후 갱신이 없다. 요구사항(Ctrl+V + 버튼, 어느 탭에서나)을 채우려면 결국 직접 JS가 필요했다. components.v2는 Streamlit 공식 API(1.67 문서 확인)라 **추가 설치·빌드 없이** 인라인 JS로 만들 수 있고, `setTriggerValue`로 이미지를 Python에 보낸다. 컴포넌트가 iframe이 아니라 앱 화면에 바로 붙어 `document`의 paste 이벤트를 들을 수 있다 |
| | `streamlit-js-eval` 등 JS 실행 패키지 | 결과를 돌려받는 방식이 폴링 위주라 붙여넣기 같은 이벤트에 맞지 않고 의존성만 늘어난다 |
| | `st.chat_input(accept_file=True)` | 붙여넣기는 되지만 채팅 입력창 모양이라 화면 콘티와 맞지 않는다 |

- 동작: 사이드바의 컴포넌트가 화면 전체의 Ctrl+V를 듣는다(어느 탭에서나). 클립보드에 **이미지 파일이 있을 때만** 가져오고,
  글자 붙여넣기(입력 칸)는 그대로 둔다. 버튼은 브라우저 Clipboard API(`navigator.clipboard.read`, 보안 연결·localhost에서 동작, 권한 질문이 뜰 수 있음)로 읽는다.
- 이미지는 data URL(base64)로 보내고 `core/intake.py`가 파일 올리기와 **같은 함수**로 '내 사진 목록'에 넣는다(중복 확인, 10장 제한, 손상 파일 건너뛰기).
- 캡처 이미지에는 EXIF(GPS)가 없으므로 OCR·직접 입력으로 찾고, 화면에 "붙여넣은 이미지는 위치 정보(GPS)가 없어요"를 안내한다.
- 보안: 컴포넌트 코드는 우리가 쓴 고정 문자열만 넣는다(사용자 입력을 HTML/JS로 넣지 않음 — 공식 문서 경고 준수).

## (확장) 이미지 유사도 위치 추정 — 2026-11-28
글자가 없는 풍경·랜드마크 사진을 관광지 대표 사진과 비교해 위치를 추정한다 (CLAUDE.md 15장). OCR까지 실패한 사진에만 쓴다.

| 선택 | 대안 | 고른 이유 |
| --- | --- | --- |
| **open_clip `ViT-B-32` / `laion2b_s34b_b79k`** (open_clip_torch 4.2.2, MIT; 가중치 Hugging Face `laion/CLIP-ViT-B-32-laion2B-s34B-b79K`, MIT, 약 605MB) | `ViT-B-32` openai (63.3%, 같은 605MB) | 같은 크기에서 ImageNet zero-shot 66.6%로 더 높고, open_clip README의 기본 예시라 사용법이 확실하다. ViT-B-32는 CPU에서 사진 1장에 수십 ms로 돌아간다 |
| | MobileCLIP-S1/S2 (340/398MB, 72.6/74.4%) | 더 작고 정확하지만 가중치 라이선스가 Apple 연구용 라이선스(apple-amlr)이고, open_clip 문서에 정확한 pretrained 태그가 없다. 과제 공개 저장소에서 쓰기에 라이선스가 명확한 MIT 모델을 골랐다 |
| | ViT-B-32 `datacomp_xl_s13b_b90k` (69.2%) | 조금 더 정확하지만 가중치 저장소를 공식 문서에서 확인하지 못했다. 정확도가 부족하면 바꿔 볼 후보로 남긴다 |
| **faiss-cpu 1.16.0** (MIT, Windows·Python 3.11 휠 약 17MB) `IndexFlatIP` | NumPy 내적, Annoy, hnswlib | 길이 1 벡터의 내적 = 코사인 유사도를 정확히(근사 없이) 구한다. 도시당 수백~1,300장이라 정확 검색으로 충분히 빠르다. **faiss가 없으면 NumPy로 같은 계산**을 하도록 해 설치 문제로 앱이 멈추지 않게 했다(테스트로 두 결과가 같음을 확인) |
| **TourAPI `areaBasedList2` + 법정동 코드(`lDongRegnCd`, `ldongCode2`)** | `locationBasedList2`(반경 검색) | 실제 응답 확인(2026-11-28): KorService2는 예전 지역코드(`areacode`)가 빈 항목이 많고, **반경 검색에 경복궁이 나오지 않았다**(경복궁 1km 안 관광지 1곳만). 법정동 코드로는 서울 관광지 768·문화시설 588곳(사진 있는 것, `arrange=O`)이 나온다. 도시 이름 → 코드는 `ldongCode2` 응답에서 찾는다(광주·전남이 "전남광주통합특별시" 12로 바뀌어 있어 코드를 하드코딩하지 않음) |

- 저장하는 것: 도시별 임베딩(`vectors.npy`)과 장소 정보(`refs.json`: 이름·좌표·주소·사진 URL·공공누리 유형)만 `data/image_index/`에. 이 폴더는 .gitignore.
- **TourAPI 사진 파일은 디스크에 저장하지 않는다.** 32장씩 메모리로 받아 448px로 줄여 임베딩하고 버린다(CLAUDE.md 11장).
- 화면 표시: 비교한 대표 사진은 TourAPI의 원본 URL을 그대로 `st.image`로 보여주고(자르기·보정 없음, 브라우저에서 크기만 줄여 표시),
  아래에 "출처: 한국관광공사 · 공공누리 제N유형"을 적는다. 항목의 `cpyrhtDivCd`(Type1/Type3)를 그대로 따른다.
  - 공공누리 제1유형: 출처표시. 제3유형: 출처표시 + **변경금지**(www.kogl.or.kr 확인). 제3유형은 바꾸지 않은 원본을 보여주므로 조건을 지킨다.
  - 공공누리 유형이 비어 있는 항목(예: 남산서울타워 — 대표 사진도 없음)은 인덱스에 넣지 않는다.
- 기준값: 1위 유사도가 기준보다 낮으면 후보를 보여주지 않고 "장소 이름을 직접 입력" 안내. 값은 실제 측정(docs/dev_log.md)으로 정했다.

### 전국 정답지 — 2026-11-29
| 선택 | 대안 | 고른 이유 |
| --- | --- | --- |
| **도시 정답지 먼저 → 전국 정답지**, 도시가 없으면 전국 | 항상 전국만 | 비교 대상이 적을수록 정확하다(서울 사진 1위 정답 37% vs 전국 24%). 도시를 골랐을 때는 정확도를 그대로 지키고, 모르는 장소만 전국으로 넓힌다 |
| 전국 기준값 **0.88(후보)/0.90(확정)** | 도시와 같은 0.84/0.88 | 전국에서는 0.84면 보여준 답의 55%만 맞았다(전통 건물끼리 헷갈림). 0.88이면 86%, 음식점 사진 오표시 0% |
| **원본 대표 사진(firstimage)** 으로 계산 | 작은 사진(firstimage2, 약 300px·17KB) | 작은 사진은 같은 곳인데도 원본 임베딩과 유사도 평균 0.86 → 기준값이 흔들린다. 원본은 약 15GB를 받지만 한 번뿐이고 저장은 35MB. `--small` 옵션으로 남겨 둠 |
| **페이지 캐시 + 256장마다 중간 저장(이어받기)** | 한 번에 끝까지 | 1만 5천 장·20분 넘는 작업이라 끊길 수 있고, TourAPI 하루 한도(개발 계정)에 걸릴 수 있다. `scripts/build_image_index.py --max-calls N --max-photos N`으로 며칠에 나눌 수 있다 |
| 정답지는 **스크립트로** 만들기 권장 (앱 버튼도 있음) | 앱 버튼만 | 스크립트는 실행 전에 예상 호출 수·내려받기 양·시간·용량을 보여주고 확인을 받는다 |

## 영어 장소 이름 → 한국어 장소 (외국인 여행 영상 캡처용) — 2026-11-29
외국인 영상에는 "Gamcheon Culture Village", "Next stop: Hwangnidan-gil" 같은 영어 자막·장소 이름이 많다.
카카오 키워드 검색은 영어 이름을 꽤 찾지만(실측 115곳 중 97곳), 엉뚱한 곳을 1위로 내기도 한다
("Myeongdong" → 남산케이블카, "Busan Tower" → CGV 서면삼정타워).

| 선택 | 대안 | 고른 이유 |
| --- | --- | --- |
| **카카오 결과의 한국어 이름을 로마자(국어의 로마자 표기법)로 바꿔 영어 이름과 비교** (locate/english_names.py, 직접 구현) | 결과를 그대로 믿기 | 영어 장소 이름은 대부분 한국어 이름을 로마자로 쓴 것이다. 1위가 아니어도 이름이 맞는 결과를 고를 수 있다. 연음·ㄴ+ㄹ→ll·자음동화 정도만 구현(광안리→gwangalli) |
| 로마자 변환 직접 구현 | 로마자 변환 라이브러리(hangul-romanize 등) | 필요한 규칙이 적고(100줄 안팎), 표기법 규칙(받침 ㅇ은 넘어가지 않음 등)을 테스트로 고정할 수 있다. 의존성을 늘리지 않음 |
| **영어 장소 낱말 사전** (Palace→궁, Market→시장, Beach→해수욕장, Village→마을 …) + **별명 사전** (Namsan Tower→N서울타워, Blue House→청와대) | 기계 번역 API | "Culture Village"처럼 뜻으로 옮긴 부분만 바꾸면 된다. 번역 API는 키·호출 비용이 늘고, 고유 이름까지 번역해 버린다(감천→sweet stream). 별명은 로마자로 비교할 수 없는 유명한 곳만 |
| 카카오가 못 찾으면 **TourAPI 국문 관광정보(KorService2) 장소 이름 목록**(31,297곳)에서 로마자로 찾고, 찾은 한국어 이름으로 카카오를 다시 검색 | TourAPI **영문** 관광정보(EngService2) | 영문 서비스는 지금 키로 **403 SERVICE_KEY_IS_NOT_REGISTERED_ERROR** (공공데이터포털에서 따로 활용 신청 필요). 국문 목록은 이미 쓰는 키로 받을 수 있고, 한 번 받아(32회 호출) 디스크에 두면 다시 부르지 않는다. 영문 서비스가 승인되면 이름 사전을 더할 수 있다 |
| 자막 문장에서 **장소 이름 부분만** 고르기 (대문자 낱말 묶음 + 장소 낱말, "We / so / delicious" 같은 낱말 제외) | 문장 전체로 검색 | 문장 전체로 검색하면 카카오가 거의 못 찾는다 |
| 영어 글자가 보이면 **EasyOCR 영어 전용 모델로 한 번 더 읽기** | 한국어+영어 모델 한 번 | 테두리 있는 영상 자막을 한국어+영어 모델은 "Weffinally mmadefftoGamcheon"처럼 붙여 읽었다. 영어 전용 모델은 장면당 약 1초 더 걸리지만 자막 8장면 1/8 → **8/8**. 한글이 있는 자리는 한국어 모델 결과를 유지 |
| 주차장·화장실·매표소 같은 시설, 시장 안 식당은 순위를 낮춤 | — | 실제로 "Boseong Green Tea Field" → '보성녹차밭 1주차장', "Sokcho Jungang Market" → 시장 안 식당이 이름이 가장 비슷하게 나왔다 |

실측 (experiments/english_names, 카카오 실제 검색. "처음 보는"은 규칙을 다 정한 뒤 한 번만 잰 목록)
| 방법 | 유명 40곳 | 덜 유명 40곳 | 처음 보는 35곳 | 전체 115곳 (맞음/틀림/보류) |
| --- | --- | --- | --- | --- |
| 전: 카카오 결과 그대로 | 37/3/0 | 32/4/4 | 28/5/2 | **97 / 12 / 6** |
| 후: 로마자 검증 (이름 목록 없이) | 39/1/0 | 36/1/3 | 31/2/2 | 106 / 4 / 5 |
| 후: 로마자 검증 + TourAPI 이름 목록 | 40/0/0 | 38/2/0 | 31/2/2 | **109 / 4 / 2** |

남은 실패: Boseong Green Tea Field, Sokcho Jungang Market, Seoul Grand Park(→어린이대공원), Busan Museum of Art(→부산박물관). 틀린 답은 위치 결과 탭의 "위치가 달라요"로 고칠 수 있다.

## 개발용 도구 (requirements.txt에는 넣지 않음)
| 선택 | 용도 |
| --- | --- |
| Playwright (설치된 Chrome 사용) | 화면 스크린샷, 실제 브라우저로 사진 업로드 → 위치 찾기 흐름 확인. 헤드리스 Chrome 단독 스크린샷은 Streamlit 재실행·지도를 기다리지 못해 빈 화면이 찍혔다 |
| streamlit.testing (AppTest) | pytest 안에서 브라우저 없이 app.py를 실행해 탭·버튼 동작 확인 |

## 이동 정보
| 선택 | 대안 | 고른 이유 |
| --- | --- | --- |
| 카카오모빌리티 자동차 길찾기 | 네이버 Directions(유료 클라우드 가입), T맵 | 카카오 로컬과 **같은 REST 키**로 쓸 수 있고 하루 10,000건 무료. 통행료·택시 요금을 함께 준다 |
| ODsay 대중교통 길찾기 | 공공 대중교통 API(지역별로 나뉨), 카카오·네이버(공개 대중교통 API 없음) | 전국 지하철·버스 환승 경로와 요금을 한 번에 준다. 무료(Basic)는 **하루 30회** → 디스크 캐시, 구간을 열 때만 조회, 1km 미만은 호출 안 함, 28회에서 미리 멈춤 |
| 추정값(직선거리 × 1.3 ÷ 평균 속도) | 도보 길찾기 API | 도보 실제 경로는 범위 밖(향후 계획). API가 실패해도 앱이 멈추지 않게 하는 대체값 |

공식 문서에서 확인한 내용 (2026-11-26)
- 카카오모빌리티 (developers.kakaomobility.com/guide/navi-api/directions.html): `GET https://apis-navi.kakaomobility.com/v1/directions`,
  `Authorization: KakaoAK {REST 키}`, origin/destination = "경도,위도", priority RECOMMEND, summary=true →
  routes[0].result_code(0 성공, 1 경로 없음, 102/103 주변 도로 없음, 104 5m 이내), summary.distance(m), duration(초), fare.taxi, fare.toll.
  오류: 401/-401 인증, 429 또는 -10 쿼터 초과. 하루 무료 10,000건
- 카카오모빌리티는 **실제 호출로 확인 (2026-11-26)**: 롯데월드타워→경복궁 summary.distance 18201m, duration 1380초, fare.taxi 22000, fare.toll 0 — 문서와 같음
- ODsay (lab.odsay.com/guide/releaseReference): `searchPubTransPathT`, SX·SY(출발 경도·위도), EX·EY, apiKey, OPT.
  result.path[].info.totalTime(분), payment, busTransitCount, subwayTransitCount, totalDistance, subPath[].trafficType(1 지하철, 2 버스, 3 도보).
  오류 -98(700m 이내), -99(결과 없음). 오류 응답 형식은 문서에 없어 {code,msg}와 [{code,message}] 둘 다 처리
- ODsay 키에는 '/' 같은 글자가 있어 URL에 직접 붙이지 않고 requests params로 넘긴다
- ODsay는 **실제 호출 2회로 확인 (2026-11-26, 사용자 확인 후)**: 롯데월드타워→경복궁 경로 21개, 가장 빠른 경로 47분·1750원·2호선→3호선(환승 1회).
  필드는 문서와 같음(info.totalTime/payment/busTransitCount/subwayTransitCount/totalDistance/totalWalk, subPath[].trafficType/sectionTime/lane[].name·busNo/startName/endName).
  오류 형식은 `{"error": {"msg": "출, 도착지가 700m이내입니다.", "code": "-98"}}` (code는 문자열). 두 노선 사이 걷기는 distance 0m로 와서 "환승 도보"로 표시

## 출처 표기 (각 약관·안내에서 확인, 2026-11-26)
| 출처 | 확인한 조건 | 적용 |
| --- | --- | --- |
| ODsay LAB | 운영정책 §10 상표 사용 가이드: ODsay의 상표임을 반드시 밝혀야 함, 예시 "powered by www.ODsay.com". 대중교통 정보를 보여주는 결과 화면에 표시. 무료(Basic)는 개인·학생 등 비상업적 이용 (lab.odsay.com/doc/totalPolicy, /guide/guide) | 이동 정보 탭(대중교통 결과가 있을 때), 화면 하단, HTML 내보내기 하단에 "powered by www.ODsay.com" |
| 한국관광공사 TourAPI | 공공데이터포털: 이용허락범위 제한 없음, 이미지는 공공누리 1유형·3유형(3유형은 변형 금지), 비방·CI/BI 사용 금지. 정해진 출처 문구는 찾지 못함 | 주변 정보 카드에 "출처: 한국관광공사", 하단 출처. 이미지는 원본 주소 그대로 표시(변형하지 않음), 저장소에 올리지 않음 |
| 카카오 (로컬, 모빌리티) | 약관 페이지가 404여서 표기 의무를 확인하지 못함 | 하단 출처에 "카카오(장소 검색·길찾기)" 표기 |
| OpenStreetMap 지도 타일 | Folium 기본 표기(© OpenStreetMap contributors) 유지 | 지도 오른쪽 아래 + 하단 출처 |
