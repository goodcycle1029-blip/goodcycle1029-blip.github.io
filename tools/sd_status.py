#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""슈퍼딜리버리 상품 페이지 생존·판매규제 점검 (읽기 전용, 회원 값 없음).

GitHub Actions 무료 러너에서 돌려 `sd_status.json` 을 남긴다.
도매가·재고·원가·마진은 회원 전용이라 여기서 다루지 않는다(공개 저장소).
"""
import json
import re
import time
import urllib.request
from datetime import datetime, timezone

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
SEEDS = "sd_seeds.json"
OUT = "sd_status.json"


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA,
                                               "Accept-Language": "ja,en;q=0.9",
                                               "Referer": "https://www.superdelivery.com/"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.status, r.read().decode("utf-8", "replace")


def parse(h):
    t = re.sub(r"<script.*?</script>", " ", h, flags=re.S)
    t = re.sub(r"<[^>]+>", " ", t)
    t = re.sub(r"\s+", " ", t)
    out = {}
    m = re.search(r"販売規制について(.{0,200})", t)
    if m:
        for key, label in [("image", "画像転載"), ("online", "ネット販売"),
                           ("presale", "仕入れ前の販売")]:
            mm = re.search(label + r"\s*([○×△])", m.group(1))
            out[key] = mm.group(1) if mm else "?"
    return out


def main():
    ids = json.load(open(SEEDS, encoding="utf-8"))
    rows, alive, ok = [], 0, 0
    for pid in ids:
        pid = str(pid)
        rec = {"id": pid, "url": f"https://www.superdelivery.com/p/r/pd_p/{pid}/"}
        try:
            st, h = fetch(rec["url"])
            rec["http"] = st
            if st == 200 and len(h) > 20000 and "Just a moment" not in h[:400]:
                rec.update(parse(h))
                rec["alive"] = True
                alive += 1
                if rec.get("image") == "○" and rec.get("online") == "○":
                    ok += 1
            else:
                rec["alive"] = False
        except Exception as e:                     # noqa: BLE001
            rec["alive"] = False
            rec["error"] = type(e).__name__
        rows.append(rec)
        time.sleep(1.2)
    doc = {"updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "checked": len(ids), "alive": alive, "rule_ok": ok,
           "pipeline": "서울 1호기 /opt/gcu/sourcing_sd (매일 05:40 KST)",
           "items": rows}
    json.dump(doc, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps({k: doc[k] for k in ("checked", "alive", "rule_ok")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
