app_name = "buy_in_minutes"
app_title = "Buy In Minutes"
app_publisher = "ADDON-S"
app_description = "Vue.js ecommerce application for ERPNext"
app_email = "nijin@addon-s.com"
app_license = "mit"

# Apps
# ------------------

# Lead, Supplier, Item, Sales Order etc. come from ERPNext
required_apps = ["erpnext"]

# Each item in the list will be shown as an app in the apps page
# add_to_apps_screen = [
# 	{
# 		"name": "buy_in_minutes",
# 		"logo": "/assets/buy_in_minutes/logo.png",
# 		"title": "Buy In Minutes",
# 		"route": "/buy_in_minutes",
# 		"has_permission": "buy_in_minutes.api.permission.has_app_permission"
# 	}
# ]

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# app_include_css = "/assets/buy_in_minutes/css/buy_in_minutes.css"
# app_include_js = "/assets/buy_in_minutes/js/buy_in_minutes.js"

# include js, css files in header of web template
# web_include_css = "/assets/buy_in_minutes/css/buy_in_minutes.css"
# web_include_js = "/assets/buy_in_minutes/js/buy_in_minutes.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "buy_in_minutes/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# page_js = {"page" : "public/js/file.js"}

# include js in doctype views
# "Invite on WhatsApp" on the Lead list and form (restaurant_onboarding.py)
doctype_js = {
	"Lead": "public/js/lead.js",
	# "View on Map" from the Supplier's Latitude / Longitude
	"Supplier": "public/js/supplier.js",
}
doctype_list_js = {"Lead": "public/js/lead_list.js"}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Svg Icons
# ------------------
# include app icons in desk
# app_include_icons = "buy_in_minutes/public/icons.svg"

# Home Pages
# ----------

# application home page (will override Website Settings)
home_page = "buy-in-minutes"

# Serve the Vue storefront for every sub-path so history-mode URLs
# (/buy-in-minutes/products/...) load the app instead of 404ing.
website_route_rules = [
	{"from_route": "/buy-in-minutes/<path:app_path>", "to_route": "buy-in-minutes"},
]

# website user home page (by Role)
# role_home_page = {
# 	"Role": "home_page"
# }

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# Jinja
# ----------

# add methods and filters to jinja environment
# jinja = {
# 	"methods": "buy_in_minutes.utils.jinja_methods",
# 	"filters": "buy_in_minutes.utils.jinja_filters"
# }

# Installation
# ------------

# before_install = "buy_in_minutes.install.before_install"
# after_install = "buy_in_minutes.install.after_install"
after_migrate = [
	"buy_in_minutes.indexes.ensure_catalog_indexes",
	"buy_in_minutes.catalog_cache.clear_catalog_cache",
	# Supplier Latitude / Longitude / Address, filled by the WhatsApp restaurant onboarding
	"buy_in_minutes.restaurant_onboarding.setup_supplier_location_fields",
	# Storefront tab (banners, hours, service info) on Supplier Store, where that DocType exists
	"buy_in_minutes.storefront.ensure_storefront_fields",
]

# Uninstallation
# ------------

# before_uninstall = "buy_in_minutes.uninstall.before_uninstall"
# after_uninstall = "buy_in_minutes.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "buy_in_minutes.utils.before_app_install"
# after_app_install = "buy_in_minutes.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "buy_in_minutes.utils.before_app_uninstall"
# after_app_uninstall = "buy_in_minutes.utils.after_app_uninstall"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "buy_in_minutes.notifications.get_notification_config"

# Permissions
# -----------
# Permissions evaluated in scripted ways

# permission_query_conditions = {
# 	"Event": "frappe.desk.doctype.event.event.get_permission_query_conditions",
# }
#
# has_permission = {
# 	"Event": "frappe.desk.doctype.event.event.has_permission",
# }

# DocType Class
# ---------------
# Override standard doctype classes

# override_doctype_class = {
# 	"ToDo": "custom_app.overrides.CustomToDo"
# }

# Document Events
# ---------------
# Hook on document methods and events

# doc_events = {
# 	"*": {
# 		"on_update": "method",
# 		"on_cancel": "method",
# 		"on_trash": "method"
# 	}
# }

_catalog_cache_events = {
	"on_update": "buy_in_minutes.catalog_cache.clear_catalog_cache",
	"on_trash": "buy_in_minutes.catalog_cache.clear_catalog_cache",
	"after_rename": "buy_in_minutes.catalog_cache.clear_catalog_cache",
}

doc_events = {
	"Sales Order": {
		"on_submit": "buy_in_minutes.payment.on_sales_order_submit",
	},
	# New Leads are invited on WhatsApp to add their restaurant (restaurant_onboarding.py)
	"Lead": {
		"after_insert": "buy_in_minutes.restaurant_onboarding.invite_new_lead",
	},
	**{
		doctype: {
			**_catalog_cache_events,
			# Readable URLs: fill custom_slug from the record's title (url_slug.py).
			**(
				{"validate": "buy_in_minutes.url_slug.set_slug"}
				if doctype in ("Item", "Item Group", "Brand")
				else {}
			),
		}
		for doctype in (
			"Item",
			"Item Price",
			"Item Group",
			"Brand",
			"Supplier",
			"Supplier Store",
			"Supplier Website Profile",
			"Product Bundle",
			"Price List",
		)
	},
	"File": {
		"after_insert": [
			"buy_in_minutes.catalog_cache.clear_catalog_cache_for_file",
			# Web-sized WebP copy of catalog images (image_optimizer.py).
			"buy_in_minutes.image_optimizer.on_file_insert",
		],
		"on_trash": [
			"buy_in_minutes.catalog_cache.clear_catalog_cache_for_file",
			"buy_in_minutes.image_optimizer.on_file_trash",
		],
	},
}

# Fixtures
# --------
# Exported customizations that reapply automatically on bench migrate.

fixtures = [
	{
		"dt": "Property Setter",
		"filters": [
			[
				"name",
				"in",
				[
					"Sales Order Item-supplier-in_list_view",
					"Sales Order Item-delivered_by_supplier-in_list_view",
				],
			]
		],
	},
	{
		"dt": "Custom Field",
		"filters": [
			[
				"name",
				"in",
				[
					"Sales Order-custom_delivery_slot",
					"Sales Order-custom_customer_location",
					"Item-custom_published",
					"Item-custom_slug",
					"Item Group-custom_slug",
					"Brand-custom_slug",
				],
			]
		],
	},
]

# Scheduled Tasks
# ---------------

scheduler_events = {
	"cron": {
		# Settle Botim Money payments whose notification never arrived.
		"*/10 * * * *": ["buy_in_minutes.botim_payment.reconcile_pending_botim_payments"],
	},
}

# scheduler_events = {
# 	"all": [
# 		"buy_in_minutes.tasks.all"
# 	],
# 	"daily": [
# 		"buy_in_minutes.tasks.daily"
# 	],
# 	"hourly": [
# 		"buy_in_minutes.tasks.hourly"
# 	],
# 	"weekly": [
# 		"buy_in_minutes.tasks.weekly"
# 	],
# 	"monthly": [
# 		"buy_in_minutes.tasks.monthly"
# 	],
# }

# Testing
# -------

# before_tests = "buy_in_minutes.install.before_tests"

# Overriding Methods
# ------------------------------
#
override_whitelisted_methods = {
	"buy_in_minutes.create_cash_on_delivery_order": "buy_in_minutes.payment.create_cash_on_delivery_order"
}
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "buy_in_minutes.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# ignore_links_on_delete = ["Communication", "ToDo"]

# Request Events
# ----------------
# before_request = ["buy_in_minutes.utils.before_request"]
# after_request = ["buy_in_minutes.utils.after_request"]

# Job Events
# ----------
# before_job = ["buy_in_minutes.utils.before_job"]
# after_job = ["buy_in_minutes.utils.after_job"]

# User Data Protection
# --------------------

# user_data_fields = [
# 	{
# 		"doctype": "{doctype_1}",
# 		"filter_by": "{filter_by}",
# 		"redact_fields": ["{field_1}", "{field_2}"],
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_2}",
# 		"filter_by": "{filter_by}",
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_3}",
# 		"strict": False,
# 	},
# 	{
# 		"doctype": "{doctype_4}"
# 	}
# ]

# Authentication and authorization
# --------------------------------

# auth_hooks = [
# 	"buy_in_minutes.auth.validate"
# ]

# Automatically update python controller files with type annotations for this app.
# export_python_type_annotations = True

# default_log_clearing_doctypes = {
# 	"Logging DocType Name": 30  # days to retain logs
# }

# Translation
# ------------
# List of apps whose translatable strings should be excluded from this app's translations.
# ignore_translatable_strings_from = []
