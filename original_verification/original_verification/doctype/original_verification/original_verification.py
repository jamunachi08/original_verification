import hashlib

import frappe
from frappe import _
from frappe.model.document import Document


class OriginalVerification(Document):
	def autoname(self):
		# one record per document, enforced by the primary key
		self.name = hashlib.sha1(f"{self.reference_doctype}|{self.reference_name}".encode()).hexdigest()[:20]

	def on_trash(self):
		if "System Manager" not in frappe.get_roles():
			frappe.throw(_("Verification records cannot be deleted."), frappe.PermissionError)
