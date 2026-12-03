/* Original Verification: adds an "Original" menu (Verify / Compare / History) to every DocType listed in
   Original Verification Settings, plus a bulk action in the list view. */
(function () {
	const doctypes = frappe.boot.original_verification_rules || [];
	const esc = frappe.utils.escape_html;
	const API = "original_verification.api.";
	const IMG_EXT = [".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"], OFFICE_EXT = [".xlsx", ".xlsm", ".xls", ".csv", ".docx"];
	const ext_of = (n) => { const m = (n || "").toLowerCase().split("?")[0].match(/\.[a-z0-9]+$/); return m ? m[0] : ""; };
	const kind_of = (n) => { const e = ext_of(n); return IMG_EXT.includes(e) ? "image" : e === ".pdf" ? "pdf" : OFFICE_EXT.includes(e) ? "office" : "other"; };
	const ACCEPT = "image/*,application/pdf,.xlsx,.xlsm,.xls,.csv,.docx,.doc";
	if (!document.getElementById("ov-css")) {
		$(`<style id="ov-css">.ov-office{overflow:auto;max-height:70vh;border:1px solid var(--border-color);padding:8px;background:var(--card-bg)}
		.ov-office table{border-collapse:collapse}.ov-office td{border:1px solid var(--border-color);padding:2px 6px;font-size:12px;vertical-align:top}</style>`).appendTo("head");
	}
	const VERDICT = { same: ["green", __("Looks the same")], partial: ["orange", __("Partly different")], different: ["red", __("Different document")],
		unreadable: ["gray", __("Could not read")], none: ["gray", __("Nothing to compare")] };
	const pill = (v) => `<span class="indicator-pill ${VERDICT[v][0]}">${VERDICT[v][1]}</span>`;
	const list = (arr) => (arr || []).map((x) => `<code>${esc(x)}</code>`).join(" ");
	function render_check(res) {
		const rows = res.pairs.map((p) => `<tr><td dir="auto">${esc(p.attachment)}</td><td dir="auto">${esc(p.scan)}</td><td>${pill(p.verdict)}<div class="text-muted small">${Math.round(p.score * 100)}%</div></td>
			<td class="small">${p.only_attachment.length ? `<div>${__("Only in attachment")}: ${list(p.only_attachment)}</div>` : ""}
			${p.only_scan.length ? `<div>${__("Only in scan")}: ${list(p.only_scan)}</div>` : ""}${p.note ? `<div class="text-muted">${esc(p.note)}</div>` : ""}</td></tr>`).join("");
		const unread = res.unreadable.map((u) => `<div class="small">⚠ <b dir="auto">${esc(u.file)}</b>: ${esc(u.reason)}</div>`).join("");
		return `<div style="margin:8px 0"><b>${__("Automatic check")}</b> ${pill(res.overall)} <span class="text-muted">${esc(res.summary)}</span>
			<div class="text-muted small">${__("Reader")}: ${esc(res.reader)}. ${__("A screening aid only: you decide.")}</div>
			${rows ? `<div style="overflow:auto;max-height:260px"><table class="table table-bordered table-sm"><thead><tr><th>${__("Attachment")}</th><th>${__("Scan of original")}</th><th>${__("Result")}</th><th>${__("Differences")}</th></tr></thead><tbody>${rows}</tbody></table></div>` : ""}${unread}</div>`;
	}
	const OUTCOMES = () => [
		{ label: __("Verified: matches the original"), value: "Verified" },
		{ label: __("Mismatch: differs from the original"), value: "Mismatch" },
		{ label: __("Original not received"), value: "Original Not Received" },
	];

	doctypes.forEach((dt) => {
		frappe.ui.form.on(dt, {
			refresh(frm) {
				if (frm.is_new() || frm.doc.docstatus === 2) return;
				frappe.xcall(API + "get_status", { doctype: frm.doctype, name: frm.doc.name }).then((s) => {
					if (!s.enabled) return;
					const colour = { Verified: "green", Pending: "orange", Mismatch: "red", "Original Not Received": "red" }[s.status] || "gray";
					frm.dashboard.add_indicator(s.version ? __("Original: {0} (v{1})", [__(s.status), s.version]) : __("Original: {0}", [__(s.status)]), colour);
					if (s.required && s.status !== "Verified" && frm.doc.docstatus === 0) {
						frm.set_intro(__("The attachments must be verified against the original before this can be submitted."), "orange");
					}
					if (s.stale_reason && s.status === "Pending") frm.set_intro(__("Verification reset: {0}", [esc(s.stale_reason)]), "orange");
					if (s.scans && s.scans.length) frm.dashboard.add_indicator(__("Scans of original: {0}", [s.scans.length]), "blue");
					const group = __("Original");
					if (s.can_verify) frm.add_custom_button(__("Verify Original"), () => verify_dialog(frm, s), group);
					if (s.is_verifier) frm.add_custom_button(__("Compare Files"), () => compare_dialog(frm), group);
					if (s.version) frm.add_custom_button(__("Verification History"), () => history_dialog(frm), group);
				});
			},
		});
	});

	// ------------------------------------------------------------------ upload
	async function upload(file) {
		const fd = new FormData();
		fd.append("file", file, file.name);
		fd.append("is_private", "1");
		fd.append("folder", "Home/Attachments");
		const res = await fetch("/api/method/upload_file", { method: "POST", headers: { "X-Frappe-CSRF-Token": frappe.csrf_token }, body: fd, credentials: "same-origin" });
		if (!res.ok) throw new Error(__("Upload failed"));
		return (await res.json()).message.file_url;
	}

	// ------------------------------------------------------------------ verify
	function verify_dialog(frm, s) {
		const v = s.next_version || 1;
		const stem = (frm.doc.name || "").replace(/[^\w\-]+/g, "_");
		const files = s.attachments.length
			? s.attachments.map((f) => `<div style="margin:4px 0">📎 <a href="${esc(f.file_url)}" target="_blank">${esc(f.file_name)}</a></div>`).join("")
			: `<div class="text-danger">${__("Nothing is attached.")}</div>`;
		let picked = []; // { file, url }  url is set once uploaded (so Compare first and Save never upload twice)
		async function ensure_uploaded() { for (const p of picked) if (!p.url) p.url = await upload(p.file); }
		const d = new frappe.ui.Dialog({
			title: __("Verify against the original: version {0}", [v]),
			fields: [
				{ fieldtype: "HTML", fieldname: "files", options: `<div class="text-muted">${__("Attached to this document")}</div>${files}` },
				{ fieldtype: "HTML", fieldname: "scan", options: `
					<div style="margin-top:14px;padding:12px;border:1px dashed var(--border-color);border-radius:8px">
						<div><b>${__("Scan of the original")}</b> <span class="text-muted">${s.require_scan ? __("(required)") : __("(optional)")}</span></div>
						<div class="text-muted small" style="margin:2px 0 8px">${__("Images, PDF, Excel (.xlsx .xls .csv) and Word (.docx) are accepted. Saved as")} <code>${esc(stem)}_v${v}_original_1.&lt;ext&gt;</code></div>
						<button type="button" class="btn btn-default btn-sm" id="ov-cam">📷 ${__("Scan / take photo")}</button>
						<button type="button" class="btn btn-default btn-sm" id="ov-up">⬆ ${__("Upload scan file")}</button>
						<input type="file" id="ov-in-cam" accept="image/*" capture="environment" class="hidden">
						<input type="file" id="ov-in-up" accept="${ACCEPT}" multiple class="hidden">
						<div id="ov-list" style="margin-top:8px"></div>
						<button type="button" class="btn btn-default btn-sm" id="ov-check" style="margin-top:6px">🔍 ${__("Check scan against attachments")}</button>
						<div id="ov-result"></div>
					</div>` },
				{ fieldtype: "Select", fieldname: "outcome", label: __("Result"), reqd: 1, default: "Verified", options: OUTCOMES() },
				{ fieldtype: "Small Text", fieldname: "remarks", label: __("Remarks"), description: __("Required unless Verified") },
				{ fieldtype: "Data", fieldname: "archive_reference", label: __("Filing reference (optional)"), default: s.archive_reference },
			],
			primary_action_label: __("Save"),
			secondary_action_label: __("Compare first"),
			async secondary_action() {
				d.disable_primary_action();
				try {
					await ensure_uploaded();
					// the scans you just chose take part in the comparison even though they are not saved yet
					compare_dialog(frm, picked.map((p) => ({ group: __("Scan to be saved (v{0})", [v]), label: p.file.name, url: p.url, kind: kind_of(p.file.name), pending: true })));
				} catch (e) { /* server message shown */ }
				d.enable_primary_action();
			},
			async primary_action(val) {
				d.disable_primary_action();
				try {
					await ensure_uploaded();
					const urls = picked.map((p) => p.url);
					let ack = 0, remarks = val.remarks;
					if (urls.length) {
						const res = await run_check(urls);
						if (val.outcome !== "Verified" && !(remarks || "").trim() && res.overall !== "same") remarks = res.summary;
						if (val.outcome === "Verified" && res.overall !== "same" && res.overall !== "none") {
							if (res.blocked) {
								frappe.msgprint({ title: __("Does not match"), indicator: "red", message: __("The automatic check says these are different documents, so this cannot be marked Verified. Choose Mismatch, or attach the correct scan.") });
								return d.enable_primary_action();
							}
							if (!(remarks || "").trim()) {
								frappe.msgprint({ title: __("Add a remark"), indicator: "orange", message: __("The automatic check found differences ({0}). Write a remark explaining why you are verifying anyway, or choose Mismatch.", [esc(res.summary)]) });
								return d.enable_primary_action();
							}
							const ok = await new Promise((resolve) => frappe.confirm(__("The automatic check says: {0}. Verify anyway?", [esc(res.summary)]), () => resolve(true), () => resolve(false)));
							if (!ok) return d.enable_primary_action();
							ack = 1;
						}
					}
					await frappe.xcall(API + "verify", { doctype: frm.doctype, name: frm.doc.name, outcome: val.outcome, remarks,
						archive_reference: val.archive_reference, scans: JSON.stringify(urls), acknowledge: ack });
					d.hide();
					frappe.show_alert({ message: __("Saved as version {0}", [v]), indicator: "green" });
					frm.reload_doc();
				} catch (e) {
					d.enable_primary_action();
				}
			},
		});
		async function run_check(urls) {
			$w.find("#ov-result").html(`<div class="text-muted small">${__("Reading and comparing the files…")}</div>`);
			const res = await frappe.xcall(API + "auto_check", { doctype: frm.doctype, name: frm.doc.name, scans: JSON.stringify(urls) });
			$w.find("#ov-result").html(render_check(res));
			return res;
		}
		const $w = d.$wrapper;
		const ICON = { image: "🖼", pdf: "📄", office: "📊", other: "📎" };
		function draw() {
			$w.find("#ov-list").html(picked.map((p, i) => {
				const f = p.file, k = kind_of(f.name);
				const thumb = k === "image" ? `<img src="${URL.createObjectURL(f)}" style="height:44px;border:1px solid var(--border-color);margin-inline-end:8px;vertical-align:middle">` : ICON[k] + " ";
				return `<div style="margin:4px 0">${thumb}<span dir="auto">${esc(f.name)}</span> → <code>${esc(stem)}_v${v}_original_${i + 1}${esc(ext_of(f.name))}</code>
					<a href="#" data-rm="${i}" style="margin-inline-start:8px">✕</a></div>`;
			}).join(""));
			$w.find("[data-rm]").off("click").on("click", function (e) { e.preventDefault(); picked.splice($(this).data("rm"), 1); draw(); });
		}
		$w.on("click", "#ov-check", async () => {
			if (!picked.length) return frappe.msgprint(__("Choose the scan of the original first."));
			try { await ensure_uploaded(); await run_check(picked.map((p) => p.url)); } catch (e) { $w.find("#ov-result").empty(); }
		});
		$w.on("click", "#ov-cam", () => $w.find("#ov-in-cam").click());
		$w.on("click", "#ov-up", () => $w.find("#ov-in-up").click());
		$w.on("change", "#ov-in-cam, #ov-in-up", function () {
			picked = picked.concat(Array.from(this.files || []).map((file) => ({ file, url: null })));
			this.value = ""; draw();
		});
		d.show();
	}

	// ------------------------------------------------------------------ compare
	function compare_dialog(frm, extra = []) {
		frappe.xcall(API + "get_compare_sources", { doctype: frm.doctype, name: frm.doc.name }).then((saved) => {
			const src = saved.map((x) => ({ ...x, kind: x.kind || kind_of(x.label) })).concat(extra);
			if (!src.length) return frappe.msgprint(__("There are no files to compare yet."));
			const opts = src.map((x) => ({ label: `${x.group}: ${x.label}`, value: x.url }));
			const by_url = Object.fromEntries(src.map((x) => [x.url, x]));
			const attached_now = __("Attached now");
			const current = src.filter((x) => x.group === attached_now);
			const others = src.filter((x) => x.group !== attached_now);
			const d = new frappe.ui.Dialog({
				title: __("Compare files"), size: "extra-large",
				fields: [
					{ fieldtype: "Select", fieldname: "left", label: __("Left"), options: opts, default: (current[0] || src[0]).url, change: () => render() },
					{ fieldtype: "Column Break" },
					{ fieldtype: "Select", fieldname: "right", label: __("Right"), options: opts, default: (extra[0] || others[0] || current[1] || src[0]).url, change: () => render() },
					{ fieldtype: "Section Break" },
					{ fieldtype: "Select", fieldname: "mode", label: __("View"), default: "side",
					  options: [{ label: __("Side by side"), value: "side" }, { label: __("Overlay (slider)"), value: "overlay" }, { label: __("Difference (images)"), value: "diff" }],
					  change: () => render() },
					{ fieldtype: "HTML", fieldname: "banner" },
					{ fieldtype: "HTML", fieldname: "view" },
				],
			});
			let seq = 0;
			function banner(L, R) {
				const my = ++seq, b = d.fields_dict.banner.$wrapper;
				if (!L || !R || L.url === R.url) return b.empty();
				b.html(`<div class="text-muted small">${__("Checking content…")}</div>`);
				frappe.xcall(API + "compare_pair", { left_url: L.url, right_url: R.url }).then((r) => {
					if (my !== seq) return;
					b.html(`<div style="margin:6px 0">${pill(r.verdict)} <span class="text-muted small">${Math.round(r.score * 100)}% ${__("content match")}</span>
						${r.only_a.length ? `<div class="small">${__("Only in left")}: ${list(r.only_a)}</div>` : ""}${r.only_b.length ? `<div class="small">${__("Only in right")}: ${list(r.only_b)}</div>` : ""}
						${(r.notes || []).map((n) => `<div class="text-muted small">${esc(n)}</div>`).join("")}</div>`);
				}).catch(() => b.empty());
			}
			const pane = (x, style = "") => !x ? "" :
				x.kind === "image" ? `<img src="${esc(x.url)}" style="${style}">` :
				x.kind === "pdf" ? `<iframe src="${esc(x.url)}" style="width:100%;height:70vh;border:1px solid var(--border-color)"></iframe>` :
				x.kind === "office" ? `<div class="ov-office" data-url="${esc(x.url)}">${__("Loading preview…")}</div>` :
				`<a href="${esc(x.url)}" target="_blank">${__("Open {0}", [esc(x.label)])}</a>`;
			function render() {
				const L = by_url[d.get_value("left")], R = by_url[d.get_value("right")], mode = d.get_value("mode");
				const w = d.fields_dict.view.$wrapper;
				const both_img = L && R && L.kind === "image" && R.kind === "image";
				if (w.data("checked") !== L.url + "|" + R.url) { w.data("checked", L.url + "|" + R.url); banner(L, R); }
				let html = "";
				if (mode !== "side" && !both_img) html += `<div class="text-muted small">${__("Overlay and difference need two images; showing side by side.")}</div>`;
				if (mode === "side" || !both_img) {
					html += `<div style="margin:6px 0">${__("Zoom (images)")} <input type="range" min="50" max="300" value="100" id="ov-z"></div>
						<div style="display:grid;grid-template-columns:1fr 1fr;gap:12px">
						<div style="overflow:auto;max-height:70vh" class="ov-p">${pane(L, "width:100%")}<div class="text-muted small">${esc(L.group)}: ${esc(L.label)}</div></div>
						<div style="overflow:auto;max-height:70vh" class="ov-p">${pane(R, "width:100%")}<div class="text-muted small">${esc(R.group)}: ${esc(R.label)}</div></div></div>`;
				} else if (mode === "overlay") {
					html += `<div style="margin:6px 0">${__("Left")} <input type="range" min="0" max="100" value="50" id="ov-o" style="width:60%"> ${__("Right")}</div>
						<div style="position:relative;max-height:75vh;overflow:auto"><img src="${esc(L.url)}" style="width:100%;display:block">
						<img id="ov-top" src="${esc(R.url)}" style="position:absolute;inset:0;width:100%;opacity:.5"></div>`;
				} else {
					html += `<div class="text-muted small" style="margin:6px 0">${__("Black = identical. Bright areas differ. Works best when both images are the same size and orientation.")}</div>
						<div style="position:relative;max-height:75vh;overflow:auto;background:#fff;isolation:isolate"><img src="${esc(L.url)}" style="width:100%;display:block">
						<img src="${esc(R.url)}" style="position:absolute;inset:0;width:100%;mix-blend-mode:difference"></div>`;
				}
				w.html(html);
				w.find("#ov-z").on("input", function () { w.find(".ov-p img").css("width", this.value + "%"); });
				w.find("#ov-o").on("input", function () { w.find("#ov-top").css("opacity", this.value / 100); });
				w.find(".ov-office").each(function () {
					const $e = $(this);
					frappe.xcall(API + "get_file_preview", { file_url: $e.attr("data-url") })
						.then((r) => $e.html(r.html)).catch(() => $e.text(__("Preview not available")));
				});
			}
			d.show();
			render();
		});
	}

	// ------------------------------------------------------------------ history
	function history_dialog(frm) {
		frappe.xcall(API + "get_history", { doctype: frm.doctype, name: frm.doc.name }).then((rows) => {
			const links = (arr) => (arr || []).map((f) => `<a href="${esc(f.url)}" target="_blank">${esc(f.name)}</a>`).join(", ");
			const body = rows.map((r) => `<tr><td>${r.version ? "v" + r.version : ""}</td><td>${esc(__(r.status))}</td><td>${esc(r.verified_by || "")}</td>
				<td>${esc(frappe.datetime.str_to_user(r.verified_on) || "")}</td><td>${esc(r.remarks || "")}${r.archive_reference ? `<div class="text-muted small">${esc(r.archive_reference)}</div>` : ""}
				<div class="text-muted small" style="white-space:pre-line">${esc(r.files_checked || "")}</div>
				${r.scan_files.length ? `<div class="small">${__("Scans")}: ${links(r.scan_files)}</div>` : ""}
				${r.archived_files.length ? `<div class="small">${__("Removed file kept")}: ${links(r.archived_files)}</div>` : ""}</td></tr>`).join("");
			frappe.msgprint({ title: __("Verification History"), wide: true,
				message: `<table class="table table-bordered table-sm"><thead><tr><th>${__("Version")}</th><th>${__("Result")}</th><th>${__("By")}</th><th>${__("On")}</th><th>${__("Details")}</th></tr></thead><tbody>${body}</tbody></table>` });
		});
	}

	// ------------------------------------------------------------------ bulk (list view)
	function bulk_dialog(listview) {
		const names = listview.get_checked_items(true);
		if (!names.length) return frappe.msgprint(__("Tick the documents you have checked first."));
		const d = new frappe.ui.Dialog({
			title: __("Verify {0} document(s) against the originals", [names.length]),
			fields: [
				{ fieldtype: "HTML", options: `<p class="text-muted">${names.map(esc).join(", ")}</p><p class="text-muted small">${__("Document types that require a scan must be verified one by one.")}</p>` },
				{ fieldtype: "Check", fieldname: "confirm", label: __("I have compared the attachments of every selected document with its original"), reqd: 1 },
				{ fieldtype: "Select", fieldname: "outcome", label: __("Result"), reqd: 1, default: "Verified", options: OUTCOMES() },
				{ fieldtype: "Small Text", fieldname: "remarks", label: __("Remarks"), description: __("Required unless Verified") },
				{ fieldtype: "Data", fieldname: "archive_reference", label: __("Filing reference (optional, e.g. the folder or box holding the originals)") },
			],
			primary_action_label: __("Save"),
			primary_action(v) {
				frappe.xcall(API + "verify_many", { doctype: listview.doctype, names, outcome: v.outcome, remarks: v.remarks, archive_reference: v.archive_reference }).then((r) => {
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
