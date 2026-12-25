# -*- coding: utf-8 -*-
"""구인정보 수집기 — 사람인·잡코리아에서 지정 지역 공고를 모아 jobs.json 으로 저장.

실행:  python collect.py        (이 파일이 있는 폴더에 jobs.json 생성)
표준 라이브러리만 사용합니다. 사이트에 부담을 주지 않도록 요청 사이에 1초씩 쉽니다.
"""
import html, json, re, sys, time, urllib.parse, urllib.request
from datetime import datetime, timezone, timedelta
from pathlib import Path

KST = timezone(timedelta(hours=9))
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/130.0 Safari/537.36")
OUT = Path(__file__).with_name("jobs.json")

# 찾을 지역 (근무지 글자에 이 이름이 있으면 포함)
REGIONS = ["금천구", "구로구", "화성시", "수원시", "용인시", "오산시"]
REGION_RE = re.compile(r"(금천|구로|화성|수원|용인|오산)")

# 탭 1: 포스 관련 — 제목·직무·키워드에 아래 말이 있는 공고
POS_RE = re.compile(r"POS|포스(?! ?코|트|터|팅|텍|처|칩|렌탈)|키오스크|KIOSK|\bVAN\b|밴사|결제단말|단말기|카드단말|테이블오더|무인주문", re.I)
# 포스 탭에서 뺄 것 (회사명·업종 때문에 걸린 무관한 공고)
POS_EXCLUDE = re.compile(r"안전관리|건축|토목|CAD|설계|고소작업|행정실장|포스코|세일즈포스|Salesforce|비포스|반도체", re.I)
POS_QUERIES = ["POS", "포스", "키오스크", "VAN 단말기"]

# 탭 2: 포스가 아니어도 할 수 있는 일 (기술지원·상담·기획 경력)
#   포스에서 했던 일(기술지원·상담·프로그램 기획)과 비슷한 일만, 세 갈래로 나눔
OTHER_QUERIES = ["기술지원", "솔루션 기술지원", "헬프데스크", "IT 유지보수", "전산 유지보수",
                 "기술상담", "고객지원 솔루션", "IT 고객센터", "CS 매니저",
                 "서비스기획", "솔루션 기획", "프로그램 기획", "IT PM"]
# 제목으로 갈래를 정함 (앞에서부터 먼저 맞는 갈래)
CATS = [
    ("기획", re.compile(r"기획|\bPM\b|\bPO\b|프로덕트 ?매니저|서비스 ?운영|운영 ?매니저|매뉴얼|교육 ?담당|트레이너", re.I)),
    ("상담·CS", re.compile(r"기술 ?상담|상담|\bCS\b|C/S|고객 ?지원|고객센터|고객 ?관리|고객 ?만족|콜센터|인바운드|VOC", re.I)),
    ("기술지원", re.compile(r"기술 ?지원|유지 ?보수|헬프 ?데스크|Help ?desk|IT ?지원|IT ?운영|전산|A/?S|"
                         r"설치|필드 ?엔지니어|서비스 ?엔지니어|시스템 ?운영|운영 ?지원|\bOA\b|IT ?담당|IT ?매니저", re.I)),
]
# IT·솔루션 쪽 공고 표시 (포스 경력과 더 가까움)
IT_RE = re.compile(r"IT|솔루션|시스템|소프트웨어|S/W|SW|프로그램|단말|네트워크|PC|ERP|서버|전산|플랫폼|앱|"
                   r"키오스크|결제|장비|통신|보안|CCTV|클라우드|SaaS", re.I)
# 다른 직무 탭에서 뺄 것 (경력과 거리가 먼 직무)
OTHER_EXCLUDE = re.compile(r"간호|요양|보험|텔레마케|\bTM\b|아웃바운드|채권|대출|추심|운전|배송|용접|생산직|조리|미용|"
                           r"개발자|developer|프론트엔드|백엔드|Android|iOS|AI 연구|반도체|회계|세무|설계|CAE|CAD|안전관리|건축|토목|"
                           r"화학|연구원|임상|약사|비서|품질|생산|물류|건물관리|시설관리|호텔|마케팅|광고|부동산|분양|"
                           r"전기기사|기계|금형|자동차|차량정비|의료|병원|치과|학원|강사|어린이|복지|물리치료|경리|사무보조|"
                           r"트레이너 모집|헬스|짐 |마케터|디자이너|상품 ?기획|전략 ?기획|경영 ?기획|사업 ?기획|마케팅 ?기획|인사 ?기획|행사|이벤트 ?기획|공간 ?기획|현지화|원어민|"
                           r"영업사원|영업직|세일즈|상품기획|MD|패션|식품|공정|환경|도장|도면|매장|점장|SaaS 영업|솔루션 · SaaS 영업", re.I)

# 영업 공고 빼기 (사용자는 영업 직무가 아님). 제목에 영업이 있어도 설치·유지보수·기술·A/S·상담 일이면 남김
SALES_RE = re.compile(r"(?<![운경자])영업|세일즈|Sales|판매|B2B ?파트너|텔레마케|\bTM\b|아웃바운드|매출", re.I)
SALES_KEEP = re.compile(r"설치|유지 ?보수|기술 ?지원|A/?S|현장지원|헬프|전산", re.I)


def is_sales(j):
    t = j["title"]
    return bool(SALES_RE.search(t) and not SALES_KEEP.search(t))


JK_ERRORS = []  # 잡코리아 요청 실패·해석 실패 기록 (보조 수집에서 사용)
DOWN, FAILS = set(), {}  # 연달아 응답 없는 사이트는 이번 수집에서 건너뛰고 이전 목록 유지


def site_fail(site):
    FAILS[site] = FAILS.get(site, 0) + 1
    if FAILS[site] >= 3 and site not in DOWN:
        DOWN.add(site)
        print(f"{site}: 응답이 없어 이번 수집에서 건너뜀 (이전 목록 유지)", flush=True)


TIMEOUT, TRIES = 20, 3  # 빠른 수집 때는 main()에서 줄임
SAL_HIGH = 5000  # 만원


def get(url, params=None):
    if params:
        url += "?" + urllib.parse.urlencode(params, safe=",")
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "ko-KR,ko;q=0.9"})
    for attempt in range(TRIES):
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                return r.read().decode("utf-8", "replace")
        except Exception as e:  # 잠깐 끊겨도 다음 시도
            print("  요청 실패", attempt + 1, e, file=sys.stderr)
            time.sleep(3)
    return ""


def text(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()


# ───────────────────────── 사람인 ─────────────────────────
SA_URL = "https://www.saramin.co.kr/zf_user/search/recruit"


def saramin(query, extra=None, max_pages=8):
    out = []
    for page in range(1, max_pages + 1):
        if "사람인" in DOWN:
            break
        p = {"searchType": "search", "searchword": query, "loc_mcd": "101000,102000",
             "recruitPage": page, "recruitPageCount": 100, "recruitSort": "reg_dt"}
        if extra:
            p.update(extra)
        s = get(SA_URL, p)
        time.sleep(1)
        if not s:
            site_fail("사람인"); break
        FAILS["사람인"] = 0  # 응답이 오면 연속 실패 수를 0으로
        blocks = s.split('class="item_recruit"')[1:]
        for b in blocks:
            m = re.search(r'value="(\d+)"', b)
            if not m:
                continue
            rid = m.group(1)
            t = re.search(r'class="job_tit">\s*<a[^>]*title="([^"]*)"', b)
            corp = re.search(r'class="corp_name">\s*<a[^>]*>(.*?)</a>', b, re.S)
            cond = re.search(r'class="job_condition">(.*?)</div>', b, re.S)
            sector = re.search(r'class="job_sector">(.*?)<span class="job_day"', b, re.S)
            day = re.search(r'class="job_day">\s*등록일\s*([\d/]+)', b)
            dl = re.search(r'class="date">([^<]*)<', b)
            spans = re.findall(r"<span>(.*?)</span>", cond.group(1), re.S) if cond else []
            spans = [text(x) for x in spans]
            loc = spans[0] if spans else ""
            out.append({
                "src": "사람인", "id": "sa" + rid,
                "title": html.unescape(t.group(1)) if t else "",
                "company": text(corp.group(1)) if corp else "",
                "loc": loc,
                "career": spans[1] if len(spans) > 1 else "",
                "edu": spans[2] if len(spans) > 2 else "",
                "type": spans[3] if len(spans) > 3 else "",
                "sector": text(sector.group(1)) if sector else "",
                "posted": "20" + day.group(1).replace("/", "-") if day else "",
                "deadline": text(dl.group(1)) if dl else "",
                "salary": "", "salMin": None, "salMax": None,
                "url": f"https://www.saramin.co.kr/zf_user/jobs/relay/view?rec_idx={rid}",
            })
        if len(blocks) < 100:
            break
    return out


# ───────────────────────── 잡코리아 ─────────────────────────
JK_URL = "https://www.jobkorea.co.kr/Search/"
JK_CAREER = {"1": "신입", "2": "경력", "3": "신입·경력", "4": "경력무관"}


def jobkorea(query, max_pages=20):
    out = []
    for page in range(1, max_pages + 1):
        if "잡코리아" in DOWN:
            break
        s = get(JK_URL, {"stext": query, "tabType": "recruit", "Page_No": page})
        time.sleep(1)
        if not s:
            JK_ERRORS.append(query); site_fail("잡코리아"); break
        FAILS["잡코리아"] = 0  # 응답이 오면 연속 실패 수를 0으로
        big = s.replace('\\"', '"').replace("\\\\", "\\")
        k = big.find('"pageSize":20')
        if k < 0:
            break
        k = big.find('"content":[', k)
        try:
            arr, _ = json.JSONDecoder().raw_decode(big[k + 10:])
        except Exception:
            break
        # 카드 HTML에서 근무지 글자 읽기
        locs = {}
        for c in s.split('data-sentry-component="CardJob"')[1:]:
            m = re.search(r"GI_Read/(\d+)", c)
            if not m:
                continue
            tx = text(c)
            lm = re.search(r"(서울|경기|인천|부산|대구|대전|광주|울산|세종|강원|충북|충남|전북|전남|경북|경남|제주|전국)"
                           r"(?: [가-힣]+(?:시|군|구))?(?: [가-힣]+구)?(?: 외)?", tx)
            locs[m.group(1)] = lm.group(0) if lm else ""
        for j in arr:
            jid = str(j.get("id", ""))
            pr = j.get("payRange") or {}
            smin = int(pr["start"]) if str(pr.get("start", "")).isdigit() else None
            smax = int(pr["end"]) if str(pr.get("end", "")).isdigit() else None
            if (smax or 0) > 20000 or (smin or 0) > 20000:  # 잘못 입력된 연봉은 무시
                smin = smax = None
            ptype = j.get("payTypeCode")
            sal = ""
            if smin and ptype == 1:
                sal = f"연봉 {smin:,}~{smax:,}만원" if smax and smax != smin else f"연봉 {smin:,}만원"
            elif ptype == 1 and not smin:
                sal = ""
            if ptype != 1:  # 월급·시급 등은 연봉 비교에서 뺌
                smin = smax = None
            end = (j.get("applicationPeriod") or {}).get("end") or ""
            loc = locs.get(jid, "") or j.get("_internal_featureLocationCode", "")
            out.append({
                "src": "잡코리아", "id": "jk" + jid,
                "title": j.get("title", ""),
                "company": j.get("postingCompanyName") or j.get("companyName", ""),
                "loc": loc,
                "career": JK_CAREER.get(str(j.get("careerType")), ""),
                "edu": "", "type": "",
                "sector": (j.get("jobClassificationOrIndustry") or "").strip(",").replace(",", ", "),
                "keywords": ", ".join(j.get("_internal_keywordList") or []),
                "posted": (j.get("createdAt") or "")[:10],
                "deadline": ("~ " + end[5:10].replace("-", "/")) if end else "",
                "salary": sal, "salMin": smin, "salMax": smax,
                "url": f"https://www.jobkorea.co.kr/Recruit/GI_Read/{jid}",
            })
        if len(arr) < 20:
            break
    return out



# ───────────────────────── 고용24 (워크넷·원티드 등 정보제공처 공고 포함) ─────────────────────────
W24_URL = "https://www.work24.go.kr/wk/a/b/1200/retriveDtlEmpSrchList.do"
# 법정동 시군구 코드: 금천구, 구로구, 화성시, 수원시, 용인시, 오산시
W24_REGION = "11545,11530,41590,41110,41460,41370"


def _won(sal):
    """'연봉 5,000 만원 ~ 6,000 만원' / '월급 300 만원 ~ 350 만원' → (표시, 연봉 최소, 연봉 최대). 월급은 12배."""
    nums = [int(x.replace(",", "")) for x in re.findall(r"([\d,]+)\s*만원", sal)]
    if not nums:
        return sal, None, None
    k = 12 if sal.startswith("월급") else (1 if sal.startswith("연봉") else 0)
    if not k:
        return sal, None, None
    return sal, nums[0] * k, nums[-1] * k


def work24(query, max_pages=4):
    out = []
    for page in range(1, max_pages + 1):
        if "고용24" in DOWN:
            break
        s = get(W24_URL, {"srcKeyword": query, "region": W24_REGION, "resultCnt": 50,
                          "sortField": "DATE", "sortOrderBy": "DESC", "pageIndex": page, "currentPageNo": page})
        time.sleep(1)
        if not s:
            site_fail("고용24"); break
        FAILS["고용24"] = 0  # 응답이 오면 연속 실패 수를 0으로
        rows = re.split(r'<tr id="list\d+">', s)[1:]
        for b in rows:
            a = re.search(r'href="(/wk/a/b/1500/empDetailAuthView\.do\?wantedAuthNo=([^&"]+)[^"]*)"[^>]*>(.*?)</a>', b, re.S)
            if not a:
                continue
            corp = re.search(r'class="cp_name[^"]*"[^>]*>(.*?)</a>', b, re.S)
            prov = re.search(r'alt="정보제공처 ([^"]+)"', b)
            dol = re.search(r'<li class="dollar">(.*?)</li>', b, re.S)
            mem = re.search(r'<li class="member">(.*?)</li>', b, re.S)
            site = re.search(r'<li class="site">(.*?)</li>', b, re.S)
            dl = re.search(r"var date\s*=\s*'([\d-]+)'", b)
            reg = re.search(r"등록일\s*:\s*([\d-]+)", b)
            sal, smin, smax = _won(text(dol.group(1)) if dol else "")
            mspans = [text(x) for x in re.findall(r"<span[^>]*>(.*?)</span>", mem.group(1), re.S)] if mem else []
            d = dl.group(1) if dl else ""
            out.append({
                "src": "고용24" + (f"·{prov.group(1)}" if prov and prov.group(1) not in ("고용24", "워크넷") else ""),
                "id": "wk" + a.group(2),
                "title": text(a.group(3)),
                "company": text(corp.group(1)) if corp else "",
                "loc": text(site.group(1)) if site else "",
                "career": mspans[0] if mspans else "",
                "edu": mspans[1] if len(mspans) > 1 else "", "type": "", "sector": "",
                "posted": reg.group(1) if reg else "",
                "deadline": "채용시까지" if d.startswith("2099") or not d else "~ " + d[5:].replace("-", "/"),
                "salary": "" if "내규" in sal else sal.replace(" 만원", "만원"),
                "salMin": smin, "salMax": smax,
                "url": "https://www.work24.go.kr" + html.unescape(a.group(1)),
            })
        if len(rows) < 50:
            break
    return out

# ───────────────────────── 정리 ─────────────────────────
def in_region(j):
    return bool(REGION_RE.search(j["loc"] or ""))


def experienced_ok(j):
    """경력무관·경력 포함 공고만 (신입 전용 제외)."""
    c = j.get("career", "")
    return not (c.startswith("신입") and "경력" not in c)


def blob(j):  # 회사 이름은 빼고 제목·직무·키워드로만 판단
    return " ".join([j["title"], j.get("sector", ""), j.get("keywords", "")])


def finalize(items, high_ids):
    seen, res = set(), []
    for j in items:
        co = re.sub(r"\(주\)|㈜|주식회사|\(유\)|유한회사|\W", "", j["company"])
        key = (co, re.sub(r"\W", "", j["title"])[:20])
        if j["id"] in seen or key in seen:
            continue
        seen.add(j["id"]); seen.add(key)
        j["high"] = bool(j["id"] in high_ids or (j["salMax"] or 0) >= SAL_HIGH or (j["salMin"] or 0) >= SAL_HIGH)
        if j["id"] in high_ids and not j["salary"]:
            j["salary"] = "연봉 5,000만원 이상"
        res.append(j)
    res.sort(key=lambda x: x.get("posted", ""), reverse=True)
    return res


RAW = Path(__file__).with_name("raw_cache.json")


def main():
    if "--refilter" in sys.argv and RAW.exists():  # 다시 받지 않고 거르기만
        c = json.loads(RAW.read_text(encoding="utf-8"))
        return build(c["pos"], c["other"], set(c["high"]))
    if "--only-jk" in sys.argv:
        return only_jobkorea()
    quick = "--quick" in sys.argv  # 빠른 수집: 검색어마다 첫 쪽만 받아 기존 목록에 합침
    global TIMEOUT, TRIES
    if quick:
        TIMEOUT, TRIES = 12, 2
    pp = (lambda n: 1) if quick else (lambda n: n)

    def site_sa():
        p, o, h = [], [], set()
        for q in POS_QUERIES:
            p += saramin(q, max_pages=pp(8)); h |= {j["id"] for j in saramin(q, {"sal_min": 17}, max_pages=pp(2))}
        for q in OTHER_QUERIES:
            o += saramin(q, max_pages=pp(4)); h |= {j["id"] for j in saramin(q, {"sal_min": 17}, max_pages=pp(2))}
        print("사람인 끝", flush=True)
        return p, o, h

    def site_jk():
        p = [j for q in POS_QUERIES for j in jobkorea(q, max_pages=pp(20))]
        o = [j for q in OTHER_QUERIES for j in jobkorea(q, max_pages=pp(8))]
        print("잡코리아 끝", flush=True)
        return p, o, set()

    def site_wk():
        p = [j for q in POS_QUERIES for j in work24(q, max_pages=pp(4))]
        o = [j for q in OTHER_QUERIES for j in work24(q, max_pages=pp(3))]
        print("고용24 끝", flush=True)
        return p, o, set()

    from concurrent.futures import ThreadPoolExecutor
    pos_raw, other_raw, high = [], [], set()
    with ThreadPoolExecutor(max_workers=3) as ex:
        for p, o, h in ex.map(lambda f: f(), [site_sa, site_jk, site_wk]):
            pos_raw += p; other_raw += o; high |= h

    from collections import Counter  # 사이트별 받은 건수 (해외 서버 차단 확인용)
    print("사이트별 원자료:", dict(Counter(j["src"].split("·")[0] for j in pos_raw + other_raw)), flush=True)
    if not quick:
        RAW.write_text(json.dumps({"pos": pos_raw, "other": other_raw, "high": sorted(high)}, ensure_ascii=False), encoding="utf-8")
    build(pos_raw, other_raw, high, merge=quick)


def only_jobkorea():
    """보조 수집(국내 PC용): 잡코리아만 받아 jk_local.json 에 저장. 한 번이라도 실패하면 저장하지 않음."""
    pos = [j for q in POS_QUERIES for j in jobkorea(q)]
    other = [j for q in OTHER_QUERIES for j in jobkorea(q, max_pages=8)]
    if JK_ERRORS or not pos or not other:
        print(f"잡코리아를 끝까지 받지 못해 저장하지 않음 (실패 {len(JK_ERRORS)}번)", file=sys.stderr)
        sys.exit(2)
    pos, other = select(pos, other, set())
    out = OUT.with_name("jk_local.json")
    out.write_text(json.dumps({"updated": datetime.now(KST).strftime("%Y-%m-%d %H:%M"), "pos": pos, "other": other},
                              ensure_ascii=False, indent=0), encoding="utf-8")
    print(f"저장: {out.name}  포스 {len(pos)}건 · 기타 {len(other)}건")


def select(pos_raw, other_raw, high):
    """지역·경력·직무 조건으로 거르고 갈래를 붙임."""
    pos = [j for j in pos_raw if in_region(j) and experienced_ok(j) and POS_RE.search(blob(j))
           and not POS_EXCLUDE.search(j["title"]) and not is_sales(j)]
    pos = finalize(pos, high)
    pos_ids = {j["id"] for j in pos}
    other = []
    for j in other_raw:
        if j["id"] in pos_ids or not in_region(j) or not experienced_ok(j) or OTHER_EXCLUDE.search(j["title"]) or is_sales(j):
            continue
        cat = next((name for name, rx in CATS if rx.search(j["title"])), None)
        if not cat:
            continue
        j["cat"] = cat
        j["it"] = bool(IT_RE.search(blob(j)))
        other.append(j)
    return pos, finalize(other, high)


def build(pos_raw, other_raw, high, merge=False):
    pos, other = select(pos_raw, other_raw, high)
    pos_ids = {j["id"] for j in pos}
    now = datetime.now(KST).strftime("%Y-%m-%d %H:%M")
    # 잡코리아를 마지막으로 전부 받은 시각 (페이지가 보조 수집 jk_local.json 과 비교해 최신 쪽을 씀)
    jk_updated = now
    if merge or "잡코리아" in DOWN:
        prev = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
        jk_updated = prev.get("jk_updated") or ("" if "잡코리아" in prev.get("down", []) or prev.get("mode") == "quick"
                                                else prev.get("updated", ""))

    if DOWN and not merge and OUT.exists():  # 응답 없던 사이트는 이전 목록의 공고를 그대로 둠
        old = json.loads(OUT.read_text(encoding="utf-8"))
        for key, new in (("pos", pos), ("other", other)):
            ids = {j["id"] for j in new}
            cut = (datetime.now(KST) - timedelta(days=30)).strftime("%Y-%m-%d")  # 30일 넘은 공고는 버림
            new += [j for j in old.get(key, []) if j["src"].split("·")[0] in DOWN and j["id"] not in ids
                    and j.get("posted", "") >= cut]
            new.sort(key=lambda x: x.get("posted", ""), reverse=True)
    if merge and OUT.exists():  # 빠른 수집: 새로 받은 것 + 기존 목록(겹치지 않는 것)
        old = json.loads(OUT.read_text(encoding="utf-8"))
        for key, new in (("pos", pos), ("other", other)):
            ids = {j["id"] for j in new}
            new += [j for j in old.get(key, []) if j["id"] not in ids and not (key == "other" and j["id"] in pos_ids)]
            new.sort(key=lambda x: x.get("posted", ""), reverse=True)
    data = {
        "updated": now,
        "jk_updated": jk_updated,
        "mode": "quick" if merge else "full",
        "down": sorted(DOWN),
        "regions": REGIONS,
        "sources": ["사람인", "잡코리아", "고용24"],
        "pos": pos, "other": other,
    }
    if not pos and not other:
        print("결과가 0건이라 기존 jobs.json 을 그대로 둡니다 (사이트 차단·구조 변경 확인 필요).", file=sys.stderr)
        sys.exit(2)
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=0), encoding="utf-8")
    print(f"저장: {OUT}  포스 {len(pos)}건 (5천↑ {sum(j['high'] for j in pos)}) · 기타 {len(other)}건 "
          f"(5천↑ {sum(j['high'] for j in other)})")


if __name__ == "__main__":
    main()
