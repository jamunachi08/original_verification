import frappe

ROLE = "Original Verifier"


def ensure_role(*args, **kwargs):
	if not frappe.db.exists("Role", ROLE):
		frappe.get_doc({"doctype": "Role", "role_name": ROLE, "desk_access": 1}).insert(ignore_permissions=True)


def boot_session(bootinfo):
	"""Hand the list of enabled DocTypes to the browser so the button appears on those forms only."""
	try:
		s = frappe.get_cached_doc("Original Verification Settings")
		bootinfo.original_verification_rules = [r.document_type for r in s.rules]
	except Exception:
		bootinfo.original_verification_rules = []
