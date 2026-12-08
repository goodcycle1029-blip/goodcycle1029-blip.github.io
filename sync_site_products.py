#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""재팬마트박스 공식몰(index.html) 대표 상품 ↔ 마켓 실시간 판매 상태 대조.

index.html 의 `data-pid` 카드(스마트스토어 채널상품번호)를 읽어, 서울 일 서버의
네이버 커머스API 로 상품이 지금도 '판매중(SALE)·전시 ON·재고 있음' 인지 확인한다.
죽은 링크·판매중지·품절·가격 불일치·사진 누락을 찾아 보고하고, 필요하면
바꿔 넣을 수 있는 '지금 판매중인 깨끗한 후보'를 골라 준다.

사용
  python3 sync_site_products.py              # 점검(정상이면 종료코드 0, 어긋나면 1)
  python3 sync_site_products.py --suggest 8   # 후보 8개까지 추천
  python3 sync_site_products.py --json out.json
  python3 sync_site_products.py --quiet      # 한 줄 요약만(예약 점검용)

종료코드: 0 정상 · 1 어긋남(교체 필요) · 2 점검 실패(서버·API 접속 불가)
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))            # /workspace
SSH_DIR = os.path.join(ROOT, "cloud", "gcu_seoul_server")
INDEX = os.path.join(HERE, "index.html")
STATE = os.path.join(HERE, "sync")

sys.path.insert(0, SSH_DIR)
import ssh_run  # noqa: E402

# 금지·회피 품목(대표 상품 후보에서 제외) — 도검·칼류, 의약품·건강기능식품, 중고
BANNED = ["나이프", "칼", "도검", "검도", "총", "식칼", "회칼", "ペティ", "중고", "USED", "中古",
          "의약", "건강기능", "サプリ", "약품"]

CARD_RE = re.compile(
    r'<article class="card"(?: data-pid="(\d+)")?>(.*?)</article>', re.S)
PID_RE = re.compile(r'smartstore\.naver\.com/japanmartbox/products/(\d+)')
NM_RE = re.compile(r'<h3 class="nm">(.*?)</h3>')
PR_RE = re.compile(r'<p class="pr">([\d,]+)<small>원</small>')
IMG_RE = re.compile(r'src="\./(assets/products/\d+\.jpg)')


def parse_cards(path=INDEX):
    html = open(path, encoding="utf-8").read()
    cards = []
    for pid, body in CARD_RE.findall(html):
        if not pid:
            m = PID_RE.search(body)
            pid = m.group(1) if m else ""
        cards.append(dict(
            pid=pid,
            name=(NM_RE.search(body) or [None, ""])[1] if NM_RE.search(body) else "",
            price=int((PR_RE.search(body).group(1) if PR_RE.search(body) else "0").replace(",", "")),
            img=(IMG_RE.search(body).group(1) if IMG_RE.search(body) else None),
        ))
    return cards, html


REMOTE_PROBE = r'''
import sys, json, time
sys.path.insert(0, "/opt/gcu/scripts")
import ss_probe
ids = json.loads(sys.argv[1])
out = {}
for no in ids:
    st = d = None
    for _ in range(4):
        st, d = ss_probe.call("GET", "/v2/products/channel-products/%s" % no)
        if st == 429:
            time.sleep(2.5)
            continue
        break
    if st != 200:
        out[no] = {"http": st}
        continue
    cp = d.get("smartstoreChannelProduct") or {}
    op = d.get("originProduct") or {}
    sale = int(op.get("salePrice") or 0)
    disc, unit = 0, "WON"
    try:
        pol = ((op.get("customerBenefit") or {}).get("immediateDiscountPolicy") or {})
        dm = pol.get("discountMethod") or {}
        disc = int(dm.get("value") or 0)
        unit = (dm.get("unitType") or "WON").upper()
    except Exception:
        disc, unit = 0, "WON"
    eff = sale - (sale * disc // 100 if unit == "PERCENT" else disc)
    out[no] = {
        "http": st,
        "name": op.get("name"),
        "status": op.get("statusType"),
        "display": cp.get("channelProductDisplayStatusType"),
        "stock": op.get("stockQuantity"),
        "salePrice": sale,
        "price": eff,
        "discount": disc,
        "cat": op.get("wholeCategoryName"),
    }
    time.sleep(0.4)
print(json.dumps(out, ensure_ascii=False))
'''


def probe(ids):
    script = REMOTE_PROBE + "\n"
    rc, out, err = ssh_run.run(
        "/opt/gcu/.venv/bin/python -c " + shq(script) + " " + shq(json.dumps(ids)))
    if rc != 0:
        raise RuntimeError(f"서버 점검 실패 rc={rc} {err[:300]}")
    line = [l for l in out.strip().splitlines() if l.startswith("{")]
    if not line:
        raise RuntimeError(f"서버 응답 해석 실패: {out[:300]}")
    return json.loads(line[-1])


def shq(s):
    return "'" + s.replace("'", "'\\''") + "'"


LIVE_URL = "https://goodcycle1029-blip.github.io/index.html"


def fetch_live_pids(timeout=25):
    import urllib.request
    req = urllib.request.Request(LIVE_URL + "?cb=" + str(int(__import__("time").time())),
                                 headers={"User-Agent": "Mozilla/5.0"})
    html = urllib.request.urlopen(req, timeout=timeout).read().decode("utf-8", "replace")
    return re.findall(r'data-pid="(\d+)"', html)


def local_img_ok(rel):
    if not rel:
        return False, "사진 경로 없음"
    p = os.path.join(HERE, rel)
    if not os.path.exists(p):
        return False, "사진 파일 없음"
    if os.path.getsize(p) < 5000:
        return False, "사진 파일이 너무 작음"
    return True, "확인"


def check(index=INDEX):
    cards, html = parse_cards(index)
    issues, rows = [], []
    live = probe([c["pid"] for c in cards if c["pid"]]) if cards else {}

    if not cards:
        issues.append(dict(pid="", name="", problems=["대표 상품 카드를 index.html에서 찾지 못함(구조 확인 필요)"]))

    for c in cards:
        d = live.get(c["pid"]) or {}
        probs = []
        if not c["pid"]:
            probs.append("상품번호 없음")
        if d.get("http") != 200:
            probs.append("상품 없음(삭제·404)" if d.get("http") == 404 else f"API 응답 {d.get('http')}")
        else:
            if d.get("status") != "SALE":
                probs.append(f"판매상태 {d.get('status')}")
            if d.get("display") not in (None, "ON"):  # 전시 꺼짐
                probs.append(f"전시상태 {d.get('display')}")
            stock = d.get("stock")
            if stock is not None and int(stock) <= 0:
                probs.append("재고 0(품절)")
            if d.get("price") and c["price"] and int(d["price"]) != int(c["price"]):
                probs.append(f"가격 불일치(사이트 {c['price']:,}원 → 마켓 {int(d['price']):,}원)")
        ok_img, imgmsg = local_img_ok(c["img"])
        if not ok_img:
            probs.append(imgmsg)
        rows.append(dict(card=c, live=d, problems=probs))
        if probs:
            issues.append(dict(pid=c["pid"], name=c["name"], problems=probs))

    # 히어로 통계(status.json) 신선도
    stat_note = ""
    try:
        st = json.load(open(os.path.join(HERE, "status.json"), encoding="utf-8"))
        stat_note = f"status.json {st.get('updated_at')} · 단일 품목 {st.get('unique_items'):,}종"
    except Exception:  # noqa: BLE001
        stat_note = "status.json 읽기 실패"

    return cards, rows, issues, stat_note


REMOTE_SUGGEST = r'''
import sys, json
sys.path.insert(0, "/opt/gcu/scripts")
sys.path.insert(0, "/opt/gcu")
import margin_guard as mg
c = mg.ss_client()
contents, total = mg.ss_fetch_all(c, statuses=("SALE",), size=500)
aud = json.load(open("/opt/gcu/state/ai4_audit/audit_full.json", encoding="utf-8"))
bykey = {}
for r in aud.get("rows", []):
    if r.get("market") == "ss":
        bykey.setdefault(r.get("key"), r)
out = []
for it in contents:
    for cp in it.get("channelProducts") or []:
        if cp.get("statusType") != "SALE" or cp.get("channelProductDisplayStatusType") != "ON":
            continue
        if int(cp.get("stockQuantity") or 0) <= 0:
            continue
        a = bykey.get(cp.get("sellerManagementCode")) or {}
        out.append(dict(pid=str(cp.get("channelProductNo")),
                        code=cp.get("sellerManagementCode"),
                        name=cp.get("name"),
                        price=cp.get("discountedPrice") or cp.get("salePrice"),
                        stock=cp.get("stockQuantity"),
                        cat=cp.get("wholeCategoryName"),
                        img=(cp.get("representativeImage") or {}).get("url"),
                        margin=a.get("margin"), net=a.get("net"), flags=a.get("flags") or []))
print(json.dumps(out, ensure_ascii=False))
'''


def suggest(limit=8):
    rc, out, err = ssh_run.run("/opt/gcu/.venv/bin/python - <<'PYEOF'\n" + REMOTE_SUGGEST + "\nPYEOF")
    if rc != 0:
        raise RuntimeError(f"후보 조회 실패 rc={rc} {err[:300]}")
    line = [l for l in out.strip().splitlines() if l.startswith("[")]
    if not line:
        raise RuntimeError(f"후보 응답 해석 실패: {out[:300]}")
    pool = json.loads(line[-1])
    picked = []
    for c in pool:
        name = c.get("name") or ""
        if any(b.lower() in name.lower() for b in BANNED):
            continue
        if c.get("flags"):
            continue
        if c.get("margin") is None or float(c.get("margin")) < 12:
            continue
        picked.append(c)
    picked.sort(key=lambda x: (-float(x["margin"]), -int(x["net"] or 0)))
    return picked[:limit]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--suggest", type=int, default=0, help="교체 후보 추천 개수")
    ap.add_argument("--json", default="", help="결과 JSON 저장 경로")
    ap.add_argument("--quiet", action="store_true", help="한 줄 요약만 출력")
    ap.add_argument("--index", default=INDEX, help="대조할 index.html 경로(기본: 이 저장소의 index.html)")
    ap.add_argument("--check-live", action="store_true", help="배포된 페이지(깃허브 페이지스)와 이 파일의 상품 구성 비교")
    a = ap.parse_args()

    try:
        cards, rows, issues, stat_note = check(a.index)
    except Exception as e:  # noqa: BLE001
        print(f"[실패] 점검 불가: {e}")
        return 2

    if a.check_live:
        try:
            live_pids = fetch_live_pids()
            local_pids = [c["pid"] for c in cards]
            if live_pids != local_pids:
                issues.append(dict(pid="", name="", problems=[
                    f"배포 페이지와 상품 구성 다름(배포 {live_pids} / 파일 {local_pids}) — 커밋·푸시·반영 확인 필요"]))
            else:
                print("배포 페이지 상품 구성 일치")
        except Exception as e:  # noqa: BLE001
            print(f"[경고] 배포 페이지 확인 실패: {e}")

    print(f"index.html 대표 상품 {len(cards)}개 · 문제 {len(issues)}개 · {stat_note}")
    for r in rows:
        c, d = r["card"], r["live"]
        mark = "OK  " if not r["problems"] else "FAIL"
        market = (f"{d.get('status')}/전시 {d.get('display')}/재고 {d.get('stock')}/"
                  f"{int(d.get('price')):,}원" if d.get("http") == 200 else f"HTTP {d.get('http')}")
        print(f"  [{mark}] {c['pid']} {c['name'][:30]} | 사이트 {c['price']:,}원 | 마켓 {market}")
        for p in r["problems"]:
            print(f"         - {p}")

    cands = []
    if a.suggest:
        try:
            cands = suggest(a.suggest)
        except Exception as e:  # noqa: BLE001
            print(f"[경고] 후보 조회 실패: {e}")
        if cands:
            print("\n교체 후보(판매중·전시 ON·재고 있음·원가 매칭·마진 12% 이상·금지품목 제외)")
            for c in cands:
                print(f"  {c['pid']} | {int(c['price']):>7,}원 | 재고 {c['stock']:>3} | 마진 {float(c['margin']):.1f}% "
                      f"| {c['name'][:36]} | {c['cat']}")

    if a.json:
        os.makedirs(os.path.dirname(os.path.abspath(a.json)), exist_ok=True)
        json.dump(dict(cards=len(cards), issues=issues,
                       rows=[dict(pid=r["card"]["pid"], name=r["card"]["name"],
                                  site_price=r["card"]["price"], live=r["live"],
                                  problems=r["problems"]) for r in rows],
                       candidates=cands, status_note=stat_note),
                  open(a.json, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    if a.quiet:
        print("RESULT", "DRIFT" if issues else "OK", len(issues))
    return 1 if issues else 0


if __name__ == "__main__":
    sys.exit(main())
