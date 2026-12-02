import hashlib

import frappe
from frappe import _
from frappe.utils import now_datetime

from original_verification.events import OV, rule_for
from original_verification.setup import ROLE

OUTCOMES = ("Verified", "Mismatch", "Original Not Received")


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


@frappe.whitelist()
def get_status(doctype, name):
	rule = rule_for(doctype)
	if not rule:
		return {"enabled": False}
	frappe.has_permission(doctype, "read", name, throw=True)
	rec = frappe.db.get_value(
		OV, {"reference_doctype": doctype, "reference_name": name},
		["status", "verified_by", "verified_on", "remarks", "archive_reference", "stale_reason", "version"], as_dict=True,
	) or {"status": "Pending"}
	owner = frappe.db.get_value(doctype, name, "owner")
	return {
		"enabled": True,
		"required": bool(rule.require_before_submit),
		"attachments": _attachments(doctype, name),
		"can_verify": _can_verify() and (bool(rule.allow_creator_to_verify) or owner != frappe.session.user),
		**rec,
	}


def _verify_one(doctype, name, outcome, remarks=None, archive_reference=None):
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
	if outcome != "Verified" and not (remarks or "").strip():
		frappe.throw(_("Please say what is wrong."))

	filters = {"reference_doctype": doctype, "reference_name": name}
	existing = frappe.db.get_value(OV, filters, "name", for_update=True)  # serialises two verifiers
	doc = frappe.get_doc(OV, existing) if existing else frappe.new_doc(OV)
	checked = [{"file": f.file_name, "url": f.file_url, "sha256": _hash(f.name)} for f in files]
	doc.update({**filters, "status": outcome, "verified_by": frappe.session.user, "verified_on": now_datetime(),
		"remarks": remarks, "archive_reference": archive_reference, "stale_reason": None,
		"attachment_snapshot": frappe.as_json(checked)})
	doc.version = (doc.version or 0) + 1
	doc.append("history", {"version": doc.version, "status": outcome, "verified_by": frappe.session.user,
		"verified_on": doc.verified_on, "remarks": remarks, "archive_reference": archive_reference,
		"files_checked": "\n".join(f"{c['file']} ({(c['sha256'] or 'n/a')[:10]})" for c in checked)})
	doc.save(ignore_permissions=True)
	frappe.get_doc(doctype, name).add_comment("Info", _("Original {0} by {1}{2}").format(
		_(outcome).lower(), frappe.session.user, f": {remarks}" if remarks else ""))
	return outcome


@frappe.whitelist()
def verify(doctype, name, outcome, remarks=None, archive_reference=None):
	return _verify_one(doctype, name, outcome, remarks, archive_reference)


MAX_BULK = 200


@frappe.whitelist()
def verify_many(doctype, names, outcome, remarks=None, archive_reference=None):
	"""Verify several documents of one type. Each is checked on its own: one failure never blocks the rest."""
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
	"""Every verification version of one document, newest first. Anyone who can read the document may see it."""
	if not rule_for(doctype):
		return []
	frappe.has_permission(doctype, "read", name, throw=True)
	rec = frappe.db.get_value(OV, {"reference_doctype": doctype, "reference_name": name}, "name")
	if not rec:
		return []
	return frappe.get_all("Original Verification History", filters={"parent": rec, "parenttype": OV},
		fields=["version", "status", "verified_by", "verified_on", "remarks", "archive_reference", "files_checked"],
		order_by="version desc")
