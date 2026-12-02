/* Original Verification: adds a "Verify Original" button to every DocType listed in Original Verification Settings. */
(function () {
	const doctypes = frappe.boot.original_verification_rules || [];
	const esc = frappe.utils.escape_html;
	const API = "original_verification.api.";

	doctypes.forEach((dt) => {
		frappe.ui.form.on(dt, {
			refresh(frm) {
				if (frm.is_new() || frm.doc.docstatus === 2) return;
				frappe.xcall(API + "get_status", { doctype: frm.doctype, name: frm.doc.name }).then((s) => {
					if (!s.enabled) return;
					const colour = { Verified: "green", Pending: "orange", Mismatch: "red", "Original Not Received": "red" }[s.status] || "gray";
					frm.dashboard.add_indicator(s.version ? __("Original: {0} (v{1})", [__(s.status), s.version]) : __("Original: {0}", [__(s.status)]), colour);
					if (s.version) frm.add_custom_button(__("Verification History"), () => history_dialog(frm), __("Original"));
					if (s.required && s.status !== "Verified" && frm.doc.docstatus === 0) {
						frm.set_intro(__("The attachments must be verified against the original before this can be submitted."), "orange");
					}
					if (s.stale_reason && s.status === "Pending") frm.set_intro(__("Verification reset: {0}", [esc(s.stale_reason)]), "orange");
					if (s.can_verify) {
						frm.add_custom_button(__("Verify Original"), () => verify_dialog(frm, s), __("Original"));
					}
				});
			},
		});
	});

	function history_dialog(frm) {
		frappe.xcall(API + "get_history", { doctype: frm.doctype, name: frm.doc.name }).then((rows) => {
			const body = rows.map((r) => `<tr><td>v${r.version}</td><td>${esc(__(r.status))}</td><td>${esc(r.verified_by || "")}</td>
				<td>${esc(frappe.datetime.str_to_user(r.verified_on) || "")}</td><td>${esc(r.remarks || "")}${r.archive_reference ? `<div class="text-muted small">${esc(r.archive_reference)}</div>` : ""}
				<div class="text-muted small" style="white-space:pre-line">${esc(r.files_checked || "")}</div></td></tr>`).join("");
			frappe.msgprint({ title: __("Verification History"), wide: true,
				message: `<table class="table table-bordered table-sm"><thead><tr><th>${__("Version")}</th><th>${__("Result")}</th><th>${__("By")}</th><th>${__("On")}</th><th>${__("Details / files checked")}</th></tr></thead><tbody>${body}</tbody></table>` });
		});
	}

	function verify_dialog(frm, s) {
		const files = s.attachments.length
			? s.attachments.map((f) => `<div style="margin:4px 0"><a href="${esc(f.file_url)}" target="_blank">${esc(f.file_name)}</a></div>`).join("")
			: `<div class="text-danger">${__("Nothing is attached.")}</div>`;
		const d = new frappe.ui.Dialog({
			title: __("Verify against the original"),
			fields: [
				{ fieldtype: "HTML", fieldname: "files", options: `<p class="text-muted">${__("Open each attachment and compare it with the paper original.")}</p>${files}` },
				{ fieldtype: "Select", fieldname: "outcome", label: __("Result"), reqd: 1, default: "Verified",
				  options: [{ label: __("Verified: matches the original"), value: "Verified" }, { label: __("Mismatch: differs from the original"), value: "Mismatch" },
				            { label: __("Original not received"), value: "Original Not Received" }] },
				{ fieldtype: "Small Text", fieldname: "remarks", label: __("Remarks"), description: __("Required unless Verified"), default: s.remarks },
				{ fieldtype: "Data", fieldname: "archive_reference", label: __("Filing reference (optional)"), default: s.archive_reference },
			],
			primary_action_label: __("Save"),
			primary_action(v) {
				frappe.xcall(API + "verify", { doctype: frm.doctype, name: frm.doc.name, ...v }).then(() => {
					d.hide();
					frappe.show_alert({ message: __("Saved"), indicator: "green" });
					frm.reload_doc();
				});
			},
		});
		d.show();
	}
})();

/* Bulk: tick several documents in the list view -> Actions -> Verify Originals */
(function () {
	const doctypes = frappe.boot.original_verification_rules || [];
	const esc = frappe.utils.escape_html;

	function bulk_dialog(listview) {
		const names = listview.get_checked_items(true);
		if (!names.length) return frappe.msgprint(__("Tick the documents you have checked first."));
		const d = new frappe.ui.Dialog({
			title: __("Verify {0} document(s) against the originals", [names.length]),
			fields: [
				{ fieldtype: "HTML", options: `<p class="text-muted">${names.map(esc).join(", ")}</p>` },
				{ fieldtype: "Check", fieldname: "confirm", label: __("I have compared the attachments of every selected document with its original"), reqd: 1 },
				{ fieldtype: "Select", fieldname: "outcome", label: __("Result"), reqd: 1, default: "Verified",
				  options: [{ label: __("Verified: matches the original"), value: "Verified" }, { label: __("Mismatch: differs from the original"), value: "Mismatch" },
				            { label: __("Original not received"), value: "Original Not Received" }] },
				{ fieldtype: "Small Text", fieldname: "remarks", label: __("Remarks"), description: __("Required unless Verified") },
				{ fieldtype: "Data", fieldname: "archive_reference", label: __("Filing reference (optional, e.g. the folder or box holding the originals)") },
			],
			primary_action_label: __("Save"),
			primary_action(v) {
				frappe.xcall("original_verification.api.verify_many", { doctype: listview.doctype, names, outcome: v.outcome,
					remarks: v.remarks, archive_reference: v.archive_reference }).then((r) => {
					d.hide();
					const bad = r.failed.map((f) => `<li><b>${esc(f.name)}</b>: ${esc(f.reason)}</li>`).join("");
					frappe.msgprint({ title: __("Done"), indicator: r.failed.length ? "orange" : "green",
						message: __("{0} saved.", [r.done.length]) + (bad ? `<br><br>${__("{0} not saved:", [r.failed.length])}<ul>${bad}</ul>` : "") });
					listview.refresh();
				});
			},
		});
		d.show();
	}

	function patch() {
		if (!frappe.views || !frappe.views.ListView) return setTimeout(patch, 500);
		const proto = frappe.views.ListView.prototype, original = proto.refresh;
		proto.refresh = function () {
			const out = original.apply(this, arguments);
			if (doctypes.includes(this.doctype) && !this._ov_bulk) {
				this._ov_bulk = true;
				this.page.add_actions_menu_item(__("Verify Originals"), () => bulk_dialog(this), true);
			}
			return out;
		};
	}
	if (doctypes.length) patch();
})();
