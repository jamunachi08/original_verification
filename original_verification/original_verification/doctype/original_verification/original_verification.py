import frappe
from frappe import _
from frappe.model.document import Document

from original_verification.events import ov_name


class OriginalVerification(Document):
	def autoname(self):
		self.name = ov_name(self.reference_doctype, self.reference_name)

	def on_trash(self):
		if "System Manager" not in frappe.get_roles():
			frappe.throw(_("Verification records cannot be deleted."), frappe.PermissionError)
