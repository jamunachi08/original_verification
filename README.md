# Original Verification

Check the **attachments on any document against the paper originals**. Nothing else.

## Install
The app installs its own dependencies (`pypdf`, `pillow`, `numpy`, `requests`, `openpyxl`, `rapidocr-onnxruntime`), so OCR works without installing anything on the server. If the OCR library cannot load (some minimal servers lack the graphics library OpenCV needs, `libGL`), *Settings → Test reader* will say so; use Claude AI or install `libgl1` on the server.
```bash
bench get-app /path/to/original_verification
bench --site <site> install-app original_verification
bench --site <site> migrate && bench build --app original_verification
```

## Set up (2 minutes)
1. Give your finance/AP clerks the role **Original Verifier**.
2. Open **Original Verification Settings** and add the DocTypes you want, e.g. Purchase Invoice, Purchase Receipt,
   Delivery Note, Sales Invoice, Payment Entry. Tick *Block submit until verified* where you want it enforced.
3. Reload the browser.

## Scan the original, or verify manually
Each DocType row in the settings has **Verifier must scan the original**.
* **On:** the verifier scans/photographs the paper (or uploads the scan) in the *Verify Original* dialog. Verified is not accepted without it. Scans are stored privately on the verification record and renamed with the document and version, e.g. `HR-EXP-2026-00104_v3_original_1.pdf`.
* **Off:** manual verification only. The verifier just compares by eye and clicks Verify (a scan can still be added). If you prefer to run the approval purely through a Frappe **Workflow**, leave *Block submit* off and use this as a workflow transition condition:
  `frappe.db.get_value("Original Verification", {"reference_doctype": doc.doctype, "reference_name": doc.name}, "status") == "Verified"`

## Automatic content check (does the scan match the attachment?)
When a scan is added, the app reads both sides and compares what identifies a business document: **amounts, dates, long numbers (invoice / VAT / reference) and wording**. It shows *Looks the same*, *Partly different*, *Different document* or *Could not read*, with the exact amounts/numbers that appear on only one side. It also runs inside **Compare Files** for any two files, and on **Save**.
Set it up in **Original Verification Settings → Automatic content check**:
* **When a scan is added:** *Off* / *Warn* (anything other than "same" needs a remark and a confirmation) / *Block* (a clearly different document cannot be marked Verified; partly different or unreadable still need a remark).
* **How pictures and scans are read** (Settings → Automatic content check). Press **Test reader** there to see what works on your server:
  * *Built-in*: PDF text, Excel, Word and CSV only. Pictures and scanned PDFs are reported as "could not read", never silently passed.
  * *OCR* (default): also reads pictures and scanned PDFs, **inside the app and on your own server**: it uses RapidOCR, installed automatically with the app (models included, no system program). Reads digits, dates, amounts and Latin text well; Arabic words are weaker (numbers in Arabic documents are still read). Uses roughly 150-300 MB of RAM per worker the first time it runs.
  * *Claude AI*: best accuracy, including poor photos, handwriting and Arabic. **The files are sent to Anthropic.** Needs an API key in the settings; if it fails or no key is saved, the app falls back to OCR automatically.
It is a screening aid, not proof of authenticity: low-resolution photos read badly with OCR, and a person still decides.

## Which files can be scanned, attached and compared
Images (JPG, PNG…), **PDF**, **Excel** (.xlsx, .xlsm, .xls, .csv) and **Word** (.docx). Images and PDFs are shown as they are; Excel and Word are shown as a read-only text/table preview (values and text only, up to 500 rows × 40 columns per sheet; images and formatting are not reproduced). Old `.doc` files cannot be previewed: save them as .docx or PDF. Overlay/difference views work for two images.
Files you have just chosen in the Verify dialog are included in **Compare first** (as *Scan to be saved*), so you can check the scan against the attachment before saving.

## Compare previous attachment with the scan or current attachment
**Original → Compare Files** lets you put any two files of the document on the left and right: what is attached now, the scan of the original, and files that were attached earlier. If an attachment is removed or replaced, a private copy is kept on the verification record so it stays available here. Views: side by side (with zoom), overlay with a slider, and a difference view that highlights changes between two images.

## After updating the app
Run `bench build --app original_verification` (Frappe Cloud does this on deploy), clear the cache and hard-reload the browser (Ctrl+Shift+R). The script is now a hashed bundle, so a stale copy cannot stick in the browser.

## Use
Open any of those documents → **Verify Original** → compare the attachments with the paper →
choose **Verified**, **Mismatch** or **Original not received** (remarks required unless Verified).

* **Many at once:** in the list view, tick several documents → **Actions → Verify Originals** (up to 200). Each document is checked on its own, so one problem document never blocks the others; failures are listed with the reason.
* **One paper covering several documents?** Give them all the same *Filing reference* and they can be found together later.
* **Versions:** every decision and every automatic reset is a numbered version (v1, v2, …). The badge shows the current one, e.g. *Original: Verified (v3)*, and **Original → Verification History** lists all of them with who, when, the remarks and the files checked.
* The form shows an **Original: Verified / Pending / Mismatch** badge.
* If someone adds or removes an attachment after verification, it goes back to **Pending** automatically.
* The person who created the document cannot verify it (switchable per DocType).
* Each decision is also written to the document's timeline; the record keeps a SHA-256 of every file checked.
* Report **Originals Pending** lists documents of one type that are still unverified.
