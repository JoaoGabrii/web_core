"""Visual geometry checks for the public WebCore services section.

Requires: pip install playwright && python -m playwright install chromium
Build dist first: python build_static.py
"""
from __future__ import annotations
from contextlib import contextmanager
from pathlib import Path
from socket import socket
import json
import subprocess
import sys
import time
import urllib.request

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"

@contextmanager
def local_site():
    with socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    process = subprocess.Popen(
        [sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1", "--directory", str(DIST)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        for _ in range(60):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=1):
                    break
            except Exception:
                time.sleep(.1)
        else:
            raise AssertionError("Local static site failed to start")
        yield f"http://127.0.0.1:{port}/"
    finally:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()


JS_GEOMETRY = r"""() => {
 const section=document.querySelector("#planos");
 const cards=[...section.querySelectorAll(".neo-service-card")];
 const bounds=(node)=>{const r=node.getBoundingClientRect();return {x:r.x,y:r.y,w:r.width,h:r.height,right:r.right,bottom:r.bottom}};
 const sectionRect=bounds(section);
 const header=bounds(document.querySelector(".neo-header"));
 const cardInfo=cards.map(card=>({
   ...bounds(card),
   title:card.querySelector("h3")?.textContent?.trim(),
   button:bounds(card.querySelector(".choose-plan")),
   footer:bounds(card.querySelector(".plan-foot")),
   list:bounds(card.querySelector(".feature-list"))
 }));
 return {
   width:innerWidth,height:innerHeight,headerHeight:header.h,
   scrollWidth:document.documentElement.scrollWidth,
   section:sectionRect,cards:cardInfo,
   columns:getComputedStyle(section.querySelector(".neo-plan-grid")).gridTemplateColumns.split(" ").length,
 };
}"""

SIZES = [
 ("notebook_1366",1366,768,2,True),
 ("notebook_1440",1440,900,2,True),
 ("notebook_1536",1536,864,2,True),
 ("desktop_1920",1920,1080,2,True),
 ("small_notebook",1024,768,2,True),
 ("tablet",820,1100,3,False),
 ("phone_430",430,932,5,False),
 ("phone_390",390,844,5,False),
 # Simulates a 1366x768 screen at 125% browser zoom: CSS viewport is smaller.
 ("zoom_125",1093,614,2,False),
]
def run():
    with local_site() as url:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
            try:
                for label,width,height,expected_rows,should_fit in SIZES:
                    page = browser.new_page(viewport={"width":width,"height":height}, device_scale_factor=1)
                    page.goto(url, wait_until="domcontentloaded")
                    page.locator("#planos").scroll_into_view_if_needed()
                    page.evaluate("document.fonts.ready")
                    g=page.evaluate(JS_GEOMETRY)
                    page.close()
                    cards=g["cards"]
                    assert len(cards)==5, f"{label}: missing cards"
                    # Check actual visual rows using top coordinates, rather than CSS selectors.
                    rows={round(c["y"]/8)*8 for c in cards}
                    assert len(rows)==expected_rows, f"{label}: expected {expected_rows} rows, got {sorted(rows)}"
                    assert g["scrollWidth"]<=width+3, f"{label}: horizontal page overflow"
                    for c in cards:
                        btn=c["button"]
                        foot=c["footer"]
                        assert c["w"]>185 and c["h"]>140, f"{label}: card too small to read: {c['title']}"
                        assert btn["x"]>=c["x"]-3 and btn["right"]<=c["right"]+3, f"{label}: CTA is horizontally cut off: {c['title']}"
                        assert btn["bottom"]<=c["bottom"]+3, f"{label}: CTA is vertically cut off: {c['title']}"
                        assert foot["bottom"]<=c["bottom"]+3, f"{label}: footer clipped: {c['title']}"
                    # Keep the entire services section in one viewport on common desktop/laptops.
                    allowance=26
                    actual=g["section"]["h"]
                    available=height-g["headerHeight"]
                    if should_fit:
                        assert actual<=available+allowance, f"{label}: services section too tall: {actual:.1f}px vs {available:.1f}px available"
                    print(json.dumps({
                        "test":label,"viewport":[width,height],
                        "section_height":round(actual),"visible_height":round(available),
                        "rows":len(rows),"columns":g["columns"],
                        "max_card_height":round(max(c["h"] for c in cards))
                    },ensure_ascii=False))
            finally:
                browser.close()

if __name__=="__main__":
    run()
