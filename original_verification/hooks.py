app_name = "original_verification"
app_title = "Original Verification"
app_publisher = "AlphaX"
app_description = "Verify document attachments against the physical originals, for any DocType"
app_email = "dev@alphax.example"
app_license = "MIT"

app_include_js = "original_verification.bundle.js"  # hashed bundle: browsers cannot keep a stale copy
boot_session = "original_verification.setup.boot_session"
after_install = "original_verification.setup.ensure_role"
after_migrate = "original_verification.setup.ensure_role"

doc_events = {
	"*": {"before_submit": "original_verification.events.before_submit"},
	"File": {
		"after_insert": "original_verification.events.file_added",
		"on_trash": "original_verification.events.file_removed",
	},
}
