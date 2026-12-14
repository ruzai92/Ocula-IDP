from . import __version__ as app_version

app_name = "ocula_idp"
app_title = "Ocula IDP"
app_publisher = "Ahmad Ruzaini"
app_description = "OCR receipt extractor PoC"
app_email = "ahmad.ruzaini@ums.edu.my"
app_license = "MIT"

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# app_include_css = "/assets/ocula_idp/css/ocula_idp.css"
# app_include_js = "/assets/ocula_idp/js/ocula_idp.js"

# include js, css files in header of web template
# web_include_css = "/assets/ocula_idp/css/ocula_idp.css"
# web_include_js = "/assets/ocula_idp/js/ocula_idp.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "ocula_idp/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# page_js = {"page" : "public/js/file.js"}

# include js in doctype views
# doctype_js = {"doctype" : "public/js/doctype.js"}
# doctype_list_js = {"doctype" : "public/js/doctype_list.js"}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# website user home page (by Role)
# role_home_page = {
#	"Role": "home_page"
# }

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# Jinja
# ----------

# add methods and filters to jinja environment
# jinja = {
#	"methods": "ocula_idp.utils.jinja_methods",
#	"filters": "ocula_idp.utils.jinja_filters"
# }

# Installation
# ------------

# before_install = "ocula_idp.install.before_install"
# after_install = "ocula_idp.install.after_install"

# Uninstallation
# ------------

# before_uninstall = "ocula_idp.uninstall.before_uninstall"
# after_uninstall = "ocula_idp.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "ocula_idp.utils.before_app_install"
# after_app_install = "ocula_idp.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "ocula_idp.utils.before_app_uninstall"
# after_app_uninstall = "ocula_idp.utils.after_app_uninstall"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "ocula_idp.notifications.get_notification_config"

# Permissions
# -----------
# Permissions evaluated in scripted ways

# permission_query_conditions = {
#	"Event": "frappe.desk.doctype.event.event.get_permission_query_conditions",
# }
#
# has_permission = {
#	"Event": "frappe.desk.doctype.event.event.has_permission",
# }

# DocType Class
# ---------------
# Override standard doctype classes

# override_doctype_class = {
#	"ToDo": "custom_app.overrides.CustomToDo"
# }

# Document Events
# ---------------
# Hook on document methods and events

# doc_events = {
#	"*": {
#		"on_update": "method",
#		"on_cancel": "method",
#		"on_trash": "method"
#	}
# }

# Scheduled Tasks
# ---------------

# scheduler_events = {
#	"all": [
#		"ocula_idp.tasks.all"
#	],
#	"daily": [
#		"ocula_idp.tasks.daily"
#	],
#	"hourly": [
#		"ocula_idp.tasks.hourly"
#	],
#	"weekly": [
#		"ocula_idp.tasks.weekly"
#	],
#	"monthly": [
#		"ocula_idp.tasks.monthly"
#	],
# }

# Testing
# -------

# before_tests = "ocula_idp.install.before_tests"

# Overriding Methods
# ------------------------------
#
# override_whitelisted_methods = {
#	"frappe.desk.doctype.event.event.get_events": "ocula_idp.event.get_events"
# }
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
#	"Task": "ocula_idp.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# ignore_links_on_delete = ["Communication", "ToDo"]

# Request Events
# ----------------
# before_request = ["ocula_idp.utils.before_request"]
# after_request = ["ocula_idp.utils.after_request"]

# Job Events
# ----------
# before_job = ["ocula_idp.utils.before_job"]
# after_job = ["ocula_idp.utils.after_job"]

# User Data Protection
# --------------------

# user_data_fields = [
#	{
#		"doctype": "{doctype_1}",
#		"filter_by": "{filter_by}",
#		"redact_fields": ["{field_1}", "{field_2}"],
#		"partial": 1,
#	},
#	{
#		"doctype": "{doctype_2}",
#		"filter_by": "{filter_by}",
#		"partial": 1,
#	},
#	{
#		"doctype": "{doctype_3}",
#		"strict": False,
#	},
#	{
#		"doctype": "{doctype_4}"
#	}
# ]

# Authentication and authorization
# --------------------------------

# auth_hooks = [
#	"ocula_idp.auth.validate"
# ]


scheduler_events = {
    "hourly": ["ocula_idp.tasks.delete_old_uploads"],
}
