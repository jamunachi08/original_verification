"""bench --site test_site run-tests --app original_verification"""
import frappe
from frappe.tests.utils import FrappeTestCase

from original_verification import api
from original_verification.setup import ensure_role


class TestOriginalVerification(FrappeTestCase):
	def setUp(self):
		ensure_role()
		s = frappe.get_doc("Original Verification Settings")
		s.rules = []
		s.append("rules", {"document_type": "ToDo", "require_attachment": 1, "require_scan": 0, "allow_creator_to_verify": 1})
		s.save(ignore_permissions=True)
		self.todo = frappe.get_doc({"doctype": "ToDo", "description": "x"}).insert()

	def attach(self, name="a.txt"):
		return frappe.get_doc({"doctype": "File", "file_name": name, "content": b"abc" + name.encode(),
			"attached_to_doctype": "ToDo", "attached_to_name": self.todo.name}).insert()

	def test_needs_attachment_and_remarks(self):
		with self.assertRaises(frappe.ValidationError):
			api.verify("ToDo", self.todo.name, "Verified")
		self.attach()
		with self.assertRaises(frappe.ValidationError):
			api.verify("ToDo", self.todo.name, "Mismatch")  # remarks required
		self.assertEqual(api.verify("ToDo", self.todo.name, "Verified"), "Verified")

	def test_new_or_removed_attachment_resets_verification(self):
		self.attach("a.txt")
		api.verify("ToDo", self.todo.name, "Verified")
		self.attach("b.txt")
		self.assertEqual(api.get_status("ToDo", self.todo.name)["status"], "Pending")

	def test_one_record_per_document(self):
		self.attach()
		api.verify("ToDo", self.todo.name, "Verified")
		api.verify("ToDo", self.todo.name, "Mismatch", "page 2 missing")
		self.assertEqual(frappe.db.count("Original Verification", {"reference_name": self.todo.name}), 1)

	def test_bulk_isolates_failures(self):
		self.attach()
		other = frappe.get_doc({"doctype": "ToDo", "description": "no file"}).insert()  # nothing attached
		r = api.verify_many("ToDo", [self.todo.name, other.name], "Verified")
		self.assertEqual(r["done"], [self.todo.name])
		self.assertEqual(r["failed"][0]["name"], other.name)

	def test_versions_increment_and_history_is_kept(self):
		self.attach("a.txt")
		api.verify("ToDo", self.todo.name, "Verified")        # v1
		self.attach("b.txt")                                   # reset -> v2
		api.verify("ToDo", self.todo.name, "Verified")        # v3
		hist = api.get_history("ToDo", self.todo.name)
		self.assertEqual([h["version"] for h in hist], [3, 2, 1])
		self.assertEqual(api.get_status("ToDo", self.todo.name)["version"], 3)

	def test_scan_required_then_attached_and_comparable(self):
		s = frappe.get_doc("Original Verification Settings")
		s.rules[0].require_scan = 1
		s.save(ignore_permissions=True)
		self.attach("invoice.txt")
		with self.assertRaises(frappe.ValidationError):
			api.verify("ToDo", self.todo.name, "Verified")  # no scan
		scan = frappe.get_doc({"doctype": "File", "file_name": "scan.txt", "content": b"scan", "is_private": 1}).insert()
		api.verify("ToDo", self.todo.name, "Verified", scans=[scan.file_url])
		groups = [x["group"] for x in api.get_compare_sources("ToDo", self.todo.name)]
		self.assertTrue(any("Scan of original" in g for g in groups))

	def test_removed_attachment_is_archived_for_comparison(self):
		f = self.attach("old.txt")
		api.verify("ToDo", self.todo.name, "Verified")
		f.delete()
		groups = [x["group"] for x in api.get_compare_sources("ToDo", self.todo.name)]
		self.assertTrue(any("Previously attached" in g for g in groups))
		self.assertEqual(api.get_status("ToDo", self.todo.name)["status"], "Pending")

	def test_excel_scan_is_previewable(self):
		from openpyxl import Workbook
		import io
		wb = Workbook(); wb.active.append(["Item", "Total"]); wb.active.append(["Pipe", 35]); buf = io.BytesIO(); wb.save(buf)
		f = frappe.get_doc({"doctype": "File", "file_name": "scan.xlsx", "content": buf.getvalue(), "is_private": 1}).insert()
		self.assertIn("Pipe", api.get_file_preview(f.file_url)["html"])
