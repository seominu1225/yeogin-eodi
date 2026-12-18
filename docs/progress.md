# 진행 상황

새 세션은 CLAUDE.md와 이 파일을 읽고 이어서 진행한다.

## 지금 하는 작업
- [x] (2026-12-06) 데모 데이터 4곳 만들기와 데모 모드 점검, 발표 노트 시연 시나리오를 데모 기준으로 — 남은 일: 발표 PC에서 리허설, 발표장 인터넷 확인(지도)
 — 마감 전 최종 점검 (2026-11-29 시작, 마감 2026-12-09, 12-06부터 버그 수정만)
사용자 지시 7가지를 순서대로 진행한다. 미리 허락: TourAPI 하루 300회, 내려받기 1GB. ODsay·카카오모빌리티는 부르지 않는다.
- [x] 1. git 기록 전체 점검 (2026-11-29): 키·개인정보 없음 — 아래 "보안 점검" 참고
- [x] 2. 전체 기능 다시 점검: 실제 브라우저(라이트·다크)로 올리기·붙여넣기·OCR·GPS·직접 입력·직접 검색·주변 4종·추가·순서·이동 정보·자동차 켜기·HTML(오프라인)·삭제·처음부터 다시·키 없음·10장 초과·깨진 파일·도시 밖·같은 장소 확인.
      ODsay·카카오모빌리티는 서버 안에서 막고 확인(실제 호출 0회, 막히면 추정값으로 바뀌는 것도 확인). 버그 4개 수정:
      도시를 고르면 다른 도시 간판을 못 찾음 → 전국에서 다시 찾고 경고 / 후보만 있는데 제목이 '못 찾았어요' / 조사('사진 2이', '광장시장'를, (으)로)
- [x] 3. README 다듬기 (처음 보는 사람 기준, 팀원 이름 비워 둠): 한눈에 보기·목차, 키별 발급처·없을 때, 문제 해결 표, 실험 결과 표
- [x] 4. CLAUDE.md 10-2 발표 시연 흐름 (외국인 여행 영상 캡처 → Ctrl+V) — PR #8
- [x] 5. 영어 장소 이름으로 찾기: 로마자 검증 + TourAPI 국문 이름 목록(영문 서비스는 키 미등록 403) + 영어 전용 OCR. 115곳 맞음 97→109, 틀림 12→4, 자막 장면 1/8→8/8 (docs/oss_choices.md). 이름 목록은 `python scripts/build_place_names.py`(TourAPI 32회)로 만든다
- [x] 6. docs/presentation_notes.md: 발표 구성, 개발 과정(PR #1~#9), 문제 해결 사례 6개, 시연 시나리오(캡처 A~D 자리), 영상 출처 표, 예상 질문 12개, 발표 전 체크리스트
- [x] 7. `python scripts/eval_presentation_photos.py` (hints.csv로 입력·정답, 결과 results.md·csv는 커밋 안 되는 같은 폴더에). 생성한 자막 장면 3장으로 실제 실행 확인

### 보안 점검 (2026-11-29)
- 모든 브랜치의 커밋 75개, 파일 390개 버전을 검사: .env의 실제 키 값(원문·URL 인코딩)·키 형식·커밋 메시지에서 **발견 없음**. `.env`는 한 번도 커밋되지 않음(.env.example만)
- 기록에 있었던 이미지 20장(로고, README 화면 캡처, 콘티) 모두 EXIF·GPS 없음. 개인 사진·인터넷 사진·TourAPI 사진은 커밋된 적 없음
- 전화번호처럼 보인 2건은 정확도 결과의 소수(0.62148**01073074341**)였다
- 참고: 커밋 작성자 이메일(git 설정의 본인 이메일)은 커밋 정보에 들어 있어 협력자에게 보인다 — 숨기려면 GitHub의 noreply 이메일을 쓰면 되지만, 이미 올린 커밋을 바꾸려면 기록을 다시 써야 하므로 하지 않았다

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

### M2 — 화면 + 주변 추천 (브랜치 `feature/m2-ui`, M1 브랜치 위에서 작업)
- [x] core/trip.py: TripState (이어서 추가, 삭제, 순서 변경, 추천 추가, 중복 장소 확인)
- [x] recommend/nearby.py: TourAPI + 카카오 카테고리 검색 합치기, 중복 제거, 거리순 5개
- [x] view/style.py (CSS 변수 라이트·다크), view/map_view.py (번호 마커, 점선, 반경 원, 범례, 다크 타일 필터)
- [x] .streamlit/config.toml: [theme.light]/[theme.dark], Pretendard
- [x] app.py: 사이드바(로고·도시·이동수단·사진 추가·데모·처음부터 다시), 탭 5개, 사진 올리기·이어서 추가·삭제·정보 입력,
      위치 결과(근거 배지·OCR 글자·후보·직접 검색), 주변 정보(카테고리 칩·반경·내 장소에 추가), 장소 목록(기본), 출처 표기
- [x] core/serialize.py + 데모 모드 불러오기(오프라인 API), `?demo=1`
- [x] 확인: AppTest(탭·버튼), 통합 테스트(사진→위치→추천→지도), Playwright 실제 업로드·OCR 실행·키 없음 안내

### M3 — 장소 목록, 이동 정보, 내보내기, 데모 (브랜치 `feature/m3-travel`, M2 위에서 작업)
- [x] travel/travel.py: TravelProvider, KakaoCarProvider, OdsayTransitProvider(+하루 호출 기록), EstimateProvider, TravelPlanner(가까운 구간 규칙, 추천, 실패 시 추정)
- [x] 장소 목록 탭: 카드(번호·썸네일·구 단위 주소·메모), 위·아래 버튼, 순서 번호, 추천 장소 빼기, 총 직선거리·예상 시간, 점선 지도
- [x] 이동 정보 탭: 구간 칩, 구간 요약, 수단 카드(추천·추정 배지), 가까운 구간 안내, 꺼진 수단 안내, 남은 ODsay 횟수, HTML 저장
- [x] view/export.py: HTML 내보내기 (썸네일 내장·EXIF 제거, 지도 iframe, 출처)
- [x] scripts/build_demo.py (예상 ODsay 호출 수 확인 후 실행), 데모 모드 전체 탭 오프라인 동작 테스트
- [x] 출처 표기: 하단, TourAPI 카드, ODsay "powered by www.ODsay.com"
- [x] tests/conftest.py: 테스트에서 외부 API 호출 차단

### 14-1 완료 기준 점검 (M3 끝, 실제 API가 필요한 항목 제외)
| 기능 | 상태 |
| --- | --- |
| 공통 | pytest 통과, 한국어 주석, 8-7 예외(10장 초과·깨진 파일·키 없음·1장만·중복 장소·도시 밖) 브라우저/AppTest 확인 |
| 위치 찾기 | 가짜 데이터로 사용자 입력·GPS·OCR 경로·근거 배지·"위치가 달라요" 확인. **실제 사진·API로는 미확인** |
| 주변 정보 | 4개 카테고리, 없으면 "주변에 없어요", 거리순, 내 장소에 추가 → 목록 반영 (가짜 데이터) |
| 장소 목록 | 위·아래 버튼 → 지도 점선·이동 정보 구간이 함께 바뀜 (AppTest) |
| 이어서 추가 | 새 사진만 분석, 기존 결과 유지, 새 구간만 조회, 삭제 정상 (단위·통합·브라우저) |
| 이동 정보 | 켠 수단만, 가장 빠른 수단 추천, 1km 미만 도보만·API 미호출, 키 없음 → 추정값 (단위·AppTest) |
| 데모 모드 | 네트워크 차단 상태에서 모든 탭 동작 (가짜 데이터로 만든 데모 파일로 확인). **실제 데모 데이터는 build_demo.py 실행 필요** |
| 내보내기 | HTML에 장소·이동 정보·지도·출처 포함 (테스트) |
| 출처 표기 | 화면 하단·HTML. README는 M4 |

### M4 — 다크 모드, 디자인, README (브랜치 `feature/m4-polish`, M3 위에서 작업)
- [x] 다크 모드: config.toml [theme.dark], CSS 변수, 다크 로고, 지도 타일 필터, 밝은 점선 → 5개 탭 모두 스크린샷 확인
- [x] 콘티 비교: 탭·칸 비율(3:2, 2:3)·칩·카드·번호 배지 색·버튼 배치 확인, 위쪽 여백 조정
- [x] README: 13장 항목 전부 (실험 결과는 합성 데이터 예비 결과, 실제 사진 실험은 대기)
- [x] 코드 정리: pyflakes 경고 0, 테스트 108개 통과 (2026-11-29 현재 테스트 170개)

## 지금 하는 작업
- (멈춤) 사용자 자료 대기: API 키, 데모 사진, 실험 사진 — 아래 "사용자가 해야 할 일"

## 남은 작업
- [x] 실제 API 확인: 카카오 로컬·TourAPI·카카오모빌리티 구조 일치, 검색 순서 문제 4건 수정 (dev_log 참고)
- [x] ODsay 실제 응답 확인 (2회, 사용자 확인 후) — 구조 일치, 오류 형식 확인
- build_demo.py 실행 → demo/cache 커밋 → README 캡처를 실제 데모 화면으로 교체
- OCR 비교 실험(실제 사진 20장) + 사진 종류별 위치 인식 성공률 → README 9장, oss_choices.md
- 4주차: 시연 시나리오 작성(CLAUDE.md 10-2장에 추가), 발표용 사진 준비
- [x] 라이트 모드 색 문제 수정(실제 테마를 재는 CSS), 콘티 비교 다듬기 (2026-11-26)
- [x] 클립보드 붙여넣기(Ctrl+V·버튼) (2026-11-28)
- [x] 확장: 이미지 유사도 위치 추정 — 서울 인덱스 1,299곳, 정확도 측정·기준값 0.84/0.88 (2026-11-28, dev_log)
- [x] 주변 정보 추천의 TourAPI 쪽 보완: 반경 원이 걸치는 시·군·구 목록(법정동 코드)을 받아 디스크 캐시 + 거리 직접 계산, 사진 없는 곳은 기본 아이콘, 같은 이름 500m 중복 제거 (2026-11-28, TourAPI 50회 사용, dev_log)
- [ ] build_demo.py를 다시 돌리면 TourAPI는 송파구 목록(7종류, 약 10회)을 새로 받는다 (ODsay 호출 수는 그대로, 실행 전 확인)
- [x] 모르는 장소 찾기 보강 (2026-11-29): 전국 정답지 14,501곳(TourAPI 157회, 이어받기 확인), 전국 기준값 0.88/0.90 실측, 인스타 본문·해시태그 정제, 워터마크 제외, 못 찾았을 때 안내·다시 찾기
- [ ] 이미지 유사도: 서울·전국 외 도시 정답지는 '사진 모양 찾기 준비' 버튼으로 만들어짐(실제로는 서울·전국만 확인). 데모 전 기준값 재확인(표본 양성 75·음성 40)
- [ ] 실제 인스타 캡처(직접 만든 게시물)로 OCR 정제 확인 — 지금은 직접 그린 가짜 캡처 4장으로만 확인

- [x] 공개 배포 준비 (2026-12-18): CPU 전용 PyTorch, Secrets로 키 읽기, 하루 사용 한도, ODsay IP 제한 시 추정값, 공개 사이트 메모리 캐시, 첫 화면 데모 안내, 정답지·이름 목록 커밋 (README 7장 "공개 배포")
- [x] 저장소 공개·사이트 배포 뒤 정리 (2026-12-18): README 맨 위 "바로 체험하기"(https://yeogin-eodi.streamlit.app/), 화면 캡처를 데모 모드로 다시 찍음, MIT LICENSE, 한계·향후 계획을 GitHub Issues로 등록, v1.0.0 "발표 버전" Release
- [ ] Community Cloud에 실제로 배포한 뒤 메모리(2.7GB)와 첫 OCR 확인 — 사용자가 배포 버튼을 누른 뒤

## 막힌 문제
- 실제 사진으로 위치 찾기·OCR 비교 실험을 못 함 (사진·API 키 없음) → 합성 샘플과 가짜 데이터로 대신 확인
- 카카오 약관 페이지가 404라 출처 표기 의무 미확인 → 하단에 "카카오" 출처는 표기함

## 사용자가 해야 할 일
1. **API 키 발급 후 `.env` 작성** (`.env.example` 복사): KAKAO_REST_API_KEY, TOUR_API_KEY, ODSAY_API_KEY
   - ODsay는 Server 플랫폼 키 + 이 PC의 공인 IP 등록
2. **데모 사진 3장**을 `demo/photos/`에 넣기: 01_gyroswing.jpg, 02_lotteworldmall.jpg, 03_night_view.jpg
3. **OCR 비교 실험 사진** (간판 10장, 인스타 캡처 10장)을 `experiments/ocr_compare/photos/`에 넣고 `labels.csv` 작성 (`labels.example.csv` 참고)
4. PaddleOCR·Tesseract도 비교하려면 설치: `pip install paddleocr paddlepaddle`, `pip install pytesseract` + Tesseract 프로그램(한국어 데이터)
5. ~~GitHub CLI 설치~~ → 완료 (2026-11-29, PR #1~#5 병합)
6. README의 팀원 이름 입력, CLAUDE.md의 최종 마감일 입력
7. 키와 데모 사진이 준비되면 `python scripts/build_demo.py` 실행 (Claude에게 맡기면 예상 호출 수를 알리고 확인받은 뒤 실행)

## PR 병합 기록 (2026-11-29, 모두 merge commit으로 개별 커밋 유지)
- #1 `feature/m1-locate` — M1 뼈대와 위치 찾기
- #2 `feature/m2-ui` — M2 화면 뼈대·주변 추천·지도
- #3 `feature/m3-travel` — M3 장소 목록·이동 정보·내보내기
- #4 `feature/m4-design` — M4 디자인·README·붙여넣기 (`feature/m4-polish`에서 확장 기능 전까지)
- #5 `feature/image-match` — 확장: 사진 모양 찾기(전국 정답지)·주변 추천 개선·인스타 보강 (`feature/m4-polish` 끝까지)
- 앞으로는 main에서 새 `feature/…` 브랜치를 만들어 작업한다
