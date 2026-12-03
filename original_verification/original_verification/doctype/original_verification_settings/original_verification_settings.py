from frappe.model.document import Document


class OriginalVerificationSettings(Document):
	def validate(self):
		if self.reader == "Built-in + Tesseract OCR":  # value used by version 0.6
			self.reader = "OCR"
