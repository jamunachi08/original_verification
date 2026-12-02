import frappe
from frappe import _

OV = "Original Verification"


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


def _reset(file_doc, why):
	dt, dn = file_doc.attached_to_doctype, file_doc.attached_to_name
	if not (dt and dn) or not rule_for(dt):
		return
	rec = frappe.db.get_value(OV, {"reference_doctype": dt, "reference_name": dn}, ["name", "status"], as_dict=True)
	if rec and rec.status == "Verified":
		ov = frappe.get_doc(OV, rec.name)
		ov.version = (ov.version or 0) + 1
		ov.status, ov.stale_reason = "Pending", why
		ov.append("history", {"version": ov.version, "status": "Pending (reset)", "verified_on": frappe.utils.now_datetime(),
			"verified_by": frappe.session.user, "remarks": why})
		ov.save(ignore_permissions=True)
		try:
			frappe.get_doc(dt, dn).add_comment("Info", _("Original verification reset: {0}").format(why))
		except Exception:
			pass


def file_added(doc, method=None):
	_reset(doc, _("an attachment was added ({0})").format(doc.file_name))


def file_removed(doc, method=None):
	_reset(doc, _("an attachment was removed ({0})").format(doc.file_name))
