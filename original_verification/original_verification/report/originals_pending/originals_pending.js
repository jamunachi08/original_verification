frappe.query_reports["Originals Pending"] = {
	filters: [
		{ fieldname: "document_type", label: __("Document Type"), fieldtype: "Link", options: "DocType", reqd: 1,
		  get_query: () => ({ filters: { name: ["in", frappe.boot.original_verification_rules || []] } }) },
		{ fieldname: "from_date", label: __("From"), fieldtype: "Date", default: frappe.datetime.add_months(frappe.datetime.get_today(), -3) },
		{ fieldname: "to_date", label: __("To"), fieldtype: "Date", default: frappe.datetime.get_today() },
		{ fieldname: "only_open", label: __("Only not yet verified"), fieldtype: "Check", default: 1 },
	],
};
