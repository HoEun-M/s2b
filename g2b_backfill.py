# -*- coding: utf-8 -*-
"""나라장터 과거분을 지금 규칙으로 다시 받는다 (소급 수집).

수집 규칙이 바뀌면(예: 2026-12-29 도서관 학습 서비스 추가) 이미 받은 날짜는 원장에 완료로 남아 있어 다시 받지 않는다.
이 스크립트는 그 기간을 지금 규칙으로 다시 받아 누적 파일에 합친다.

 - 서비스별 일일 호출 예산(g2b_api_crawler.DAILY_CALL_BUDGET) 안에서만 받고, 남은 일은 상태 파일에 적어 두었다가 다음 실행 때 이어 받는다.
   하루에 한 번, 새벽 정기 수집이 끝난 뒤에 돌린다. 며칠 걸린다.
 - 원장(crawl_ledger.json)은 건드리지 않는다. 진행 상황은 outputs/g2b_backfill/state.json 에 남긴다.
 - 예전에 지운 건(outputs/removed_records/)은 다시 넣지 않는다.

사용:
  python -u g2b_backfill.py --from 20260201 --to 20261228          # 처음: 할 일 목록을 만들고 오늘 분량을 받는다
  python -u g2b_backfill.py                                        # 이어 받기
  python -u g2b_backfill.py --status                               # 남은 양만 본다
  python -u g2b_backfill.py --nightly                              # 새벽 정기 수집(daily_crawl.py)이 부르는 방식

--nightly: 그날 분량을 따로 띄운 프로세스로 받고 기록은 logs/g2b_backfill_날짜.log 에 남긴다. 남은 일이 있어도 0으로 끝나고
(아침 점검이 오류로 보지 않게), 예상과 다르게 끝났을 때만 3으로 끝난다. 모두 끝나면 상태 파일을 state_finished_날짜.json 으로
바꿔 두어, 다음 날부터는 daily_crawl.py 가 부르지 않는다.
"""
import argparse
import glob
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta

import g2b_api_crawler as g
import s2b_local_crawler as local

STATE_DIR = os.path.join(local.APP_DIR, "outputs", "g2b_backfill")
STATE_FILE = os.path.join(STATE_DIR, "state.json")
REMOVED_DIR = os.path.join(local.APP_DIR, "outputs", "removed_records")
CATEGORIES = ("물품", "용역")          # 공사는 학습 서비스와 무관해 받지 않는다
# 받는 순서. 서비스(예산)별로 따로 센다: contract / bid(bid_pub 포함) / award(award_pub·참여업체 포함) / plan
SOURCE_PRIORITY = ("bid_pub", "award_pub", "contract", "bid", "plan", "award")
NAME_SEARCH_DAYS = 7                 # 공고명 검색은 한 달 범위를 주면 "07 입력범위값 초과"로 거절한다. 정기 수집처럼 7일씩.
DEFAULT_MAX_CALLS = 760              # 서비스당 하루 이만큼 쓰면 멈춘다 (수집기 한도 800보다 조금 아래)
FLUSH_EVERY = 25                     # 이만큼 일을 끝낼 때마다 누적 파일·상태 파일에 반영
MAX_ERRORS_IN_A_ROW = 4
NIGHTLY_MAX_MINUTES = 180            # 새벽 실행: 이 시간이 지나면 하던 일까지만 하고 멈춘다 (보통 1시간 45분쯤 걸린다)
NIGHTLY_HARD_TIMEOUT = 200 * 60      # 새벽 실행: 그래도 안 끝나면 강제로 끊는다 (초)


def budget_key(source):
    return g.SOURCES[source].get("budget", source)


def job_key(job):
    return "|".join((job["source"], job["category"], job["from"], job["to"]))


def build_jobs(date_from, date_to):
    days = local.period_days(date_from, date_to)
    days.reverse()   # 최근 날짜부터
    jobs = []
    for source in SOURCE_PRIORITY:
        if g.SOURCES[source].get("name_search"):
            end = datetime.strptime(date_to, "%Y%m%d")
            start = datetime.strptime(date_from, "%Y%m%d")
            while end >= start:
                begin = max(start, end - timedelta(days=NAME_SEARCH_DAYS - 1))
                for category in CATEGORIES:
                    jobs.append({"source": source, "category": category, "from": begin.strftime("%Y%m%d"), "to": end.strftime("%Y%m%d")})
                end = begin - timedelta(days=1)
        else:
            for day in days:
                for category in CATEGORIES:
                    jobs.append({"source": source, "category": category, "from": day, "to": day})
    return jobs


def load_state():
    if not os.path.exists(STATE_FILE):
        return None
    with open(STATE_FILE, "r", encoding="utf-8") as file:
        return json.load(file)


def save_state(state):
    os.makedirs(STATE_DIR, exist_ok=True)
    temp = STATE_FILE + ".tmp"
    with open(temp, "w", encoding="utf-8") as file:
        json.dump(state, file, ensure_ascii=False, indent=1)
    os.replace(temp, STATE_FILE)


def removed_ids():
    ids = set()
    for path in glob.glob(os.path.join(REMOVED_DIR, "*.json")):
        try:
            with open(path, "r", encoding="utf-8") as file:
                rows = json.load(file)
        except Exception:
            continue
        for row in rows if isinstance(rows, list) else rows.get("records", []):
            if isinstance(row, dict) and row.get("id"):
                ids.add(str(row["id"]))
    return ids


def remaining_by_source(state):
    done = set(state["done"])
    left = {}
    for job in build_jobs(state["from"], state["to"]):
        if job_key(job) not in done:
            left[job["source"]] = left.get(job["source"], 0) + 1
    return left


def print_status(state):
    left = remaining_by_source(state)
    total = len(build_jobs(state["from"], state["to"]))
    print("[backfill] 기간 " + local.display_date(state["from"]) + "~" + local.display_date(state["to"])
          + " | 전체 " + str(total) + "개 중 " + str(len(state["done"])) + "개 완료, " + str(sum(left.values())) + "개 남음")
    for source in SOURCE_PRIORITY:
        print("    " + g.SOURCES[source]["label"] + ": 남은 일 " + str(left.get(source, 0)) + "개")
    print("    오늘 쓴 호출: " + ", ".join(key + " " + str(g.calls_today(key)) for key in ("contract", "bid", "award", "plan")))
    for entry in state.get("runs", [])[-6:]:
        print("    실행 " + entry["at"] + " | 완료 " + str(entry["jobs"]) + "개, 새로 " + str(entry["added"]) + "건, 오류 " + str(entry["errors"]) + "개")


def run(state, max_calls, max_minutes=0):
    deadline = time.time() + max_minutes * 60 if max_minutes else None
    data = g.load_cumulative()
    original_period = (data.get("meta") or {}).get("lastSearchPeriod", "")
    known = {}          # id -> 참여업체가 이미 있는지
    for row in data["records"]:
        known[g.canonical_id(row)] = bool(row.get("bidders"))
    before_ids = set(known)
    skip_ids = removed_ids()
    done = set(state["done"])
    jobs = [job for job in build_jobs(state["from"], state["to"]) if job_key(job) not in done]
    print("[backfill] 남은 일 " + str(len(jobs)) + "개 | 서비스당 하루 " + str(max_calls) + "회까지")
    for key in ("contract", "bid", "award", "plan"):
        print("[backfill] " + key + " calls today so far: " + str(g.calls_today(key)))

    pending_records, pending_keys = [], []
    stats = {"jobs": 0, "errors": 0, "skipped_removed": 0}
    closed = {}          # 오늘 더 받지 않는 서비스: 이유
    errors_in_a_row = {}

    def flush():
        nonlocal pending_records, pending_keys
        if pending_records:
            g.merge_cumulative(pending_records, state["from"], state["to"])
        state["done"].extend(pending_keys)
        save_state(state)
        pending_records, pending_keys = [], []

    for job in jobs:
        if deadline and time.time() > deadline:
            print("[backfill] 정해 둔 시간(" + str(max_minutes) + "분)이 지나 오늘은 여기까지 받습니다.")
            break
        source, category = job["source"], job["category"]
        key = budget_key(source)
        if key in closed:
            continue
        if g.calls_today(key) >= max_calls:
            closed[key] = "오늘 예산 사용"
            print("[backfill] " + key + " 오늘 분량 끝 (" + str(g.calls_today(key)) + "회)")
            continue
        label = "[" + g.SOURCES[source]["label"] + "/" + category + "] " + local.display_date(job["from"]) + ("~" + local.display_date(job["to"]) if job["to"] != job["from"] else "")
        try:
            raw, total, pages = g.fetch_source_day(source, category, job["from"], None, job["to"])
            records, edu_count = g.select_records(raw, source, category, False, job["from"])
            kept = []
            for record in records:
                record["id"] = g.canonical_id(record)
                if record["id"] in skip_ids:
                    stats["skipped_removed"] += 1
                    continue
                kept.append(record)
            bidder_calls = 0
            if g.SOURCES[source].get("record_source", source) == "award":
                need = [record for record in kept if not known.get(record["id"])]   # 참여업체가 이미 있는 낙찰은 다시 묻지 않는다
                bidder_calls = g.attach_bidders(need)
            new = [record for record in kept if record["id"] not in known]
            for record in kept:
                known[record["id"]] = known.get(record["id"], False) or bool(record.get("bidders"))
            print(label + " raw " + str(total) + " -> edu " + str(edu_count) + " -> kept " + str(len(kept)) + " (새로 " + str(len(new)) + ") | " + str(pages + bidder_calls) + " calls")
            for record in new:
                print("      + " + str(record.get("date", "")) + " | " + str(record.get("institution", ""))[:30] + " | " + str(record.get("name", ""))[:70] + " | " + str(record.get("amount", "")))
            pending_records.extend(kept)
            pending_keys.append(job_key(job))
            stats["jobs"] += 1
            errors_in_a_row[key] = 0
        except g.BudgetExceeded as exc:
            closed[key] = str(exc)
            print(label + " 중단: " + str(exc))
        except g.G2BError as exc:
            stats["errors"] += 1
            errors_in_a_row[key] = errors_in_a_row.get(key, 0) + 1
            print(label + " 오류 (다음 실행 때 다시 받음): " + str(exc)[:200])
            if errors_in_a_row[key] >= MAX_ERRORS_IN_A_ROW:
                closed[key] = "오류가 이어짐"
                print("[backfill] " + key + " 오류가 " + str(MAX_ERRORS_IN_A_ROW) + "번 이어져 오늘은 멈춤")
        if len(pending_keys) >= FLUSH_EVERY:
            flush()
    flush()

    # 누적 파일의 "마지막 수집 기간"은 정기 수집이 쓰던 값으로 되돌려 놓고, 화면을 다시 만든다
    period = original_period.split("~") if "~" in original_period else [state["from"], state["to"]]
    data = g.merge_cumulative([], period[0], period[1])
    added = len({g.canonical_id(row) for row in data["records"]} - before_ids)
    g.save_html(data)
    try:
        local.save_cumulative_html(local.load_cumulative_json())
    except Exception as exc:
        print("[html] 통합 대시보드 재생성 실패 (나라장터 파일은 저장됨): " + str(exc))
    try:
        import export_courseware
        export_courseware.main([])
    except Exception as exc:
        print("[courseware] 내보내기 실패: " + str(exc))

    state.setdefault("runs", []).append({"at": datetime.now().strftime("%Y-%m-%d %H:%M"), "jobs": stats["jobs"], "added": added,
                                         "errors": stats["errors"], "skipped_removed": stats["skipped_removed"]})
    save_state(state)
    print("=" * 55)
    print("[backfill] 이번 실행: 완료 " + str(stats["jobs"]) + "개, 새로 들어온 건 " + str(added) + "건, 오류 " + str(stats["errors"]) + "개"
          + (", 예전에 지운 건이라 넣지 않음 " + str(stats["skipped_removed"]) + "건" if stats["skipped_removed"] else ""))
    print_status(state)
    return 0 if not remaining_by_source(state) else 2


def nightly():
    state = load_state()
    if state is None:
        print("[backfill] 진행 중인 소급 수집이 없습니다.")
        return 0
    log_dir = os.path.join(local.APP_DIR, "logs")
    os.makedirs(log_dir, exist_ok=True)
    log_path = os.path.join(log_dir, "g2b_backfill_" + datetime.now().strftime("%Y%m%d") + ".log")
    # 도중에 강제로 끊겨 누적 파일이 깨질 때를 대비해 시작 전 파일을 따로 둔다
    backups = ((g.CUMULATIVE_FILE, os.path.join(STATE_DIR, "before_run_cumulative.json")),
               (STATE_FILE, os.path.join(STATE_DIR, "before_run_state.json")))
    for source, copy in backups:
        shutil.copy2(source, copy)
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
    with open(log_path, "a", encoding="utf-8") as log:
        log.write("=== " + datetime.now().strftime("%m-%d %H:%M:%S") + " nightly\n")
        log.flush()
        try:
            code = subprocess.run([sys.executable, "-u", os.path.abspath(__file__), "--max-minutes", str(NIGHTLY_MAX_MINUTES)],
                                  stdout=log, stderr=subprocess.STDOUT, env=env, cwd=local.APP_DIR, timeout=NIGHTLY_HARD_TIMEOUT).returncode
        except subprocess.TimeoutExpired:
            code = -1
    with open(log_path, "r", encoding="utf-8", errors="replace") as log:
        summary = [line.strip() for line in log if line.startswith("[backfill] 이번 실행:")]
    if code in (0, 2):
        print(summary[-1] if summary else "[backfill] 이번 실행 결과 줄을 찾지 못했습니다.")
        left = sum(remaining_by_source(load_state()).values())
        print("[backfill] 남은 일 " + str(left) + "개 | 기록: " + log_path)
        if code == 0:
            os.replace(STATE_FILE, os.path.join(STATE_DIR, "state_finished_" + datetime.now().strftime("%Y%m%d") + ".json"))
            print("[backfill] 소급 수집이 모두 끝났습니다. 다음 날부터는 정기 수집만 돕니다.")
        return 0
    print("[backfill] 소급 수집이 예상과 다르게 끝났습니다 (code " + str(code) + "). 정기 수집 결과에는 영향이 없습니다. 기록: " + log_path)
    try:
        with open(g.CUMULATIVE_FILE, "r", encoding="utf-8") as file:
            json.load(file)
        load_state()
    except Exception:
        for source, copy in backups:
            shutil.copy2(copy, source)
        print("[backfill] 누적 파일이 온전하지 않아 소급 수집 전 상태로 되돌렸습니다. 다음 실행 때 다시 받습니다.")
    return 3


def main(argv=None):
    parser = argparse.ArgumentParser(description="나라장터 과거분 소급 수집 (며칠에 나눠 이어 받기)")
    parser.add_argument("--from", dest="date_from", help="처음 시작할 때: 시작일 YYYYMMDD")
    parser.add_argument("--to", dest="date_to", help="처음 시작할 때: 종료일 YYYYMMDD")
    parser.add_argument("--max-calls", type=int, default=DEFAULT_MAX_CALLS, help="서비스당 하루 호출 상한 (기본 " + str(DEFAULT_MAX_CALLS) + ")")
    parser.add_argument("--max-minutes", type=int, default=0, help="이 시간(분)이 지나면 하던 일까지만 하고 멈춘다 (기본: 제한 없음)")
    parser.add_argument("--status", action="store_true", help="남은 양만 출력하고 종료")
    parser.add_argument("--nightly", action="store_true", help="새벽 정기 수집이 부르는 방식 (설명은 파일 맨 위)")
    args = parser.parse_args(argv)
    if args.nightly:
        return nightly()
    state = load_state()
    if state is None:
        if not (args.date_from and args.date_to):
            print("[backfill] 상태 파일이 없습니다. --from, --to 로 기간을 주세요.")
            return 1
        state = {"from": args.date_from, "to": args.date_to, "started_at": datetime.now().strftime("%Y-%m-%d %H:%M"), "done": [], "runs": []}
        save_state(state)
    elif args.date_from or args.date_to:
        if (args.date_from, args.date_to) != (state["from"], state["to"]):
            print("[backfill] 진행 중인 소급 수집(" + state["from"] + "~" + state["to"] + ")이 있습니다. 끝내거나 상태 파일을 지운 뒤 새 기간을 주세요.")
            return 1
    if args.status:
        print_status(state)
        return 0
    return run(state, min(args.max_calls, g.DAILY_CALL_BUDGET), args.max_minutes)


if __name__ == "__main__":
    sys.exit(main())
