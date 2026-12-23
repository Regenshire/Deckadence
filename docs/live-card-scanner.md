# Scan cards in Deckadence

Open [Cards → Card Catalogue](http://127.0.0.1:5050/card-catalogue) on the computer with the camera and choose **Scan cards**. Camera access starts when you open the scanner. The browser may ask for video permission.

## Use a phone as the camera

1. Open [Card Catalogue on the computer](http://127.0.0.1:5050/card-catalogue) and select **Phone**. You can also switch from the webcam with **Phone** in the scan window. Leave that tab open. The selected binder, tags and batch stay on the computer.
2. Connect the phone to the same private network. Choose **Take photos** or **Live camera** on the desktop. Each mode has its own address. Scan the current QR code, or open the displayed address on the phone and enter the eight digits. You can also open **Card Catalogue → Scan cards** on the phone through the normal IP address. For live mode, use the secure link.
3. For live scanning tap **Start camera** and allow video. The scanner requests the rear camera, without audio. **Camera** switches lenses. Tap the resolution to adjust quality and supported focus controls. The phone guide starts at full height, or the largest size that fits the width of the preview. To align a phone on a stand, tap the crop icon, adjust **Frame size**, drag the guide to any edge and tap **Done**. The zoom buttons change magnification. Hold a card still or use **Scan card**. Clear the view before presenting another copy. Turn **Auto** off to use only the shutter.
4. The latest result, the finish and the batch count appear on the phone. **Change card** searches the computer's library by name, set or number. **Undo last** removes the latest phone capture. For earlier cards, quantity or destination, use the desktop. Opening the desktop editor or batch summary pauses phone capture.
5. **Finish batch** on the computer lets you add all recognized cards together. **Disconnect** ends camera access. Keep the desktop tab until you add or discard your pending batch.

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
- Live mode sends a compressed guide preview up to about three times per second. A stable card or shutter press sends the native guide crop separately. The desktop server runs the reader on the higher-resolution crop. Outside the guide, pixels stay on the phone.
- A failed upload retries using the same capture ID. The server remembers 128 recent receipts and keeps a bounded queue of unacknowledged photos in memory. During a connection problem, leave both pages open. **Retry sending photo** sends the pending capture again. Pending scans are not durable after a page reload or a server restart.
- To test without using a physical camera, run `.\.venv\Scripts\python.exe -B tests\check_scanner_phone.py`. The test uses loopback, a temporary catalogue and certificate, a separate TLS verification client and two browser sessions. It covers a dropped response, phone correction and Undo, rear-camera constraints, live preview, duplicate suppression, capture, framing, zoom, desktop pause and disconnect.

## Capture

1. **Auto scan** starts as soon as video is available. Hold one card still in the guide, even if it was there when the scanner opened. You can leave the desk as it is. **Scanner status** shows when the scanner sees movement, reads a card, captures a match or needs a closer look.
2. Press **Scan card** or Space to take a photo immediately. This works with Auto scan on or off. The photo appears in Last capture while identification runs. If the name is unknown, use **Change card**.
3. Remove the card before presenting the next copy. For identical copies, leave a gap until the previous card has cleared or adjust quantity. **Undo last** removes a capture. Turn Auto scan off for a manual-only session. Closing the scanner releases the webcam.

## Camera controls

1. Choose the camera from the upper left of the preview. Deckadence prefers an MX Brio when available. If you use a different camera, choose it from the source menu.
2. The resolution button shows the actual feed. It also opens the resolution, autofocus and manual focus controls supported by the camera. The default request is 3840 × 2160. The browser can fall back to another mode. Check the live dimensions before starting a stack. Open **Focus preview** and click a detail in the video to see it enlarged while adjusting focus. The yellow rectangle shows the sampled area. Moving it leaves the scan guide in place.
3. Rotate the feed and adjust the guide. Drag the guide over a single card and use **Frame size** to leave a little clearance. The plus and minus buttons apply digital zoom. Captures preserve the sensor pixels inside the guide. A 4K feed does not produce a 4K crop of a small card.

The small motion check runs in the browser. It samples the middle of the guide on a timer, independent of video frame callbacks. After the image settles, the local reader tries a full-resolution guide crop and can retry on a tighter center area. Unrecognized scenes do not add cards automatically. **Scan card** always keeps its own photo. Hiding the tab suspends automatic scanning and returning resumes it.

If **Reader offline** appears, Deckadence keeps checking the local service while the scanner is open. Leave a card still to let Auto scan try again. **Scan card** saves a photo immediately. The scanner rechecks these photos in place when the service returns and skips any you corrected or removed. Keep the scanner open until the reader finishes if you need those photos.

## Check and add

- Recognized cards go straight to **Ready**, including the reader's best match when several printings look similar. No per-card confirmation is required. A wrong printing can be included if you leave it unchanged. **Printings** and **Change card** let you correct it. Unidentified photos stay in Review.
- The active binder, status and tags supply defaults. Use **Settings** to adjust the next scans. **Regular** is the default for new scans and the edit form. Choose **Foil** or **Etched** for a stack. **Auto** uses the detected finish with Regular as the fallback. A conflicting finish hint is informational.
- Check the quantity before adding copies. Click the photo to inspect the crop at actual pixels. Use **Title**, **Set symbol** or **Collector no.** to jump to details in the original capture. If the reader spots a possible promo, prerelease or List mark, **Stamp** jumps to the relevant area. **Change card** opens a single-selection version of Add Cards. A correction preserves the captured photo and quantity. Late automatic results cannot overwrite the manual choice.
- **Match repeats from corrected artwork** is on by default for desktop camera captures. A correction can help identify another copy in this batch. Conflicting printings suppress the artwork match. Switching this off clears the learned features and withdraws dependent matches that you have not edited. Phone captures use the full local reader separately.
- **Finish batch** pauses intake and lists the pending scans. The explicit **Add** action writes only ready copies through the normal catalogue transaction. Unresolved scans stay available. The catalogue’s **Undo** reverses that batch until another catalogue edit replaces the undo step.
- Pending card details stay in the catalogue tab when you close **Scan cards**. Reloading or leaving the catalogue loses unfinished entries. Finish the batch first.

## Clear scanner photos

Closing **Scan cards** stops the camera and clears captured photos, artwork comparisons, and copies held for retry. Pending card names, quantities, finishes and tags remain editable in the same tab. If a card was still being identified, choose the correct printing manually or remove that entry and scan it again. Adding or removing a card also releases its scan photo.

On the computer running Deckadence, open **Settings → Advanced → Danger Zone → Clear Scanner Photos** and confirm **Clear Photos** to end all active scanner sessions. This clears the scanner’s server queue and preview. Other open scanner tabs clear their photos when they receive the request. A disconnected phone may need to reconnect or close its scanner tab. Unsent photos are discarded when the session ends.

Cleanup leaves saved catalogue entries, reference artwork, local models and original files in your phone’s photo library alone.

## Local models and data

The live scanner uses `scanner/live.py` and `scanner/vision.py`. The strict reader reconciles title, symbol and printed identifiers. Uncertain reads get additional visual comparison. The title detector localizes text on the photo. It can retry with reduced glare and a different scale. It reads enlarged title regions from the native crop, checks the shape of the printed letters and compares learned title and illustration embeddings. The printing comparison also tests the lower-left set and collector area at multiple magnifications.

The models are trained on cached original card images and rendered local titles. No camera frames are used for training. The code checks possible printings against the local library even when artwork is missing. The review gallery keeps cache misses local. Neither a visual similarity score nor a shared illustration can certify a printing or finish. A paired phone uses the same local AI. There is no cloud inference.

The Windows and Linux releases include all six models and their runtime libraries. They work offline once the card database is available. **Settings** reports the number of titles and illustrations loaded.

| Display name | Packaged file | Purpose |
| --- | --- | --- |
| Deckadence Artwork v1 | `deckadence-artwork-v1.npz` | Compare 57,760 illustration references |
| Deckadence Titles v1 | `deckadence-titles-v1.npz` | Compare 37,374 rendered card names |
| Deckadence Stamps v1 | `deckadence-stamps-v1.npz` | Identify promotional stamps and The List markings |
| Deckadence Art Treatment v1 | `deckadence-art-treatment-v1.npz` | Compare regular and extended art |
| Deckadence PP-OCRv4 Detection | `deckadence-pp-ocrv4-detection.onnx` | Locate text |
| Deckadence PP-OCRv4 Recognition | `deckadence-pp-ocrv4-recognition.onnx` | Read the enlarged text |

The two PP-OCRv4 files are the unmodified `ch_PP-OCRv4_det_infer.onnx` and `ch_PP-OCRv4_rec_infer.onnx` weights supplied by RapidOCR. Their Deckadence filenames apply only inside the release package.

### Building and verifying a release

Install the build dependencies with `python -m pip install -r requirements.txt -r scanner/requirements.txt`. The Windows builder prefers the project's `.venv`. Use Python 3.12 for Windows. Ubuntu 22.04 uses a separate ONNX Runtime pin for Python 3.10.

The four trained NPZ files are release inputs kept outside Git. Place them in `data/cache` or set `DECKADENCE_SCANNER_MODELS` to their directory. A fresh checkout can reuse the four NPZ files from the previous matching release under `_internal/scanner/models`. Development checkouts still recognize the older `scanner-*-v1.npz` names. Newly trained files use the names above.

The build checks the six SHA-256 values in `scanner/models.py` and copies only the named inputs to `_internal/scanner/models`. After training or changing RapidOCR, verify the new models and update the corresponding checksums before building. The packaged scanner reads this managed folder directly, so a cache cleanup cannot remove its models.

The builder runs the packaged executable with `--check-scanner` before packaging. To repeat this check after extracting the release, run `.\Deckadence.exe --check-scanner` on Windows or `./Deckadence --check-scanner` on Linux. The check uses a disposable database and a generated text image. It leaves the live catalogue, camera and network ports alone.

### Training the Deckadence models

To rebuild after a library refresh, run the following from the repository root in a Python environment with NumPy, Pillow and PyTorch. These commands use only existing local material. GPU training is optional. PyTorch is only needed for training. Restart Deckadence after rebuilding so it loads the new files.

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

The stamp network compares two views of three small regions for evidence of a promo stamp, prerelease date or The List symbol. It only reorders variants with a common printed set and number. It never resolves a finish, removes alternatives or certifies a printing. An absent or obscured mark leaves the existing ranking in place.

The stamp trainer held out 2,141 images by name, keeping all printings of each held-out name together. On transformed whole cards from that split, the two-view check found 187 of 245 promo stamps, 306 of 354 date stamps and 458 of 466 List symbols. It also reported a date stamp on one of 1,076 ordinary examples. These are results for the stamp network alone. The separate illustration and title indexes can include the same names.

### Regular and extended-art printings

A separate network checks the sides of the artwork and the transition into the rules box. Training pairs share a name, set and illustration. This comparison can reorder otherwise close review suggestions. Stronger printed identifiers take precedence. It does not identify a finish. If no clear winner emerges, all available printing alternatives stay in the review list.

The training split excluded 335 pairs across 321 card names. The classifier separated all 670 examples after a second simulated transformation at a range of sizes. This measures a narrow, two-way choice on transformed references. Actual pictures may have obscured borders or other treatments. The test uses the supplied Dreamtide Whale screenshot separately to check the complete recognition flow. Webcam photos and the screenshot are excluded from model training.

### Separating visual recognition from transcription

Run `python -B -m scanner.live_benchmark --count 50 --seed 7371` in the project environment. These switches operate only on the benchmark. The same 50 transformed modern cards were used in each row.

| Options | Name first | Printing first | Printing in top five |
| --- | ---: | ---: | ---: |
| Default reader | 50 | 42 | 50 |
| `--visual-only` | 50 | 40 | 48 |
| `--no-art` | 48 | 38 | 45 |
| `--visual-only --no-art` | 46 | 32 | 40 |

With `--visual-only`, a detector can still find the title box. The neural model sees the printed word shapes without character transcriptions. Printing ranking can also compare visual templates of printed identifiers. With `--no-art`, the illustration index is unavailable. All four modes can compare stamp shapes and inspect printed details. An image may be missing in ordinary use, or a printing may reuse the same art as another edition.
