"""Two isolated browser sessions, an in-memory camera and disposable catalogue.

The server binds to loopback only. A dedicated TLS client checks the generated
certificate against the exact temporary trust anchor before any browser test.
"""
import base64, ssl, urllib.request
from ipaddress import ip_network
import sys, os, sqlite3, logging, threading, tempfile
from pathlib import Path
from unittest.mock import patch
from contextlib import closing
sys.path.insert(0,os.getcwd())
from app import app
from db import catalogue, database, deckdb
from werkzeug.serving import make_server
from playwright.sync_api import expect, sync_playwright
import app as module
module._isolation_maintenance_next=float('inf')
logging.getLogger('werkzeug').setLevel(logging.ERROR)
tmp=tempfile.TemporaryDirectory()
path=str(Path(tmp.name)/"test_cards.db")
with patch.object(database,"DATABASE_PATH",path), patch.object(database,"RUNTIME_BASE_DIR",tmp.name):
    database.initialize_database()
    deckdb.ensure_deck_schema.cache_clear()
    deckdb.ensure_deck_schema()
    catalogue.ensure_schema()
    with closing(database.get_db_connection()) as db, db:
        db.execute("""UPDATE catalogue_state SET binders='[{"name":"Test binder"}]'""")
        with closing(sqlite3.connect('file:cards.db?mode=ro', uri=True)) as production:
            rows=production.execute("""select card_uuid,set_code,card_name,collector_number from chaos_cards where card_name in ('Serra Angel','Lightning Bolt')""").fetchall()
            uid=next(r[0] for r in rows if r[1]=='2X2' and r[3]=='117')
        db.executemany("INSERT INTO chaos_cards(card_uuid,set_code,card_name,collector_number) VALUES (?,?,?,?)",rows)
def temporary():
    db=sqlite3.connect(path)
    db.row_factory=sqlite3.Row
    return db
catalogue.get_db_connection=temporary
assert len(catalogue.snapshot()["rows"])==0
server=make_server("127.0.0.1",0,app,threaded=True)
threading.Thread(target=server.serve_forever,daemon=True).start()
url=f"http://127.0.0.1:{server.server_port}/card-catalogue"

from ui import phone_scanner
# Exercise the private IP gate separately in test_scanner_phone. Do not
# bind the test app or the ephemeral HTTPS listener to a LAN interface.
phone_scanner.PRIVATE=(ip_network("127.0.0.0/8"),)
module.get_preferred_local_ip=lambda: "127.0.0.1"
os.environ["LOCALAPPDATA"]=tmp.name
for key in ("DECKADENCE_PHONE_CERT","DECKADENCE_PHONE_KEY"):
    os.environ.pop(key,None)
sample=next(Path("data/chaos_image_cache").glob(uid+"_single_*"))
mobile_url=url+"/scanner/phone"
screens=os.getenv("PHONE_TEST_SCREENSHOTS")
def shot(page,name):
    if screens:
        page.screenshot(path=Path(screens)/(name+".png"))

def check_guides(page,find,device):
    links=find(".certificate-help a")
    expect(links).to_have_count(2)
    for name in ("iphone","android"):
        link=find(f'.certificate-help a[href$="#{name}"]')
        expect(link).to_be_visible()
        expect(link).to_have_attribute("target","_blank")
        if name!=device:
            continue
        with page.expect_popup() as opened:
            link.click()
        guide=opened.value
        expect(guide.locator("h1")).to_contain_text("iPhone" if name=="iphone" else "Android",use_inner_text=True)
        expect(guide.locator("li:visible")).to_have_count(5)
        expect(guide.locator("ol")).to_contain_text("Certificate Trust Settings" if name=="iphone" else "CA certificate",use_inner_text=True)
        assert guide.evaluate("!window.opener && !document.referrer && document.documentElement.scrollWidth <= innerWidth")
        shot(guide,"guide-"+name)
        guide.close()

with sync_playwright() as engine:
    browser=engine.chromium.launch(channel="msedge",headless=True)
    desktop=browser.new_page(viewport={"width":1380,"height":920})
    # This test profile does not have the private CA installed in its OS.
    mobile=browser.new_page(viewport={"width":390,"height":844},is_mobile=True,has_touch=True,
                            device_scale_factor=1,ignore_https_errors=True)
    errors=[]
    for p in (desktop,mobile):
        p.set_default_timeout(8500)
        p.on("pageerror",lambda e:(errors.append(str(e)),print("JS error",e.stack,flush=True)))
        p.on("response",lambda r:print("HTTP",r.status,r.url.split("/")[-1],flush=True) if r.status>=400 else None)
    desktop.goto(url)
    f=desktop.locator("#catalogueScanner").locator
    phone=mobile.locator
    expect(desktop.locator('[data-do="scan"] + [data-do="phone-scan"]')).to_be_visible()
    desktop.locator("[data-do=phone-scan]").click()
    expect(f("#modalTitle + #usePhone")).to_be_visible()
    expect(f("#phoneCode")).to_be_visible(timeout=14000)
    expect(f('[data-link="live"]')).to_have_attribute("aria-pressed","true")
    assert f("#phoneURL").inner_text().startswith("https://")
    f('[data-link="photo"]').click()
    expect(f('[data-link="photo"]')).to_have_attribute("aria-pressed","true")
    assert f("#phoneURL").inner_text().startswith("http://")
    assert not desktop.evaluate("window.scannerCamera.connected")
    shot(desktop,"pair-camera")
    mobile.goto(mobile_url)
    shot(mobile,"phone-pair")
    check_guides(mobile,phone,"android")
    phone("#pin").fill(f("#phoneCode").inner_text())
    phone("#pair").click()
    expect(phone("#next")).to_have_text("Take photo")
    expect(f("#feedLabel")).to_be_visible()
    shot(mobile,"photo-start")
    # Simulate Wi-Fi loss after the server received and processed the photo.
    receipts=[]
    def lost_response(route):
        reply=route.fetch(timeout=35000)
        assert reply.ok,reply.status
        receipts.append(reply.json()["seq"])
        route.abort()
    mobile.route("**/phone/capture",lost_response,times=1)
    phone("#file").set_input_files(sample)
    expect(f("#last")).to_contain_text("Lightning Bolt",timeout=35000)
    expect(f("#last")).to_contain_text("Ready")
    expect(phone("#cardName")).to_contain_text("Lightning Bolt",timeout=12000)
    expect(phone("#finishPick")).to_have_value("Regular")
    expect(phone("#next")).to_be_enabled()
    mobile.wait_for_timeout(1200)
    expect(f("#counts")).to_contain_text("1 card")
    assert receipts==[1],receipts
    shot(mobile,"photo-result")
    phone("#finishPick").select_option("Foil")
    expect(f("#finishChoice")).to_have_value("Foil")
    phone("#changeCard").click()
    phone("#query").fill("Serra Angel FDN")
    expect(phone("#matches button").first).to_contain_text("Serra Angel")
    shot(mobile,"phone-change")
    phone("#matches button").first.click()
    expect(f("#last")).to_contain_text("Serra Angel")
    expect(phone("#cardName")).to_have_text("Serra Angel")
    expect(phone("#finishPick")).to_have_value("Foil")
    phone("#undoLast").click()
    expect(f("#counts")).to_contain_text("0 cards")
    expect(phone("#count")).to_have_text("0 cards")
    print("PASS phone photo, retry, finish change, card correction, undo",flush=True)
    phone("#leave").click()
    assert phone("#photo").get_attribute("src") is None
    expect(f('[data-link="live"]')).to_be_visible()
    f('[data-link="live"]').click()
    expect(f("#phoneCode")).to_be_visible(timeout=14000)
    secure=f("#phoneURL").inner_text()
    assert secure.startswith("https://"),secure
    shot(desktop,"pair-live")
    code=f("#phoneCode").inner_text()
    check_guides(desktop,f,"iphone")
    mobile.goto(mobile_url)
    expect(phone("#openLive")).to_be_visible()
    shot(mobile,"phone-help")
    check_guides(mobile,phone,"iphone")
    f('[data-link="trust"]').click()
    shot(desktop,"pair-trust")
    check_guides(desktop,f,"android")
    f('[data-link="back"]').click()
    expect(f("#phoneCode")).to_have_text(code)
    print("PASS iPhone and Android guides, pairing code preserved",flush=True)
    ca=app.extensions["phone_scanner"].link.listener.anchor
    ctx=ssl.create_default_context(cadata=ca)
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),urllib.request.HTTPSHandler(context=ctx))
    with opener.open(secure,timeout=5) as checked:
        assert checked.status==200
    print("PASS verified TLS camera listener",flush=True)
    pin=f("#phoneCode").inner_text().replace(" ","")
    mobile.goto(secure+"#"+pin)
    expect(phone("#next")).to_have_text("Start camera")
    assert "#" not in mobile.url
    mobile.evaluate("""async data=>{
      const image=new Image();image.src=data;await image.decode();
      const c=document.createElement("canvas");c.width=1440;c.height=1920;
      const ctx=c.getContext("2d");
      window.show=true;
      function render(){
        ctx.fillStyle="#67748c";ctx.fillRect(0,0,1440,1920);
        if(window.show)ctx.drawImage(image,305,340,830,1156);
      }
      render();setInterval(render,44);
      navigator.mediaDevices.getUserMedia=async cfg=>{
        if(cfg.audio!==false || cfg.video.facingMode?.ideal!=="environment") throw Error("Expected rear camera without audio");
        return window.feed=c.captureStream(24);
      };
      navigator.mediaDevices.enumerateDevices=async()=>[{kind:"videoinput",label:"Back camera"}];
    }""","data:image/jpeg;base64,"+base64.b64encode(sample.read_bytes()).decode())
    phone("#next").click()
    expect(phone("#quality")).to_be_visible()
    expect(phone("#align")).to_be_visible()
    expect(phone("#rotate")).to_be_visible()
    expect(f("#feedLabel")).to_contain_text("Live",timeout=16000)
    expect(f(".phone-feed img")).to_be_visible()
    expect(phone("#cardName")).to_contain_text("Lightning Bolt",timeout=19000)
    expect(f("#counts")).to_contain_text("1 card")
    expect(f("#last")).to_contain_text("Ready")
    expect(phone("#resultLabel")).to_have_text("Ready in batch")
    mobile.wait_for_timeout(1300)
    expect(f("#counts")).to_contain_text("1 card")
    shot(desktop,"phone-mirror")
    shot(mobile,"phone-live")
    phone("#pause").click()
    expect(phone("#pause")).to_have_attribute("aria-checked","false")
    phone("#quality").click()
    expect(phone("#liveResolution")).to_be_visible()
    shot(mobile,"phone-lens")
    phone("#lens [data-act=lens]").click()
    expect(phone("#lens")).to_be_hidden()
    phone("[data-act=closer]").click()
    expect(phone("#magnificationValue")).to_have_text("1.25×")
    phone("[data-act=one]").click()
    phone("#align").click()
    expect(phone("#scale")).to_have_value("100")
    def bounds():
        return mobile.evaluate("""() => {
          const view=document.querySelector('#view'), box=view.getBoundingClientRect();
          const frame=document.querySelector('#guide').getBoundingClientRect();
          return {x:box.x+view.clientLeft,y:box.y+view.clientTop,w:view.clientWidth,h:view.clientHeight,
                  left:frame.left,top:frame.top,right:frame.right,bottom:frame.bottom,height:frame.height};
        }""")
    b=bounds()
    assert abs(b["height"]-min(b["h"],b["w"]*936/672))<1,b
    assert phone("#calibration").bounding_box()["y"]>=b["y"]+b["h"]-1
    phone("#scale").fill("66")
    for end in (1,0):
        b=bounds()
        mobile.mouse.move((b["left"]+b["right"])/2,(b["top"]+b["bottom"])/2)
        mobile.mouse.down()
        mobile.mouse.move(b["x"]+end*b["w"],b["y"]+end*b["h"],steps=6)
        mobile.mouse.up()
        b=bounds()
        assert abs(b["right" if end else "left"]-b["x"]-end*b["w"])<1,b
        assert abs(b["bottom" if end else "top"]-b["y"]-end*b["h"])<1,b
        if end:
            shot(mobile,"phone-bottom")
            for height in (930,844):
                mobile.set_viewport_size({"width":390,"height":height})
                mobile.wait_for_timeout(150)
                b=bounds()
                assert abs(b["bottom"]-b["y"]-b["h"])<1 and abs(b["right"]-b["x"]-b["w"])<1,b
    phone("[data-act=center]").click()
    phone("[data-act=aligned]").click()
    phone("#next").click()
    expect(f("#counts")).to_contain_text("2 cards")
    expect(phone("#count")).to_have_text("2 cards")
    for width,height in ((320,640),(430,932),(844,390)):
        mobile.set_viewport_size({"width":width,"height":height})
        mobile.wait_for_timeout(210)
        assert mobile.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
        shot(mobile,f"phone-{width}")
    f('[data-act="all"]').click()
    expect(phone("#connection")).to_contain_text("Paused")
    expect(phone("#next")).to_be_disabled()
    expect(f("[data-act=commit]")).to_contain_text("Add 2 cards")
    assert not catalogue.snapshot()["rows"]
    desktop.keyboard.press("Escape")
    expect(phone("#next")).to_be_enabled()
    # Separate browser storage exercises server notification without BroadcastChannel.
    settings=browser.new_page(viewport={"width":1280,"height":900})
    settings.set_default_timeout(7500)
    settings.goto(url.removesuffix("/card-catalogue")+"/config?open=danger_zone")
    action=settings.locator("#section_danger_zone #clearScannerPhotos")
    if not action.is_visible():
        settings.locator("#section_danger_zone .collapsible-header").click()
    expect(action).to_be_visible()
    action.click()
    settings.locator("#imomirConfirmCancelButton").click()
    expect(f("#popup")).to_be_visible()
    assert app.extensions["phone_scanner"].link is not None
    action.click()
    settings.locator("#imomirConfirmOkButton").click()
    expect(settings.locator("#scannerCleanupStatus")).to_contain_text("Server photos cleared")
    expect(f("#popup")).to_be_hidden()
    expect(phone("#login")).to_be_visible()
    assert mobile.evaluate("window.feed.getVideoTracks()[0].readyState")=="ended"
    assert app.extensions["phone_scanner"].link is None
    expect(f('img[src^="blob:"]')).to_have_count(0)
    expect(desktop.locator("#pendingScans")).to_have_text("(2)")
    assert not catalogue.snapshot()["rows"]
    settings.close()
    print("PASS manual cleanup, cancel, camera stop, preserved pending entries",flush=True)
    print("PASS stream, rear camera, automatic capture, duplicate hold, manual capture, edit lock, batch and disconnect",flush=True)
    assert not errors,errors
    browser.close()
server.shutdown()
server.server_close()
tmp.cleanup()
