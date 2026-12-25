#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
============================================================================
 jiwongum11 지원금 사이트 — GitHub Pages 정적 JSON 생성기  (scripts/fetch_gov24.py)
============================================================================
 데이터 출처 : 행정안전부 「대한민국 공공서비스(혜택) 정보」 (공공데이터포털 15113968)
               https://www.data.go.kr/data/15113968/openapi.do
 사용 API    : https://api.odcloud.kr/api/gov24/v3/serviceList
               https://api.odcloud.kr/api/gov24/v3/supportConditions

 하는 일
   1) 공공데이터포털에서 serviceList · supportConditions 전량을 수집
   2) 기존 Apps Script(jiwongum-apps-script.gs v2.1.0)와 같은 규칙으로 정규화
      (기한/마감일, 금액, 지역, 대상·분야 태그, 나이 범위)
   3) GitHub Pages 에 올릴 정적 JSON 을 만든다
        data/services-index.json   — 목록·검색·필터용 경량 인덱스 (전체 1개 파일)
        data/detail-00.json …      — 상세 모달용 분할 파일 (16개 조각)
        data/meta.json             — 버전/건수/해시 (약 1KB)
   4) 키가 없거나 수집·검증에 실패하면 기존 data/ 를 건드리지 않고 non-zero exit
   5) 데이터 내용이 지난번과 같으면 파일을 다시 쓰지 않는다 (커밋 없음)

 환경변수 (GitHub Actions Secret / 로컬)
   DATA_GO_KR_KEY   [필수] 공공데이터포털 인증키 (Encoding/Decoding 둘 다 가능)
   GOV24_API_BASE   (선택) 기본 https://api.odcloud.kr/api/gov24/v3
   GOV24_DATA_DIR   (선택) 기본 data
   GOV24_SHARD_COUNT(선택) 기본 16
   GOV24_PER_PAGE   (선택) 기본 500 (odcloud 최대 1000, 안전하게 500)
   GOV24_MAX_PAGES  (선택) 기본 60   (30,000건 상한)
   GOV24_MIN_COUNT  (선택) 기본 1000 (이보다 적게 수집되면 비정상으로 보고 중단)
   GOV24_TIMEOUT    (선택) 기본 60   (요청 1회 타임아웃 초)
   GOV24_FORCE      (선택) 1 이면 내용이 같아도 다시 쓴다

 실행:  DATA_GO_KR_KEY=... python3 scripts/fetch_gov24.py
 종료코드: 0 성공(갱신 또는 변경 없음) / 1 실패(기존 데이터 유지)
============================================================================
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone

SCRIPT_VERSION = "3.0.0"
SCHEMA_VERSION = "jiwongum-static-v1"
INDEX_SCHEMA = "jiwongum-index-v1"
DETAIL_SCHEMA = "jiwongum-detail-v1"

DEFAULT_API_BASE = "https://api.odcloud.kr/api/gov24/v3"
DEFAULT_DATA_DIR = "data"
DEFAULT_SHARD_COUNT = 16
DEFAULT_PER_PAGE = 500
DEFAULT_MAX_PAGES = 60
DEFAULT_MIN_COUNT = 1000
DEFAULT_TIMEOUT = 60

SOON_DAYS = 7
AGE_MAX = 120
KST = timezone(timedelta(hours=9))

# 경량 인덱스 열 순서 (services-index.json 의 "cols")
#   i=id, t=title, ag=agency, rg=region(원본 '광주,전남' 형식), f=field, ty=type,
#   s=summary, am=amount label, an=amountNum, pd=period(신청기한 문구, 80자),
#   ed=endDate, al=always(0/1), tg=targets[], ct=categories[], v=views, u=url,
#   on=online(0/1), ca=cash(0/1), a1/a2=유효 나이범위(-1=연령 단서 없음),
#   up=updated, sh=상세 조각 번호, q=검색 보조 텍스트(purpose+targetText)
IDX_COLS = ["i", "t", "ag", "rg", "f", "ty", "s", "am", "an", "pd", "ed", "al",
            "tg", "ct", "v", "u", "on", "ca", "a1", "a2", "up", "sh", "q"]

# 상세 조각(detail-NN.json) 의 "cols"
DET_COLS = ["purpose", "targetText", "criteria", "support", "method", "docs",
            "deadline", "contact", "onlineUrl", "detailUrl", "orgType",
            "gender", "userType", "ageMin", "ageMax", "updated"]

PERIOD_MAX = 80          # 인덱스에 넣는 신청기한 문구 길이
SUMMARY_MAX = 180        # 기존 toCard_ 와 동일
Q_MAX_CHARS = 240        # 검색 보조 텍스트(purpose + targetText) 상한
SUPPORT_MAX = 5000
TARGET_MAX = 3000
CRITERIA_MAX = 3000
METHOD_MAX = 1000
DOCS_MAX = 1000
PURPOSE_MAX = 400

REGION_RULES = [
    ("서울", r"서울(특별시|시)?"),
    ("부산", r"부산(광역시|시)?"),
    ("대구", r"대구(광역시|시)?"),
    ("인천", r"인천(광역시|시)?"),
    ("광주", r"광주(광역시|시)?"),
    ("대전", r"대전(광역시|시)?"),
    ("울산", r"울산(광역시|시)?"),
    ("세종", r"세종(특별자치시|시)?"),
    ("경기", r"경기(도)?"),
    ("강원", r"강원(특별자치도|도)?"),
    ("충북", r"충청북도|충북"),
    ("충남", r"충청남도|충남"),
    ("전북", r"전북특별자치도|전라북도|전북"),
    ("전남", r"전라남도|전남"),
    ("경북", r"경상북도|경북"),
    ("경남", r"경상남도|경남"),
    ("제주", r"제주(특별자치도|도)?"),
]


def log(msg: str) -> None:
    print("[fetch_gov24] " + msg, flush=True)


# ============================================================================
#  기본 유틸 (jiwongum-apps-script.gs 의 str_/clip_/toNum_ 등과 동일 규칙)
# ============================================================================

def str_(v) -> str:
    if v is None:
        return ""
    return str(v).strip()


def clip_(s, n: int) -> str:
    s = "" if s is None else str(s)
    return s[:n] if len(s) > n else s


def to_num_(v) -> float:
    if isinstance(v, bool):
        return 0.0
    if isinstance(v, (int, float)):
        return float(v) if math.isfinite(float(v)) else 0.0
    s = re.sub(r"[^0-9.\-]", "", "" if v is None else str(v))
    if not s:
        return 0.0
    try:
        n = float(s)
    except ValueError:
        return 0.0
    return n if math.isfinite(n) else 0.0


def js_round(x: float) -> int:
    """JavaScript Math.round 와 같은 반올림 (0.5 → 위)"""
    return int(math.floor(x + 0.5))


def split_list_(v):
    if isinstance(v, (list, tuple)):
        return [str(x) for x in v]
    s = str_(v)
    if not s:
        return []
    return [x.strip() for x in s.split(",") if x.strip()]


def has_cond_(cond_row, code: str) -> bool:
    if not cond_row:
        return False
    v = cond_row.get(code)
    return v is True or v == 1 or v == "1" or v == "Y" or v == "y"


# ============================================================================
#  인증키 / URL / API 호출
# ============================================================================

def normalize_service_key(key: str) -> str:
    """serviceKey 이중 인코딩 방지.
    - Encoding 키(이미 %XX 포함)는 그대로
    - Decoding 키(일반 인증키)는 여기서 한 번만 인코딩
    """
    k = str(key or "").strip()
    if not k:
        return ""
    if re.search(r"%[0-9A-Fa-f]{2}", k):
        return k
    return urllib.parse.quote(k, safe="")


def build_api_url(api_base: str, path: str, params: dict, key: str) -> str:
    if not key:
        raise ApiError("NO_KEY", "DATA_GO_KR_KEY 가 설정되지 않았습니다.")
    parts = ["serviceKey=" + normalize_service_key(key)]
    has_return_type = False
    for k, v in (params or {}).items():
        if v is None:
            continue
        if k == "returnType":
            has_return_type = True
        parts.append(urllib.parse.quote(str(k), safe="") + "=" +
                     urllib.parse.quote(str(v), safe=""))
    if not has_return_type:
        parts.append("returnType=JSON")
    return api_base.rstrip("/") + "/" + path + "?" + "&".join(parts)


class ApiError(Exception):
    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind
        self.message = message


def api_get_json(api_base: str, path: str, params: dict, key: str, timeout: int = DEFAULT_TIMEOUT) -> dict:
    url = build_api_url(api_base, path, params, key)
    req = urllib.request.Request(url, headers={"Accept": "application/json",
                                               "User-Agent": "jiwongum-fetch/1.0"})
    code = 0
    text = ""
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            code = res.status
            text = res.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        code = e.code
        try:
            text = e.read().decode("utf-8", errors="replace")
        except Exception:
            text = ""
    except Exception as e:  # 네트워크 오류
        raise ApiError("NETWORK", "요청 실패(%s): %s" % (path, e))

    try:
        js = json.loads(text)
    except Exception:
        raise ApiError("BAD_JSON", "응답을 해석할 수 없습니다 (HTTP %s, %s): %s" %
                       (code, path, text[:160].replace("\n", " ")))

    if code < 200 or code >= 300:
        msg = ""
        if isinstance(js, dict):
            msg = str(js.get("msg") or js.get("message") or "")
        raise ApiError("HTTP_%s" % code, "공공데이터 API 오류(%s, %s): %s" % (code, path, msg or ("HTTP %s" % code)))
    if isinstance(js, dict) and js.get("code") is not None and js.get("data") is None:
        raise ApiError("API_CODE", "공공데이터 API 오류: %s" % (js.get("msg") or js.get("message") or ("code %s" % js.get("code"))))
    if not isinstance(js, dict):
        raise ApiError("BAD_SHAPE", "응답 형식이 예상과 다릅니다(%s)" % path)
    return js


def fetch_paged(api_base: str, path: str, key: str, per_page: int, max_pages: int,
                timeout: int = DEFAULT_TIMEOUT, retries: int = 3) -> dict:
    """페이지를 끝까지 넘기며 rows 를 모은다.
    반환: {rows, totalCount, pages, complete}
    한 페이지라도 재시도 후 실패하면 예외를 그대로 올린다(부분 저장 금지)."""
    rows = []
    page = 1
    total_count = None
    complete = False
    while page <= max_pages:
        last_err = None
        resp = None
        for attempt in range(retries):
            try:
                resp = api_get_json(api_base, path, {"page": page, "perPage": per_page}, key, timeout)
                last_err = None
                break
            except ApiError as e:
                last_err = e
                if attempt < retries - 1:
                    time.sleep(1.5 * (attempt + 1))
        if last_err is not None:
            raise last_err
        if "data" not in resp or not isinstance(resp.get("data"), list):
            raise ApiError("BAD_SHAPE", "공공데이터 API 응답 형식이 예상과 다릅니다(%s)" % path)
        data = resp["data"]
        if total_count is None:
            total_count = int(to_num_(resp.get("totalCount")))
        if not data:
            complete = True
            break
        rows.extend(data)
        if page * per_page >= (total_count or 0):
            complete = True
            break
        page += 1
    return {"rows": rows, "totalCount": total_count or 0, "pages": page, "complete": complete}


# ============================================================================
#  파싱 / 정규화 (jiwongum-apps-script.gs 의 로직을 1:1로 옮김)
# ============================================================================

RE_DEADLINE_DATE = re.compile(r"([0-9]{4})\s*[.\-/년]\s*([0-9]{1,2})\s*[.\-/월]\s*([0-9]{1,2})\s*일?")
RE_DEADLINE_PAIR = re.compile(
    r"^\s*(?:[~\-–]|부터)\s*(?:([0-9]{4})\s*[.\-/년]\s*)?([0-9]{1,2})\s*[.\-/월]\s*([0-9]{1,2})\s*일?")
RE_ALWAYS_WORD = re.compile(r"상시|연중|수시|예산\s*소진")


def parse_deadline(text):
    """신청기한 자유 텍스트 → (endDate 'YYYY-MM-DD' | '', always bool)"""
    t = re.sub(r"\s+", " ", str(text or "")).strip()
    if not t:
        return "", False
    always_word = bool(RE_ALWAYS_WORD.search(t))
    last = None
    last_end = 0
    for m in RE_DEADLINE_DATE.finditer(t):
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 2000 <= y <= 2100 and 1 <= mo <= 12 and 1 <= d <= 31:
            last = (y, mo, d)
            last_end = m.end()
    if last:
        rest = t[last_end:]
        pm = RE_DEADLINE_PAIR.match(rest)
        if pm:
            py = int(pm.group(1)) if pm.group(1) else last[0]
            pmo, pd = int(pm.group(2)), int(pm.group(3))
            if 1 <= pmo <= 12 and 1 <= pd <= 31:
                a = last[0] * 10000 + last[1] * 100 + last[2]
                b = py * 10000 + pmo * 100 + pd
                if b >= a:
                    last = (py, pmo, pd)
        return "%04d-%02d-%02d" % last, False
    if always_word:
        return "", True
    return "", False


def _utc_days(y: int, m: int, d: int) -> int:
    """JavaScript Date.UTC 처럼 2월 31일 같은 값도 다음 달로 넘겨 계산한다."""
    return (date(y, m, 1) + timedelta(days=d - 1) - date(1970, 1, 1)).days


def diff_days(today_str: str, end_date: str) -> int:
    a = [int(x) for x in today_str.split("-")]
    b = [int(x) for x in end_date.split("-")]
    return _utc_days(b[0], b[1], b[2]) - _utc_days(a[0], a[1], a[2])


def compute_d(end_date: str, always: bool, today_str: str) -> int:
    if end_date:
        return diff_days(today_str, end_date)
    return 9999


def status_from(end_date: str, d: int, always: bool) -> str:
    if end_date:
        if d < 0:
            return "closed"
        if d <= SOON_DAYS:
            return "soon"
        return "open"
    return "always" if always else "unknown"


RE_AMOUNT = re.compile(
    r"(?:1인당|가구당|1명당|사업장당|건당|월|매월|연|매년)?\s*(?:최대|최고|약)?\s*"
    r"([0-9][0-9,]*(?:\.[0-9]+)?)\s*(억\s*원|만\s*원|천\s*원|원)")
RE_AMOUNT_SKIP = re.compile(r"발생|납입|저축|부담|초과|제외|과태료|위약금|상환")
RE_AMOUNT_BEFORE = re.compile(r"(지원금?|지급|보조금?|장학금?|수당|대여|교부|적립|감면|면제|컨설팅|훈련비|바우처|지원비)\s*$")
RE_AMOUNT_AROUND = re.compile(r"지원|지급|보조|장학|수당|감면|면제|교부|대여|바우처")
RE_AMOUNT_UNIT = re.compile(r"^(월|매월|연|매년|1인당|가구당|1명당|사업장당|건당|최대|최고)")


def extract_amount(text):
    """지원내용 등 실제 문구에서 금액 표현을 뽑는다. 없으면 None (임의 금액 생성 금지)."""
    t = re.sub(r"\s+", " ", str(text or "")).strip()
    if not t:
        return None
    best = None
    best_score = -1
    for m in RE_AMOUNT.finditer(t):
        start, end = m.start(), m.end()
        before_short = t[max(0, start - 4):start]
        after_short = t[end:min(len(t), end + 10)]
        if RE_AMOUNT_SKIP.search(before_short + " " + after_short):
            continue
        before = t[max(0, start - 14):start]
        after = t[end:min(len(t), end + 12)]
        around = before + " " + after
        try:
            num = float(m.group(1).replace(",", ""))
        except ValueError:
            continue
        if not math.isfinite(num) or num <= 0:
            continue
        score = 0
        if RE_AMOUNT_BEFORE.search(before):
            score += 2
        if RE_AMOUNT_AROUND.search(around):
            score += 1
        if RE_AMOUNT_UNIT.match(re.sub(r"^\s+", "", m.group(0))):
            score += 1
        if score > best_score:
            unit = re.sub(r"\s+", "", m.group(2))
            mul = 100000000 if unit == "억원" else 10000 if unit == "만원" else 1000 if unit == "천원" else 1
            best = {"label": re.sub(r"\s+", " ", m.group(0)).strip(), "num": js_round(num * mul)}
            best_score = score
            if best_score >= 4:
                break
    return best


def derive_region(agency, org_type) -> str:
    """소관기관명에서 시도 추출. 기관명에 없으면 중앙/공공기관은 '전국', 그 외는 ''."""
    name = str_(agency)
    if name:
        if "전남광주통합" in name:
            return "광주,전남"
        best = None
        best_idx = 10 ** 9
        best_len = 0
        for reg, pat in REGION_RULES:
            mm = re.search(pat, name)
            if not mm:
                continue
            idx = mm.start()
            ln = len(mm.group(0))
            if idx < best_idx or (idx == best_idx and ln > best_len):
                best, best_idx, best_len = reg, idx, ln
        if best:
            return best
    t = str_(org_type)
    if t in ("중앙행정기관", "공공기관"):
        return "전국"
    return ""


RE_AGE_RANGE = [
    re.compile(r"만?\s*([0-9]{1,2})\s*세?\s*이상[^0-9]{0,10}만?\s*([0-9]{1,2})\s*세?\s*이하"),
    re.compile(r"만?\s*([0-9]{1,2})\s*세?\s*이상[^0-9]{0,10}만?\s*([0-9]{1,2})\s*세\s*미만"),
    re.compile(r"만?\s*([0-9]{1,2})\s*세?\s*[~∼\-–—]\s*만?\s*([0-9]{1,2})\s*세"),
    re.compile(r"만?\s*([0-9]{1,2})\s*세?\s*부터[^0-9]{0,8}만?\s*([0-9]{1,2})\s*세?\s*까지"),
]
RE_AGE_LO = re.compile(r"만?\s*([0-9]{1,2})\s*세\s*이상")
RE_AGE_HI = re.compile(r"만?\s*([0-9]{1,2})\s*세\s*(이하|미만)")
RE_AGE_UNDER = re.compile(r"미만\s*$")

AGE_WORDS = [
    (re.compile(r"영유아|영·유아|유아"), 0, 5),
    (re.compile(r"초등"), 6, 12),
    (re.compile(r"중학"), 13, 15),
    (re.compile(r"고등"), 16, 18),
    (re.compile(r"청소년"), 9, 24),
    (re.compile(r"청년"), 19, 34),
    (re.compile(r"노인|어르신"), 65, AGE_MAX),
    (re.compile(r"어린이"), 0, 12),
    (re.compile(r"아동"), 0, 18),
]


def numeric_age_range(text):
    """숫자로 명시된 연령 표현 추출. 여러 연령대가 섞이면 보수적으로 넓은 구간으로 합친다."""
    t = re.sub(r"\s+", " ", str(text or ""))
    if not t or not re.search(r"[0-9]", t):
        return None
    state = {"lo": -1, "hi": -1}

    def widen(a, b):
        if not (0 <= a <= b <= AGE_MAX):
            return
        if state["lo"] < 0 or a < state["lo"]:
            state["lo"] = a
        if b > state["hi"]:
            state["hi"] = b

    masked = t

    def mask(start, length):
        nonlocal masked
        masked = masked[:start] + " " * length + masked[start + length:]

    for pat in RE_AGE_RANGE:
        for m in list(pat.finditer(t)):
            a, b = int(m.group(1)), int(m.group(2))
            if RE_AGE_UNDER.search(m.group(0)):
                b -= 1
            widen(a, b)
            mask(m.start(), m.end() - m.start())
    for m in RE_AGE_LO.finditer(masked):
        widen(int(m.group(1)), AGE_MAX)
    for m in RE_AGE_HI.finditer(masked):
        widen(0, int(m.group(1)) - (1 if m.group(2) == "미만" else 0))
    lo, hi = state["lo"], state["hi"]
    if lo >= 0 or hi >= 0:
        a = lo if lo >= 0 else 0
        b = hi if hi >= 0 else AGE_MAX
        if a <= b:
            return (a, b)
    return None


def word_age_range(text):
    """숫자 표현이 없을 때만 지원대상 문구의 대표 연령 단어로 보수적으로 판단"""
    t = str(text or "")
    if not t:
        return None
    lo, hi, hit = -1, -1, False
    for pat, a, b in AGE_WORDS:
        if pat.search(t):
            hit = True
            if lo < 0 or a < lo:
                lo = a
            if b > hi:
                hi = b
    if not hit:
        return None
    return (lo, hi)


def item_age_range(it):
    """항목의 연령 범위: ageMin/ageMax 최우선, 없으면 문구 보조(숫자 → 지원대상 단어).
    반환 (lo, hi, known)"""
    mn = to_num_(it.get("ageMin"))
    mx = to_num_(it.get("ageMax"))
    if mn > 0 or mx > 0:
        lo = mn if mn > 0 else 0
        hi = mx if mx > 0 else AGE_MAX
        if lo > hi:
            lo, hi = 0, AGE_MAX
        lo = max(0, min(AGE_MAX, lo))
        hi = max(0, min(AGE_MAX, hi))
        return (int(lo), int(hi), True)
    all_text = " ".join([str_(it.get("title")), str_(it.get("targetText")),
                         str_(it.get("purpose")), str_(it.get("summary"))])
    num = numeric_age_range(all_text)
    if num:
        return (num[0], num[1], True)
    word = word_age_range(str_(it.get("targetText")))
    if word:
        return (word[0], word[1], True)
    return (0, AGE_MAX, False)


def derive_targets(it) -> list:
    hay = " ".join([it["title"], it["targetText"], it.get("purpose", ""), it["support"]])
    age_min, age_max = it["ageMin"], it["ageMax"]
    gender = it["gender"]
    out = []

    def add(name, ok):
        if ok and name not in out:
            out.append(name)

    add("청년", bool(re.search(r"청년", hay)) or
        (19 <= age_min <= 39 and 0 < age_max <= 39))
    add("여성", bool(re.search(r"여성", hay)) or gender == "여성")
    add("임산부", bool(re.search(r"임산부|임신|출산|산모|신생아", hay)))
    add("소상공인", bool(re.search(r"소상공인|소기업|소상공|자영업|중소기업", hay)))
    add("저소득", bool(re.search(r"저소득|기초생활|차상위|수급자|수급권|한부모|위기가구", hay)))
    add("노인", bool(re.search(r"노인|어르신|고령|만\s*65\s*세", hay)) or age_min >= 65)
    add("장애인", bool(re.search(r"장애인", hay)))
    return out


def derive_categories(it) -> list:
    hay = " ".join([it["title"], it["targetText"], it.get("purpose", ""), it["support"]])
    field = it["field"]
    type_ = it["type"]
    out = []

    def add(name, ok):
        if ok and name not in out:
            out.append(name)

    add("현금", bool(re.search(r"현금", type_)) or bool(re.search(r"수당|현금\s*지급|현금\s*지원", hay)))
    add("감면", bool(re.search(r"감면", type_)) or bool(re.search(r"감면|면제|경감", hay)))
    add("바우처", bool(re.search(r"이용권|바우처", type_)) or bool(re.search(r"바우처|이용권|상품권", hay)))
    add("주거", bool(re.search(r"주거|주택", field)) or bool(re.search(r"월세|전세|임대주택|보증금|집수리|임대료|주거비", hay)))
    add("교육", bool(re.search(r"교육", field)) or bool(re.search(r"장학|학자금|등록금|학비|교육비|학원비", hay)))
    add("의료", bool(re.search(r"의료|보건", field)) or bool(re.search(r"의료비|진료|병원비|치료|건강검진|검진|예방접종", hay)))
    add("일자리", bool(re.search(r"일자리|고용|창업", field)) or bool(re.search(r"취업|일자리|구직|직업훈련|인턴|창업", hay)))
    return out


def normalize_service(raw: dict, cond_row: dict, today_str: str):
    """serviceList 한 행(+ supportConditions 한 행) → 내부 정규화 객체 (없으면 None)"""
    raw = raw or {}
    sid = str_(raw.get("서비스ID") or raw.get("SVC_ID") or raw.get("serviceId") or raw.get("svcId"))
    title = str_(raw.get("서비스명") or raw.get("serviceName"))
    if not sid or not title:
        return None

    agency = str_(raw.get("소관기관명")) or str_(raw.get("접수기관")) or str_(raw.get("접수기관명"))
    org_type = str_(raw.get("소관기관유형"))
    field = str_(raw.get("서비스분야"))
    type_ = str_(raw.get("지원유형"))
    support = clip_(str_(raw.get("지원내용")), SUPPORT_MAX)
    target_text = clip_(str_(raw.get("지원대상")), TARGET_MAX)
    criteria = clip_(str_(raw.get("선정기준")), CRITERIA_MAX)
    method = clip_(str_(raw.get("신청방법")), METHOD_MAX)
    docs = clip_(str_(raw.get("구비서류")), DOCS_MAX)
    deadline = str_(raw.get("신청기한"))
    purpose = clip_(str_(raw.get("서비스목적요약") or raw.get("서비스목적")), PURPOSE_MAX)
    summary = purpose or clip_(support, 140)
    online_url = str_(raw.get("온라인신청사이트URL"))
    detail_url = str_(raw.get("상세조회URL"))
    url = online_url or detail_url or ("https://www.gov.kr/portal/rcvfvrSvc/dtlEx/" + urllib.parse.quote(sid, safe=""))
    contact = str_(raw.get("문의처") or raw.get("문의처전화번호") or raw.get("전화문의"))
    updated = str_(raw.get("수정일시") or raw.get("등록일시"))
    views = max(0, js_round(to_num_(raw.get("조회수"))))
    user_type = str_(raw.get("사용자구분"))

    # --- 지원조건 코드 (supportConditions) ---
    cond_codes = []
    age_min, age_max, gender = 0, 0, "제한없음"
    if cond_row:
        for k in sorted(cond_row.keys()):
            if re.match(r"^JA[0-9]{4}$", str(k)) and has_cond_(cond_row, k):
                cond_codes.append(k)
        g1 = has_cond_(cond_row, "JA0101")  # 남성
        g2 = has_cond_(cond_row, "JA0102")  # 여성
        if g2 and not g1:
            gender = "여성"
        elif g1 and not g2:
            gender = "남성"
        a1 = to_num_(cond_row.get("JA0110"))
        a2 = to_num_(cond_row.get("JA0111"))
        if 0 < a1 < 120:
            age_min = js_round(a1)
        if 0 < a2 < 120:
            age_max = js_round(a2)
        if age_min and age_max and age_min > age_max:
            age_min, age_max = 0, 0

    # --- 기한 ---
    end_date, always = parse_deadline(deadline)

    # --- 금액 ---
    am = extract_amount(support) or extract_amount(purpose) or {"label": "", "num": 0}

    # --- 지역 ---
    region = derive_region(agency, org_type)

    it = {
        "id": sid,
        "title": title,
        "agency": agency,
        "orgType": org_type,
        "region": region,
        "field": field,
        "type": type_,
        "summary": summary,
        "purpose": purpose,
        "targetText": target_text,
        "criteria": criteria,
        "support": support,
        "method": method,
        "docs": docs,
        "deadline": deadline,
        "endDate": end_date,
        "always": bool(always),
        "amount": am["label"],
        "amountNum": int(am["num"]),
        "onlineUrl": online_url,
        "detailUrl": detail_url,
        "url": url,
        "contact": contact,
        "updated": updated,
        "views": int(views),
        "userType": user_type,
        "ageMin": age_min,
        "ageMax": age_max,
        "gender": gender,
        "condCodes": ",".join(cond_codes),
    }
    it["targets"] = derive_targets(it)
    it["categories"] = derive_categories(it)
    it["cash"] = "현금" in it["categories"]
    it["online"] = bool(online_url or re.search(r"온라인", method))

    a_lo, a_hi, a_known = item_age_range(it)
    it["ageRangeEff"] = (a_lo, a_hi) if a_known else (-1, -1)
    return it


# ============================================================================
#  정적 JSON 산출물 (인덱스 + 상세 분할 + meta)
# ============================================================================

def json_bytes(obj) -> bytes:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def gzip_size(data: bytes) -> int:
    import gzip
    return len(gzip.compress(data, 9))


def shard_of(item_id: str, shard_count: int) -> int:
    h = hashlib.md5(item_id.encode("utf-8")).hexdigest()[:8]
    return int(h, 16) % shard_count


def index_row(it: dict, shard_count: int) -> list:
    q = (str_(it.get("purpose")) + " " + str_(it.get("targetText"))).strip()
    q = clip_(re.sub(r"\s+", " ", q), Q_MAX_CHARS)
    a_lo, a_hi = it.get("ageRangeEff", (-1, -1))
    vals = {
        "i": it["id"],
        "t": it["title"],
        "ag": it["agency"],
        "rg": it["region"],
        "f": it["field"],
        "ty": it["type"],
        "s": clip_(it["summary"], SUMMARY_MAX),
        "am": it["amount"],
        "an": it["amountNum"],
        "pd": clip_(it["deadline"], PERIOD_MAX),
        "ed": it["endDate"],
        "al": 1 if it["always"] else 0,
        "tg": it["targets"],
        "ct": it["categories"],
        "v": it["views"],
        "u": it["url"],
        "on": 1 if it["online"] else 0,
        "ca": 1 if it["cash"] else 0,
        "a1": a_lo,
        "a2": a_hi,
        "up": it["updated"],
        "sh": shard_of(it["id"], shard_count),
        "q": q,
    }
    return [vals[c] for c in IDX_COLS]


def detail_row(it: dict) -> list:
    vals = {
        "purpose": it.get("purpose", ""),
        "targetText": it.get("targetText", ""),
        "criteria": it.get("criteria", ""),
        "support": it.get("support", ""),
        "method": it.get("method", ""),
        "docs": it.get("docs", ""),
        "deadline": it.get("deadline", ""),
        "contact": it.get("contact", ""),
        "onlineUrl": it.get("onlineUrl", ""),
        "detailUrl": it.get("detailUrl", ""),
        "orgType": it.get("orgType", ""),
        "gender": it.get("gender", "제한없음"),
        "userType": it.get("userType", ""),
        "ageMin": it.get("ageMin", 0),
        "ageMax": it.get("ageMax", 0),
        "updated": it.get("updated", ""),
    }
    return [vals[c] for c in DET_COLS]


def build_outputs(items: list, *, shard_count: int = DEFAULT_SHARD_COUNT,
                  now: datetime | None = None, total_count: int = 0,
                  conditions_count: int = 0, skipped: int = 0,
                  partial: bool = False) -> dict:
    """정규화 항목 목록 → {files: {name: bytes}, meta: dict, dataHash: str}"""
    now = now or datetime.now(KST)
    updated_at = now.astimezone(KST).strftime("%Y-%m-%d %H:%M")
    updated_at_iso = now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    if shard_count < 1:
        shard_count = 1
    if shard_count > 100:
        shard_count = 100

    # 안정적 순서: id 순 (빌드마다 순서가 흔들려 diff 가 커지지 않게)
    items_sorted = sorted(items, key=lambda x: str(x["id"]))

    idx_rows = [index_row(it, shard_count) for it in items_sorted]

    shards = [dict() for _ in range(shard_count)]
    for it in items_sorted:
        sh = shard_of(it["id"], shard_count)
        shards[sh][it["id"]] = detail_row(it)

    index_bytes = json_bytes({
        "schema": INDEX_SCHEMA,
        "updatedAt": updated_at,
        "count": len(idx_rows),
        "cols": IDX_COLS,
        "items": idx_rows,
    })

    files = {}
    detail_total = 0
    detail_gzip_total = 0
    shard_meta = []
    detail_hash_parts = []
    for k in range(shard_count):
        body = json_bytes({
            "schema": DETAIL_SCHEMA,
            "shard": k,
            "count": len(shards[k]),
            "cols": DET_COLS,
            "items": shards[k],
        })
        name = "detail-%02d.json" % k
        files[name] = body
        gz = gzip_size(body)
        detail_total += len(body)
        detail_gzip_total += gz
        shard_meta.append({"file": name, "count": len(shards[k]), "bytes": len(body), "gzipBytes": gz})
        detail_hash_parts.append(name + ":" + hashlib.sha256(body).hexdigest())

    index_gzip = gzip_size(index_bytes)
    index_hash = hashlib.sha256(index_bytes).hexdigest()[:12]
    detail_hash = hashlib.sha256("|".join(detail_hash_parts).encode("utf-8")).hexdigest()[:12]

    # 내용 해시: 갱신 시각을 뺀 실제 데이터만 (같으면 파일을 다시 쓰지 않는다)
    data_hash = hashlib.sha256(
        hashlib.sha256(json_bytes(idx_rows)).hexdigest().encode() +
        "|".join(detail_hash_parts).encode("utf-8")
    ).hexdigest()[:16]

    version = now.astimezone(KST).strftime("%Y%m%dT%H%M") + "-" + data_hash[:8]

    files["services-index.json"] = index_bytes

    meta = {
        "schema": SCHEMA_VERSION,
        "scriptVersion": SCRIPT_VERSION,
        "version": version,
        "updatedAt": updated_at,
        "updatedAtIso": updated_at_iso,
        "count": len(idx_rows),
        "totalCount": int(total_count or len(idx_rows)),
        "conditionsCount": int(conditions_count),
        "skipped": int(skipped),
        "status": "partial" if partial else "complete",
        "indexHash": index_hash,
        "detailHash": detail_hash,
        "dataHash": data_hash,
        "shardCount": shard_count,
        "indexBytes": len(index_bytes),
        "indexGzipBytes": index_gzip,
        "detailBytes": detail_total,
        "detailGzipBytes": detail_gzip_total,
        "files": {
            "meta": "data/meta.json",
            "index": "data/services-index.json",
            "detailPattern": "data/detail-{NN}.json",
        },
        "shards": shard_meta,
        "soonDays": SOON_DAYS,
        "source": "행정안전부_대한민국 공공서비스(혜택) 정보 (data.go.kr 15113968)",
    }
    files["meta.json"] = json_bytes(meta)
    return {"files": files, "meta": meta, "dataHash": data_hash}


def read_previous_meta(data_dir: str):
    p = os.path.join(data_dir, "meta.json")
    try:
        with open(p, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def write_atomic(data_dir: str, files: dict) -> None:
    """모든 파일을 임시 폴더에 먼저 쓰고, 검증한 뒤 한 번에 바꿔치기한다."""
    data_dir = data_dir.rstrip("/\\") or "data"
    parent = os.path.dirname(os.path.abspath(data_dir))
    os.makedirs(parent, exist_ok=True)
    tmp = os.path.join(parent, ".tmp-" + os.path.basename(data_dir) + "-" + str(os.getpid()))
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp, exist_ok=True)
    try:
        for name, body in files.items():
            with open(os.path.join(tmp, name), "wb") as f:
                f.write(body)
        # 다시 읽어 JSON 이 유효한지 확인
        for name in files:
            with open(os.path.join(tmp, name), "r", encoding="utf-8") as f:
                json.load(f)
        os.makedirs(data_dir, exist_ok=True)
        for name in files:
            os.replace(os.path.join(tmp, name), os.path.join(data_dir, name))
        # 새 구성에 없는 옛 상세 조각 정리
        for fn in os.listdir(data_dir):
            if fn.startswith("detail-") and fn.endswith(".json") and fn not in files:
                try:
                    os.remove(os.path.join(data_dir, fn))
                except OSError:
                    pass
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ============================================================================
#  메인
# ============================================================================

def env_str(name: str, default: str = "") -> str:
    v = os.environ.get(name)
    return default if v is None or str(v).strip() == "" else str(v).strip()


def env_int(name: str, default: int) -> int:
    try:
        return int(env_str(name, str(default)))
    except ValueError:
        return default


def parse_args(argv):
    """아주 단순한 --key value 옵션 파서 (환경변수를 덮어쓴다)"""
    opts = {}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a.startswith("--"):
            key = a[2:]
            if i + 1 < len(argv) and not argv[i + 1].startswith("--"):
                opts[key] = argv[i + 1]
                i += 2
            else:
                opts[key] = "1"
                i += 1
        else:
            i += 1
    return opts


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    opts = parse_args(argv)
    if "help" in opts or "h" in opts:
        print(__doc__)
        return 0

    key = opts.get("key") or env_str("DATA_GO_KR_KEY")
    api_base = opts.get("api-base") or env_str("GOV24_API_BASE", DEFAULT_API_BASE)
    data_dir = opts.get("data-dir") or env_str("GOV24_DATA_DIR", DEFAULT_DATA_DIR)
    shard_count = int(opts.get("shards") or env_int("GOV24_SHARD_COUNT", DEFAULT_SHARD_COUNT))
    per_page = int(opts.get("per-page") or env_int("GOV24_PER_PAGE", DEFAULT_PER_PAGE))
    max_pages = int(opts.get("max-pages") or env_int("GOV24_MAX_PAGES", DEFAULT_MAX_PAGES))
    min_count = int(opts.get("min-count") or env_int("GOV24_MIN_COUNT", DEFAULT_MIN_COUNT))
    timeout = int(opts.get("timeout") or env_int("GOV24_TIMEOUT", DEFAULT_TIMEOUT))
    force = bool(opts.get("force")) or env_str("GOV24_FORCE") == "1"
    today_str = opts.get("today") or datetime.now(KST).strftime("%Y-%m-%d")

    if not key:
        log("오류: DATA_GO_KR_KEY 가 없습니다. GitHub 저장소 Settings → Secrets → Actions 에 "
            "DATA_GO_KR_KEY 를 등록하세요. (기존 data/ 는 그대로 유지됩니다)")
        return 2

    started = time.time()

    # 1) 목록 수집
    try:
        list_res = fetch_paged(api_base, "serviceList", key, per_page, max_pages, timeout)
    except ApiError as e:
        log("목록(serviceList) 수집 실패: %s — 기존 data/ 를 유지하고 종료합니다." % e.message)
        return 1
    rows = list_res["rows"]
    if not rows:
        log("serviceList 응답 데이터가 0건입니다 — 기존 data/ 를 유지하고 종료합니다.")
        return 1
    if not list_res["complete"]:
        log("목록 수집이 끝까지 완료되지 않았습니다(페이지 상한 %d). 기존 data/ 유지 후 종료." % max_pages)
        return 1

    # 2) 지원조건 수집 (나이/성별/조건 코드)
    cond_map = {}
    try:
        cond_res = fetch_paged(api_base, "supportConditions", key, per_page, max_pages, timeout)
        if not cond_res["complete"]:
            log("지원조건 수집이 끝까지 완료되지 않았습니다(페이지 상한 %d). 기존 data/ 유지 후 종료." % max_pages)
            return 1
        for cr in cond_res["rows"]:
            cid = str_(cr.get("서비스ID") or cr.get("SVC_ID"))
            if cid:
                cond_map[cid] = cr
    except ApiError as e:
        log("지원조건(supportConditions) 수집 실패: %s — 기존 data/ 를 유지하고 종료합니다." % e.message)
        return 1
    if not cond_map:
        log("supportConditions 응답이 0건입니다 — 기존 data/ 를 유지하고 종료합니다.")
        return 1

    # 3) 정규화 (+ 중복 제거)
    seen = set()
    items = []
    skipped = 0
    for raw in rows:
        sid = str_(raw.get("서비스ID") or raw.get("SVC_ID") or raw.get("serviceId") or raw.get("svcId"))
        try:
            it = normalize_service(raw, cond_map.get(sid), today_str)
        except Exception as e:  # 개별 행 오류는 건너뛴다
            log("행 정규화 오류(건너뜀) %s: %s" % (sid, e))
            it = None
        if not it:
            skipped += 1
            continue
        if it["id"] in seen:
            skipped += 1
            continue
        seen.add(it["id"])
        items.append(it)

    if not items:
        log("정규화된 항목이 0건입니다 — 기존 data/ 를 유지하고 종료합니다.")
        return 1
    if len(items) < min_count:
        log("수집 건수(%d)가 최소 기준(%d)보다 적어 비정상으로 판단했습니다 — 기존 data/ 유지 후 종료." %
            (len(items), min_count))
        return 1

    prev = read_previous_meta(data_dir)
    if prev and to_num_(prev.get("count")) > 0 and len(items) < to_num_(prev["count"]) * 0.5:
        log("수집 건수(%d)가 기존 저장 건수(%s)의 절반 미만이라 기존 data/ 를 유지합니다." %
            (len(items), prev.get("count")))
        return 1

    # 4) 산출물 생성
    out = build_outputs(
        items,
        shard_count=shard_count,
        total_count=list_res["totalCount"] or len(items),
        conditions_count=len(cond_map),
        skipped=skipped,
        partial=(list_res["totalCount"] and len(items) < list_res["totalCount"] * 0.9),
    )
    meta = out["meta"]

    # 5) 내용이 지난번과 같으면 쓰지 않는다 (변경분 있을 때만 커밋)
    if prev and not force and prev.get("dataHash") == meta["dataHash"] and \
            int(prev.get("shardCount", 0)) == int(meta["shardCount"]):
        log("데이터 변경 없음 (count=%d, dataHash=%s) — 파일을 다시 쓰지 않습니다." %
            (meta["count"], meta["dataHash"]))
        return 0

    # 6) 원자적 저장
    try:
        write_atomic(data_dir, out["files"])
    except Exception as e:
        log("파일 저장 실패: %s — 기존 data/ 를 유지합니다." % e)
        return 1

    log("완료: %d건 / 지원조건 %d건 / 건너뜀 %d / %.1f초" %
        (meta["count"], meta["conditionsCount"], skipped, time.time() - started))
    log("  index : services-index.json  %s bytes (gzip %s)" %
        (format(meta["indexBytes"], ","), format(meta["indexGzipBytes"], ",")))
    log("  detail: %d개 조각  %s bytes (gzip %s)" %
        (meta["shardCount"], format(meta["detailBytes"], ","), format(meta["detailGzipBytes"], ",")))
    log("  version=%s  status=%s  -> %s/" % (meta["version"], meta["status"], data_dir.rstrip("/")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
