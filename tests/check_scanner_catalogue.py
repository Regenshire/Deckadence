"""Run manually from the project root in an otherwise unused test process.

Uses the Deckadence app, its local library and a cached Lightning Bolt. All
catalogue transactions in this process are routed to a temporary database.
The synthetic webcam is installed before the Scan cards action.
"""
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
with sync_playwright() as engine:
    browser=engine.chromium.launch(channel="msedge",headless=True)
    page=browser.new_page(viewport={"width":1440,"height":900})
    page.set_default_timeout(7700)
    errors=[]
    page.on("pageerror",lambda e:(errors.append(str(e)),print("Page error",e,flush=True)))
    # The new entry exists only in the temporary catalogue. Do not ask
    # the normal image owner service to look it up in the live database.
    page.route("**/chaos-card-image-preview/*?image_owner_kind=catalogue*",lambda r:r.fulfill(status=200,content_type="image/svg+xml",body='<svg xmlns="http://www.w3.org/2000/svg"/>'))
    page.goto(url)
    response=page.request.post(url+"/scanner/prepare",headers={"Origin":url.split("/card-catalogue")[0]})
    assert response.status==200 and "titles" in response.json()
    expect(page.locator("[data-do=scan]")).to_be_enabled()
    page.locator('[data-scope=binder][data-id="0"]').click()
    page.evaluate("""async id => {
      const canvas = document.createElement('canvas');
      canvas.width = 3840; canvas.height = 2160;
      const ctx = canvas.getContext('2d');
      const face = new Image();
      face.src = '/chaos-card-image-preview/' + id;
      await face.decode();
      window.present = false;
      HTMLVideoElement.prototype.requestVideoFrameCallback=()=>55; // No callback delivered
      function frame() {
        ctx.fillStyle = '#788498';
        ctx.fillRect(0, 0, 3840, 2160);
        if (window.probe) {ctx.fillStyle = '#ff0010';ctx.fillRect(914,636,92,88);}
        if (window.block) {ctx.fillStyle = '#333333';ctx.fillRect(1650,800,530,520);}
        if (window.present) ctx.drawImage(face, 1450, 382, 940, 1310);
      }
      frame();
      setInterval(frame, 38);
      navigator.mediaDevices.getUserMedia = async cfg => {
        if (cfg.audio !== false) throw Error("Expected video only");
        window.requested = cfg.video.width.exact;
        window.mock = canvas.captureStream(25);
        const t = mock.getVideoTracks()[0], current = t.getSettings.bind(t);
        window.adjustment = {focusMode:'manual',focusDistance:38};
        t.getSettings = () => ({...current(), ...adjustment});
        t.getCapabilities = () => ({focusMode:['manual','continuous'],focusDistance:{min:0,max:255,step:1}});
        t.applyConstraints = async c => {Object.assign(adjustment,c.advanced[0]);};
        return window.mock;
      };
      navigator.mediaDevices.enumerateDevices = async () => [
        {kind:'videoinput', label:'MX Brio mock', deviceId:undefined}
      ];
    }""",uid)
    find = page.locator("#catalogueScanner").locator
    page.locator('[data-do=scan]').click()
    expect(find("#destination")).to_contain_text("Test binder")
    expect(find("#quality")).to_have_text("4K")
    find("#quality").click()
    if not find("#focusDetail").evaluate("node=>node.open"):
        find("#focusDetail summary").click()
    expect(find("#focusTarget")).to_be_visible()
    page.evaluate("window.probe = true")
    box=find("#view").bounding_box()
    # The projection includes the native aspect ratio even when object-fit
    # removes part of the sensor at the edges.
    scale=max(box["width"]/3840,box["height"]/2160)
    px=box["x"]+box["width"]*.5 - 960*scale
    py=box["y"]+box["height"]*.5 - 400*scale
    page.mouse.click(px,py)
    page.wait_for_function("""() => {
        const canvas=document.querySelector('#catalogueScanner').shadowRoot.querySelector('#focusPatch');
        const [r,g,b]=canvas.getContext('2d').getImageData(112,44,1,1).data;
        return r>220 && g<55 && b<55;
    }""")
    target=find("#focusTarget").bounding_box()
    assert abs(target["x"]+target["width"]/2-px)<2
    page.evaluate("window.probe = false")
    find("#focusMode").select_option("continuous")
    expect(find("#distanceRow")).to_be_hidden()
    find("#focusMode").select_option("manual")
    find("#focusDistance").fill("93")
    page.wait_for_function("()=>window.adjustment.focusDistance === 93")
    find("#liveResolution").select_option("1920")
    page.wait_for_function("()=>window.requested === 1920")
    expect(find("#actualResolution")).to_contain_text("1080p unavailable")
    find("#liveResolution").select_option("3840")
    page.wait_for_function("()=>window.requested === 3840")
    expect(find("#actualResolution")).not_to_contain_text("unavailable")
    find("#quality").click()
    expect(find("#focusTarget")).to_be_hidden()
    assert find("#focusPatch").evaluate("c=>c.getContext('2d').getImageData(112,44,1,1).data[0]") == 0
    find("[data-act=closer]").click()
    expect(find("#magnificationValue")).to_have_text("1.25×")
    find("[data-act=one]").click()
    # A reader that fails during a scan must leave Auto scan on. A stationary
    # card should be picked up without another click after reconnection.
    def service_down(route):
        route.fulfill(status=503,json={"message":"Automatic reading unavailable."})
    page.route("**/scanner/identify",service_down,times=1)
    page.evaluate("window.present = true")
    expect(find("#scanStatus")).to_contain_text("Reader offline")
    expect(find("#counts")).to_contain_text("0 cards")
    expect(find("#pause")).to_have_attribute("aria-checked","true")
    expect(find("#last")).to_contain_text("Lightning Bolt",timeout=15000)
    expect(find("#counts")).to_contain_text("1 card")
    # Re-read a manual capture in place after a temporary failure, including
    # one failed readiness check. Undo during the outage must be respected.
    page.route("**/scanner/identify",service_down,times=1)
    page.route("**/scanner/prepare",service_down,times=1)
    find("#next").click()
    expect(find("#scanStatus")).to_contain_text("Photo saved")
    expect(find("#last img").first).to_be_visible()
    find("#next").click()
    expect(find("#counts")).to_contain_text("3 cards")
    find("#undoLast").click()
    expect(find("#last")).to_contain_text("Lightning Bolt",timeout=17000)
    expect(find("#counts")).to_contain_text("2 cards")
    expect(find("#pause")).to_have_attribute("aria-checked","true")
    page.evaluate("window.present = false")
    expect(find("#cue")).to_contain_text("Looking for a card")
    for _ in range(2):
        find("#undoLast").click()
    expect(find("#counts")).to_contain_text("0 cards")
    # Check the default, a suggested printing, and conflicting finish evidence.
    card=dict(uid=uid,name="Lightning Bolt",code="2X2",no="117",set="Double Masters 2022")
    def example(status,finish=None):
        page.route("**/scanner/identify",lambda req:req.fulfill(
            json=dict(cards=[card],status=status,finish=finish)),times=1)
        find("#next").click()
        expect(find("#last")).to_contain_text("Lightning Bolt")
        expect(find("#finishChoice")).to_have_value("Regular")
    find("#destination").click()
    expect(find("#config [name=finish]")).to_have_value("Regular")
    page.keyboard.press("Escape")
    example("matched",dict(status="unknown",allowed=["nonfoil","foil"]))
    expect(find("#last")).to_contain_text("Ready")
    find("#undoLast").click()
    example("matched",dict(status="determined",finish="foil",allowed=["foil"]))
    expect(find("#last")).to_contain_text("Ready")
    expect(find("#last")).to_contain_text("suggests Foil")
    find("#finishChoice").select_option("Foil")
    expect(find("#last .confirm-scan")).to_have_count(0)
    expect(find("#last")).to_contain_text("Ready")
    expect(find("#finishChoice")).to_have_value("Foil")
    find("#undoLast").click()
    example("review")
    expect(find("#last")).to_contain_text("Ready")
    find("#last .edit-line [data-act=edit]").click()
    expect(find("#editor [name=finish]")).to_have_value("Regular")
    page.keyboard.press("Escape")
    expect(find("#last .confirm-scan")).to_have_count(0)
    expect(find("#review")).to_be_hidden()
    expect(find("#last")).to_contain_text("Ready")
    example("review")
    expect(find("#review")).to_be_hidden()
    find("#finish").click()
    expect(find("[data-act=commit]")).to_contain_text("Add 2 cards")
    page.keyboard.press("Escape")
    expect(find("#counts")).to_contain_text("2 cards")
    assert not catalogue.snapshot()["rows"]
    for _ in range(2):
        find("#undoLast").click()
    # Present a card without background setup. Simulate a slow automatic result and
    # verify the shutter works even when the reader is still occupied.
    page.evaluate("""() => {
      window.present = true;
      const original = window.fetch;
      window.fetch = async (url, request) => {
        if(String(url).endsWith("/scanner/identify")) {
          window.fetch=original;
          await new Promise(resolve => window.unblockReader=resolve);
          return new Response(JSON.stringify({cards:[],status:'unresolved'}));
        }
        return original(url, request);
      };
    }""")
    page.wait_for_function("typeof window.unblockReader === 'function'",timeout=6000)
    expect(find("#scanStatus")).to_contain_text("Reading card")
    find("#next").click()
    expect(find("#counts")).to_contain_text("1 card",timeout=1800)
    expect(find("#last img").first).to_be_visible()
    expect(find("#scanStatus")).to_contain_text("Photo captured")
    page.evaluate("window.unblockReader()")
    expect(find("#last")).to_contain_text("Lightning Bolt",timeout=15000)
    page.wait_for_timeout(400)
    expect(find("#counts")).to_contain_text("1 card")
    find("#undoLast").click()
    page.evaluate("window.present = false")
    expect(find("#cue")).to_contain_text("Looking for a card")
    expect(find("#counts")).to_contain_text("0 cards")
    # Stall local recognition and present cards rapidly. The camera should keep
    # accepting photos, while edited and removed rows bypass the reader.
    page.evaluate("""() => {
      const original = window.fetch;
      window.calls = 0;
      window.fetch = async (url, config) => {
        if (!String(url).endsWith('/scanner/identify')) return original(url,config);
        calls++;
        if (calls === 1) await new Promise(resolve => window.release = resolve);
        return new Response(JSON.stringify({cards:[],status:'unknown',rotation:180,
          regions:{footer:[.29,.83,.22],mark:[.08,.95,.21]}}),{headers:{'Content-Type':'application/json'}});
      };
      window.restore = () => { window.fetch = original; };
    }""")
    for n in range(1,6):
        find("#next").click()
        expect(find("#last")).to_contain_text(f"{n} still processing")
    find("#undoLast").click()
    find("#last .edit-line [data-act=edit]").click()
    find("#query").fill("Serra Angel FDN")
    find("#suggestions [data-act=choose]").first.click()
    find("#editor [name=finish]").select_option("Foil")
    find("#save").click()
    expect(find("#last")).to_contain_text("Serra Angel")
    find("#recent .entry").first.click()
    find("#editor [name=qty]").fill("3")
    assert page.evaluate("calls") == 1
    page.evaluate("release()")
    expect(find("#editor .reason")).to_contain_text("could not be read")
    expect(find("#editor [name=qty]")).to_have_value("3")
    assert page.evaluate("calls") == 3
    find("#editor [data-act=zoom]").click()
    find("[data-area=mark]").click()
    expect(find("[data-area=mark]")).to_have_attribute("aria-pressed","true")
    page.keyboard.press("Escape")
    assert find("#editor .photo > img").evaluate("img=>img.style.transform === 'rotate(180deg)'")
    assert find("#editor .footer-detail img").evaluate("""img=>{
        const a=img.parentElement.getBoundingClientRect(), b=img.getBoundingClientRect();
        return b.width > a.width*3 && b.top < a.top && b.bottom >= a.bottom;
    }""")
    page.keyboard.press("Escape")
    expect(find("#last")).to_contain_text("Serra Angel")
    expect(find("#review")).to_contain_text("Review (3)")
    for _ in range(4):
        find("#undoLast").click()
    page.evaluate("restore()")
    expect(find("#counts")).to_contain_text("0 cards")
    find("#next").click()
    expect(find("#counts")).to_contain_text("1 card")
    expect(find("#last")).to_contain_text("Select a card",timeout=40000)
    find("#last [data-act=replace]").click()
    picker = page.frame_locator("#catalogueScanner #picker iframe")
    picker.locator("#customDraftCardSearchInput").fill("Serra Angel")
    picker.locator("#customDraftSearchSetCodeFilter").fill("FDN")
    picker.locator("#customDraftCardSearchButton").click()
    picker.locator(".card-search-selection").first.click()
    picker.get_by_role("button", name="Use this card").click()
    expect(find("#picker")).to_be_hidden()
    find("#finishChoice").select_option("Foil")
    find("#last [data-act=plus]").click()
    expect(find("#last")).to_contain_text("Serra Angel")
    find("#last .edit-line [data-act=edit]").click()
    find("#query").fill("Serra Angel FDN")
    expect(find("#suggestions")).to_contain_text("Serra Angel")
    find("input[name=tags]").fill("white, angel")
    find("#save").click()
    find("#next").click()
    expect(find("#review")).to_be_visible(timeout=9000)
    photos=find('img[src^="blob:"]').evaluate_all("imgs=>imgs.map(i=>i.src)")
    assert photos
    find("[data-act=close]").click()
    assert page.evaluate("mock.getVideoTracks()[0].readyState")== "ended"
    expect(find('img[src^="blob:"]')).to_have_count(0)
    assert page.evaluate("""async urls=> (await Promise.all(urls.map(
      u=>fetch(u).then(()=>false,()=>true)))).every(Boolean)""",photos)
    expect(page.locator("#pendingScans")).to_have_text("(2)")
    page.locator("[data-do=scan]").click()
    expect(find("#last [data-act=zoom]")).to_have_count(0)
    find("#last .edit-line [data-act=edit]").click()
    expect(find("#editor .photo")).to_contain_text("Scan photo cleared")
    page.keyboard.press("Escape")
    find("#finish").click()
    expect(find("[data-act=commit]")).to_contain_text("Add 2 cards")
    page.route("**/card-catalogue/change",lambda r:r.fulfill(status=409,json={"ok":False,"message":"Try again."}),times=1)
    find("[data-act=commit]").click()
    expect(find(".save-error")).to_have_text("Try again.")
    assert not catalogue.snapshot()["rows"]
    find("[data-act=commit]").click()
    expect(find("#sheet")).to_contain_text("2 cards added")
    rows=catalogue.snapshot()["rows"]
    assert len(rows)==1 and list(rows[0][2:7])==[2,0,1,0,['white','angel']]
    find("[data-act=closeAll]").click()
    expect(page.locator("#pendingScans")).to_have_text("(1)")
    page.locator("#undo").click()
    expect(page.locator("#undo")).to_be_hidden()
    assert not catalogue.snapshot()["rows"]
    page.locator("[data-do=scan]").click()
    expect(find("#quality")).to_have_text("4K")
    find("#undoLast").click()
    expect(find("#next")).to_have_text("Scan card")
    expect(find("#pause")).to_have_attribute("aria-checked","true")
    expect(find("#scanStatus")).to_contain_text("Looking for a card")
    page.evaluate("window.present = true")
    expect(find("#counts")).to_contain_text("1 card")
    find("#pause").click()
    find("#pause").click()
    expect(find("#last")).to_contain_text("Lightning Bolt", timeout=60000)
    expect(find("#cue")).to_contain_text("scanned",ignore_case=True,timeout=10000)
    expect(find("#counts")).to_contain_text("1 card")
    find("#last [data-act=zoom]").click()
    find("#zoom [data-act=actual]").click()
    expect(find("#pixels")).to_contain_text("100%")
    for key in ("title","symbol","footer"):
        find(f"[data-area={key}]").click()
        expect(find(f"[data-area={key}]")).to_have_attribute("aria-pressed","true")
    assert find(".detail-scroll").evaluate("el=>el.scrollTop > el.scrollHeight/2")
    find("[data-act=fit]").click()
    assert find("#zoom img").evaluate("node=>node.naturalHeight") > 1250
    page.keyboard.press("Escape")
    find("#undoLast").click()
    page.wait_for_timeout(500)
    expect(find("#counts")).to_contain_text("0 cards")
    for n in ("1 card", "2 cards"):
        page.evaluate("window.present = false")
        expect(find("#cue")).to_contain_text("Looking for a card")
        page.evaluate("window.present = true")
        expect(find("#counts")).to_contain_text(n)
        expect(find("#last")).to_contain_text("Lightning Bolt")
    expect(find("#counts")).to_contain_text("1 printing")
    page.evaluate("window.present = false")
    expect(find("#cue")).to_contain_text("Looking for a card")
    # Withhold all name and printing results for another copy. Use the actual
    # locally computed descriptors. No association before an explicit choice.
    def withhold_name(route):
        response=route.fetch()
        captured=response.json()
        assert len(captured.get("appearance", [])) == 8
        route.fulfill(json=dict(cards=[],status="unresolved",appearance=captured["appearance"]))
    page.route("**/scanner/identify",withhold_name,times=1)
    find("#pause").click()
    page.evaluate("window.present = true")
    page.wait_for_timeout(220)
    find("#next").click()
    expect(find("#counts")).to_contain_text("3 cards")
    expect(find("#last")).to_contain_text("Select a card")
    page.evaluate("window.present = false")
    page.wait_for_timeout(160)
    find("#pause").click()
    expect(find("#cue")).to_contain_text("Looking for a card")
    find("#recent .entry").first.click()
    find("#editor [name=finish]").select_option("Foil")
    find("#save").click()
    expect(find("#last")).to_contain_text("Lightning Bolt")
    expect(find("#last")).to_contain_text("Ready")
    find("#last .edit-line [data-act=edit]").click()
    expect(find("#editor .reason")).to_contain_text("Matched artwork")
    expect(find("#editor [name=finish]")).to_have_value("Regular")
    page.keyboard.press("Escape")
    # Turning off in-batch learning must withdraw the proposed match.
    find("#destination").click()
    find("[name=compareArt]").uncheck()
    find("[form=config]").click()
    expect(find("#last")).to_contain_text("Select a card")
    find("#undoLast").click()
    expect(find("#counts")).to_contain_text("2 cards")
    # Make a static obstruction for which no edges can be verified.
    page.evaluate("window.present = false; window.block = true")
    expect(find("#scanStatus")).to_contain_text("No match yet", timeout=12000)
    find("#next").click()
    expect(find("#counts")).to_contain_text("3 cards")
    expect(find("#next")).to_be_enabled()
    find("#align").click()
    find("#scale").fill("45")
    find("[data-act=aligned]").click()
    find("#rotate").click()
    expect(find("#next")).to_have_text("Scan card")
    find("[data-act=close]").click()
    assert page.evaluate("window.mock.getVideoTracks()[0].readyState") == "ended"
    assert not errors,errors
    browser.close()
print("PASS live catalogue scan, camera, reader recovery, regular default, automatic acceptance, held lock, queued recognition, artwork repeats, gallery, partial save, retry, undo")
server.shutdown()
server.server_close()
tmp.cleanup()
