"""Pure tests (no bench):  python -m unittest original_verification.tests.test_matcher"""
import io
import unittest
import zipfile

from original_verification import matcher, reader

INV = """Tax Invoice No 4166194430  Date 19/08/2026  Customer 135834985  VAT 310365219100003
.COM Domain Renewal 84.43  Ultimate Domain Protection 149.00  Subtotal 233.43  Taxes 35.12  Fees 0.73  Total (AED) 269.28"""
WAYBILL = """Shipping Document SMSA Express TIN 300057426910003 Date 11/22/2026 Employee Number 13584
Total Packages 1 Total Weight 0.10 Kg Declared value for custom 10 Saudi Riyal Amount after VAT 127.01"""


class TestMatcher(unittest.TestCase):
	def test_same_document_with_arabic_digits_and_ocr_noise(self):
		noisy = INV.replace("269.28", "٢٦٩٫٢٨").replace("Domain", "Domaln")
		self.assertEqual(matcher.compare_texts(INV, noisy)["verdict"], "same")

	def test_unrelated_documents_are_different(self):
		r = matcher.compare_texts(INV, WAYBILL)
		self.assertEqual(r["verdict"], "different")
		self.assertIn("amount 269.28", r["only_a"])

	def test_changed_total_is_never_same(self):
		r = matcher.compare_texts(INV, INV.replace("269.28", "962.82").replace("233.43", "329.34"))
		self.assertNotEqual(r["verdict"], "same")
		self.assertIn("amount 962.82", r["only_b"])

	def test_unreadable_is_reported_not_guessed(self):
		self.assertEqual(matcher.compare_texts("", INV)["verdict"], "unreadable")

	def test_same_purchase_in_two_documents_is_at_least_partial(self):
		page = "Checkout Subtotal AED 233.43 Taxes AED 35.85 Total AED 269.28 Review order Billing Information Riyadh"
		receipt = "Receipt 4166194430 Date 19/08/2026 Subtotal 233.43 Taxes 35.12 Fees 0.73 Total (AED) 269.28 Balance Due 0.00 Riyadh"
		self.assertEqual(matcher.compare_texts(page, receipt)["verdict"], "partial")

	def test_dates_compare_across_formats(self):
		a = matcher.signals("Date 19/08/2026")["date"]
		b = matcher.signals("2026-08-19")["date"]
		self.assertEqual(a, b)


class TestReader(unittest.TestCase):
	@unittest.skipUnless(reader.engines()["rapidocr"] or reader.engines()["tesseract"], "no OCR engine installed")
	def test_ocr_reads_a_generated_picture(self):
		from PIL import Image, ImageDraw, ImageFont
		im = Image.new("RGB", (1100, 260), "white"); d = ImageDraw.Draw(im)
		f = ImageFont.load_default(size=44)
		d.text((30, 40), "Invoice 4166194430", fill="black", font=f); d.text((30, 110), "Total AED 269.28", fill="black", font=f)
		b = io.BytesIO(); im.save(b, "PNG")
		r = reader.extract("x.png", b.getvalue(), {"reader": "OCR"})
		self.assertIn("269.28", r["text"])


	def test_docx_and_csv_are_read(self):
		doc = '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Invoice 4166194430 Total 269.28 مرحبا</w:t></w:r></w:p></w:body></w:document>'
		b = io.BytesIO()
		with zipfile.ZipFile(b, "w") as z:
			z.writestr("word/document.xml", doc)
		r = reader.extract("a.docx", b.getvalue(), {"reader": "Built-in"})
		self.assertIn("269.28", r["text"])
		self.assertIn("4166194430", reader.extract("a.csv", b"no,total\n4166194430,269.28", {"reader": "Built-in"})["text"])

	def test_picture_without_reader_says_so_instead_of_staying_silent(self):
		r = reader.extract("a.png", b"not really a png", {"reader": "Built-in"})
		self.assertEqual(r["text"], "")
		self.assertIn("ocr", r["note"].lower())


if __name__ == "__main__":
	unittest.main()
