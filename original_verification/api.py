import hashlib
import json
import os
import re

import frappe
from frappe import _
from frappe.utils import now_datetime

from original_verification.events import OV, ov_name, rule_for
from original_verification import matcher, preview, reader
from original_verification.setup import ROLE

OUTCOMES = ("Verified", "Mismatch", "Original Not Received")
MAX_BULK = 200
IMAGE_EXT = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp")


def _can_verify(user=None):
	roles = frappe.get_roles(user)
	return ROLE in roles or "System Manager" in roles


def _attachments(doctype, name):
	return frappe.get_all(
		"File",
		filters={"attached_to_doctype": doctype, "attached_to_name": name},
		fields=["name", "file_name", "file_url", "is_private"],
		order_by="creation asc",
	)


def _hash(file_name):
	try:
		data = frappe.get_doc("File", file_name).get_content()
		return hashlib.sha256(data.encode() if isinstance(data, str) else data).hexdigest()
	except Exception:
		return None


def _loads(v):
	try:
		return json.loads(v) if isinstance(v, str) and v else (v or [])
	except ValueError:
		return []


def _is_image(url):
	return (url or "").lower().split("?")[0].endswith(IMAGE_EXT)


def _versioned_name(doc_name, version, kind, index, original_name):
	"""e.g. HR-EXP-2026-00104_v3_original_1.pdf"""
	ext = os.path.splitext(original_name or "")[1].lower()
	safe = re.sub(r"[^\w\-]+", "_", doc_name)
	return f"{safe}_v{version}_{kind}_{index}{ext}"


def _claim_scans(urls, record_name, doc_name, version):
	"""Attach the verifier's uploaded scans privately to the verification record, named with the version."""
	out = []
	for i, url in enumerate(urls or [], 1):
		fname = frappe.db.get_value("File", {"file_url": url}, "name", order_by="creation desc")
		f = frappe.get_doc("File", fname) if fname else None
		if not f or f.owner != frappe.session.user:
			frappe.throw(_("A scan was not uploaded by you."), frappe.PermissionError)
		if f.attached_to_doctype and f.attached_to_doctype != OV:
			frappe.throw(_("{0} is already attached to another record.").format(f.file_name), frappe.PermissionError)
		original = f.file_name
		f.file_name = _versioned_name(doc_name, version, "original", i, original)
		f.is_private = 1
		f.attached_to_doctype, f.attached_to_name = OV, record_name
		f.save(ignore_permissions=True)
		out.append({"name": f.file_name, "original_name": original, "url": f.file_url, "sha256": _hash(f.name), "version": version})
	return out


@frappe.whitelist()
def get_status(doctype, name):
	rule = rule_for(doctype)
	if not rule:
		return {"enabled": False}
	frappe.has_permission(doctype, "read", name, throw=True)
	rec = frappe.db.get_value(
		OV, ov_name(doctype, name),
		["status", "verified_by", "verified_on", "remarks", "archive_reference", "stale_reason", "version"], as_dict=True,
	) or {"status": "Pending"}
	owner = frappe.db.get_value(doctype, name, "owner")
	scans = []
	if _can_verify() and rec.get("version"):
		for h in frappe.get_all("Original Verification History", filters={"parent": ov_name(doctype, name), "parenttype": OV},
				fields=["scan_files"], order_by="verified_on desc, creation desc"):
			scans = _loads(h.scan_files)
			if scans:
				break
	return {
		"enabled": True,
		"scans": scans,
		"required": bool(rule.require_before_submit),
		"require_scan": bool(rule.require_scan),
		"next_version": (rec.get("version") or 0) + 1,
		"attachments": _attachments(doctype, name),
		"is_verifier": _can_verify(),
		"can_verify": _can_verify() and (bool(rule.allow_creator_to_verify) or owner != frappe.session.user),
		**rec,
	}


def _verify_one(doctype, name, outcome, remarks=None, archive_reference=None, scans=None, acknowledge=False):
	rule = rule_for(doctype)
	if not rule:
		frappe.throw(_("{0} is not enabled for original verification.").format(_(doctype)))
	if not _can_verify():
		frappe.throw(_("Only an Original Verifier can do this."), frappe.PermissionError)
	frappe.has_permission(doctype, "read", name, throw=True)
	if outcome not in OUTCOMES:
		frappe.throw(_("Choose Verified, Mismatch or Original Not Received."))
	if not rule.allow_creator_to_verify and frappe.db.get_value(doctype, name, "owner") == frappe.session.user:
		frappe.throw(_("You created this document, so someone else must verify it."), frappe.PermissionError)
	files = _attachments(doctype, name)
	if outcome == "Verified" and rule.require_attachment and not files:
		frappe.throw(_("There is nothing attached to verify."))
	if outcome == "Verified" and rule.require_scan and not scans:
		frappe.throw(_("Scan or photograph the original and add it before marking this Verified."))
	if outcome != "Verified" and not (remarks or "").strip():
		frappe.throw(_("Please say what is wrong."))

	check = None
	cfg = _reader_cfg()
	if outcome == "Verified" and scans and cfg["mode"] != "Off":
		check = _auto_check(doctype, name, scans)
		if check["overall"] != "same":
			if cfg["mode"] == "Block" and check["overall"] == "different":
				frappe.throw(_("The automatic check says these are different documents, so this cannot be marked Verified.") + "<br>" + frappe.utils.escape_html(check["summary"]), title=_("Does not match"))
			if not (acknowledge and (remarks or "").strip()):
				frappe.throw(_("The automatic check found: {0}. Confirm and add a remark explaining why you are verifying anyway, or choose Mismatch.").format(frappe.utils.escape_html(check["summary"])), title=_("Check the scan"))

	record = ov_name(doctype, name)
	existing = frappe.db.get_value(OV, record, "name", for_update=True)  # serialises two verifiers
	doc = frappe.get_doc(OV, record) if existing else frappe.new_doc(OV)
	version = (doc.version or 0) + 1
	scan_info = _claim_scans(scans, record, name, version)
	checked = [{"file": f.file_name, "url": f.file_url, "sha256": _hash(f.name)} for f in files]
	doc.update({"reference_doctype": doctype, "reference_name": name, "status": outcome,
		"verified_by": frappe.session.user, "verified_on": now_datetime(), "remarks": remarks,
		"archive_reference": archive_reference, "stale_reason": None, "attachment_snapshot": frappe.as_json(checked)})
	doc.version = version
	doc.append("history", {"version": doc.version, "status": outcome, "verified_by": frappe.session.user,
		"verified_on": doc.verified_on, "remarks": remarks, "archive_reference": archive_reference,
		"files_checked": "\n".join(f"{c['file']} ({(c['sha256'] or 'n/a')[:10]})" for c in checked),
		"files_json": frappe.as_json(checked), "scan_files": frappe.as_json(scan_info) if scan_info else None,
		"check_summary": check["summary"] if check else None, "check_json": frappe.as_json(check) if check else None})
	doc.save(ignore_permissions=True)
	frappe.get_doc(doctype, name).add_comment("Info", _("Original {0} by {1}{2}").format(
		_(outcome).lower(), frappe.session.user, f": {remarks}" if remarks else ""))
	return outcome


@frappe.whitelist()
def verify(doctype, name, outcome, remarks=None, archive_reference=None, scans=None, acknowledge=0):
	scans = frappe.parse_json(scans) if isinstance(scans, str) else scans
	return _verify_one(doctype, name, outcome, remarks, archive_reference, scans, bool(int(acknowledge or 0)))


@frappe.whitelist()
def verify_many(doctype, names, outcome, remarks=None, archive_reference=None):
	"""Verify several documents of one type. Each is checked on its own: one failure never blocks the rest.
	Types that require a scan must be verified one by one (each paper has its own scan)."""
	names = frappe.parse_json(names) if isinstance(names, str) else names
	names = list(dict.fromkeys(names or []))
	if not names:
		frappe.throw(_("Select at least one document."))
	if len(names) > MAX_BULK:
		frappe.throw(_("Select at most {0} documents at a time.").format(MAX_BULK))
	done, failed = [], []
	for n in names:
		frappe.db.savepoint("ov_bulk")
		try:
			_verify_one(doctype, n, outcome, remarks, archive_reference)
			done.append(n)
		except Exception as e:
			frappe.db.rollback(save_point="ov_bulk")
			failed.append({"name": n, "reason": frappe.utils.strip_html(str(e))})
	return {"done": done, "failed": failed}


@frappe.whitelist()
def get_history(doctype, name):
	"""Every verification version of one document, newest first."""
	if not rule_for(doctype):
		return []
	frappe.has_permission(doctype, "read", name, throw=True)
	rec = ov_name(doctype, name)
	if not frappe.db.exists(OV, rec):
		return []
	rows = frappe.get_all("Original Verification History", filters={"parent": rec, "parenttype": OV},
		fields=["version", "status", "verified_by", "verified_on", "remarks", "archive_reference", "files_checked",
			"scan_files", "archived_files"], order_by="verified_on desc, creation desc")
	show_files = _can_verify()  # scans live on the verification record, readable by verifiers only
	for r in rows:
		r["scan_files"] = _loads(r["scan_files"]) if show_files else []
		r["archived_files"] = _loads(r["archived_files"]) if show_files else []
	return rows


@frappe.whitelist()
def get_compare_sources(doctype, name):
	"""Every file that can be put on either side of the comparison view."""
	if not rule_for(doctype):
		return []
	frappe.has_permission(doctype, "read", name, throw=True)
	if not _can_verify():
		frappe.throw(_("Only an Original Verifier can compare files."), frappe.PermissionError)
	seen, out = set(), []

	def add(group, label, url):
		if url and url not in seen:
			seen.add(url)
			out.append({"group": group, "label": label, "url": url, "is_image": _is_image(url), "kind": preview.kind_of(label or url)})

	for f in _attachments(doctype, name):
		add(_("Attached now"), f.file_name, f.file_url)
	rec = ov_name(doctype, name)
	if frappe.db.exists(OV, rec):
		for h in frappe.get_all("Original Verification History", filters={"parent": rec, "parenttype": OV},
				fields=["version", "scan_files", "archived_files"], order_by="verified_on desc, creation desc"):
			for s in _loads(h.scan_files):
				add(_("Scan of original (v{0})").format(h.version), s["name"], s["url"])
			for a in _loads(h.archived_files):
				add(_("Previously attached, since removed (v{0})").format(h.version), a["name"], a["url"])
	return out


MAX_PREVIEW_BYTES = 15 * 1024 * 1024


@frappe.whitelist()
def get_file_preview(file_url):
	"""HTML preview of an Excel / Word / CSV file for the comparison screen."""
	if not _can_verify():
		frappe.throw(_("Only an Original Verifier can preview files here."), frappe.PermissionError)
	name = frappe.db.get_value("File", {"file_url": file_url}, "name", order_by="creation desc")
	if not name:
		frappe.throw(_("File not found."), frappe.DoesNotExistError)
	f = frappe.get_doc("File", name)
	if f.owner != frappe.session.user and not frappe.has_permission("File", "read", doc=f):
		frappe.throw(_("Not permitted."), frappe.PermissionError)
	data = f.get_content()
	data = data.encode() if isinstance(data, str) else data
	if len(data) > MAX_PREVIEW_BYTES:
		return {"html": "<p>" + _("File is too large to preview. Download it instead.") + "</p>"}
	try:
		return {"html": preview.render(f.file_name, data)}
	except Exception:
		frappe.log_error(title="Original Verification: preview failed")
		return {"html": "<p>" + _("This file could not be previewed. Download it to view it.") + "</p>"}


# --------------------------------------------------------------------------- automatic content check
SEVERITY = {"same": 0, "partial": 1, "unreadable": 2, "different": 3}
MAX_FILES = 12


def _reader_cfg():
	s = frappe.get_cached_doc("Original Verification Settings")
	key = None
	if s.reader == "Claude AI":
		try:
			key = s.get_password("anthropic_api_key", raise_exception=False)
		except Exception:
			key = None
	return {"mode": s.auto_check_mode or "Warn", "reader": s.reader or "Built-in", "api_key": key, "model": s.ai_model}


def _file_doc_for_url(url):
	name = frappe.db.get_value("File", {"file_url": url}, "name", order_by="creation desc")
	if not name:
		frappe.throw(_("File not found."), frappe.DoesNotExistError)
	f = frappe.get_doc("File", name)
	if f.owner != frappe.session.user and not frappe.has_permission("File", "read", doc=f):
		frappe.throw(_("Not permitted."), frappe.PermissionError)
	return f


def _content(f):
	data = f.get_content()
	return data.encode() if isinstance(data, str) else data


def _read_all(items, cfg):
	"""items: [{'label','content'}] -> adds 'text','method','note'. Cached per file content + reader; parallel."""
	from concurrent.futures import ThreadPoolExecutor, as_completed

	rcfg = {k: cfg[k] for k in ("reader", "api_key", "model")}
	tag = hashlib.sha256(f"{cfg['reader']}|{cfg.get('model')}".encode()).hexdigest()[:8]
	todo = {}
	for it in items:
		it["key"] = f"ov_text:{hashlib.sha256(it['content']).hexdigest()}:{tag}"
		hit = frappe.cache().get_value(it["key"])
		if hit:
			it.update(hit)
		else:
			it["_f"] = None
			todo[it["key"]] = it
	if todo:
		ex = ThreadPoolExecutor(max_workers=4)
		futs = {ex.submit(reader.extract, it["label"], it["content"], rcfg): it for it in todo.values()}
		try:
			for fut in as_completed(futs, timeout=100):
				it, res = futs[fut], fut.result()
				it.update(res)
				if res["method"] != "none" or res["text"].strip():
					frappe.cache().set_value(it["key"], res, expires_in_sec=7 * 86400)
		except Exception:
			pass
		ex.shutdown(wait=False)
	for it in items:
		it.setdefault("text", "")
		it.setdefault("method", "none")
		it.setdefault("note", "Reading took too long; try again.")
	return items


def _auto_check(doctype, name, scan_urls):
	cfg = _reader_cfg()
	atts = _attachments(doctype, name)[:MAX_FILES]
	A = [{"label": a.file_name, "content": _content(frappe.get_doc("File", a.name))} for a in atts]
	S = []
	for u in (scan_urls or [])[:MAX_FILES]:
		fd = _file_doc_for_url(u)
		S.append({"label": fd.file_name, "content": _content(fd)})
	_read_all(A + S, cfg)

	def best(x, others):
		cands = [(matcher.compare_texts(x["text"], o["text"]), o) for o in others]
		if not cands:
			return None, None
		res, o = max(cands, key=lambda c: (c[0]["verdict"] != "unreadable", c[0]["score"]))
		return res, o

	pairs, worst, unreadable = [], "same", []
	for x in A:
		res, o = best(x, S)
		if res:
			pairs.append({"attachment": x["label"], "scan": o["label"], "verdict": res["verdict"], "score": res["score"], "note": res["note"],
				"only_attachment": res["only_a"], "only_scan": res["only_b"], "shared": res["shared"]})
			worst = max(worst, res["verdict"], key=lambda v: SEVERITY[v])
	for x in S:
		res, o = best(x, A)
		if res and res["verdict"] in ("different", "unreadable"):
			pairs.append({"attachment": o["label"] if o else "", "scan": x["label"], "verdict": res["verdict"], "score": res["score"],
				"note": res["note"], "only_attachment": res["only_b"], "only_scan": res["only_a"], "shared": [], "scan_side": True})
			worst = max(worst, res["verdict"], key=lambda v: SEVERITY[v])
	for x in A + S:
		if len(matcher.normalize(x["text"]).strip()) < matcher.MIN_TEXT:
			unreadable.append({"file": x["label"], "reason": x["note"] or "no readable text"})
	if not S or not A:
		worst = "none"
	nsame = sum(1 for p in pairs if p["verdict"] == "same")
	summary = {"none": _("Nothing to compare."), "same": _("The scan(s) look the same as the attachments.")}.get(worst) or _(
		"{0} of {1} comparisons do not look the same ({2}).").format(len(pairs) - nsame, len(pairs), worst)
	return {"overall": worst, "summary": summary, "mode": cfg["mode"], "reader": cfg["reader"], "pairs": pairs,
		"unreadable": unreadable, "blocked": cfg["mode"] == "Block" and worst == "different"}


@frappe.whitelist()
def auto_check(doctype, name, scans=None):
	"""Compare the document's attachments with the scan(s) of the original. Anyone verifying can run it."""
	if not rule_for(doctype):
		frappe.throw(_("{0} is not enabled for original verification.").format(_(doctype)))
	if not _can_verify():
		frappe.throw(_("Only an Original Verifier can do this."), frappe.PermissionError)
	frappe.has_permission(doctype, "read", name, throw=True)
	scans = frappe.parse_json(scans) if isinstance(scans, str) else scans
	if not scans:  # fall back to the scans saved with the latest verification
		scans = [s["url"] for s in get_status(doctype, name).get("scans", [])]
	return _auto_check(doctype, name, scans)


@frappe.whitelist()
def compare_pair(left_url, right_url):
	"""Automatic check of any two files, for the comparison screen."""
	if not _can_verify():
		frappe.throw(_("Only an Original Verifier can do this."), frappe.PermissionError)
	cfg = _reader_cfg()
	items = []
	for u in (left_url, right_url):
		f = _file_doc_for_url(u)
		items.append({"label": f.file_name, "content": _content(f)})
	_read_all(items, cfg)
	res = matcher.compare_texts(items[0]["text"], items[1]["text"])
	res["notes"] = [f"{i['label']}: {i['note']}" for i in items if i["note"]]
	res["methods"] = [i["method"] for i in items]
	return res


@frappe.whitelist()
def test_reader():
	"""Settings -> Test reader: reads a generated test picture with the saved settings and reports what worked."""
	if "System Manager" not in frappe.get_roles():
		frappe.throw(_("Only a System Manager can test the reader."), frappe.PermissionError)
	import io

	from PIL import Image, ImageDraw, ImageFont

	im = Image.new("RGB", (1100, 260), "white")
	d = ImageDraw.Draw(im)
	try:
		font = ImageFont.load_default(size=44)
	except TypeError:
		font = ImageFont.load_default()
	d.text((30, 40), "Invoice 4166194430", fill="black", font=font)
	d.text((30, 110), "Total AED 269.28   Date 19/08/2026", fill="black", font=font)
	buf = io.BytesIO()
	im.save(buf, "PNG")
	cfg = _reader_cfg()
	res = reader.extract("test.png", buf.getvalue(), {k: cfg[k] for k in ("reader", "api_key", "model")})
	eng = reader.engines()
	eng["ai_key"] = bool(cfg["api_key"])
	ok = "269.28" in res["text"] and "4166194430" in res["text"].replace(" ", "")
	return {"ok": ok, "mode": cfg["reader"], "method": res["method"], "text": res["text"][:300], "note": res["note"], "engines": eng}
