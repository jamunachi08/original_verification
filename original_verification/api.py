import hashlib
import json
import os
import re

import frappe
from frappe import _
from frappe.utils import now_datetime

from original_verification.events import OV, ov_name, rule_for
from original_verification import preview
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


def _verify_one(doctype, name, outcome, remarks=None, archive_reference=None, scans=None):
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
		"files_json": frappe.as_json(checked), "scan_files": frappe.as_json(scan_info) if scan_info else None})
	doc.save(ignore_permissions=True)
	frappe.get_doc(doctype, name).add_comment("Info", _("Original {0} by {1}{2}").format(
		_(outcome).lower(), frappe.session.user, f": {remarks}" if remarks else ""))
	return outcome


@frappe.whitelist()
def verify(doctype, name, outcome, remarks=None, archive_reference=None, scans=None):
	scans = frappe.parse_json(scans) if isinstance(scans, str) else scans
	return _verify_one(doctype, name, outcome, remarks, archive_reference, scans)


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
