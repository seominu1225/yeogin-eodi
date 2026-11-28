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

## 환경변수·테스트
| 선택 | 대안 | 고른 이유 |
| --- | --- | --- |
| python-dotenv | 직접 파싱, OS 환경변수 | .env 파일 하나로 키를 관리하고 저장소에는 .env.example만 올린다. |
| pytest | unittest | 짧은 테스트 코드, `monkeypatch`로 requests.get을 가짜로 바꿔 외부 API 없이 테스트. |

## 앞으로 추가할 것 (M2~M3)
- 주변 추천: 한국관광공사 TourAPI (위치기반 관광정보) — 관광 타입 코드는 공식 문서 확인 후 기록
- 자동차: 카카오모빌리티 길찾기 / 대중교통: ODsay
- 출처 표기 문구와 공공누리 유형 — 각 이용약관 확인 후 기록
