# 우리의 틈 — 최종 수정 검증 기록

검증일: 2026년 10월 13일 / 검증 수행: AI 지원 도구

## 1. 검증 환경과 범위

- Python 3.14.7, Flask 3.1.3, Pillow 12.3.0, SQLite 3.53.4
- Playwright 1.62.1 및 Brave의 Chromium 기반 헤드리스 브라우저
- PC: 1365×900 / 모바일 에뮬레이션: 390×844, 터치 설정
- localhost에서는 UUID 사용 가능. 일반 HTTP 테스트 도메인에서는 isSecureContext=false와 randomUUID 미지원 확인
- 별도 서버 프로세스·자동 배정 포트·임시 DB·신규 브라우저 세션 사용

사용 중인 5002 서버를 종료하거나 재시작하지 않았습니다. 실제 instance DB와 업로드 데이터는 테스트에 사용하지 않았습니다.

## 2. 결과 요약

| 구분 | 실행 결과 | 의미 |
| --- | --- | --- |
| Python 회귀 검사 | 73개 통과 | 기존 65개와 이번에 추가한 8개. 상속된 기본 검사도 포함되며 모두 서로 다른 기능이라는 뜻은 아닙니다. |
| JavaScript 논리 검사 | 10항목 통과 | 시간표 ID 6항목, 검색 안내 조건 4항목. 두 JS 파일의 문법도 검사했습니다. |
| 브라우저 검사 | 16개 시나리오 통과 | 수정 전 문제 재현 2개, 수정 후 PC 7개·모바일 7개입니다. |
| 기존 입력 오류 재현 | 4개 예외 재현 | CSRF 1개, 알림 번호 3개. 문제 재현이 기대 결과인 검사입니다. |
| 설치된 패키지 관계 검사 | 통과 | pip check에서 깨진 의존성 없음. 새 가상환경 설치 검사는 아닙니다. |
| 별도 소스 폴더 실행 | 통과 | 소스·템플릿·정적 파일만 복사한 폴더에서 로그인·설정 저장·메인·모임 개설 화면 확인. 기존 가상환경 패키지를 사용했습니다. |

문법 검사만으로 동작 성공을 판단하지 않았습니다. 입력 거부, 데이터 유지, 브라우저 화면 조작을 함께 확인했습니다.

## 3. 항목별 검증

| 입력 또는 상황 | 기대 결과 | 실제 결과 |
| --- | --- | --- |
| UUID 지원 환경 | UUID 사용, 정상 추가 | 통과 |
| UUID 미지원 일반 HTTP | 임시 ID 사용, 정상 추가 | 통과 |
| crypto 객체가 없는 환경 | 임시 ID 반환 | 논리 검사 통과 |
| 같은 시각에 ID 100회 생성 | 모두 서로 다른 ID | 통과 |
| 기존 ID와 번호 충돌 | 사용 중인 번호 건너뜀 | 통과 |
| 기존 일정 수정 | ID 및 일정 개수 유지 | 통과 |
| 일정 시간 겹침 | 안내 표시, 추가 거부 | PC·모바일 통과 |
| 일정 하나 삭제 | 선택한 일정만 삭제 | PC·모바일 통과 |
| 전체 저장·재진입·새로고침 | 수정한 일정 유지 | PC·모바일 통과 |
| 정상 CSRF 토큰 | 정상 로그인·설정 저장·알림 요청 | 통과 |
| 한글 또는 다른 자료형의 CSRF | 비교 예외 없이 거부 | 함수·폼 요청 검사 통과 |
| CSRF 누락 | 잘못된 요청으로 거부 | 통과 |
| 알림 필수 번호 누락·빈 문자열·문자·소수·음수 | HTTP 400 | 통과 |
| 알림 번호 상한 초과 | HTTP 400, OverflowError 없음 | 조회·전체 삭제·읽음 처리 통과 |
| 알림 번호 0 및 최대값 | 정상 처리 | 통과 |
| 조회 since 생략 | 정상 조회 | 통과 |
| 삭제 응답의 since 상한 초과 | HTTP 400, 삭제 취소 | 개별·전체 삭제 모두 알림 유지 |
| 검색어 조건만 존재, 결과 0개 | 조건에 맞는 모임 없음 안내 | PC·모바일 및 새로고침 통과 |
| 카테고리 조건만 존재, 결과 0개 | 조건에 맞는 모임 없음 안내 | PC·모바일 및 새로고침 통과 |
| 검색 조건 없이 전체 모임 0개 | 첫 모임 개설 안내 | PC·모바일 및 새로고침 통과 |
| 메인·시간표의 문서 가로 폭 | 문서 전체 가로 넘침 없음 | PC 1365px, 모바일 390px와 일치 |
| 수정 후 브라우저 JS 예외 | 미처리 예외 없음 | 두 환경 모두 0개 |

기존 회귀 검사는 모임 권한, 사진 형식·용량, 검색 특수문자·SQL 입력, 알림 수신 대상·중복·삭제, 페이지 처리 등도 포함합니다. 이번 브라우저 검사가 모든 기존 기능의 화면을 다시 조작했다는 뜻은 아닙니다.

## 4. 수정 전 비교 방법과 증거

2026년 10월 12일 페이지 처리 작업 당시의 임시 보관본을 비교에 사용했습니다. Git 커밋이나 최종 제출 파일은 아닙니다.

1. 이전 시간표 JS를 일반 HTTP 브라우저에 제공하여 일정 추가 오류를 확인했습니다.
2. 이전 메인 JS를 검색 조건이 있는 화면에 제공하여 잘못된 안내를 확인했습니다.
3. 이전 app.py와 groups.py는 별도 Python 프로세스와 임시 DB에서 실행하여 입력 예외를 확인했습니다.

브라우저 비교는 해당 JS 파일만 바꿔 제공한 검사이며, 이전 전체 프로그램을 그대로 브라우저로 검증한 것은 아닙니다. 비교에 사용한 파일은 verification-artifacts/before-code에 보존했습니다.

기존 시간표 JS의 SHA-256:

    6c9d3572f78cdd9f200ae43f5cba23660f8964421c331b1ec0cc4a47c6ea2873

- [수정 전 API 오류 원본](verification-artifacts/before-api-results.json)
- [브라우저 조건·결과 원본](verification-artifacts/browser-results.json)
- [최종 자동 검사 실행 요약](verification-artifacts/execution-summary.txt)
- [수정 전 HTTP 시간표 오류](verification-artifacts/before-http-error.png)
- [수정 전 검색 안내 오류](verification-artifacts/before-search-wrong-message.png)
- [PC 시간표 수정 후](verification-artifacts/desktop-timetable.png)
- [모바일 시간표 수정 후](verification-artifacts/mobile-http-timetable.png)
- [PC 검색 결과 없음](verification-artifacts/desktop-search-no-result.png)
- [모바일 검색 결과 없음](verification-artifacts/mobile-http-search-no-result.png)
- [모바일 전체 모임 없음](verification-artifacts/mobile-http-empty-main.png)

시간표는 작은 화면에서 표 내부를 가로로 스크롤하는 구조입니다. ‘가로 넘침 없음’은 문서 전체의 폭에 대한 검사이며, 모든 요일이 모바일 화면에 동시에 보인다는 의미가 아닙니다.

## 5. 다시 실행하는 방법

프로젝트 폴더에서 가상환경을 활성화한 뒤 실행합니다.

    python -B -m unittest discover -v
    node scripts/verify_revision_logic.cjs

브라우저 검사는 별도 Node.js·Playwright·브라우저가 필요합니다. Flask 운영 의존성에 Playwright를 추가하지 않았습니다.

    node scripts/verify_revision_browser.cjs

기본 Python은 프로젝트의 venv/bin/python, 기본 브라우저는 이 맥의 Brave입니다. 환경이 다르면 BETWEEN_US_TEST_PYTHON과 BETWEEN_US_TEST_BROWSER에 실행 파일 경로를 지정합니다. Playwright가 제공되는 Node 모듈 경로도 필요합니다.

실행 시 verification-artifacts에 새 결과를 생성합니다. 기존 증거를 보존하려면 다른 출력 폴더를 지정합니다.

    node scripts/verify_revision_browser.cjs . /tmp/between-us-browser-recheck

수정 전 비교는 선택 사항입니다. BETWEEN_US_BEFORE_JS에 이전 시간표 JS 경로를 지정하면 실행됩니다. 기본 실행은 현재 버전 검사 14개이며, 이번 기록의 16개는 수정 전 재현 2개를 포함합니다.

    BETWEEN_US_BEFORE_JS=docs/verification-artifacts/before-code/onboarding.js node scripts/verify_revision_browser.cjs . /tmp/between-us-browser-recheck
    python -B scripts/verify_revision_before.py docs/verification-artifacts/before-code /tmp/between-us-before-api.json

## 6. 한계와 남은 확인

- 실제 아이폰·안드로이드 단말, 학교 Wi-Fi, 방화벽, 모바일 Safari는 검증하지 않았습니다.
- 학교 계정 인증·시간표 API, 외부 API 키 사용, 시간표 기반 모임 자동 추천은 검증 대상이 아닙니다.
- 완전히 새 가상환경에서 인터넷으로 패키지를 설치하는 검사는 수행하지 않았습니다.
- 테스트는 가능한 모든 잘못된 입력이나 운영 보안을 보증하지 않습니다.
- 최종 제출 ZIP은 생성하지 않았습니다. 학생 학번·이름 확인, 포함 파일 검토와 교수님의 AI 활용 기준 확인이 남아 있습니다.
- 이번 자동 검증은 AI가 수행했습니다. 학생 본인이 실행했다는 기록으로 사용하면 안 됩니다.

검증 도구의 준비 오류도 구분했습니다. 처음에는 실행 환경의 서버 소켓 제한으로 검사가 시작되지 않았고 승인 후 진행했습니다. 수정 전 비교를 확장하는 과정에서는 테스트 도메인의 요청 방식 오류가 발생하여 브라우저 내부 요청으로 변경한 뒤 재실행했습니다. 이 두 가지는 프로그램 기능 오류로 집계하지 않았습니다.
