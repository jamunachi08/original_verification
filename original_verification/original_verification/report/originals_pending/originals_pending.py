import frappe
from frappe import _

from original_verification.events import rule_for


def execute(filters=None):
	filters = filters or {}
	dt = filters.get("document_type")
	if not dt or not rule_for(dt):
		frappe.throw(_("Choose a Document Type that is enabled in Original Verification Settings."))
	f = {"docstatus": ["<", 2]}
	if filters.get("from_date") and filters.get("to_date"):
		f["creation"] = ["between", [filters["from_date"], filters["to_date"] + " 23:59:59"]]
	docs = frappe.get_list(dt, filters=f, fields=["name", "owner", "creation", "docstatus"], order_by="creation desc", limit_page_length=1000)
	names = [d.name for d in docs]
	ver = {v.reference_name: v for v in frappe.get_all("Original Verification",
		filters={"reference_doctype": dt, "reference_name": ["in", names or [""]]},
		fields=["reference_name", "status", "verified_by", "verified_on", "remarks", "archive_reference"])}
	files = {}
	for r in frappe.get_all("File", filters={"attached_to_doctype": dt, "attached_to_name": ["in", names or [""]]}, fields=["attached_to_name"]):
		files[r.attached_to_name] = files.get(r.attached_to_name, 0) + 1
	rows = []
	for d in docs:
		v = ver.get(d.name) or {}
		status = v.get("status") or "Pending"
		if filters.get("only_open") and status == "Verified":
			continue
		rows.append({"document": d.name, "created": d.creation, "owner": d.owner, "files": files.get(d.name, 0), "status": status,
			"verified_by": v.get("verified_by"), "verified_on": v.get("verified_on"), "remarks": v.get("remarks"),
			"archive_reference": v.get("archive_reference")})
	cols = [
		{"fieldname": "document", "label": _("Document"), "fieldtype": "Dynamic Link", "options": "doctype_hidden", "width": 180},
		{"fieldname": "created", "label": _("Created"), "fieldtype": "Datetime", "width": 150},
		{"fieldname": "owner", "label": _("Created By"), "fieldtype": "Link", "options": "User", "width": 150},
		{"fieldname": "files", "label": _("Attachments"), "fieldtype": "Int", "width": 90},
		{"fieldname": "status", "label": _("Original"), "fieldtype": "Data", "width": 150},
		{"fieldname": "verified_by", "label": _("Verified By"), "fieldtype": "Link", "options": "User", "width": 150},
		{"fieldname": "verified_on", "label": _("Verified On"), "fieldtype": "Datetime", "width": 150},
		{"fieldname": "archive_reference", "label": _("Filing Ref"), "fieldtype": "Data", "width": 120},
		{"fieldname": "remarks", "label": _("Remarks"), "fieldtype": "Small Text", "width": 220},
	]
	# make the Document column clickable for any DocType
	for r in rows:
		r["doctype_hidden"] = dt
	return cols, rows
