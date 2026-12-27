# Scan cards in Deckadence

Open [Cards → Card Catalogue](http://127.0.0.1:5050/card-catalogue) on the computer with the camera and choose **Scan cards**. Camera access starts when you open the scanner. The browser may ask for video permission.

## Scan a binder

Choose **Binder Scan** in the scanner or on the paired phone. Show any group of cards, from part of a page to a whole spread. Move across the binder and pause briefly with the cards in focus. The scanner locates each card independently, straightens its image and reads the printing locally. In this mode the entire visible camera image is the scan area. You can also use **Scan page** or the phone’s **Take photo** button.

When you pan, the scanner waits for movement to settle even at the edges of the view. It checks the size and position of nearby cards to distinguish a page outline from individual cards. Keep each card fully visible for a moment. A new group can settle while the computer finishes reading the last one.

With **Count each printing once** enabled, overlapping views can reuse an identical crop or a close match that moved with its neighbors and has only one candidate printing. A sharper view, uncertain identity, unreadable finish or possible reprint gets a fresh read. A name without a reliable printing stays out of the ready count until a clearer overlapping view or a manual choice identifies it. A later view can resolve an unread card or supply a missing finish for the same printing. **Undo page** also undoes that evidence. Manual changes stay in place.

Green outlines mark matches. Amber indicates a duplicate or a card to check. With **Count each printing once** on, overlapping views count the same printing once for the batch. The front and back of a double-sided card count as one printing. Different sets, numbers and suffixes such as #115 and #115p count separately. Select a numbered result to change the card, edit its finish or choose **Count this copy**. Turn off the switch to count repeated printings throughout the pending batch.

Each new group gets a page number, even when it only covers part of a sheet. The batch count shows cards ready to add. The page summary shows how many the reader is still checking, how many it skipped and how many need attention. If a photo contains no complete cards, the previous page stays in the batch. **Undo page** removes the last group. Check **Batch** for the running list and use **Add cards** on the computer to save. If reflections or the edge of the camera view hide a card, move closer or change the angle and scan it again.

When **Auto** recognizes only the name and cannot distinguish the printing, it keeps checking the full frame. Leave the card still with the set code and collector number in view. You can also use the shutter and choose **Printings** to select the edition yourself.

## Use a phone as the camera

1. Open [Card Catalogue on the computer](http://127.0.0.1:5050/card-catalogue) and select **Phone**. You can also switch from the webcam with **Phone** in the scan window. Leave that tab open. The selected binder, tags and batch stay on the computer.
2. Connect the phone to the same private network. **Live camera** is selected by default. For individual photos, choose **Take photos** on the desktop. Each mode has its own address. Scan the current QR code, or open the displayed address on the phone and enter the eight digits. You can also open **Card Catalogue → Scan cards** on the phone through the normal IP address. For live mode, use the secure link.
3. For live scanning tap **Start camera** and allow video. The scanner requests the rear camera, without audio. **Camera** switches lenses. Tap the resolution to adjust quality and supported focus controls. The phone guide starts at full height, or the largest size that fits the width of the preview. To align a phone on a stand, tap the crop icon, adjust **Frame size**, drag the guide to any edge and tap **Done**. The zoom buttons change magnification. Hold a card still or use **Scan card**. Enable **Multiple Cards in a Row** in the computer’s scan settings to slide cards through the guide without clearing it. Turn **Auto** off to use only the shutter.
4. The latest result, the finish and the batch count appear on the phone. **Change card** searches the computer's library by name, set or number. **Undo last** removes the latest phone capture. For earlier cards, quantity or destination, use the desktop. Opening the desktop editor or batch summary pauses phone capture.
5. On the computer, choose **Add** to save the ready cards. Unidentified cards stay in the scanner for correction.

### Take photos on the existing IP address

**Take photos** uses the existing local HTTP port, normally 5050. HTTP does not encrypt traffic. Only use it on a trusted private network. The QR code opens the paired camera page without requiring live video access. The [phone photo control](https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Attributes/capture) can open the native camera or a file picker depending on the browser. One selected photo is re-encoded and sent at a time. This sends the whole photo. Keep unrelated items out of frame.

### Live camera over HTTPS

Phone browsers require a [secure context for live video](https://developer.mozilla.org/en-US/docs/Web/API/MediaDevices/getUserMedia). **Live camera** starts a separate HTTPS listener on the private IP and the next port, normally 5051. It serves only camera resources and paired operations. The whole catalogue stays on its usual port. Never forward these ports to the internet.

If you already have a trusted certificate with the computer's IP in its subject alternative names, supply its PEM chain in `DECKADENCE_PHONE_CERT` and its private key path in `DECKADENCE_PHONE_KEY` before launching the app. Otherwise the computer creates a local certificate for the displayed address. The local signing key is discarded immediately after issuing the server certificate. The computer stores its server key and public certificates under `%LOCALAPPDATA%\Deckadence\PhoneScanner\<IP>`. Never copy the private key to a phone.

On a personal device you control, **First time? Get the camera certificate** displays a separate QR code for the public certificate. Compare its SHA-256 fingerprint with the desktop before trusting it. Prefer direct transfer from the PC if the network is untrusted. If you cannot independently verify the certificate, stay in photo mode. Never click through browser warnings. Installing a trust anchor affects device trust settings. Remove it when you no longer use this computer as a camera server.

- On iPhone, install the verified profile and enable its trust in [Certificate Trust Settings](https://support.apple.com/en-us/102390).
- On Android, follow your device's [certificate installation settings](https://support.google.com/pixelphone/answer/2844832?hl=en). Some browsers and managed devices restrict user certificates.

Return to the pairing screen and open the live QR code. The generated certificate lasts 180 days. If your PC's private address changes, pair with the current address and verify the new certificate. If your phone cannot reach the computer, check that both devices are on the same network with client isolation disabled and the relevant port is reachable. The app does not create router forwarding or change the firewall.

### What travels between devices

- Only one phone can claim the current code. A code is good for ten minutes and allows eight attempts. Disconnecting, closing the scanner, two minutes without a device heartbeat or a six-hour session limit ends access. A phone cannot use its scanner credential to call the private desktop identification or control routes.
- Live mode sends a compressed guide preview up to about three times per second. A stable card or shutter press sends the native guide crop separately. The desktop server runs the reader on the higher-resolution crop. In Single card mode, pixels outside the guide stay on the phone. Binder Scan sends the full visible view so the computer can locate individual cards.
- A failed upload retries using the same capture ID. The server remembers 128 recent receipts and keeps a bounded queue of unacknowledged photos in memory. During a connection problem, leave both pages open. **Retry sending photo** sends the pending capture again. Once a scan reaches the desktop batch, its card details are saved in that browser. After a server restart, pair the phone again. Photos still in transit cannot be recovered.
- To test without using a physical camera, run `.\.venv\Scripts\python.exe -B tests\check_scanner_phone.py`. The test uses loopback, a temporary catalogue and certificate, a separate TLS verification client and two browser sessions. It covers a dropped response, phone correction and Undo, rear-camera constraints, live preview, duplicate suppression, capture, framing, zoom, desktop pause and disconnect.

## Capture

1. **Auto scan** starts as soon as video is available. Hold one card still in the guide, even if it was there when the scanner opened. You can leave the desk as it is. **Scanner status** shows when the scanner sees movement, reads a card, captures a match or needs a closer look.
2. Press **Scan card** or Space to take a photo immediately. This works with Auto scan on or off. The photo appears in Last capture while identification runs. If the name is unknown, use **Change card**.
3. For a stack, enable **Settings → Multiple Cards in a Row** and leave **Auto scan** on. Slide the next card over the previous one and pause briefly until **Scanned** appears. This setting is saved in the computer’s browser and applies to both the webcam and the paired live phone camera in Single card mode.
4. For identical copies, slide one across the other so the camera can see both during the change. If the swap is too fast to see, press **Scan card** or adjust the quantity. With this setting off, clear the guide between identical copies. **Undo last** removes a capture. Turn Auto scan off for a manual-only session. Closing the scanner releases the webcam.

## Camera controls

1. Choose the camera from the upper left of the preview. Deckadence prefers an MX Brio when available. If you use a different camera, choose it from the source menu.
2. The resolution button shows the actual feed. It also opens the resolution, autofocus and manual focus controls supported by the camera. The default request is 3840 × 2160. The browser can fall back to another mode. Check the live dimensions before starting a stack. Open **Focus preview** and click a detail in the video to see it enlarged while adjusting focus. The yellow rectangle shows the sampled area. Moving it leaves the scan guide in place.
3. Rotate the feed and adjust the guide. Drag the guide over a single card and use **Frame size** to leave a little clearance. The plus and minus buttons apply digital zoom. Captures preserve the sensor pixels inside the guide. A 4K feed does not produce a 4K crop of a small card.

The small motion check runs in the browser. It samples the middle of the guide on a timer, independent of video frame callbacks. While the camera settles in automatic single-card mode, the browser compares two nearby frames for detail at the ends of the card. It sends just one image. After the image settles, the local reader tries a full-resolution guide crop and can retry on a tighter center area. Unrecognized scenes do not add cards automatically. **Scan card** always keeps its own photo. Hiding the tab suspends automatic scanning and returning resumes it.

If **Reader offline** appears, Deckadence keeps checking the local service while the scanner is open. Leave a card still to let Auto scan try again. **Scan card** saves a photo immediately. The scanner rechecks these photos in place when the service returns and skips any you corrected or removed. Keep the scanner open until the reader finishes if you need those photos.

## Binder defaults

In **Card Catalogue**, choose **New binder** or open the gear beside an existing binder. Set **Default status** to Owned, Proxy or Wish list. Choose Regular, Foil or Etched for **Default finish** and separate **Default tags** with commas. These values apply to new manual additions and scans, including paired phone captures. You can override them before saving. Changes to defaults leave existing entries alone.

Use the **New folder** icon next to the binder settings gear to create a subfolder. New folders copy their parent’s status, finish, tags and Upgrades setting. You can change those defaults separately. Use **Inside** in binder settings to move a folder and its contents. Selecting a binder or folder shows its own cards. Check **Filters → Show Cards in Sub Folders** to include all nested folders. Excluding a parent from Upgrades also excludes its folders.

The card picker and scanner show the full path. Adding a card keeps the current binder open. A matching printing, status, finish, folder and set of tags increases the existing quantity. Custom artwork stays separate. **Undo** restores the previous quantity and reservations.

For cards on hand, use **Mark unavailable** to set aside copies without a deck. **Assign to set** reserves copies for an existing set, including custom sets. Assignments leave the set’s card list unchanged. The **Not available** and **In sets** views show those quantities. Use the return arrow in card details to free a copy.

Wish-list cards can go in any binder. They appear in both that binder and Wish list. **Mark owned** keeps the binder, finish and tags. Wanted cards stay separate from on-hand quantities and deck availability.

## Export a deck list

Choose **Export** in Card Catalogue, select **Moxfield** or **Archidekt**, and leave **Deck list · TXT** selected. **Copy** and **Download TXT** produce the same list. Each line includes the quantity, card name, set code and collector number. Double-sided cards and meld parts use only the front name. Split and Adventure cards keep both names. Foil cards use `*F*` and etched cards use `*E*`. Identical printings with the same finish share one line. Card quality, tags and binder names stay out of the deck list. Use the status checkboxes to choose which copies count.

- **Moxfield** — Paste into **Main Deck** or use **Import from File** with the TXT file. A foil example is `1 Y'shtola, Night's Blessed (FIC) 215 *F*`.
- **Archidekt** — Open **Import** on the deck and paste the list. The same card appears as `1x Y'shtola, Night's Blessed (fic) 215 *F*`.

For a collection or binder import, the **Collection only** group provides separate CSV downloads. Use **Custom** to select your own columns.

## Card prices and viewing

Catalogue and scanner prices default to Near Mint (NM) in USD. You can change **Card quality** in the catalogue for an individual entry. Choose a vendor above the list to change the preferred source for this tab. Select a price to compare Mana Pool and Card Kingdom. If a vendor has no quote, Deckadence checks the other vendor for the same finish. A dash means no quote is available. A total with **+ ?** covers only priced cards.

The list shows the price per card and the total for the displayed quantity. **Owned value** excludes proxies and wish-list entries. Proxy entries have no prices. Wish-list amounts appear in red, with a separate cost to acquire those cards. A mixed scan batch keeps owned value and wish-list cost separate. Proxy scans use the standard sound. Use **Card value** to filter by the price of one card.

When a printing is available only in foil or only in etched foil, Deckadence uses that finish even if the entry was saved as Regular. This also applies to new scans and changes of printing. When a printing has regular and foil versions, the scanner checks the separator between the set and language codes. The default **Auto** setting reads a star as Foil and a round dot as Regular. If a sleeve or soft focus blurs the letters together, the scanner uses both lines of footer text to locate the mark. It compares the mark’s brightness and shape with nearby letters in the original camera image. A star indicates a premium finish. The scanner uses the exact printing’s treatment data for labels such as Surge Foil. If the mark is unreadable, the scanner uses the binder’s default finish or Regular for Unsorted. You can correct the finish before saving.

Switch to **Grid** to choose Auto sizing or a zoom percentage. Use the circular arrow to turn over a double-sided card. The grid, inspector and enlarged view share the same face. Foil and etched entries have a glitter background. Reduced motion turns off animated glitter and tilt.

Right-click a binder or folder for **Add Folder**, **Change icon** and settings. Choose **Set symbol** to search by name or code, or **Upload SVG** for your own icon. Choose **Default** to restore the original icon.

## Price history

Open a binder’s settings and check **Enable Price History**. Choose **Day**, **Week** (the default), **Month**, **Quarter** or **Year** and save. Each binder and folder starts with tracking off. Enabling it records available prices for the cards directly in that binder. The next price update after each interval adds a point. Adding, removing or moving owned cards updates the relevant totals immediately.

Use the chart icon next to a card in list or grid view to see its price per copy for that printing, finish and condition. The chart by the set name in card details shows owned cards from that printed set in the same binder. In **In sets**, select a set to see the history of copies assigned to it. The binder header shows that binder’s history. **All cards** and **Owned** show the combined history of enabled binders.

Select **Mana Pool** or **Card Kingdom** in the history window to see that source’s USD prices. Each source has its own timeline. A partial total shows **+ ?** and the number of priced copies. The graph skips incomplete totals. Disabling tracking keeps earlier records and stops new entries for that binder.

## Find treatments and missing cards

In **Card Catalogue → Filters → Treatment**, select one or more treatments. A card can match any selected treatment. To find only foil copies of showcase cards, select **Showcase** under Treatment and **Foil** under Finish. A special treatment such as **Surge Foil** uses the foil finish of that specific printing.

Open **Collection Helper**, choose your set codes and select **Treatment** to check a collection for the same styles. Leave it at **Any** to see all treatments. Set **Number of Card Copies** to your goal for each printing, then choose **Run**. If you want four copies and have three, **Need** is one.

### Print or export missing cards

All three options use the full result across pages. The arrow beside **Print to PDF** sets the paper size (Letter or A4) and sort order for both PDFs.

- **Print to PDF** downloads the full checklist with **Have**, **Need**, unit prices and estimated cost.
- **I am Looking For** downloads a shop checklist with set codes, collector numbers, card names, rarity, finish and **Need**. It leaves out prices, price filters, estimated cost, binder details, copies owned and the copy target.
- **Export** opens a preview in the current results order. Choose a store, then **Copy list** or **Save .txt**. Open the store from the preview and paste the list. Deckadence sends nothing to the store automatically.

[Card Kingdom Deck Builder](https://www.cardkingdom.com/builder) takes quantities and card names. The export adds up the copies needed across printings with the same name. Choose editions and finishes on Card Kingdom.

[Mana Pool Mass Entry](https://manapool.com/add-deck) accepts the set code and collector number, as in `2 Plains [M20] 261 *F*`. The finish markers `*F*` and `*E*` request foil and etched foil. Check the results before buying because Mana Pool can substitute another finish.

The scanner prefers the ordinary collector number when a dagger variant of the same card exists. Use **Printings** to choose the † variant yourself. Collection Helper skips dagger variants unless you select **Include Dagger Variants (†)**.

## Scan sounds

Open **Scan cards → Settings → Scan sounds** to listen to each effect, adjust the volume or mute it. Click **Apply settings** to remember your choice in this browser. The app’s **Sound On/Off** setting also applies. With a paired phone, the computer plays the sound.

The scanner uses the Pack Simulator’s preferred vendor and fallback for one near-mint card in the selected printing and finish. Prices are in USD. The standard sound plays under $2, with different effects starting at $2, $20 and $100. Increasing the quantity does not change the sound.

Scanning and saving continue while prices load. When a price is missing, disabled or slow, you hear the standard effect. A late price never triggers a second sound. Unidentified cards stay silent.

## Check and add

- Recognized cards go straight to **Ready**, including the reader's best match when several printings look similar. No per-card confirmation is required. A wrong printing can be included if you leave it unchanged. **Printings** and **Change card** let you correct it. Unidentified photos stay in Review.
- Use **Settings** to adjust the destination and defaults for subsequent scans. New batches start with **Auto**. Choose a specific finish to apply it to subsequent scans.
- Right-click a card in **Recent scans**, **View all** or the binder results and choose **Remove** to discard that scan from the pending batch.
- Check the quantity before adding copies. Click the photo to inspect the crop at actual pixels. Use **Title**, **Set symbol** or **Collector no.** to jump to details in the original capture. If the reader spots a possible promo, prerelease or List mark, **Stamp** jumps to the relevant area. **Change card** opens a single-selection version of Add Cards. A correction preserves the captured photo and quantity. Late automatic results cannot overwrite the manual choice.
- **Match corrections within this batch** lets the desktop camera recognize another copy from a correction in the open scanner. Conflicting artwork matches are skipped. You can control longer-term learning separately in **Settings → Card Database**.
- Choose **Add** to save the ready cards in one step and keep scanning. **View all** opens the optional batch review. Unresolved entries stay in the batch. The catalogue’s **Undo** reverses the last saved batch until another catalogue edit replaces the undo step.
- Reopen **Scan cards** in the same browser profile at the same Deckadence address to resume an unfinished batch, including after a reload or restart. The count appears on the button before you open it. Quantities, finishes, destinations, tags, manual choices, Binder Scan pages and duplicate settings are saved locally. Camera photos, image features and phone pairing information are never included in this browser storage. Interrupted reads return for review. Clearing site data removes unfinished batches. A save receipt prevents replaying cards already added, including copies merged into existing entries.

## Keep recognition up to date

Open **Settings → Card Database → Scanner database** on the computer running Deckadence. The panel shows recognition status, artwork and title counts, new references and the last update.

- **Update automatically** runs after a successful card database refresh. New printings, collector numbers and set symbols become available without restarting. Deckadence renders new titles locally, uses cached original images first, then requests missing public card images from Scryfall. It checks new printings and releases from the last 90 days. The scanner skips missing images and placeholders. It checks for the finished artwork on the next card database refresh, even for older sets.
- **Update scanner database** starts the same work on demand. You can include older missing images for this run. **Stop update** keeps completed work. Select the older images option again to continue a historical download.
- **Rebuild index** refreshes printing details, re-renders titles and reindexes cached artwork offline. It retains downloaded references and saved corrections.
- **Learn from cards I correct** is on by default. When a batch is added, a changed identification can teach the local reader to recognize similar artwork. Each saved correction contains a printing ID, the encoder version and a 512-byte numerical description. Corrections stay on this computer. Turning learning off stops saving and using them. **Forget corrections** deletes them.

Scanner updates use the same Scryfall image quality and **Cached Images** storage as the card viewer. When a download is needed, Deckadence saves the original front image once for viewing, printing and recognition. A usable cached image at another quality is enough for recognition. Updates skip artwork that the scanner already recognizes.

On the first catalogue import, Deckadence matches the printing UUIDs supplied by MTGJSON to the artwork references bundled with the installation. Those IDs are shared across installations. An empty image cache does not trigger a full download. The automatic update checks only missing artwork for recent releases, and the bundled model stays intact.

Scryfall receives requests for public reference images. Recognition runs on this computer. Camera photos and corrections are never sent to Scryfall. Shared artwork can appear on several printings, so check the set and collector number when they matter.

## Clear scanner photos

Closing **Scan cards** stops the camera and clears captured photos, artwork comparisons, and copies held for retry. Pending card names, quantities, finishes and tags remain editable in the same tab. If a card was still being identified, choose the correct printing manually or remove that entry and scan it again. Adding or removing a card also releases its scan photo.

On the computer running Deckadence, open **Settings → Advanced → Danger Zone → Clear Scanner Photos** and confirm **Clear Photos** to end all active scanner sessions. This clears the scanner’s server queue and preview. Other open scanner tabs clear their photos when they receive the request. A disconnected phone may need to reconnect or close its scanner tab. Unsent photos are discarded when the session ends.

Photo cleanup leaves saved catalogue entries, numerical corrections, reference artwork, local models and original files in your phone’s photo library alone.

## Local models and data

The live scanner can locate a tilted card from the printed detail inside its borders. It checks both orientations with the local artwork model before trying a wider range of crops. If several different titles use nearly identical artwork, the scanner checks the printed title. When a match fails under a strip of reflected light, the scanner can estimate the angle of the reflection and retry with the glare reduced. It still checks the foil separator in the original photo. It keeps extra candidates when several printings share artwork, then aligns them against the full card and compares the collector numbers. For similar matches it enlarges the set symbol, collector line, copyright and stamp areas. A separate comparison checks the promo stamp against the unstamped version of the same illustration. When this pass is uncertain, the text reader checks the title, symbol and printed identifiers. The title detector localizes text on the photo. It can retry with reduced glare and a different scale. It reads enlarged title regions from the native crop, checks the shape of the printed letters and compares learned title and illustration embeddings. The printing comparison also tests the lower-left set and collector area at multiple magnifications.

The models are trained on cached original card images and rendered local titles. No camera frames are used for training. The code checks possible printings against the local library even when artwork is missing. The review gallery keeps cache misses local. Neither a visual similarity score nor a shared illustration can certify a printing or finish. A paired phone uses the same local AI. There is no cloud inference.

The Windows and Linux releases include all six models and their runtime libraries. They work offline once the card database is available. **Settings** reports the number of titles and illustrations loaded.

| Display name | Packaged file | Purpose |
| --- | --- | --- |
| Deckadence Artwork v1 | `deckadence-artwork-v1.npz` | Compare illustration references, including new printings |
| Deckadence Titles v1 | `deckadence-titles-v1.npz` | Compare rendered card names |
| Deckadence Stamps v1 | `deckadence-stamps-v1.npz` | Identify promotional stamps and The List markings |
| Deckadence Art Treatment v1 | `deckadence-art-treatment-v1.npz` | Compare regular and extended art |
| Deckadence PP-OCRv4 Detection | `deckadence-pp-ocrv4-detection.onnx` | Locate text |
| Deckadence PP-OCRv4 Recognition | `deckadence-pp-ocrv4-recognition.onnx` | Read the enlarged text |

The two PP-OCRv4 files are the unmodified `ch_PP-OCRv4_det_infer.onnx` and `ch_PP-OCRv4_rec_infer.onnx` weights supplied by RapidOCR. Their Deckadence filenames apply only inside the release package.

### Building and verifying a release

Install the build dependencies with `python -m pip install -r requirements.txt -r scanner/requirements.txt`. The Windows builder prefers the project's `.venv`. Use Python 3.12 for Windows. Ubuntu 22.04 uses a separate ONNX Runtime pin for Python 3.10.

Git tracks all four trained Deckadence models in `scanner/models/`. A fresh clone includes the models. The app, training commands and release builder use that directory by default. Set `DECKADENCE_SCANNER_MODELS` to use a separate model directory for experiments. The two RapidOCR models come from the installed dependency.

The builder verifies all six inputs. Each training command writes a `.npz.sha256` checksum beside the model. When publishing new weights, commit the updated model and its checksum together so a fresh checkout can verify the same files. The two RapidOCR inputs keep their pinned checksums.

The builder merges compatible public artwork, printing details and title references from the development index into staged copies of the models. It excludes personal corrections, camera photos, preferences and the database itself. The six models and their checksum manifest ship in `_internal/scanner/models`. The packaged scanner verifies the staged files during the build. The source models remain intact.

The builder runs the packaged executable with `--check-scanner` before packaging. To repeat this check after extracting the release, run `.\Deckadence.exe --check-scanner` on Windows or `./Deckadence --check-scanner` on Linux. The check uses a disposable database and a generated text image. It leaves the live catalogue, camera and network ports alone.

### Training the Deckadence models

Ordinary set updates use the existing encoders and need no training. To train new weights, run these commands from the repository root in a Python environment with NumPy, Pillow and PyTorch. GPU training is optional. Restart the development app after training. References from different encoder weights are kept separate.

```powershell
python -B -m scanner.train_visual --epochs 12
python -B -m scanner.train_visual --titles --epochs 25
python -B -m scanner.train_marks --epochs 35
python -B -m scanner.train_treatment --epochs 30
```

## Validation

Run the checks below from the project root. The browser check needs Edge, a local printing database and a cached Lightning Bolt from Double Masters 2022, number 117. It creates a disposable catalogue and supplies a synthetic video stream. It checks camera controls, focus alignment, rapid batches, correction, repeat matching, save failure, retry, partial import and Undo.

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -p 'test_scanner*.py'
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -p 'test_catalogue.py'
node --test tests/catalogue_inventory.test.js
.\.venv\Scripts\python.exe -B tests\check_scanner_catalogue.py
.\.venv\Scripts\python.exe -B -m scanner.live_benchmark --count 80 --seed 34453
.\.venv\Scripts\python.exe -B -m scanner.train_marks --evaluate
.\.venv\Scripts\python.exe -B -m scanner.train_treatment --evaluate
```

The loose-guide benchmark resizes, rotates, blurs and JPEG-compresses local reference images. The reference cache is also used to train the illustration model. These results measure retrieval on transformed references. They do not establish webcam accuracy on unseen physical cards.

### Local checkpoint, December 2026

| Frame design | Seed | Trials | Right name first | Right printing first | Right printing in top five | Automatic printing decisions |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1993 | 1950 | 24 | 24 | 21 | 23 | 0 |
| 1997 | 9067 | 24 | 24 | 21 | 24 | 0 |
| 2003 | 32295 | 24 | 24 | 16 | 23 | 0 |
| 2015 | 34453 | 80 | 80 | 74 | 80 | 21 |

Across 152 simulated presentations the first suggestion had the right name 152 times and the right printing 132 times. The correct printing was in the first five 150 times. All 21 automatic printing decisions were correct on this set. Here, automatic printing decisions count strict recognition matches only. The batch now also accepts best guesses automatically. Use the right-printing column to estimate how often you might need to make corrections on these examples.

The live browser test used the MX Brio at 3840 × 2160 and 30 fps. The guide was positioned over one desk card at a time. The test covered **Arwen, Mortal Queen**, **Tekuthal, Inquiry Dominus**, **Kami of Whispered Hopes**, **Innkeeper’s Talent**, **Dreamtide Whale**, **Thrummingbird** and **Kutzil, Malamet Exemplar**. All seven names ranked first in the corrected pass. This was a development set used for tuning. The printings and finishes were left for manual confirmation. No desk cards were imported.

An offline tracker replay composited each of those seven crops over an empty desk region twice with visible removal between presentations. The tracker captured exactly 14 presentations. A second check applied seven transformations per card, including inversion, tilt, exposure, blur and reduced resolution. All 49 versions agreed with the initial name and printing suggestions after tuning. Eighteen blank, noisy or non-card inputs produced no name. A new physical stack and separately verified printings are needed to estimate real accuracy.

A second simulation used fresh seeds. It found 190 of 190 names and ranked 152 of 190 printings first, with 179 in the first five. All 16 automatic printing decisions were correct. The seeds were 896218 for 100 modern presentations and 990044, 201951 and 31587 for 30 each from the 1993, 1997 and 2003 frame groups. These are also transformed references.

The current live capture path was checked separately with the camera-frame callback deliberately suppressed. Both Firefox and Edge identified Dreamtide Whale from the supplied guide screenshot, accepted a direct shutter click, and counted a further presentation after removal. This check verifies the browser capture flow. On a simulated 4K feed with that screenshot, both browsers showed Dreamtide Whale, MH3 #59, as the first suggestion. An injected HTTP 503 on each capture path verified that automatic reading resumes and a manual photo is identified without adding a second copy. Exact printing still needs review.

### Small cards in a wide field of view

At a wide zoom setting the reader can isolate a single centered, upright rectangular card at roughly a third of the guide height. It rejects small off-center objects, landscape artwork and competing outlines. Moving the camera closer to the card gives the sensor more detail to read. Digital zoom helps framing, but cannot recover missing print detail.

A separate 48-card simulation used seed 72301 and 540-pixel-tall cards in a 1150 × 1600 guide. The earlier outline check missed all 48 small rectangles. The revised check found 47. The full reader ranked 47 names and 40 printings first, with 11 correct automatic printing matches and zero incorrect ones. Tests with 18 synthetic patterned backgrounds and 10 blank card-shaped rectangles produced no suggestions. These are checks on local reference images and artificial backgrounds. They do not measure accuracy on new physical cards.

### Reading promo and reprint marks

The scanner checks for a printed **P** beside the collector digits on modern promos. Artwork still matters because different cards and even different illustrations of one card can share the same footer, such as **PRM 0001**. A catalogue suffix such as **115p** can identify a stamped promo whose physical card still shows the base set code and number.

The **star** or **dot** between the set code and language is separate. A visible star indicates a premium finish and a dot indicates regular. A clear separator can rule out a finish-only variant when the faces and printed numbers otherwise match. If glare hides the mark, you can still change the finish after scanning.

The stamp network compares two views of three small regions for evidence of a promo stamp, prerelease date or The List symbol. It only reorders variants with a common printed set and number. It never resolves a finish, removes alternatives or certifies a printing. An absent or obscured mark leaves the existing ranking in place.

The stamp trainer held out 2,141 images by name, keeping all printings of each held-out name together. On transformed whole cards from that split, the two-view check found 187 of 245 promo stamps, 306 of 354 date stamps and 458 of 466 List symbols. It also reported a date stamp on one of 1,076 ordinary examples. These are results for the stamp network alone. The separate illustration and title indexes can include the same names.

### Regular and extended-art printings

A separate network checks the sides of the artwork and the transition into the rules box. Training pairs share a name, set and illustration. This comparison can reorder otherwise close review suggestions. Stronger printed identifiers take precedence. It does not identify a finish. If no clear winner emerges, all available printing alternatives stay in the review list.

The training split excluded 335 pairs across 321 card names. The classifier separated all 670 examples after a second simulated transformation at a range of sizes. This measures a narrow, two-way choice on transformed references. Actual pictures may have obscured borders or other treatments. The test uses the supplied Dreamtide Whale screenshot separately to check the complete recognition flow. Webcam photos and the screenshot are excluded from model training.

### Separating visual recognition from transcription

Run `python -B -m scanner.live_benchmark --count 50 --seed 7371` in the project environment. These switches operate only on the benchmark. The benchmark reports first-choice name, set, collector number and exact printing separately. It also reports startup time, the median and 95th percentile per card, and how often a wrong suggestion would enter the batch automatically. Timings exclude camera settling, JPEG transfer and browser rendering. The following earlier checkpoint used the same 50 transformed modern cards in each row.

| Options | Name first | Printing first | Printing in top five |
| --- | ---: | ---: | ---: |
| Default reader | 50 | 42 | 50 |
| `--visual-only` | 50 | 40 | 48 |
| `--no-art` | 48 | 38 | 45 |
| `--visual-only --no-art` | 46 | 32 | 40 |

With `--visual-only`, a detector can still find the title box. The neural model sees the printed word shapes without character transcriptions. Printing ranking can also compare visual templates of printed identifiers. With `--no-art`, the illustration index is unavailable. All four modes can compare stamp shapes and inspect printed details. An image may be missing in ordinary use, or a printing may reuse the same art as another edition.
