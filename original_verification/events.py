import hashlib
import os

import frappe
from frappe import _

OV = "Original Verification"


def ov_name(doctype, name):
	"""Deterministic record name: one verification record per document, enforced by the primary key."""
	return hashlib.sha1(f"{doctype}|{name}".encode()).hexdigest()[:20]


def rule_for(doctype):
	if doctype in (OV, "Original Verification Settings"):
		return None
	for r in frappe.get_cached_doc("Original Verification Settings").rules:
		if r.document_type == doctype:
			return r


def before_submit(doc, method=None):
	"""Block submission until the originals are verified (only for DocTypes with that rule ticked)."""
	rule = rule_for(doc.doctype)
	if not rule or not rule.require_before_submit:
		return
	status = frappe.db.get_value(OV, {"reference_doctype": doc.doctype, "reference_name": doc.name}, "status")
	if status != "Verified":
		frappe.throw(
			_("The attachments on this {0} must be verified against the originals before it can be submitted. Current status: {1}.")
			.format(_(doc.doctype), _(status or "Pending")),
			title=_("Original not verified"),
		)


def _record_change(dt, dn, why, archived=None):
	"""An attachment changed. Verified -> Pending (new version); otherwise just keep a note in the history."""
	name = ov_name(dt, dn)
	if not frappe.db.exists(OV, name):
		return
	ov = frappe.get_doc(OV, name)
	was_verified = ov.status == "Verified"
	if was_verified:
		ov.version = (ov.version or 0) + 1
		ov.status, ov.stale_reason = "Pending", why
	ov.append("history", {
		"version": ov.version, "status": "Pending (reset)" if was_verified else "Attachment changed",
		"verified_by": frappe.session.user, "verified_on": frappe.utils.now_datetime(), "remarks": why,
		"archived_files": frappe.as_json(archived) if archived else None})
	ov.save(ignore_permissions=True)
	if was_verified:
		try:
			frappe.get_doc(dt, dn).add_comment("Info", _("Original verification reset: {0}").format(why))
		except Exception:
			pass


def file_added(doc, method=None):
	dt, dn = doc.attached_to_doctype, doc.attached_to_name
	if dt and dn and rule_for(dt):
		_record_change(dt, dn, _("an attachment was added ({0})").format(doc.file_name))


def file_removed(doc, method=None):
	"""Keep a private copy of a removed/replaced file on the verification record so it can still be compared."""
	dt, dn = doc.attached_to_doctype, doc.attached_to_name
	if not (dt and dn and rule_for(dt)):
		return
	name = ov_name(dt, dn)
	if not frappe.db.exists(OV, name):
		return
	archived = []
	cur = frappe.db.get_value(OV, name, ["status", "version"], as_dict=True)
	version = (cur.version or 0) + (1 if cur.status == "Verified" else 0)
	stem, ext = os.path.splitext(doc.file_name or "file")
	archive_name = f"{stem}_v{version}_removed{ext}"
	try:
		data = doc.get_content()
		copy = frappe.get_doc({"doctype": "File", "file_name": archive_name, "is_private": 1,
			"content": data.encode() if isinstance(data, str) else data,
			"attached_to_doctype": OV, "attached_to_name": name}).insert(ignore_permissions=True)
		archived = [{"name": archive_name, "original_name": doc.file_name, "url": copy.file_url, "version": version}]
	except Exception:
		frappe.log_error(title="Original Verification: could not archive removed file")
	_record_change(dt, dn, _("an attachment was removed ({0})").format(doc.file_name), archived)
