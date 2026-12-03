frappe.ui.form.on("Original Verification Settings", {
	refresh(frm) {
		frm.add_custom_button(__("Test reader"), () => {
			if (frm.is_dirty()) return frappe.msgprint(__("Save the settings first, then test."));
			frappe.show_alert({ message: __("Testing… the first run loads the OCR models and can take a few seconds."), indicator: "blue" });
			frappe.xcall("original_verification.api.test_reader").then((r) => {
				const yes = (b) => (b ? "✅" : "❌");
				frappe.msgprint({
					title: __("Reader test"), indicator: r.ok ? "green" : "red", wide: true,
					message: `<p>${__("Mode")}: <b>${frappe.utils.escape_html(r.mode)}</b> · ${__("method used")}: <b>${frappe.utils.escape_html(r.method)}</b></p>
						<p>${yes(r.engines.rapidocr)} OCR (RapidOCR) &nbsp; ${yes(r.engines.tesseract)} Tesseract &nbsp; ${yes(r.engines.ai_key)} ${__("Claude API key saved")}</p>
						<p>${__("The test picture says: 'Invoice 4166194430 Total 269.28 Date 19/08/2026'. The reader returned:")}</p>
						<pre style="white-space:pre-wrap">${frappe.utils.escape_html(r.text || __("(nothing)"))}</pre>
						${r.note ? `<p class="text-muted">${frappe.utils.escape_html(r.note)}</p>` : ""}`,
				});
			});
		});
	},
});
