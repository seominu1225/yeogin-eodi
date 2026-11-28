# 진행 상황

새 세션은 CLAUDE.md와 이 파일을 읽고 이어서 진행한다.

## 끝난 작업
### M1 — 뼈대 + 위치 찾기 (브랜치 `feature/m1-locate`)
- [x] 폴더 구조, requirements.txt, .gitignore(“Claude outputs/” 포함), .env.example, README 초안, pytest.ini
- [x] core/models.py, core/config.py(카카오 카테고리 코드·도시 목록), core/cache.py, core/errors.py
- [x] locate/exif_reader.py (GPS, 촬영 시간, 썸네일, HEIC)
- [x] locate/ocr.py (EasyOCR + 정제: 신뢰도·길이·숫자 필터, 간판 우선, 인스타 위치 태그·해시태그·UI 글자 제거)
- [x] locate/place_search.py (PlaceSearcher 인터페이스 + KakaoPlaceSearcher, 오류 종류 구분, 캐시)
- [x] locate/locator.py (사용자 입력 → GPS → OCR, 검색 범위 좁히기, GPS 충돌 경고, 도시 밖 경고, 직접 검색)
- [x] experiments/ocr_compare/compare.py (합성 샘플로 실행 확인, PaddleOCR·Tesseract는 미설치 시 건너뜀)
- [x] 테스트 50개 통과 (외부 API 호출 없음)

## 지금 하는 작업
- M2: Streamlit 화면 뼈대

## 남은 작업
- M2: 화면 뼈대(사이드바·탭·테마·로고), 사진 올리기·이어서 추가, 위치 결과·수정, 주변 정보(TourAPI+카카오), 지도
- M3: 장소 목록, 이동 정보(카카오모빌리티·ODsay·추정값), HTML 내보내기, 예외 처리, 출처 표기, 데모 모드·build_demo.py
- M4: 다크 모드, 디자인 다듬기, README 완성
- 확장: 이미지 유사도

## 막힌 문제
- 실제 사진으로 위치 찾기·OCR 비교 실험을 못 함 (사진·API 키 없음) → 합성 샘플과 가짜 데이터로 대신 확인

## 사용자가 해야 할 일
1. **API 키 발급 후 `.env` 작성** (`.env.example` 복사): KAKAO_REST_API_KEY, TOUR_API_KEY, ODSAY_API_KEY
   - ODsay는 Server 플랫폼 키 + 이 PC의 공인 IP 등록
2. **데모 사진 3장**을 `demo/photos/`에 넣기: 01_gyroswing.jpg, 02_lotteworldmall.jpg, 03_night_view.jpg
3. **OCR 비교 실험 사진** (간판 10장, 인스타 캡처 10장)을 `experiments/ocr_compare/photos/`에 넣고 `labels.csv` 작성 (`labels.example.csv` 참고)
4. PaddleOCR·Tesseract도 비교하려면 설치: `pip install paddleocr paddlepaddle`, `pip install pytesseract` + Tesseract 프로그램(한국어 데이터)
5. GitHub CLI(gh)가 없어 PR은 직접 만들어야 함 (아래 참고). 설치하면 `gh auth login` 후 Claude가 PR까지 만든다
6. README의 팀원 이름 입력, CLAUDE.md의 최종 마감일 입력

## PR 대기 중인 브랜치
- `feature/m1-locate` → main (푸시 완료 후 GitHub에서 "Compare & pull request")
