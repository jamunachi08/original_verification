# Original Verification

Check the **attachments on any document against the paper originals**. Nothing else.

## Install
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
