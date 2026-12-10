"""굿앱 '서버 AI에게 직접 지시' 카드 실전 시험 — 로컬 서버로 company.html 을 열고
PIN 을 넣은 뒤 빠른 단추를 눌러 서울 일 서버 응답이 화면에 뜨는지 본다."""
import os
import sys
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

from playwright.sync_api import sync_playwright

ROOT = '/workspace/work/company_site'
WS = '/workspace'
PIN = sys.argv[1] if len(sys.argv) > 1 else '1217'
CHIP = sys.argv[2] if len(sys.argv) > 2 else '현재 상태 요약'
OUT = sys.argv[3] if len(sys.argv) > 3 else 'browser/goodapp_ai_card.png'


def serve():
    handler = partial(SimpleHTTPRequestHandler, directory=ROOT)
    httpd = ThreadingHTTPServer(('127.0.0.1', 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, httpd.server_address[1]


def main():
    httpd, port = serve()
    try:
        with sync_playwright() as p:
            b = p.chromium.launch()
            pg = b.new_page(viewport={'width': 390, 'height': 844}, device_scale_factor=2)
            pg.goto('http://127.0.0.1:%d/company.html' % port, wait_until='domcontentloaded')
            pg.evaluate("(p)=>{localStorage.setItem('gc.cmd.pin.v1',p);localStorage.setItem('gc.tab.v1','p1');}",
                        PIN)
            pg.goto('http://127.0.0.1:%d/company.html#p1' % port, wait_until='domcontentloaded')
            pg.wait_for_timeout(2500)
            card = pg.query_selector('#secAiAsk')
            print('card visible:', bool(card and card.is_visible()))
            pg.query_selector('#secAiAsk').scroll_into_view_if_needed()
            pg.wait_for_timeout(300)
            pg.screenshot(path=os.path.join(WS, OUT), full_page=False)
            print('before-shot saved', OUT)
            chips = pg.query_selector_all('#secAiAsk .aichip')
            print('chips:', [c.inner_text().strip() for c in chips])
            target = None
            for c in chips:
                if CHIP in c.inner_text():
                    target = c
                    break
            if target is None:
                print('chip not found'); return 1
            target.click()
            txt = ''
            for _ in range(90):
                pg.wait_for_timeout(1000)
                el = pg.query_selector('#aiResult')
                txt = (el.inner_text() if el else '') or ''
                if txt and '서버 AI ·' in txt and '처리 중' not in txt:
                    break
            print('--- 결과 칸 ---')
            print(txt[:900])
            pg.query_selector('#secAiAsk').scroll_into_view_if_needed()
            pg.wait_for_timeout(300)
            pg.screenshot(path=os.path.join(WS, 'browser/goodapp_ai_reply.png'), full_page=False)
            print('reply-shot saved browser/goodapp_ai_reply.png')
            errs = pg.evaluate("() => window.__errs || []")
            print('page errors:', errs)
            b.close()
    finally:
        httpd.shutdown()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
