# jiwongum-data — 지원금 정적 JSON 저장소 (5분 설치 가이드)

`jiwongum11.blogspot.com` 지원금 페이지가 **매일 새벽 5시 10분(한국시간)** 에 공공데이터포털에서
행정안전부 「대한민국 공공서비스(혜택) 정보」를 새로 받아, GitHub Pages 로 바로 서빙되는 JSON 을 자동으로 갱신하는 저장소입니다.

- 화면(Blogger 테마)은 이 저장소의 `data/services-index.json` 하나만 받으면
  검색·지역·나이·대상·분야·탭·정렬을 브라우저에서 **즉시(0.01~0.05초)** 처리합니다.
- 갱신은 GitHub Actions 가 `scripts/fetch_gov24.py` 를 실행해 합니다. 내 PC 가 켜져 있지 않아도 됩니다.
- 인증키는 **GitHub Secret(`DATA_GO_KR_KEY`)** 에만 저장되고 파일에는 적히지 않습니다.
- 이 저장소는 **Public** 이어야 GitHub Pages(무료)가 동작합니다.
  (올라가는 내용은 공개된 정부 공공데이터뿐이고, 인증키는 Secret 이라 공개되지 않습니다.)

---

## 저장소에 들어 있는 파일

| 파일 | 하는 일 |
|---|---|
| `scripts/fetch_gov24.py` | 공공데이터 수집 → 정규화 → `data/*.json` 생성 (Python 표준 라이브러리만 사용) |
| `.github/workflows/update-gov24.yml` | 매일 05:10 KST 자동 실행 + 수동 실행 버튼 |
| `.nojekyll` | GitHub Pages 가 파일을 그대로 서빙하도록 (Jekyll 처리 끄기) |
| `data/` | 결과물 (Actions 가 자동으로 만듦 — 직접 만들 필요 없음) |
| `README.md` | 이 문서 |

`data/` 에 생기는 파일:

| 파일 | 크기(10,849건 기준, gzip) | 쓰임 |
|---|---|---|
| `data/meta.json` | 약 1 KB | 버전·건수·해시. 화면이 가장 먼저 읽음 |
| `data/services-index.json` | 약 1.3~1.5 MB | 목록 카드 + 검색·필터용 경량 인덱스 (통째로 1번 받음) |
| `data/detail-00.json` ~ `detail-15.json` | 조각당 약 160~250 KB | 상세 모달을 열 때 그 조각만 추가로 받음 |

---

## 5분 설치 (seyoon775 계정 기준)

### 1단계 — 새 저장소 만들기 (30초)

1. <https://github.com/new> 열기 (로그인: `seyoon775`)
2. **Repository name**: `jiwongum-data`  ← 이름을 바꾸면 나중에 Blogger 테마의 `DATA_BASE_URL` 도 같이 바꿔야 합니다.
3. **Public** 선택
4. 아래 "Initialize this repository with" 항목은 **아무것도 체크하지 않기** (README 추가 안 함)
5. **[Create repository]**

> 이미 `jiwongum-data` 저장소가 있다면 그 저장소를 그대로 쓰면 됩니다.

### 2단계 — 파일 4개 올리기 (1분)

이 압축 파일(`jiwongum-github-kit.zip`)을 풀면 나오는 것을 **통째로** 올립니다.

1. 새 저장소 페이지에서 **[Add file] → [Upload files]** 클릭 (또는 "uploading an existing file" 링크)
2. 압축을 푼 폴더 안의 아래 4개를 끌어다 놓기:
   - `README.md`
   - `.nojekyll`
   - `scripts` 폴더 (`fetch_gov24.py` 가 들어 있음)
   - `.github` 폴더 (`workflows/update-gov24.yml` 이 들어 있음)
3. 아래 **[Commit changes]** 클릭

> **`.github` / `.nojekyll` 이 안 보일 때**
> - Windows: 파일 탐색기 → [보기] → [표시] → **숨긴 항목** 체크
> - Mac: Finder 에서 **⌘ + Shift + .** (점) 누르기
>
> 그래도 안 되면: 저장소에서 **[Add file] → [Create new file]** → 파일 이름 칸에
> `.github/workflows/update-gov24.yml` 이라고 그대로 입력 → 압축 푼 파일 내용을 붙여넣고 Commit.
> (같은 방법으로 `.nojekyll` 도 빈 파일로 만들 수 있습니다.)
>
> 폴더째 끌어다 놓기가 잘 안 되면 **scripts** 와 **.github** 폴더를 각각 따로 끌어다 놓아도 됩니다.

### 3단계 — 인증키를 Secret 에 등록 (1분)

1. 저장소 위쪽 **[Settings]** 탭
2. 왼쪽 메뉴 **[Secrets and variables] → [Actions]**
3. **[New repository secret]** (Repository secrets 쪽) 클릭
4. 아래처럼 입력 → **[Add secret]**

   | 항목 | 값 |
   |---|---|
   | **Name** | `DATA_GO_KR_KEY` |
   | **Secret** | 공공데이터포털 인증키 (기존 Apps Script 의 스크립트 속성에 넣었던 그 키) |

> 키는 저장소 파일 어디에도 남지 않고 Actions 실행 중에만 환경변수로 들어갑니다.
> Encoding 키·Decoding 키 둘 다 그대로 넣어도 됩니다.

### 4단계 — GitHub Pages 켜기 (30초)

1. **[Settings] → [Pages]**
2. **Source**: `Deploy from a branch`
3. **Branch**: `main` , 폴더: `/ (root)` → **[Save]**
4. 1~2분 뒤 이 주소가 열리는지 확인:
   <https://seyoon775.github.io/jiwongum-data/data/meta.json>
   → 아직은 404 가 정상입니다. 5단계 Actions 가 데이터를 만들어야 파일이 생깁니다.

### 5단계 — Actions 한 번 수동 실행 (2~4분)

1. 저장소 위쪽 **[Actions]** 탭
   - 처음이면 `Workflows aren't being run on this forked repository` 안내가 아니라
     "Workflows on this repository are disabled" 같은 안내가 나올 수 있음 →
     **[I understand my workflows, go ahead and enable them]** 클릭
2. 왼쪽 목록에서 **Update gov24 data** 클릭
3. 오른쪽 **[Run workflow]** → Branch `main` → **[Run workflow]**
4. 실행이 초록색 체크(✅)로 바뀔 때까지 기다립니다 (보통 3~5분, 10,849건 수집 + ~45회 API 호출)
   - 단계별 로그에서 `완료: 10849건 …` 이 보이면 성공입니다.
5. 성공하면 저장소에 `data/` 폴더와 커밋이 자동으로 생깁니다.
6. 확인 (1~2분 뒤):
   - <https://seyoon775.github.io/jiwongum-data/data/meta.json>
     → `"count":10849`, `"status":"complete"`, `"version":"20261226T0510-…"` 가 보이면 끝!
   - <https://seyoon775.github.io/jiwongum-data/data/services-index.json>
     → 브라우저가 ~1MB 남짓 JSON 을 빠르게 표시

### 6단계 — Blogger 테마에 새 XML 올리기 (1분)

1. Blogger → **[테마] → 현재 테마 ⋮ → [백업]** (먼저 받아 두세요)
2. 같은 **⋮ → [복원] → [업로드]** → **`jiwongum11-v3-fast.xml`** 선택 → 저장
3. <https://jiwongum11.blogspot.com/> 새로고침
   - 개발자도구(F12) → Network 탭에서 `seyoon775.github.io/jiwongum-data/data/services-index.json` 이 보이고
     `script.google.com/…/exec` 호출이 **없으면** 정적 JSON 으로 동작 중입니다.

> `jiwongum11-v3-fast.xml` 맨 위 스크립트의 기본값이 이미
> `var DATA_BASE_URL = "https://seyoon775.github.io/jiwongum-data";`
> 로 되어 있어 **저장소 이름을 `jiwongum-data` 로 만들면 XML 은 한 글자도 고칠 필요가 없습니다.**
> 다른 이름을 썼다면 XML 의 `DATA_BASE_URL` 한 줄만 바꾸면 됩니다.
> GitHub Pages 가 잠시 안 될 때는 기존 Apps Script `…/exec` 로 자동 fallback 하므로
> 지금 쓰는 Apps Script(매일 05:05 트리거)는 **지우지 말고 그대로 두세요.**

---

## 매일 자동 갱신

- 시각: 매일 **05:10 KST** (`cron: '10 20 * * *'`, UTC 기준 20:10)
- 하는 일: `scripts/fetch_gov24.py` 실행 → 데이터가 바뀌었으면 `data/` 커밋·푸시 → GitHub Pages 자동 반영 (1~3분 뒤)
- 바뀐 내용이 없으면 **커밋하지 않습니다** (로그: `데이터 변경 없음`).
- 수동 실행: **Actions → Update gov24 data → Run workflow**
- 실패해도 기존 `data/` 는 그대로 남습니다. Actions 로그의 빨간 단계 본문을 확인하세요.

---

## 문제 해결 빠른 표

| 증상 | 원인 / 해결 |
|---|---|
| Actions 로그: `DATA_GO_KR_KEY 가 없습니다` | 3단계 Secret 이름이 정확히 `DATA_GO_KR_KEY` 인지, Repository secrets 에 넣었는지 확인 |
| Actions 로그: `공공데이터 API 오류(401)` / `403` | 인증키 값 오타(앞뒤 공백), 해당 API(**15113968**) 활용신청 승인 여부 확인 |
| Actions 로그: `수집 건수(…)가 최소 기준(1000)보다 적어…` | API 일시 장애. 몇 시간 뒤 다시 Run workflow |
| Actions 는 성공했는데 meta.json 이 404 | 4단계 Pages 설정(Branch `main` / `/ (root)`) 확인, 커밋이 `main` 에 올라갔는지 확인 |
| 정해진 시각에 안 돌았음 | GitHub 무료 cron 은 혼잡하면 10~40분 늦게 실행될 수 있음. Actions 탭에서 확인 |
| Actions 탭에 워크플로가 안 보임 | `.github/workflows/update-gov24.yml` 경로가 맞는지 확인 (폴더 이름 앞에 점 `.` 필수) |
| 쇼핑몰/블로그에서 `data/meta.json` 이 열리는데 화면이 구버전 | Blogger 테마 캐시 — 새로고침(또는 시크릿 창), `services-index.json?v=…` 주소는 Pages 캐시 10분 |
| 인증키를 바꾸고 싶다 | Settings → Secrets → `DATA_GO_KR_KEY` 옆 연필 → 값 변경 → Actions 수동 실행 |

## 참고

- 공공데이터포털 일일 호출 한도(개발계정 10,000회) 중 이 갱신은 **약 45회**만 씁니다
  (serviceList 22페이지 + supportConditions 22페이지, 페이지당 500건).
- 저장소 파일 수정은 GitHub 웹 UI 에서도 됩니다. `scripts/fetch_gov24.py` 는 Python 3.10+ 이면 어디서나
  `DATA_GO_KR_KEY=키 python3 scripts/fetch_gov24.py` 로 직접 실행할 수 있습니다.
- 데이터 원문: 행정안전부 「대한민국 공공서비스(혜택) 정보」 (공공데이터포털 번호 15113968).
