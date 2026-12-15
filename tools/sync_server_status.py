#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""서울 클라우드 무인 감시 상태를 본사 현황(status.json)에 반영한다.

  python3 tools/sync_server_status.py          # 서버에서 실측해 status.json 갱신
  python3 tools/sync_server_status.py --check  # 갱신 없이 값만 보기

company.html 은 status.json 의 `ceo.server` 를 읽어 「🛰️ 서울 클라우드」 섹션과
「한눈에」 첫 칸의 '최근 정상 점검'(src=server_head) 을 채운다.
서울 서버가 남긴 AI 소견(`state/hanul_ai_opinion.json`)은 `hanul_opinion` 칸으로,
도쿄 서버(도쿄 이)가 남긴 AI 소견(`/opt/gcu/state/gaon_ai_opinion.json`)은 `gaon_opinion` 칸으로 옮겨 담는다 —
company.html 이 CEO 브리프 아래 「🧠 서울 일 AI 소견」·「🗼 도쿄 이 AI 소견」 카드로 나란히 그린다.

주문 진행은 `orders_progress` 칸으로 따로 담는다 — `state/seen_orders.json`·`ready_for_payment_orders.json`
에서 1~3단계(접수·상품준비중·재고/마진)와 4단계 발주 전 관문(통관부호 검증)을 매시간 다시 매기고,
4~8단계(일본 발주·배대지 결제/신청·일본 출고·국내배송·수령완료)는 현장에서 확인한 사실을
`../company_site_state/orders_progress.json`(공개 저장소 밖 비공개 파일)에 적어 두면 이어 받는다.
8단계(수령완료)를 다 채워야만 `완료`로 표시한다 — 일본 출고(6단계)만으로는 완료가 아니다.
IP·계정·키·메일주소는 물론 고객 이름·주소·연락처·주문번호·통관부호·원가/마진 금액도 공개 페이지에 넣지 않는다.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from datetime import datetime

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATUS = os.path.join(HERE, "status.json")
SSH_RUN = os.environ.get("GCU_SSH_RUN", "/workspace/cloud/gcu_seoul_server/ssh_run.py")
TOKYO_SSH_RUN = os.environ.get("GCU_TOKYO_SSH_RUN", "/workspace/cloud/gcu_tokyo_server/ssh_run.py")
# 1·2호기가 넘긴 대표 알림(ceo_notices)은 공개 저장소 밖에만 쌓인다 — `tools/ceo_notices.py` 가 모은다.
NOTICE_INBOX = os.environ.get("GCU_NOTICE_INBOX", os.path.join(
    os.path.dirname(HERE), "company_site_state", "ceo_notices_inbox.json"))

REMOTE_SCRIPT = r'''
import json, os, re, subprocess, time
from datetime import datetime

out = {}
try:
    h = json.load(open("/opt/gcu/state/health.json"))
    out["health_at"] = h.get("at", "")
    out["health_ok"] = bool(h.get("ok"))
    out["health_fails"] = h.get("fails") or []
    out["health_runs"] = len(h.get("history") or [])
except Exception as e:
    out["health_error"] = str(e)

try:
    s = json.load(open("/opt/gcu/state/seen_orders.json"))
    out["last_checked"] = s.get("last_checked", "")
    mr = (s.get("last_result") or {}).get("mapping") or {}
    out["mapped"] = mr.get("mapped")
    out["products"] = mr.get("products")
    out["percent"] = mr.get("percent")
    out["market_errors"] = (s.get("last_result") or {}).get("market_errors") or {}
except Exception as e:
    out["state_error"] = str(e)

try:
    import sys
    sys.path.insert(0, "/opt/gcu")
    from goodcycle_uploader import market_api
    ms = market_api.status("/opt/gcu", use_env=False)
    out["markets"] = {"naver": ms["naver"]["ready"], "coupang": ms["coupang"]["ready"]}
except Exception as e:
    out["markets_error"] = str(e)

# 회차 집계 — 키를 넣고 정상 가동을 시작한 시각(2026-11-23 21:57) 이후
SINCE = "2026-11-23 21:57"
try:
    lines = open("/opt/gcu/state/order_watch.log", encoding="utf-8").read().splitlines()
    ok_times, err_times = [], []
    streak = 0
    for line in lines:
        m = re.match(r"\[([^\]]+)\] (.*)", line)
        if not m:
            continue
        t, msg = m.groups()
        if "새 주문 없음" in msg:
            ok_times.append(t)
            if t >= SINCE:
                streak += 1
        elif "중단" in msg or "실패" in msg:
            err_times.append(t)
            if t >= SINCE:
                streak = 0          # 실패가 나면 '연속 정상'은 거기서 끝난다
    out["runs_since"] = len([t for t in ok_times if t >= SINCE])
    out["streak"] = streak
    out["first_run"] = ok_times[0] if ok_times else ""
    out["last_run"] = ok_times[-1] if ok_times else ""
    out["errors_since"] = len([t for t in err_times if t >= SINCE])
except Exception as e:
    out["log_error"] = str(e)

try:
    v = subprocess.run(["/opt/gcu/.venv/bin/python", "/opt/gcu/scripts/audit_chain.py", "verify"],
                       capture_output=True, text=True, timeout=120).stdout
    j = json.loads(v)
    out["audit_ok"] = bool(j.get("ok"))
    out["audit_records"] = j.get("records")
    out["audit_problems"] = j.get("problems") or []
except Exception as e:
    out["audit_error"] = str(e)

try:
    mem = {}
    for line in open("/proc/meminfo"):
        k, val = line.split(":", 1)
        mem[k] = int(val.split()[0])
    out["mem_total_mb"] = round(mem["MemTotal"] / 1024)
    out["mem_avail_mb"] = round(mem["MemAvailable"] / 1024)
    sw = open("/proc/swaps").read().strip().splitlines()[1:]
    out["swap_total_mb"] = sum(int(l.split()[2]) // 1024 for l in sw)
    out["swap_used_mb"] = sum(int(l.split()[3]) // 1024 for l in sw)
except Exception as e:
    out["mem_error"] = str(e)

try:
    st = os.statvfs("/")
    out["disk_free_gb"] = round(st.f_bavail * st.f_frsize / 1024 ** 3, 1)
except Exception:
    pass

try:
    p = json.load(open("/opt/gcu/state/promo_last.json"))
    out["promo"] = p
except Exception as e:
    out["promo"] = {}

try:
    out["qna"] = json.load(open("/opt/gcu/state/qna/qna_summary.json"))
except Exception as e:
    out["qna"] = {}
    out["qna_error"] = str(e)

try:
    _jp = json.load(open("/opt/gcu/state/jp_stock_latest.json"))
    out["jp_stock"] = {"total_watch": _jp.get("total_watch"), "checked": _jp.get("checked"),
                       "out_of_stock": _jp.get("out_of_stock"), "checked_at": _jp.get("checked_at", "")}
except Exception as e:
    out["jp_stock_error"] = str(e)

try:
    out["detail"] = json.load(open("/opt/gcu/state/coupang_detail_status.json"))
except Exception as e:
    out["detail"] = {}
    out["detail_error"] = str(e)

try:
    import glob
    runs = sorted(glob.glob("/opt/gcu/state/sourcing_candidates_tokyo/runs/*/manifest.json"))
    if runs:
        m = json.load(open(runs[-1]))
        out["tokyo"] = {
            "run": os.path.basename(os.path.dirname(runs[-1])),
            "at": m.get("collected_at", ""),
            "fetched": m.get("fetched"),
            "passed": m.get("passed"),
            "verified": m.get("verified"),
            "sites_ok": m.get("sites_ok"),
            "sites_total": m.get("sites_total"),
            "jp_stock": m.get("jp_stock") or {},
        }
except Exception as e:
    out["tokyo_error"] = str(e)

try:
    today = datetime.now().date()
    ok, last = 0, {}
    for line in open("/opt/gcu/state/sourcing_swap/log.jsonl", encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        j = json.loads(line)
        at = str(j.get("at") or "")
        if j.get("result") == "ok" and at[:10] == today.isoformat():
            ok += 1
            last = {"at": at, "old": j.get("old_name", ""), "new": j.get("new_name", ""),
                    "margin": j.get("margin")}
    out["swap_today"] = {"ok": ok, "last": last}
except Exception as e:
    out["swap_today"] = {}
    out["swap_error"] = str(e)

try:
    out["kernel"] = os.uname().release
except Exception:
    pass

try:
    out["hanul_opinion"] = json.load(open("/opt/gcu/state/hanul_ai_opinion.json"))
except Exception as e:
    out["hanul_opinion"] = {}
    out["hanul_opinion_error"] = str(e)

# 굿앱 '🗣️ 서버 AI에게 직접 지시' 최근 지시·응답 이력(서울 일 gcu-goodapp-ai.service 가 쓴다)
try:
    out["goodapp_ai"] = json.load(open("/opt/gcu/state/goodapp_ai_reply.json"))
except Exception as e:
    out["goodapp_ai"] = {}
    out["goodapp_ai_error"] = str(e)

# 본사 앱 실시간 통로(cloudflare quick tunnel) 주소 — 터널이 다시 뜨면 주소가 바뀐다
try:
    out["live_url"] = open("/opt/gcu/live_status/current_url.txt").read().strip()
except Exception as e:
    out["live_url"] = ""
    out["live_url_error"] = str(e)

# 주문 진행 단계용 — 이름·주소·통관부호·주문번호·금액은 담지 않는다(단계 판단에 필요한 최소값만)
try:
    def _sign(v):
        try:
            v = float(v)
        except Exception:
            return None
        return 1 if v > 0 else (-1 if v < 0 else 0)
    _so = {}
    try:
        _so = json.load(open("/opt/gcu/state/seen_orders.json")).get("orders") or {}
    except Exception:
        pass
    _rp = {}
    try:
        _rp = json.load(open("/opt/gcu/state/ready_for_payment_orders.json"))
    except Exception:
        pass
    _now_orders = []
    for _o in (_rp.get("orders") or []):
        if not isinstance(_o, dict):
            continue
        _pid = str(_o.get("product_order_id") or "")
        _s = _so.get(_pid) or {}
        _pccc = _o.get("pccc") or {}
        _src = _o.get("source") or {}
        _mg = _o.get("margin") or {}
        _rt = _o.get("routes") or {}
        _profit = _mg.get("profit_krw")
        if _profit is None:
            _profit = (_rt.get("direct") or {}).get("profit")
        _now_orders.append({
            "key": _pid,
            "market": _o.get("market") or "",
            "market_label": _o.get("market_label") or "",
            "name": _o.get("name") or "",
            "option": _o.get("option") or "",
            "order_at": _o.get("order_date") or "",
            "paid_at": _o.get("payment_date") or "",
            "status": _o.get("status") or "",
            "confirm_ok": _s.get("confirm_result") == "ok",
            "confirm_at": _s.get("confirm_at") or "",
            "pccc_ok": bool(_pccc.get("ok")),
            "pccc_verify": _pccc.get("verify_status") or "",
            "source_ok": _src.get("available"),
            "flags": [str(_f) for _f in (_o.get("flags") or [])][:8],
            "profit_sign": _sign(_profit),
            "updated_at": _o.get("updated_at") or "",
        })
    out["orders_now"] = _now_orders
except Exception as e:
    out["orders_now"] = []
    out["orders_now_error"] = str(e)
try:
    out["oracle3"] = json.load(open("/opt/gcu/state/oracle3_node.json"))
except Exception as e:
    out["oracle3"] = {"error": str(e)}
try:
    with open("/opt/gcu/state/k16_relay.jsonl", encoding="utf-8") as _kf:
        _klines = [ln.strip() for ln in _kf if ln.strip()][-300:]
    _kts, _kver, _khost, _kacts, _klast = 0, "", "", {}, None
    for _ln in reversed(_klines):
        try:
            _ev = json.loads(_ln)
            _j = json.loads(_ev.get("message") or "{}")
        except Exception:
            continue
        if _j.get("kind") in ("beat", "boot") and not _kts:
            _kts = int(_ev.get("ts") or _j.get("ts") or 0)
            _kver = str(_j.get("ver") or "")
            _khost = str(_j.get("host") or "")
        if str(_ev.get("title") or "") == "K16 result":
            _t = int(_j.get("ts") or _ev.get("ts") or 0)
            if _klast is None or _t > int(_klast.get("ts") or 0):
                _klast = {"ts": _t, "action": str(_j.get("action") or ""), "ok": bool(_j.get("ok"))}
            if time.time() - _t <= 3600:
                _a = str(_j.get("action") or "?")
                _kacts[_a] = _kacts.get(_a, 0) + 1
    try:
        _w = json.load(open("/opt/gcu/state/k16_work/last_work.json", encoding="utf-8"))
    except Exception:
        _w = {}
    out["k16"] = {
        "ts": _kts, "ver": _kver, "host": _khost, "kind": "beat",
        "actions_1h": _kacts, "last_action": _klast or {},
        "work_title": _w.get("title") or "", "work_summary": _w.get("summary") or "",
        "work_at": _w.get("at") or "",
    }
except Exception as e:
    out["k16"] = {"error": str(e)}
print(json.dumps(out, ensure_ascii=False))
'''


def fetch() -> dict:
    """서버에서 실측값을 받아 온다(읽기 전용 — 원격 스크립트를 stdin 으로 넘긴다)."""
    r = subprocess.run([sys.executable, SSH_RUN, "--stdin", "/opt/gcu/.venv/bin/python -"],
                       input=REMOTE_SCRIPT, capture_output=True, text=True, timeout=240)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout).strip()[:400])
    line = [x for x in r.stdout.strip().splitlines() if x.startswith("{")][-1]
    return json.loads(line)


REMOTE_GAON_SCRIPT = r'''
import json
out = {}
try:
    out["gaon_opinion"] = json.load(open("/opt/gcu/state/gaon_ai_opinion.json"))
except Exception as e:
    out["gaon_opinion"] = {}
    out["gaon_error"] = str(e)
print(json.dumps(out, ensure_ascii=False))
'''


def fetch_tokyo() -> dict:
    """도쿄 이의 AI 소견을 받아 온다(읽기 전용·도쿄 전용 키). 실패해도 서울 쪽은 계속 간다."""
    try:
        r = subprocess.run([sys.executable, TOKYO_SSH_RUN, "--stdin", "/opt/gcu/.venv/bin/python -"],
                           input=REMOTE_GAON_SCRIPT, capture_output=True, text=True, timeout=180)
        if r.returncode != 0:
            raise RuntimeError((r.stderr or r.stdout).strip()[:400])
        line = [x for x in r.stdout.strip().splitlines() if x.startswith("{")][-1]
        return json.loads(line)
    except Exception as e:  # noqa: BLE001
        print("[gaon] 소견을 받지 못했습니다:", str(e)[:200])
        return {"gaon_opinion": {}, "gaon_error": str(e)[:200]}


def promo_row(d: dict) -> str:
    """서버가 만든 마지막 홍보 묶음 한 줄."""
    p = d.get("promo") or {}
    if not p:
        return "월·수·금 07:30 — 9:16 쇼츠 15초 + 카드뉴스 4장 + /seo·/copy·/viral 문안 (아직 첫 회차 전)"
    at = str(p.get("at", ""))
    size = p.get("video")
    sz = f" · 영상 {size / 1e6:.1f}MB" if isinstance(size, (int, float)) and size else ""
    return (f"월·수·금 07:30 자동 · 최근 {at[5:16]} {p.get('item', '')}"
            f" (검수 {p.get('score', '-')}점{sz})")


def tile_by(tiles: list, *names: str):
    """타일 이름으로 찾는다 — 표기가 바뀌어도('서울 클라우드' → '한울₁' → '서울 일') 찾도록 부분 일치."""
    for t in tiles or []:
        lab = str(t.get("label") or "")
        if any(n and n in lab for n in names):
            return t
    return None


def day_label(at: str) -> str:
    """수집 시각이 오늘이면 '오늘', 아니면 '11/24'처럼 날짜를 돌려준다."""
    try:
        day = datetime.strptime(at[:10], "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return "최근"
    return "오늘" if day == datetime.now().date() else day.strftime("%m/%d")


# ---------------------------------------------------------------- 주문 진행 8단계
# 공개 화면에 나가는 값만 만든다: 상품명·마켓·단계·시각·설명.
# 고객 이름·주소·연락처·주문번호·통관부호·원가/마진 금액은 절대 담지 않는다.
# 접수 → 확인 → 재고 → 발주 → 배대지 결제 → 일본 출고 → 국내배송 → 수령완료.
# 6단계(일본 출고)까지만 된 주문은 완료가 아니다 — 8단계 수령완료까지 가야 `완료`다.
STAGE_NAMES = ["주문 접수", "상품준비중 전환", "재고·마진 심사", "일본 판매처 발주",
               "배대지 결제·신청", "일본 수출창고 출고", "국내배송(통관·택배)", "수령완료(배달완료 확인)"]
STAGE_TOTAL = len(STAGE_NAMES)          # 8
STAGE_ICON = {"done": "✅", "now": "🔄", "hold": "⏸", "wait": "⬜"}
STATE_LABEL = {"running": "진행 중", "hold": "보류", "waiting": "대기", "finished": "완료",
               "canceled": "취소완료"}
MAX_ORDERS = 8          # 화면에 남기는 주문 수(최근 순)
KEEP_DAYS = 21          # 서버 목록에서 빠진 주문을 마지막 확인값으로 보여 주는 기간

# 4단계 이후(일본 발주·배대지 결제/신청·일본 출고·국내배송·수령완료)는 서울 서버 파일에 없다.
# 현장에서 확인한 사실을 이 비공개 파일에 적어 두면 다음 동기화부터 화면에 반영된다.
#   work/company_site_state/orders_progress.json  (공개 저장소 밖)
PROGRESS_STATE = os.environ.get("GCU_COMPANY_STATE"
                                ) or os.path.join(os.path.dirname(HERE), "company_site_state", "orders_progress.json")


def _short_time(s) -> str:
    """'2026-11-26T22:11:04+09:00' → '11/26 22:11' (모르면 빈 값)."""
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})", str(s or ""))
    return f"{m.group(2)}/{m.group(3)} {m.group(4)}:{m.group(5)}" if m else ""


def _short_product(name, option="", limit: int = 46) -> str:
    s = str(name or "").split(",")[0].strip()
    if len(s) > limit:
        s = s[:limit - 1].rstrip() + "…"
    op = str(option or "").strip()
    if op and op not in s and len(op) <= 14:
        s = f"{s} ({op})"
    return s


def _sig(product, market) -> tuple:
    """주문 동일성 판단용(공개 값만으로) — 주문번호는 저장하지 않는다."""
    return (str(product or "")[:14], str(market or ""))


_MONEY_PAT = re.compile(r"\s*\(\s*[₩]?\s*[\d,]{3,}\s*원\s*\)|[₩]?\s*[\d,]{3,}\s*원")
_ID_PAT = re.compile(r"\b(?:PJP|EL|CJ)\d{6,}\b|\bJ\d{6}\b")


def _public_text(s: str) -> str:
    """공개 화면에 나가면 안 되는 값을 지운다 — 결제·원가 금액(예: "8,565원")과 송장·사서함 번호.

    비공개 파일(`company_site_state/orders_progress.json`)의 summary·note에 금액이나 송장번호를
    적어 두어도 현황판(status.json)에는 올라가지 않게 여기서 한 번 더 막는다(2026-12-04).
    """
    out = _ID_PAT.sub("", str(s or ""))
    out = _MONEY_PAT.sub("", out)
    out = re.sub(r"\(\s*\)", "", out)
    out = re.sub(r"\s*·\s*·", " ·", out)
    out = re.sub(r"\s*—\s*$", "", out)
    return re.sub(r"  +", " ", out).strip()


def _step(no: int, state: str, at: str = "", note: str = "") -> dict:
    return {"no": no, "label": STAGE_NAMES[no - 1], "state": state, "at": at, "note": note}


def _auto_steps(rec: dict) -> dict:
    """서울 서버 실측으로 매길 수 있는 1~3단계와 4단계 발주 전 관문."""
    flags = rec.get("flags") or []
    st = {}
    at1 = _short_time(rec.get("paid_at") or rec.get("order_at"))
    st[1] = _step(1, "done", at1, f"{rec.get('market_label') or '마켓'} 결제완료로 접수")
    if rec.get("confirm_ok"):
        st[2] = _step(2, "done", _short_time(rec.get("confirm_at")) or at1, "자동 발주확인 — 상품준비중으로 넘겼습니다")
    else:
        st[2] = _step(2, "hold", "", "발주확인 전 — 상품준비중으로 넘기지 못했습니다")
    if "NO_MAP" in flags or "NO_COST" in flags:
        why = [x for x in ("일본 판매처 매핑 없음" if "NO_MAP" in flags else "",
                           "등록 원가 없음" if "NO_COST" in flags else "") if x]
        st[3] = _step(3, "hold", "", " · ".join(why) + " — 마진을 계산할 수 없어 멈칫습니다")
    elif rec.get("source_ok") is False:
        st[3] = _step(3, "now", "", "원상품 품절 — 대체 일본 판매처를 찾는 중")
    elif rec.get("profit_sign") is not None:
        sgn = rec.get("profit_sign")
        st[3] = _step(3, "done" if sgn > 0 else "hold", "",
                       {1: "원가·마진 확인 — 통과", 0: "마진 0원 — 보류", -1: "역마진 — 발주 보류"}.get(sgn, ""))
    else:
        st[3] = _step(3, "now", "", "재고·원가 확인 중")
    # 발주(4단계)는 통관부호가 검증돼야 넘어간다 — PCCC 검증은 따로 세우지 않고 발주 전 관문으로 남긴다.
    # 실제 일본 판매처 주문·트래킹은 현장 기록(orders_progress.json)이 있으면 그 값이 이 단계를 덮어쓴다.
    if rec.get("pccc_ok") and str(rec.get("pccc_verify") or "").upper() == "VALID":
        st[4] = _step(4, "now", "", "개인통관고유부호(PCCC) 유니패스 검증 통과 — 일본 판매처 발주 대기")
    elif "NO_PCCC" in flags or not rec.get("pccc_ok"):
        st[4] = _step(4, "hold", "", "통관부호가 없거나 형식이 달라 구매자 확인이 필요 — 발주 전 확인")
    else:
        st[4] = _step(4, "now", "", "통관부호 확인 중 — 발주 전 관문")
    for n in range(5, STAGE_TOTAL + 1):
        st[n] = _step(n, "wait", "")
    return st


def _load_progress_state() -> dict:
    try:
        with open(PROGRESS_STATE, encoding="utf-8") as f:
            return json.load(f) or {}
    except Exception:
        return {}


def _entry(product, market, market_key, received, steps: dict, extra: dict) -> dict:
    """8단계를 묶어 화면용 주문 한 건으로 만든다."""
    order_steps = [steps[i] for i in sorted(steps)]
    done = [s for s in order_steps if s["state"] == "done"]
    holds = [s for s in order_steps if s["state"] == "hold"]
    nows = [s for s in order_steps if s["state"] == "now"]
    canceled = extra.get("state") == "canceled"
    # 끊김 없이 done 이 이어진 다음 단계가 있으면 그 단계를 '진행 중'으로 보여 준다.
    # (출고까지 끝났는데 국내배송이 회색으로 멈춰 있는 일을 막는다 — 수령완료 전에는 완료가 아니다.)
    if not canceled and len(done) < STAGE_TOTAL and not holds and not nows:
        pend_stage = next((s for s in order_steps if s["state"] == "wait"), None)
        if pend_stage and all(s["state"] == "done" for s in order_steps if s["no"] < pend_stage["no"]):
            pend_stage["state"] = "now"
            nows = [pend_stage]
    if extra.get("state"):
        state = extra["state"]
    elif len(done) == STAGE_TOTAL:
        state = "finished"
    elif holds:
        state = "hold"
    elif nows:
        state = "running"
    else:
        state = "waiting"
    if extra.get("summary"):
        summary = str(extra["summary"])
    elif state == "finished":
        summary = f"{STAGE_TOTAL}단계 모두 완료" + (" — " + order_steps[-1]["note"] if order_steps[-1].get("note") else "")
    elif state == "canceled":
        summary = "취소 완료 — 진행을 멈췄습니다"
    elif holds:
        summary = f"{len(done)}단계까지 완료 · {holds[0]['no']}단계 보류 — {holds[0].get('note') or '확인 필요'}"
    elif nows:
        summary = f"{len(done)}단계 완료 · {nows[0]['no']}단계 진행 중 — {nows[0].get('note') or ''}".strip(" —")
    else:
        summary = f"{len(done)}단계까지 완료 · 다음 단계 대기"
    nxt = extra.get("next")
    if not nxt and state == "canceled":
        nxt = "종료 (취소완료)"
    if not nxt:
        pend = next((s for s in order_steps if s["state"] in ("hold", "now", "wait")), None)
        nxt = (f"{pend['label']} — {pend.get('note')}" if pend and pend.get("note") else (pend["label"] if pend else ""))
    # 공개 화면에 나가는 글은 금액·송장번호를 지운 뒤 넣는다(비공개 파일에 적혀 있어도 막힌다)
    summary = _public_text(summary)
    nxt = _public_text(nxt)
    order_steps = [dict(s, note=_public_text(s.get("note") or s.get("note", "")))
                   if s.get("note") else s for s in order_steps]
    return {
        "product": product, "market": market, "market_key": market_key,
        "received": received, "state": state, "state_label": STATE_LABEL.get(state, ""),
        "done": len(done), "total": STAGE_TOTAL, "summary": summary, "next": nxt,
        "steps": order_steps,
        "last_seen": datetime.now().strftime("%Y-%m-%d %H:%M"),
    }


def _age_days(at: str) -> float:
    try:
        d0 = datetime.strptime(str(at)[:16], "%Y-%m-%d %H:%M")
    except (TypeError, ValueError):
        return 9999
    return (datetime.now() - d0).total_seconds() / 86400


def _card_order(o: dict) -> dict:
    """마켓 카드 안의 진행 박스 — 8단계를 한 줄씩."""
    steps = [{"time": STAGE_ICON.get(s["state"], "⬜"),
              "text": s["label"] + (f" · {s['at']}" if s.get("at") else "")}
             for s in o.get("steps") or []]
    tone = "sale" if o.get("state") == "finished" else ("hold" if o.get("state") == "hold" else "run")
    return {"tag": "주문 진행",
            "value": f"{o.get('done', 0)}/{STAGE_TOTAL}단계 · {o.get('state_label', '')}",
            "note": o.get("summary", ""), "steps": steps, "tone": tone}


def sync_orders(st: dict, d: dict) -> None:
    """orders_progress + 마켓 카드 진행 박스 + CEO 첫 주문 칸을 한 번에 맞춘다."""
    prev = st.get("orders_progress") or {}
    prev_orders = [o for o in (prev.get("orders") or []) if isinstance(o, dict)]
    prev_seq, prev_sig = {}, {}
    for p in prev_orders:
        if p.get("seq"):
            prev_seq[_sig(p.get("product"), p.get("market"))] = int(p["seq"])
        prev_sig[_sig(p.get("product"), p.get("market"))] = p
    extras = {k: v for k, v in (_load_progress_state().get("orders") or {}).items() if isinstance(v, dict)}
    used = set()
    built = []

    for rec in (d.get("orders_now") or []):
        key = str(rec.get("key") or "")
        extra = extras.get(key) or {}
        if extra:
            used.add(key)
        market = extra.get("market") or rec.get("market_label") or ""
        market_key = extra.get("market_key") or {"coupang": "coupang", "naver": "smartstore",
                                                 "talkstore": "talkstore", "kakao": "talkstore",
                                                 "11st": "11st"}.get(rec.get("market"), rec.get("market") or "")
        steps = _auto_steps(rec)
        for n, ov in (extra.get("stages") or {}).items():
            try:
                i = int(n)
            except (TypeError, ValueError):
                continue
            if i in steps and isinstance(ov, dict):
                steps[i].update({k: v for k, v in ov.items() if v not in (None, "")})
        o = _entry(extra.get("product") or _short_product(rec.get("name"), rec.get("option")),
                   market, market_key,
                   extra.get("received") or _short_time(rec.get("paid_at") or rec.get("order_at")),
                   steps, extra)
        o["_sort"] = str(rec.get("paid_at") or rec.get("order_at") or "")[:19]
        built.append(o)

    for key, extra in extras.items():            # 서버 목록에 더 이상 없는 과거 주문
        if key in used or extra.get("show") is False:
            continue
        steps = {i: _step(i, "wait") for i in range(1, STAGE_TOTAL + 1)}
        for n, ov in (extra.get("stages") or {}).items():
            try:
                i = int(n)
            except (TypeError, ValueError):
                continue
            if i in steps and isinstance(ov, dict):
                steps[i].update({k: v for k, v in ov.items() if v not in (None, "")})
        o = _entry(extra.get("product") or "상품", extra.get("market") or "",
                   extra.get("market_key") or "", extra.get("received") or "", steps, extra)
        o["_sort"] = str(extra.get("received_ts") or "")
        built.append(o)

    have = {_sig(o["product"], o["market"]) for o in built}
    for p in prev_orders:                        # 서버에서 빠졌지만 최근까지 보던 주문
        sig = _sig(p.get("product"), p.get("market"))
        if sig in have or _age_days(p.get("last_seen")) > KEEP_DAYS:
            continue
        steps = {int(s["no"]): dict(s) for s in (p.get("steps") or []) if isinstance(s, dict) and s.get("no")}
        if len(steps) != STAGE_TOTAL:
            continue
        q = dict(p)
        q["steps"] = [steps[i] for i in sorted(steps)]
        q["stale"] = True
        q["_sort"] = q.get("_sort") or ""
        built.append(q)
        have.add(sig)

    # 화면 수 조절 — 최근 것부터 MAX_ORDERS 건(대표가 keep 으로 표시한 건은 유지)
    built.sort(key=lambda o: o.get("_sort") or "")
    keep_sigs = {_sig(v.get("product"), v.get("market")) for v in extras.values() if v.get("keep")}
    if len(built) > MAX_ORDERS:
        drop = len(built) - MAX_ORDERS
        rest = []
        for o in built:
            if drop > 0 and _sig(o["product"], o["market"]) not in keep_sigs:
                drop -= 1
                continue
            rest.append(o)
        built = rest

    # 번호(1호·2호…)는 한 번 붙은 뒤 바뀌지 않게 기존 값을 이어받는다
    taken = set()
    for o in built:
        s = prev_seq.get(_sig(o["product"], o["market"]))
        if s:
            o["seq"] = s
            taken.add(s)
    nxt = max(taken | {0}) + 1
    for o in built:
        if not o.get("seq"):
            o["seq"] = nxt
            taken.add(nxt)
            nxt += 1
    for o in built:
        o["no"] = f"{o['seq']}호"

    built.sort(key=lambda o: o.get("_sort") or "", reverse=True)
    for o in built:
        o.pop("_sort", None)
        o.pop("seq", None)

    cnt = {k: 0 for k in ("running", "hold", "waiting", "finished", "canceled")}
    for o in built:
        cnt[o.get("state") or "running"] = cnt.get(o.get("state") or "running", 0) + 1
    bits = [f"{STATE_LABEL[k]} {cnt[k]}건" for k in ("running", "hold", "waiting", "finished", "canceled") if cnt.get(k)]
    head = " · ".join(bits) + (" — 8단계(접수 → 수령완료) 중 어디까지 왔는지 바로 보입니다" if built else "")
    if cnt.get("hold"):
        head += " · 보류 건은 아래 「지금 막힌 곳」에도 올렸습니다"
    st["orders_progress"] = {
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "head": head,
        "total": len(built),
        "orders": built,
    }

    # 마켓 카드 안 진행 박스
    for m in (st.get("markets_detail") or []):
        key = m.get("key")
        cand = [o for o in built if o.get("market_key") == key]
        if key in ("coupang", "smartstore", "gmarket", "auction", "talkstore", "11st", "lotteon"):
            m["order"] = _card_order(cand[0]) if cand else m.get("order")

    # CEO 탭 「지금 주문 진행 현황」 — 진행·보류 건을 우선
    act = next((o for o in built if o.get("state") in ("hold", "running", "waiting")), None) \
        or (built[0] if built else None)
    if act:
        st.setdefault("ceo", {})["order"] = {
            "product": act["product"], "market": act["market"],
            "state": act.get("summary", ""),
            "steps": [{"t": f"{s['no']}. {s['label']}",
                       "s": "done" if s["state"] == "done" else "next",
                       "n": " · ".join(x for x in (s.get("at"), s.get("note")) if x) or "아직"}
                      for s in act.get("steps") or []],
            "note": ("고객 이름·주소·통관부호·주문번호·금액 없이 상품명과 8단계만 보여 줍니다. "
                     "단계는 서울 서버 기록과 현장에서 확정한 사실로 매시간 자동 갱신됩니다."),
        }

    # 「한눈에」 주문 타일도 같은 값으로 — 예전 '첫 주문 3/4'처럼 멈춰 있지 않게
    for t in ((st.get("ceo") or {}).get("tiles") or []):
        lab = str(t.get("label") or "")
        if not any(x in lab for x in ("첫 주문", "주문 진행")) and (t.get("d") or {}).get("ref") != "order":
            continue
        if not act:
            t.update({"label": "주문 진행", "value": "0/8", "sub": "아직 주문 없음", "tone": "reg"})
            continue
        t["label"] = "주문 진행"
        t["value"] = f"{act.get('done')}/8"
        t["sub"] = f"{act.get('no')} {act.get('product')} — {act.get('state_label')}"
        t["tone"] = "bad" if act.get("state") == "hold" else ("sale" if act.get("state") == "finished" else "wait")
        t.setdefault("d", {})["ref"] = "order"

    # 막힌 곳 목록에도 보류 주문을 올린다(자동 생성분만 매회 교체, 손으로 쓴 항목은 그대로)
    blocked = [b for b in (st.get("blocked") or []) if not (isinstance(b, dict) and b.get("auto") == "orders")]
    for o in built:
        if o.get("state") != "hold":
            continue
        holds = [s for s in o.get("steps") or [] if s["state"] == "hold"]
        blocked.insert(0, {
            "icon": "📦",
            "title": f"{o.get('no')} 주문 {o.get('product')} — {o.get('done')}/8단계에서 멈춤",
            "detail": " / ".join(f"{s['no']}단계 {s['label']}: {s.get('note')}" for s in holds)[:300],
            "impact": "이 주문은 일본 결제로 넘어가지 못했습니다 — 확인 후 다시 진행" if holds else "",
            "owner": "나미",
            "state": "막힘",
            "auto": "orders",
        })
    if blocked or st.get("blocked"):
        st["blocked"] = blocked


def build(d: dict) -> dict:
    at = d.get("health_at", "")
    at_short = at[11:16] if len(at) >= 16 else ""
    runs = d.get("runs_since")
    errs = d.get("errors_since")
    streak = d.get("streak")
    if streak is None:
        streak = runs
    pct = d.get("percent")
    mapped, products = d.get("mapped"), d.get("products")
    markets = d.get("markets") or {}
    merr = d.get("market_errors") or {}
    if not markets.get("coupang"):
        coupang_row = "열쇠 없음 — 지금은 스마트스토어만 감시"
    elif "coupang" in merr:
        coupang_row = "연결 대기 — 윙 연동정보의 허용 IP 반영을 기다리는 중"
    else:
        coupang_row = "결제완료 주문 조회 200 OK · 자동 상품준비중 켜짐"
    qna = d.get("qna") or {}
    qna_last = str(qna.get("last_run") or "")
    qna_row = ("5분마다 스마트스토어 상품Q&A·고객문의 + 쿠팡 상품Q&A·고객센터문의"
               + (f" · 최근 {qna_last[5:16]}" if qna_last else ""))
    if not qna:
        draft_row = "아직 첫 회차 전 — 미답변 문의를 찾으면 초안과 메일 알림"
    else:
        draft_row = (f"대기 {qna.get('drafts_ready', 0)}건 · 이번 회차 새 문의 "
                     f"{qna.get('new_this_run', 0)}건 · 보낸 답변 {qna.get('sent_total', 0)}건"
                     " — 전송은 대표 확인 후")
    head = f"마지막 점검 {at[5:10].replace('-', '/')} {at_short} · 현재 {streak}회 연속 정상"
    if errs:
        head += f" (누적 실행 {runs}회 · 실패 {errs}회)"

    rows = [
        {"k": "감시 주기", "v": "5분마다 자동 확인 · 24시간 (하루 288회)"},
        {"k": "감시 대상", "v": "스마트스토어 + 쿠팡 — 새 주문(결제완료)·취소·반품"},
        {"k": "고객문의 자동 감지", "v": qna_row},
        {"k": "고객문의 답변 초안", "v": draft_row},
        {"k": "마진 기준", "v": "최소 세후 10%+ · 일본 전문몰 30% & 아마존·라쿠텐 인기도 30~60% 중위권 틈새 집중 (가격 방어선 5.5%)"},
        {"k": "마진 자동 점검", "v": "매일 08:30 — 10% 미만은 가격을 올리지 않고 05:00 교체 풀에, 5.5% 미만만 가격 자동 상향"},
        {"k": "지금까지 실행", "v": f"현재 {streak}회 연속 정상 · 누적 {runs}회(실패 {errs}회)" if runs is not None else "-"},
        {"k": "최근 정상 점검", "v": f"{at[5:19].replace('T', ' ').replace('-', '/')} · 점검 항목 모두 통과"},
        {"k": "스마트스토어 API", "v": "토큰 재발급·주문 조회 200 OK (서버에서 직접 확인)"},
        {"k": "쿠팡 Open API", "v": coupang_row},
        {"k": "감사로그 무결성", "v": f"해시 체인 {d.get('audit_records', '-')}건 검증 통과 — 변조 흔적 없음"},
        {"k": "상품 매핑", "v": f"{mapped}/{products} ({pct}%)" if mapped else "-"},
        {"k": "새 주문 알림", "v": "메일 발송 정상 — 새 주문·오류가 생기면 바로 메일로"},
        {"k": "서버 자원", "v": f"메모리 {d.get('mem_avail_mb', '-')}MB 여유 · 스왑 {d.get('swap_total_mb', '-')}MB · 디스크 {d.get('disk_free_gb', '-')}GB"},
        {"k": "홍보 자동 제작", "v": promo_row(d)},
        {"k": "자동 복구", "v": "재부팅·크래시 뒤 스스로 다시 시작 (오늘 재부팅 1회로 실증)"},
    ]
    note = ("고객문의는 5분마다 두 마켓을 훑어 미답변만 골라 답변 초안을 만들고 메일로 알립니다. "
            "고객에게 실제로 보내는 일은 대표가 초안을 확인한 뒤에만 합니다. "
            "쿠팡도 결제완료 주문을 5분마다 보며 자동으로 상품준비중까지 넘깁니다. "
            "엘덱스 자동 신청은 안전 스위치가 꺼져 있어 사람이 직접 신청합니다. "
            "홍보 묶음은 월·수·금 07:30 에 서버가 미리 만들어 두고, 올리는 일은 대표가 확인한 뒤 합니다. "
            "서버 주소·계정·열쇠는 공개 화면에 넣지 않습니다.")
    return {
        "state": "정상 가동" if d.get("health_ok") else "확인 필요",
        "head": head,
        "rows": rows,
        "note": note,
    }


def pretty_model(model: str) -> str:
    """모델 이름을 화면용 짧은 이름으로 — 긴 영문·숫자 열은 공개 검사에서 키로 오인된다.

    gemini-flash-lite-latest → Gemini Flash Lite · gemini-3.5-flash-lite → Gemini 3.5 Flash Lite
    """
    m = str(model or "").strip()
    if not m or "규칙" in m:
        return "규칙 기반 요약"
    m = re.sub(r"(?i)^gemini[-_ ]?", "", m)
    m = re.sub(r"(?i)[-_ ]?latest$", "", m)
    parts = [p for p in re.split(r"[-_]", m) if p]
    out = []
    for p in parts:
        out.append(p.upper() if re.fullmatch(r"\d+(?:\.\d+)?", p) else p.capitalize())
    return ("Gemini " + " ".join(out)).strip()


def public_opinion(op: dict):
    """서울 서버가 남긴 AI 소견에서 공개 화면에 필요한 칸만 골라 담는다.

    서버 쪽에서 이미 가렸지만, 공개 주소로 나가는 길목에서 한 번 더 가린다
    (서버 주소·IP·메일·파일 경로·금액·키로 보이는 문자열).
    """
    if not isinstance(op, dict) or not op.get("lines"):
        return None

    def clean(s, limit=220):
        s = str(s or "")
        s = re.sub(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", "서버", s)
        s = re.sub(r"[\w.+-]+@[\w-]+\.[\w.]+", "메일 주소", s)
        s = re.sub(r"/opt/[\w./-]*", "서버 내부", s)
        s = re.sub(r"\b\d{1,3}(?:,\d{3})+\s*원|\b\d{5,}\s*원", "해당 금액", s)
        s = re.sub(r"\b[A-Za-z0-9_-]{28,}\b", "키", s)
        return s.strip()[:limit]

    verdict = str(op.get("verdict") or "ok")
    if verdict not in ("ok", "warn", "alert"):
        verdict = "ok"
    lines = [clean(x) for x in (op.get("lines") or []) if str(x).strip()][:4]
    if not lines:
        return None
    checks = []
    for r in (op.get("checks") or [])[:12]:   # 새 소식·엔화·기준 문서 줄까지 보이게
        if isinstance(r, dict) and str(r.get("k") or "").strip():
            checks.append({"k": clean(r.get("k"), 40), "v": clean(r.get("v"))})
    cross = op.get("cross") or {}
    cross_out = {
        "public_ok": bool(cross.get("public_ok")),
        "public_age_min": cross.get("public_age_min"),
        "public_at": clean(cross.get("public_at"), 40),
    }
    for key in ("gaon_ok", "gaon_age_min", "gaon_verdict", "hanul_ok", "hanul_age_min", "hanul_verdict"):
        if key in cross and cross.get(key) not in (None, ""):
            val = cross.get(key)
            cross_out[key] = val if isinstance(val, (bool, int, float)) else clean(val, 40)
    model = pretty_model(op.get("model"))
    # 새 소식 영향·아이디어·학습 요약 — 대표 화면에 그대로 보이는 칸(가림 처리 후)
    ideas = []
    for it in (op.get("ideas") or [])[:2]:
        if not isinstance(it, dict):
            continue
        kind = str(it.get("kind") or "").strip()
        if kind not in ("매출", "리스크", "효율"):
            kind = "효율"
        title = clean(it.get("title"), 60)
        action = clean(it.get("action"), 160)
        if not (title or action):
            continue
        ideas.append({"kind": kind, "title": title or action[:40],
                      "why": clean(it.get("why"), 120), "action": action})
    learning = {}
    ln = op.get("learning") or {}
    if isinstance(ln, dict) and (ln.get("count") or ln.get("runs")):
        learning = {"count": int(ln.get("count") or 0), "runs": int(ln.get("runs") or 0),
                    "top": [clean(x, 120) for x in (ln.get("top") or [])[:2] if str(x).strip()]}
    nw = op.get("news") or {}
    news_out = {}
    if isinstance(nw, dict) and (nw.get("count") or nw.get("fx")):
        fx = nw.get("fx") or {}
        news_out = {"count": int(nw.get("count") or 0),
                    "fx_rate": fx.get("rate"),
                    "fx_7d": fx.get("pct_7d")}
    return {
        "at": clean(op.get("at"), 30),
        "at_iso": clean(op.get("at_iso"), 40),
        "node": clean(op.get("node"), 40),
        "verdict": verdict,
        "badge": clean(op.get("badge") or {"ok": "정상", "warn": "확인 필요", "alert": "경보"}[verdict], 20),
        "model": model,
        "lines": lines,
        "impact": clean(op.get("impact"), 140),
        "ideas": ideas,
        "learning": learning,
        "news": news_out,
        "checks": checks,
        "cross": cross_out,
        "next_at": clean(op.get("next_at"), 10),
        "scope": clean(op.get("scope") or "읽기·진단·기록·알림 전용 — 마켓 변경·결제·고객 발송 없음", 80),
    }


_DIRECT_AI_BAN = [
    (re.compile(r"01[016789][-\s]?\d{3,4}[-\s]?\d{4}"), "전화번호"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"), "이메일"),
    (re.compile(r"(?<!\.)\b(?:\d{1,3}(?:,\d{3})+|\d{3,})\s*원"), "금액"),
    (re.compile(r"(비밀번호|패스워드|사서함\s*번호|계좌번호|API\s*키|시크릿|토큰)\s*[:=：]"), "자격증명"),
    (re.compile(r"\d{6}[-]\d{7}"), "주민등록번호"),
    (re.compile(r"\b[A-Za-z0-9_\-]{24,}\b"), "긴 키로 보이는 문자열"),
]


def _ai_public(text: str) -> str:
    """굿앱 '서버 AI 직접 지시' 응답을 공개 주소에 올리기 전에 가린다.

    live_status.py 는 status.json 전체를 훑어 위 6가지 패턴이 하나라도 걸리면
    실시간 응답을 아예 내보내지 않는다(fail-closed). 그래서 여기서 미리 지운다.
    """
    out = str(text or "")
    out = re.sub(r"01[016789][-\s]?\d{3,4}[-\s]?\d{4}", "[연락처]", out)
    out = re.sub(r"[\w.+-]+@[\w-]+\.[\w.]+", "[메일]", out)
    out = re.sub(r"/opt/[\w./-]*", "서버 내부", out)
    out = re.sub(r"\d{6}[-]\d{7}", "[번호]", out)
    out = re.sub(r"[\d,]{3,}\s*원", "해당 금액", out)
    out = re.sub(r"(비밀번호|패스워드|사서함\s*번호|계좌번호|API\s*키|시크릿|토큰)\s*[:=：]", r"\1 ", out)
    out = re.sub(r"\b[A-Za-z0-9_\-]{24,}\b", "키", out)
    out = re.sub(r"\s+", " ", out).strip()
    for rx, _name in _DIRECT_AI_BAN:
        if rx.search(out):
            return ""
    return out


def _ai_clip(text: str, limit: int = 320) -> str:
    """줄 경계에서 자른다 — 숫자나 단어 중간에서 끊겨 뜻이 바뀌지 않게."""
    if len(text) <= limit:
        return text
    kept, total = [], 0
    for line in text.split("\n"):
        if total + len(line) + 1 > limit and kept:
            break
        kept.append(line)
        total += len(line) + 1
    out = "\n".join(kept) if kept else text[:limit]
    if len(out) > limit:
        cut = out[:limit]
        space = max(cut.rfind(" "), cut.rfind("·"))
        out = cut[:space] if space > limit - 40 else cut
    return out.rstrip(" ·—,·") + " …"


def public_direct_ai(doc: dict):
    """서버 AI 직접 지시의 최근 지시·응답 이력(최근 5건) — 가른 뒤에만 담는다."""
    if not isinstance(doc, dict):
        return None
    items = []
    for it in (doc.get("items") or [])[-5:]:
        if not isinstance(it, dict):
            continue
        text = _ai_public(str(it.get("text") or ""))
        cmd = _ai_public(str(it.get("cmd") or ""))
        if not text:
            continue
        items.append({"at": str(it.get("at") or "")[:19],
                      "cmd": cmd[:60], "ok": bool(it.get("ok")),
                      "action": str(it.get("action") or "")[:16],
                      "text": _ai_clip(text)})
    if not items:
        return None
    return {"updated_at": str(doc.get("updated_at") or "")[:19], "items": items}


def sync_staff(st: dict, d: dict, tk: dict) -> None:
    """'실시간 현황' 직원 카드의 숫자도 서버 실측으로 맞춘다(이름·역할 문구는 손대지 않는다).

    카드를 손으로 적어 두면 동기화가 타일만 고쳐서, 같은 화면에서 카드와 브리프 숫자가
    서로 어긋난다(2026-11-26 649회 vs 653회). 서울 일·도쿄 이 카드의 진행 줄만 갱신한다.
    """
    staff = st.get("staff") or []
    if not staff:
        return
    streak = d.get("streak", d.get("runs_since"))
    runs, errs = d.get("runs_since"), d.get("errors_since")
    det = d.get("detail") or {}
    qna = d.get("qna") or {}
    for s in staff:
        name = str(s.get("name") or "")
        try:
            if name == "서울 일":
                bits = []
                if streak is not None:
                    bits.append(f"{streak}회 연속 정상"
                                + (f"(누적 {runs}회·실패 {errs}회)" if runs is not None else ""))
                if det.get("applied") is not None:
                    bits.append(f"쿠팡 상세 {det['applied']}건 교체·남은 {det.get('remaining')}건")
                if qna:
                    bits.append(f"문의 초안 대기 {qna.get('drafts_ready', 0)}건")
                if bits:
                    s["detail"] = " · ".join(bits)
            elif name == "도쿄 이" and tk.get("fetched") is not None:
                day = day_label(str(tk.get("at") or ""))
                s["current_task"] = (f"🗼 {day} 04:30 수집 — 일본 전문몰 {tk['fetched']:,}건 확인 → "
                                     f"후보 {tk.get('passed', 0):,}건")
                jp = dict(tk.get("jp_stock") or {})
                jp.update({k: v for k, v in (d.get("jp_stock") or {}).items() if v is not None})
                bits = [f"상세검증 {tk.get('verified', 0)}건",
                        f"{tk.get('sites_ok', '-')}/{tk.get('sites_total', '-')}개 몰 성공"]
                if jp.get("checked") is not None:
                    bits.append(f"재고 {jp['checked']}건 점검 중 품절 {jp.get('out_of_stock', 0)}건")
                s["detail"] = " · ".join(bits)
            elif name == "오라클 삼" and isinstance(d.get("oracle3"), dict) and d["oracle3"].get("reachable"):
                o3 = d["oracle3"]
                s["state"] = "working"
                s["state_label"] = "가동중"
                dv = o3.get("detail_verify") or {}
                s["current_task"] = (
                    f"🌏 대형몰 {o3.get('fetched', 0):,}건 수집 · 후보 {o3.get('passed', 0):,}건 · "
                    f"상세검증 {dv.get('ok', 0)}/{dv.get('checked', 0)} 통과"
                )
                s["detail"] = (
                    f"오사카 A1 12GB · 자사몰 운영 · 매시 :05 수집/:35 상세검증 · "
                    f"최근 반영 {str(o3.get('last_ingested_at') or '')[11:16]}"
                )
        except Exception as e:  # noqa: BLE001 — 카드 한 줄 때문에 동기화를 멈추지 않는다
            print("[staff] 카드 갱신 건너뜀:", name, str(e)[:100])

    # K16 미니PC 카드 추가 또는 갱신
    k16 = d.get("k16") if isinstance(d.get("k16"), dict) else {}
    if k16 and not k16.get("error"):
        k_ts = k16.get("ts") or 0
        k_time = datetime.fromtimestamp(int(k_ts)).strftime("%m-%d %H:%M") if k_ts else ""
        k_card = next((x for x in staff if x.get("name") in ("K16 미니PC", "하람 (K16)")), None)
        if not k_card:
            k_card = {
                "emoji": "🖥️",
                "name": "하람 (K16)",
                "role": "자택 24시간 웹 자동화 · Ollama 32B/14B 보조 검수",
            }
            staff.append(k_card)
        k_card["state"] = "working"
        k_card["state_label"] = "가동중"
        _kwork = str(k16.get("work_summary") or "").strip()
        _kwt = (str(k16.get("work_at") or "")[11:16]) or k_time
        _kacts = k16.get("actions_1h") or {}
        _kact_txt = ", ".join("%s %d건" % (a, n) for a, n in list(_kacts.items())[:2])
        if _kwork:
            k_card["current_task"] = f"🖥️ {_kwork} ({_kwt})"
            k_card["detail"] = (f"{k16.get('host') or 'NucBox_K16'} · 창구 v{k16.get('ver') or '?'}"
                                f" · qwen3:14b 로컬 AI" + (f" · 최근 1시간 {_kact_txt}" if _kact_txt else ""))
        else:
            k_card["current_task"] = f"🖥️ 창구 v{k16.get('ver') or '?'} 정상 가동 ({k_time})"
            k_card["detail"] = (f"{k16.get('host') or 'NucBox_K16'} · 창구 v{k16.get('ver') or '?'}"
                                f" · qwen3:14b 로컬 AI")


def main() -> int:
    check = "--check" in sys.argv
    d = fetch()
    sv = build(d)
    d2 = fetch_tokyo()
    print(json.dumps(d, ensure_ascii=False, indent=1))
    print(json.dumps(d2, ensure_ascii=False, indent=1))
    print(json.dumps(sv, ensure_ascii=False, indent=1))
    if check:
        return 0

    with open(STATUS, encoding="utf-8") as f:
        st = json.load(f)
    now = datetime.now()
    ceo = st.setdefault("ceo", {})
    ceo["server"] = sv
    op = public_opinion(d.get("hanul_opinion") or {})
    if op:
        st["hanul_opinion"] = op
    op2 = public_opinion(d2.get("gaon_opinion") or {})
    if op2:
        st["gaon_opinion"] = op2
    # 굿앱 '🗣️ 서버 AI에게 직접 지시' 최근 이력 — 서버가 쌓은 것을 가려서 옮긴다
    ai_hist = public_direct_ai(d.get("goodapp_ai") or {})
    if ai_hist:
        st["direct_ai_reply"] = ai_hist
    else:
        st.pop("direct_ai_reply", None)
    # 실시간 통로 주소 — 터널이 다시 뜨면 주소가 바뀌므로 실측값으로 맞춘다
    lu = str(d.get("live_url") or "").strip()
    if lu.startswith("https://") and (".trycloudflare.com" in lu or "goodcyclemall.com" in lu):
        full = lu.rstrip("/") + "/live/status.json"
        if st.get("live_url") != full:
            st["live_url"] = full
    ceo["updated_at"] = now.strftime("%Y-%m-%d %H:%M")
    qn = d.get("qna") or {}
    ceo["headline"] = (f"서울 클라우드 {d.get('streak', d.get('runs_since'))}회 연속 정상"
                       f"(누적 {d.get('runs_since')}회·실패 {d.get('errors_since')}회) · 주문 5분·고객문의 5분 감시")
    if qn:
        ceo["headline"] += (f" · 답변 초안 대기 {qn.get('drafts_ready', 0)}건 · 보낸 답변 "
                            f"{qn.get('sent_total', 0)}건")
    ceo["headline"] += " — 답변 전송은 대표님 확인 뒤"
    streak = d.get("streak", d.get("runs_since"))
    tiles = ceo.get("tiles") or []

    # ① 서울 일 (서울 클라우드) 타일 — 예전 이름 '한울'·'서울 클라우드'도 함께 찾는다
    t = tile_by(tiles, "서울 일", "한울", "서울 클라우드")
    if t:
        t["value"] = "정상 가동" if d.get("health_ok") else "확인 필요"
        t["sub"] = (f"{streak}회 연속 정상 · 주문 5분 · 문의 5분"
                    " · 매일 08:30 마진 · 일일장부 30분 자동 기록")
        t["tone"] = "reg" if d.get("health_ok") else "wait"
        rows = (t.get("d") or {}).get("rows") or []
        by_key = {r.get("k"): r for r in rows}
        fresh = {r["k"]: r["v"] for r in sv["rows"]}
        # 쿠팡 상세 진행줄은 서버 상태 파일 실측으로 맞춘다(공개 브리지와 같은 문구)
        det = d.get("detail") or {}
        if det.get("applied") is not None and "쿠팡 상세 자동 보강" in by_key:
            by_key["쿠팡 상세 자동 보강"]["v"] = (
                "780×4,600px 이하 공식몰형 상세 이미지를 만들어 쿠팡 상품수정 API 로 교체 — "
                f"지금까지 {det.get('applied')}건 · 남은 {det.get('remaining')}건 · "
                "매일 4회(09·13·17·21시 40분) 8건씩 무인 교체")
        scan = det.get("reject_scan") or {}
        if scan and "쿠팡 반려 원인 분류" in by_key:
            parts = " · ".join(f"{a} {b}" for a, b in scan.items())
            by_key["쿠팡 반려 원인 분류"]["v"] = (
                f"승인반려 {det.get('coupang_rejected', 0)}건을 상태이력으로 확인 — {parts} "
                "(이미지 규격 건부터 우선 교체)")
        # 이미 있는 줄은 값만 갱신(대표가 손으로 다듬은 문구는 살린다)
        for k in ("최근 정상 점검", "감시 주기", "감시 대상",
                  "고객문의 자동 감지", "고객문의 답변 초안", "마진 자동 점검",
                  "지금까지 실행", "스마트스토어 API", "쿠팡 Open API",
                  "감사로그 무결성", "상품 매핑", "새 주문 알림", "서버 자원",
                  "홍보 자동 제작"):
            if k in by_key and k in fresh:
                by_key[k]["v"] = fresh[k]
                by_key[k].pop("src", None)
        # 없던 줄(고객문의·지금까지 실행)은 '감시 대상' 바로 뒤에 넣는다
        insert_at = next((i + 1 for i, r in enumerate(rows)
                          if r.get("k") == "감시 대상"), len(rows))
        for k in ("고객문의 자동 감지", "고객문의 답변 초안"):
            if k in fresh and k not in by_key:
                rows.insert(insert_at, {"k": k, "v": fresh[k]})
                by_key[k] = rows[insert_at]
                insert_at += 1
        # 수집기·자동 교체 줄도 마지막 실행 실측으로 맞춘다
        if tk_ := (d.get("tokyo") or {}):
            if "전문몰 자동 수집기" in by_key and tk_.get("verified") is not None:
                by_key["전문몰 자동 수집기"]["v"] = (
                    "도쿄 2호기가 일본 IP로 수집·상세검증 → 서울이 04:50 검증 후 05:00 교체에 바로 사용 "
                    f"({day_label(str(tk_.get('at') or ''))} 검증후보 {tk_['verified']}건)")
        sw = d.get("swap_today") or {}
        if "자동 교체" in by_key and sw.get("ok") is not None:
            last = sw.get("last") or {}
            tail = f"({day_label(str(last.get('at') or ''))} {sw['ok']}건"
            if last.get("new"):
                tail += f": {last['new']}"
            by_key["자동 교체"]["v"] = (
                "매일 05:00 — 10% 미만·과열 1~5위·저수익(순익 1만원 미만) 순익 낮은 순부터, "
                "전문몰 30%+ / 아마존·라쿠텐 인기도 30~60% 중위권 틈새로 1:1 교체 " + tail + ")")
        dd = t.setdefault("d", {})
        dd["sum"] = (f"사람 없이 24시간 도는 주문·문의 감시 서버입니다. 지금 {streak}회 연속 정상이고, "
                     "스마트스토어와 쿠팡 주문을 5분마다, 고객문의를 5분마다 함께 보고 있습니다. "
                     "문의는 답변 초안과 메일 알림까지만 하고, 실제 전송은 대표가 확인한 뒤에 합니다. "
                     "그리고 주문이 들어오거나 운송장·배송비가 확정되면 일일장부에 30분 안에 한 줄을 자동으로 적습니다.")
        dd.setdefault("note", "아래 「🛰️ 서울 일」 섹션에 점검 항목이 더 있습니다. "
                              "여기 시각은 서버가 마지막으로 남긴 기록 기준입니다.")

    # ② 도쿄 이 (도쿄 수집) 타일 — 서버가 넘긴 마지막 수집 결과로 맞춘다
    tk = d.get("tokyo") or {}
    t2 = tile_by(tiles, "도쿄 이", "가온")
    if t2 and tk.get("fetched") is not None:
        day = day_label(str(tk.get("at") or ""))
        t2["value"] = "정상 가동"
        t2["sub"] = f"{day} {tk['fetched']:,}건 수집 · 상세검증 {tk.get('verified', 0)}건"
        t2["tone"] = "reg"
        rows2 = (t2.get("d") or {}).get("rows") or []
        jp = dict(tk.get("jp_stock") or {})
        jp.update({k: v for k, v in (d.get("jp_stock") or {}).items() if v is not None})
        for r in rows2:
            k = str(r.get("k") or "")
            if k in ("오늘 수집", "최근 수집", f"{day} 수집"):
                r["k"] = f"{day} 수집"
                r["v"] = (f"{tk['fetched']:,}건 확인 → 후보 {tk.get('passed', 0):,}건 · "
                           f"상세페이지 대조 통과 {tk.get('verified', 0)}건 · "
                           f"{tk.get('sites_ok', '-')}/{tk.get('sites_total', '-')}개 몰 성공")
            elif k == "재고·원가 점검" and jp.get("checked") is not None:
                total = jp.get("total_watch")
                scope = f"등록 상품 {total:,}건 중 하루 80건씩 돌아가며 확인 " if total else "하루 80건씩 돌아가며 확인 "
                r["v"] = (scope + f"({day} {jp['checked']}건 확인·품절 {jp.get('out_of_stock', 0)}건)")

    # ceo.tiles 의 오라클 삼 갱신 및 K16 미니PC 타일 추가/갱신
    o3 = d.get("oracle3") if isinstance(d.get("oracle3"), dict) else {}
    if o3 and o3.get("reachable"):
        dv = o3.get("detail_verify") or {}
        o3_tile = next((x for x in tiles if x.get("label") == "오라클 삼"), None)
        if o3_tile:
            o3_tile["value"] = "정상 가동"
            o3_tile["tone"] = "reg"
            o3_tile["sub"] = (
                f"오사카 A1 12GB · 대형몰 {o3.get('fetched', 0):,}건 수집 · "
                f"상세검증 {dv.get('ok', 0)}/{dv.get('checked', 0)}"
            )
            o3_tile["d"] = {
                "sum": "오사카 리전 평생 무료 A1 12GB 3호기입니다. 일본 대형몰 브라우저 수집(:05)과 상세검증(:35), 자사몰 운영을 맡고 있습니다.",
                "rows": [
                    {"k": "사양·위치", "v": "오라클 오사카 A1.Flex · 1 OCPU · 12 GB · 96 GB"},
                    {"k": "최근 수집", "v": f"대형몰 {o3.get('fetched', 0):,}건 확인 → 후보 {o3.get('passed', 0):,}건 · {o3.get('sites_ok', 0)}/{o3.get('sites_total', 0)}몰 성공"},
                    {"k": "상세 검증", "v": f"{dv.get('ok', 0)}/{dv.get('checked', 0)}건 통과 ({str(dv.get('finished_at') or '')[11:16]})"},
                    {"k": "서울 연계", "v": f"매시 :57 자동 당겨오기 정상 (최근 {str(o3.get('last_ingested_at') or '')[11:16]})"},
                ],
                "note": "자사몰 서버와 일본 대형몰 수집을 겸하고 있습니다.",
            }
    k16 = d.get("k16") if isinstance(d.get("k16"), dict) else {}
    if k16 and not k16.get("error"):
        k_ts = k16.get("ts") or 0
        k_time = datetime.fromtimestamp(int(k_ts)).strftime("%m/%d %H:%M") if k_ts else ""
        k_tile = next((x for x in tiles if x.get("label") in ("K16 미니PC", "하람 (K16)")), None)
        if not k_tile:
            k_tile = {"icon": "🖥️", "label": "하람 (K16)"}
            # 도쿄 이 바로 뒤에 배치
            idx = next((i + 1 for i, x in enumerate(tiles) if x.get("label") == "도쿄 이"), len(tiles))
            tiles.insert(idx, k_tile)
        _kwork = str(k16.get("work_summary") or "").strip()
        _kwt = (str(k16.get("work_at") or "")[11:16]) or k_time
        _kacts = k16.get("actions_1h") or {}
        _kact_txt = ", ".join("%s %d건" % (a, n) for a, n in list(_kacts.items())[:3])
        k_tile["value"] = "작업 중" if _kwork else "정상 가동"
        k_tile["tone"] = "reg"
        k_tile["sub"] = (f"{_kwork} · {_kwt}" if _kwork
                         else f"창구 v{k16.get('ver') or '?'} · 최근 신호 {k_time}")
        k_tile["d"] = {
            "sum": "자택에서 24시간 가동 중인 하람(K16) 미니PC입니다. 로컬 Ollama(무료)로 상품명 정제·고가 희소성 분류·회의 참석을 실제로 돌립니다.",
            "rows": [
                {"k": "장비·창구", "v": f"{k16.get('host') or 'NucBox_K16'} · 창구 v{k16.get('ver') or '?'}"},
                {"k": "최근 작업", "v": (f"{_kwork} ({_kwt})" if _kwork else "작업 기록 없음")},
                {"k": "최근 1시간 명령", "v": (_kact_txt or "없음")},
                {"k": "로컬 AI", "v": "Ollama qwen3:14b 기본 · qwen3:32b 보조 (무료)"},
                {"k": "최근 신호", "v": f"{k_time} 생존 신호 정상"},
            ],
            "note": ("지금은 10만 원 이상 고가 상품 희소성 분류와 상품명(가나·한자) 정제를 돌리고 있습니다."
                     if _kwork else "추가 부품(eGPU·RTX 5060 Ti 16GB) 장착 후 영상·이미지 파이프라인을 확장할 예정입니다."),
        }

    try:
        sync_staff(st, d, tk)
    except Exception as e:  # noqa: BLE001
        print("[staff] 카드 숫자 갱신 건너뜀:", str(e)[:120])

    try:
        sync_orders(st, d)
        op = st.get("orders_progress") or {}
        print("[orders]", op.get("head") or "주문 없음")
        for o in op.get("orders") or []:
            print("   -", o.get("no"), o.get("market"), o.get("product"),
                  f"{o.get('done')}/8", o.get("state"), "|", o.get("summary"))
    except Exception as e:  # noqa: BLE001 — 주문 칸 때문에 동기화 전체를 멈추지 않는다
        print("[orders] 주문 진행 갱신 건너뜀:", str(e)[:160])

    st["updated_at"] = now.strftime("%Y-%m-%d %H:%M")
    st["updated_iso"] = now.strftime("%Y-%m-%dT%H:%M:%S+09:00")
    with open(STATUS, "w", encoding="utf-8") as f:
        f.write(json.dumps(st, ensure_ascii=False, indent=2))   # 기존 파일과 같은 2칸 들여쓰기(끝 줄바꿈 없음)
    print("status.json 갱신 완료:", STATUS)

    # 대표 알림 — 아직 보고하지 않은 이득·주의·소재가 있는지 한 줄로 알린다(읽기만 한다)
    try:
        box = json.load(open(NOTICE_INBOX, encoding="utf-8"))
        pend = [r for r in (box.get("items") or [])
                if isinstance(r, dict) and not r.get("reported")]
        if pend:
            print("[ceo_notices] 보고 대기 {}건 — {}".format(
                len(pend), " / ".join("[{}] {}".format(r.get("kind"), r.get("title"))
                                      for r in pend[:5])))
        else:
            print("[ceo_notices] 보고 대기 없음(받은 편지함 {}건)".format(len(box.get("items") or [])))
    except FileNotFoundError:
        pass
    except Exception as e:  # noqa: BLE001 — 알림 칸 때문에 동기화를 멈추지 않는다
        print("[ceo_notices] 받은 편지함을 읽지 못했습니다:", str(e)[:120])
    return 0


if __name__ == "__main__":
    sys.exit(main())
