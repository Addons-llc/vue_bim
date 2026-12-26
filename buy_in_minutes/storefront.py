"""Public data for a supplier's storefront page (/suppliers/<name> in the Vue app).

Everything here is scoped to one supplier on the server: the products, categories, banners,
counts and sales picks all come from that supplier's own published Items. Only customer-safe
fields leave this module: the Supplier master's phone and email, bank and tax details are
never returned. The store's own public contact fields (Supplier Store contact number,
WhatsApp number, email) are shown, because a store fills those in for its customers. So are
the contact details and links on its Supplier Website Profile, for the same reason.
"""

import re

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
from frappe.query_builder import Order
from frappe.query_builder.functions import Sum
from frappe.utils import add_days, cint, flt, get_time, getdate, now_datetime, nowdate, strip_html

from buy_in_minutes import api
from buy_in_minutes.catalog_cache import clear_catalog_cache, get_cached_catalog_value
from buy_in_minutes.image_optimizer import apply_web_images

STORE_DOCTYPE = "Supplier Store"
BANNER_DOCTYPE = "BIM Store Banner"
BANNER_FIELD = "bim_store_banners"
MAX_BANNERS = 3
MAX_PROFILE_BANNERS = 6
ITEM_LIMIT = 2000
PAGE_LENGTH_DEFAULT = 12
PAGE_LENGTH_MAX = 48
HIGHLIGHT_LIMIT = 8
PICKS_MINIMUM = 4
PICKS_SALES_DAYS = 90
SORT_ORDERS = ("newest", "price-asc", "price-desc")

# Contact details of the Supplier master record: private, never sent to the storefront.
PRIVATE_ITEM_KEYS = (
	"supplier_phone",
	"supplier_mobile",
	"supplier_email",
	"custom_supplier_phone",
	"custom_supplier_email",
)

LOGO_FIELDS = (
	"store_logo",
	"store_image",
	"logo",
	"image",
	"website_image",
	"supplier_image",
	"supplier_logo",
	"custom_store_logo",
	"custom_supplier_logo",
)
SUPPLIER_LOGO_FIELDS = ("image", "supplier_logo", "supplier_image", "custom_supplier_logo", "custom_supplier_image")

# Storefront fields added to Supplier Store. Supplier Store is not part of this app, so the
# fields are created by after_migrate on every site where that DocType exists.
STOREFRONT_FIELDS = [
	{
		"fieldname": "bim_storefront_tab",
		"fieldtype": "Tab Break",
		"label": "Storefront",
	},
	{
		"fieldname": "bim_store_banners",
		"fieldtype": "Table",
		"label": "Hero Banners",
		"options": BANNER_DOCTYPE,
		"description": "Up to 3 banners for the top of the store page, in this order. "
		"Without any, the page shows the store logo and name.",
	},
	{
		"fieldname": "bim_store_details_section",
		"fieldtype": "Section Break",
		"label": "Store Details",
	},
	{
		"fieldname": "bim_store_type",
		"fieldtype": "Data",
		"label": "Store Type",
		"description": "Shown under the store name, e.g. Bakery, Printing & Stationery.",
	},
	{
		"fieldname": "bim_store_area",
		"fieldtype": "Data",
		"label": "Area",
		"description": "Neighbourhood shown under the store name, e.g. Al Nahda, Sharjah.",
	},
	{
		"fieldname": "bim_minimum_order",
		"fieldtype": "Currency",
		"label": "Minimum Order (AED)",
		"description": "Shown on the store page only. Checkout keeps its own minimum order rules.",
	},
	{
		"fieldname": "bim_store_hours_column",
		"fieldtype": "Column Break",
	},
	{
		"fieldname": "bim_opening_time",
		"fieldtype": "Time",
		"label": "Opening Time",
	},
	{
		"fieldname": "bim_closing_time",
		"fieldtype": "Time",
		"label": "Closing Time",
		"description": "Leave both times empty to hide open / closed. A closing time earlier "
		"than the opening time means the store is open past midnight.",
	},
	{
		"fieldname": "bim_store_service_section",
		"fieldtype": "Section Break",
		"label": "Service Information",
		"description": "Shown in the service strip at the bottom of the store page. "
		"Empty items are hidden.",
	},
	{
		"fieldname": "bim_delivery_areas",
		"fieldtype": "Small Text",
		"label": "Delivery Areas",
	},
	{
		"fieldname": "bim_return_policy",
		"fieldtype": "Small Text",
		"label": "Return Policy",
	},
	{
		"fieldname": "bim_store_service_column",
		"fieldtype": "Column Break",
	},
	{
		"fieldname": "bim_support_hours",
		"fieldtype": "Data",
		"label": "Support Hours",
		"description": "e.g. Every day, 9 am to 10 pm. Support contact uses the store's contact "
		"number, WhatsApp number and email.",
	},
]


def ensure_storefront_fields():
	"""after_migrate: add the storefront fields to Supplier Store where that DocType exists."""
	if not frappe.db.exists("DocType", STORE_DOCTYPE) or not frappe.db.exists("DocType", BANNER_DOCTYPE):
		return

	meta = frappe.get_meta(STORE_DOCTYPE)
	if all(meta.has_field(field["fieldname"]) for field in STOREFRONT_FIELDS if field.get("label")):
		return

	previous = meta.fields[-1].fieldname if meta.fields else None
	fields = []
	for field in STOREFRONT_FIELDS:
		fields.append({**field, "insert_after": previous} if previous else dict(field))
		previous = field["fieldname"]

	create_custom_fields({STORE_DOCTYPE: fields}, ignore_validate=True, update=True)
	frappe.clear_cache(doctype=STORE_DOCTYPE)
	clear_catalog_cache()


# ---------------------------------------------------------------------------
# Resolving the supplier
# ---------------------------------------------------------------------------


def _store_is_public(store):
	meta = frappe.get_meta(STORE_DOCTYPE)
	if meta.has_field("published") and not cint(store.get("published")):
		return False
	if meta.has_field("store_status") and (store.get("store_status") or "Active") != "Active":
		return False
	return True


def _find_store(identifier):
	if not identifier or not frappe.db.exists("DocType", STORE_DOCTYPE):
		return None

	store = api._get_supplier_store_record(identifier)
	return store if store and _store_is_public(store) else None


def _resolve(identifier):
	"""(Supplier Store doc or None, Supplier ID or None) for a /suppliers/<identifier> URL.

	The URL may hold a Supplier ID, a supplier name, a store code or a store name."""
	identifier = str(identifier or "").strip()
	if not identifier:
		return None, None

	store = _find_store(identifier)
	supplier_id = None

	if store and store.get("supplier") and frappe.db.exists("Supplier", store.get("supplier")):
		supplier_id = store.get("supplier")

	if not supplier_id:
		if frappe.db.exists("Supplier", identifier):
			supplier_id = identifier
		else:
			supplier_id = frappe.db.get_value("Supplier", {"supplier_name": identifier}, "name")

	if supplier_id and cint(frappe.db.get_value("Supplier", supplier_id, "disabled")):
		return None, None

	if supplier_id and not store:
		store = _find_store(supplier_id)

	return store, supplier_id


# ---------------------------------------------------------------------------
# Products
# ---------------------------------------------------------------------------


def _is_truthy(value):
	return value in (True, 1, "1", "Yes", "yes", "true")


def _item_price(item):
	# Same order as the Vue app's getItemSellingPrice().
	for key in ("selling_price", "price_list_rate", "item_price", "rate", "standard_rate"):
		value = item.get(key)
		if value is not None and value != "":
			return flt(value)
	return 0


def _item_image(item):
	return item.get("image") or item.get("website_image") or item.get("thumbnail") or ""


def _is_quote_only(item):
	# Request-for-quotation items have no fixed price: they are sold through a quotation.
	return _is_truthy(item.get("custom_rfq_only"))


def _is_out_of_stock(item):
	return _is_truthy(item.get("custom_out_of_stock"))


def _customer_safe(item):
	safe = {key: value for key, value in item.items() if key not in PRIVATE_ITEM_KEYS}
	if isinstance(safe.get("supplier_options"), list):
		safe["supplier_options"] = [
			{key: value for key, value in option.items() if key not in PRIVATE_ITEM_KEYS}
			for option in safe["supplier_options"]
			if isinstance(option, dict)
		]
	return safe


def _load_items(store_name, supplier_id):
	items = api.get_items(
		limit_page_length=ITEM_LIMIT,
		supplier=supplier_id or None,
		supplier_store=store_name or None,
	)
	seen = set()
	result = []

	for item in items:
		name = item.get("name")
		# Data quality: no duplicates and no photo-less products. Products without a price are
		# listed, but the page shows them as "Price unavailable" and they cannot be ordered.
		if not name or name in seen or not _item_image(item):
			continue
		seen.add(name)
		result.append(_customer_safe(dict(item)))

	return result


def _storefront_items(store, supplier_id):
	"""This supplier's listed products, newest first (get_items orders by modified desc)."""
	store_name = store.name if store else None
	if not store_name and not supplier_id:
		return []

	return get_cached_catalog_value(
		"storefront_items",
		{"store": store_name, "supplier": supplier_id, "price_list": api._get_selling_price_list()},
		lambda: _load_items(store_name, supplier_id),
	)


def _cannot_be_ordered(item):
	return _is_out_of_stock(item) or (_item_price(item) <= 0 and not _is_quote_only(item))


def _orderable_first(items):
	# sorted() is stable, so each group keeps its incoming order.
	return sorted(items, key=_cannot_be_ordered)


def _categories(items):
	groups = {}
	for item in items:
		group = item.get("item_group")
		if not group:
			continue
		entry = groups.setdefault(group, {"name": group, "count": 0, "image": "", "product_image": ""})
		entry["count"] += 1
		if not entry["image"] and item.get("item_group_image"):
			entry["image"] = item.get("item_group_image")
		if not entry["product_image"]:
			entry["product_image"] = _item_image(item)

	return [
		{"name": entry["name"], "count": entry["count"], "image": entry["image"] or entry["product_image"]}
		for entry in sorted(groups.values(), key=lambda entry: (-entry["count"], entry["name"].lower()))
	]


def _recent_sales(item_names):
	"""[(item_code, quantity)] sold in submitted Sales Orders lately, best sellers first."""
	if not item_names:
		return []

	sales_order = frappe.qb.DocType("Sales Order")
	sales_order_item = frappe.qb.DocType("Sales Order Item")
	quantity = Sum(sales_order_item.qty)
	rows = (
		frappe.qb.from_(sales_order_item)
		.join(sales_order)
		.on(sales_order_item.parent == sales_order.name)
		.select(sales_order_item.item_code, quantity.as_("quantity"))
		.where(sales_order.docstatus == 1)
		.where(sales_order.transaction_date >= add_days(nowdate(), -PICKS_SALES_DAYS))
		.where(sales_order_item.item_code.isin(list(item_names)))
		.groupby(sales_order_item.item_code)
		.orderby(quantity, order=Order.desc)
		.limit(50)
		.run(as_dict=True)
	)
	return [(row.item_code, flt(row.quantity)) for row in rows if flt(row.quantity) > 0]


# ---------------------------------------------------------------------------
# Store profile
# ---------------------------------------------------------------------------


def _first(record, fieldnames):
	return next((record.get(fieldname) for fieldname in fieldnames if record.get(fieldname)), "") if record else ""


def _first_public_image(*images):
	"""The first image shoppers can load: private files answer 403 to anyone not signed in."""
	return next((image for image in images if image and not str(image).startswith("/private/")), "")


def _logos(record, fieldnames):
	return [record.get(fieldname) for fieldname in fieldnames] if record else []


def _time_label(value):
	if not value:
		return ""
	try:
		return get_time(value).strftime("%H:%M")
	except Exception:
		return ""


def _is_open(opening, closing):
	"""True / False from the store hours, None when the store has not set them."""
	if not opening or not closing:
		return None

	now = now_datetime().time()
	opens, closes = get_time(opening), get_time(closing)
	if opens == closes:
		return True
	if opens < closes:
		return opens <= now < closes
	return now >= opens or now < closes


def _active_banners(store):
	if not store or not store.meta.has_field(BANNER_FIELD):
		return []

	today = getdate(nowdate())
	banners = []
	for row in sorted(store.get(BANNER_FIELD) or [], key=lambda row: row.idx or 0):
		if not cint(row.get("enabled")) or not row.get("desktop_image") or not row.get("headline"):
			continue
		if row.get("start_date") and getdate(row.start_date) > today:
			continue
		if row.get("end_date") and getdate(row.end_date) < today:
			continue
		banners.append(
			{
				"label": row.get("label") or "",
				"headline": row.get("headline") or "",
				"text": strip_html(row.get("supporting_text") or "").strip(),
				"button_label": row.get("button_label") or "",
				"link": row.get("link") or "",
				"desktop_image": row.get("desktop_image"),
				"mobile_image": row.get("mobile_image") or "",
			}
		)
		if len(banners) == MAX_BANNERS:
			break

	return banners


def _payment_methods():
	"""Payment methods the checkout actually offers right now."""
	methods = []
	try:
		from buy_in_minutes import payment

		if payment._get_stripe_settings().get("secret_key"):
			methods.append("Card")
	except Exception:
		pass

	try:
		from buy_in_minutes.botim_payment import is_botim_money_enabled

		if is_botim_money_enabled():
			methods.append("Botim Money")
	except Exception:
		pass

	# The cart always offers Cash on Delivery (payment.create_cash_on_delivery_order).
	methods.append("Cash on delivery")
	return methods


# Supplier Website Profile is not part of this app, so its link fields are found by what their
# fieldname or label contains (letters only), e.g. "Google Map URL" -> googlemapurl.
SOCIAL_LINKS = {
	"linkedin": "linkedin",
	"instagram": "instagram",
	"facebook": "facebook",
	"google_map": "googlemap",
}
# Contact fields of the same profile, matched on the whole fieldname or label.
PROFILE_CONTACT_FIELDS = {
	"phone": "contactphone",
	"email": "contactemail",
	"whatsapp": "whatsappnumber",
	"address": "address",
	"business_hours": "businesshours",
}
# Where the profile may hold the business's full name, best first (matched like the above).
PROFILE_NAME_FIELDS = (
	"displayname",
	"companyname",
	"businessname",
	"tradename",
	"brandname",
	"suppliername",
	"websitename",
	"websitetitle",
	"title",
)
PROFILE_FIELDTYPES = ("Data", "Phone", "Small Text", "Text", "Long Text", "Text Editor")


def _public_url(value):
	"""A safe http(s) link, or "" for anything else (javascript: links, embed code, plain words)."""
	url = str(value or "").strip()
	if url and not re.match(r"^[a-z][a-z0-9+.-]*:", url, re.IGNORECASE):
		url = f"https://{url.lstrip('/')}"
	return url if re.match(r"^https?://[^\s/<>\"']+\.[^\s<>\"]+$", url, re.IGNORECASE) else ""


def _website_profile_name(doctype, store, supplier_id):
	name = api._get_matching_supplier_website_profile_name(doctype, supplier_id) if supplier_id else ""
	if not name and store and frappe.get_meta(doctype).has_field("supplier_store"):
		name = frappe.db.get_value(doctype, {"supplier_store": store.name}, "name")
	return name


def _profile_company_name(profile, known_names):
	"""The full business name, e.g. "Addons Printing and Packaging" for the store "Addons Printing".

	A field that only repeats a name the storefront already has is passed over."""
	values = {}
	for field in profile.meta.fields:
		if field.fieldtype not in PROFILE_FIELDTYPES:
			continue
		value = strip_html(str(profile.get(field.fieldname) or "")).strip()
		for text in (field.fieldname, field.label):
			if value:
				values.setdefault(re.sub(r"[^a-z]", "", (text or "").lower()), value)

	known = {str(name).strip().lower() for name in known_names if name}
	return next(
		(values[key] for key in PROFILE_NAME_FIELDS if key in values and values[key].lower() not in known),
		"",
	)


def _is_banner_field(field):
	text = f"{field.fieldname or ''} {field.label or ''}".lower()
	return "banner" in text or "hero" in text


def _profile_banners(profile):
	"""The profile's Banner Images: a table with an image column, or image fields on the profile.

	They are finished artwork, so they carry no headline and the page adds no text to them."""
	images = []
	for field in profile.meta.fields:
		if not _is_banner_field(field):
			continue
		if field.fieldtype in ("Table", "Table MultiSelect"):
			for row in sorted(profile.get(field.fieldname) or [], key=lambda row: row.idx or 0):
				if row.meta.has_field("enabled") and not cint(row.get("enabled")):
					continue
				images.append(
					next(
						(
							row.get(column.fieldname)
							for column in row.meta.fields
							if column.fieldtype in ("Attach Image", "Attach") and row.get(column.fieldname)
						),
						None,
					)
				)
		elif field.fieldtype in ("Attach Image", "Attach"):
			images.append(profile.get(field.fieldname))

	# Private files would not load for shoppers.
	public = [image for image in images if image and not image.startswith("/private/")]
	return [
		{
			"label": "",
			"headline": "",
			"text": "",
			"button_label": "",
			"link": "",
			"desktop_image": image,
			"mobile_image": "",
		}
		for image in list(dict.fromkeys(public))[:MAX_PROFILE_BANNERS]
	]


def _profile_logo(profile):
	"""The profile's own logo: an image field with "logo" in its fieldname or label."""
	return _first_public_image(
		*(
			profile.get(field.fieldname)
			for field in profile.meta.fields
			if field.fieldtype in ("Attach Image", "Attach")
			and "logo" in f"{field.fieldname or ''} {field.label or ''}".lower()
		)
	)


def _website_profile_details(store, supplier_id):
	"""Banners, social links, contact details and company name from the Supplier Website Profile."""
	doctype = api._find_supplier_website_profile_doctype()
	name = _website_profile_name(doctype, store, supplier_id) if doctype else ""
	links, contact = {}, {}
	if not name:
		return {"social": links, "contact": contact, "company_name": "", "banners": [], "logo": ""}

	profile = frappe.get_doc(doctype, name)
	for field in profile.meta.fields:
		if field.fieldtype not in PROFILE_FIELDTYPES:
			continue
		names = [re.sub(r"[^a-z]", "", (text or "").lower()) for text in (field.fieldname, field.label)]
		for key, keyword in SOCIAL_LINKS.items():
			if key not in links and any(keyword in text for text in names):
				url = _public_url(profile.get(field.fieldname))
				if url:
					links[key] = url
		for key, keyword in PROFILE_CONTACT_FIELDS.items():
			if key not in contact and keyword in names:
				text = strip_html(str(profile.get(field.fieldname) or "")).strip()
				if text:
					contact[key] = text

	known_names = (supplier_id, store.get("store_name") if store else "")
	return {
		"social": links,
		"contact": contact,
		"company_name": _profile_company_name(profile, known_names),
		"banners": _profile_banners(profile),
		"logo": _profile_logo(profile),
	}


def _build_profile(identifier):
	store, supplier_id = _resolve(identifier)
	if not store and not supplier_id:
		return {"found": False}

	supplier = api._get_supplier_detail_record(supplier_id) if supplier_id else None
	supplier = supplier or {}
	# The list endpoint's copy has web-sized images applied.
	store_row = (api.get_supplier_store(supplier_store=store.name) or {}) if store else {}
	store_doc = store or frappe._dict()
	items = _storefront_items(store, supplier_id)
	categories = _categories(items)

	description = strip_html(
		_first(store_row, ("short_description", "description", "store_details", "about"))
		or supplier.get("supplier_details")
		or ""
	).strip()
	delivery_radius = flt(supplier.get("custom_delivery_radius")) or next(
		(flt(item.get("supplier_custom_delivery_radius")) for item in items if item.get("supplier_custom_delivery_radius")),
		0,
	)
	minimum_order = flt(store_doc.get("bim_minimum_order"))

	website_profile = _website_profile_details(store, supplier_id)

	profile = {
		"found": True,
		"id": supplier_id or store.name,
		"supplier": supplier_id or "",
		"store_code": (store_row.get("store_code") or store.name) if store else "",
		"store_name": store_row.get("store_name") or "",
		"name": store_row.get("store_name") or supplier.get("supplier_name") or supplier_id,
		"logo": _first_public_image(
			*_logos(store_row, LOGO_FIELDS),
			website_profile["logo"],
			*_logos(supplier, SUPPLIER_LOGO_FIELDS),
		),
		"description": description,
		"primary_colour": store_row.get("primary_colour") or "",
		"website": _first(store_row, ("website", "store_website")) or supplier.get("website") or "",
		"whatsapp": store_row.get("whatsapp_number") or "",
		"social": website_profile["social"],
		"contact": website_profile["contact"],
		"company_name": website_profile["company_name"],
		"store_type": store_doc.get("bim_store_type") or (categories[0]["name"] if categories else ""),
		"area": store_doc.get("bim_store_area") or "",
		"opening_time": _time_label(store_doc.get("bim_opening_time")),
		"closing_time": _time_label(store_doc.get("bim_closing_time")),
		"minimum_order": minimum_order if minimum_order > 0 else None,
		"seller_since": store_row.get("seller_since") or supplier.get("custom_seller_since") or "",
		# The Supplier Website Profile's Banner Images, else the banners set on the Supplier Store.
		"banners": website_profile["banners"] or _active_banners(store),
		"categories": categories,
		"product_count": len(items),
		"service": {
			"delivery_radius_km": delivery_radius or None,
			"delivery_areas": strip_html(store_doc.get("bim_delivery_areas") or "").strip(),
			"payments": _payment_methods(),
			"returns": strip_html(store_doc.get("bim_return_policy") or "").strip(),
			"support_hours": store_doc.get("bim_support_hours") or "",
			"support_phone": store_row.get("contact_number") or "",
			"support_email": _first(store_row, ("email", "contact_email")),
			"support_whatsapp": store_row.get("whatsapp_number") or "",
		},
	}
	# Serve the web-sized copies of the logo and banner photos where they exist.
	apply_web_images([profile])
	return profile


def storefront_description(profile):
	"""Meta description from the store's own data. Keep in step with the Vue page's version."""
	if profile.get("description"):
		return profile["description"]

	name = profile.get("name") or ""
	count = profile.get("product_count") or 0
	categories = [category["name"] for category in profile.get("categories") or []][:3]
	text = f"Shop {count} {'product' if count == 1 else 'products'} from {name}" if count else f"Shop {name}"
	if profile.get("area"):
		text += f" in {profile['area']}"
	if categories:
		text += f": {', '.join(categories)}"
	return f"{text}. Delivered in minutes with Buy In Minutes."


@frappe.whitelist(allow_guest=True)
def get_storefront(supplier=None):
	identifier = str(supplier or "").strip()
	profile = get_cached_catalog_value("storefront", {"supplier": identifier}, lambda: _build_profile(identifier))
	if not profile.get("found"):
		return profile

	# Opening hours depend on the time of day, so they are worked out after the cache.
	return {**profile, "is_open": _is_open(profile.get("opening_time"), profile.get("closing_time"))}


# ---------------------------------------------------------------------------
# Product listings
# ---------------------------------------------------------------------------


def _matches_search(item, words):
	text = " ".join(
		str(item.get(key) or "") for key in ("item_name", "item_code", "item_group", "brand", "description")
	).lower()
	return all(word in text for word in words)


@frappe.whitelist(allow_guest=True)
def get_storefront_products(
	supplier=None,
	category=None,
	search=None,
	min_price=None,
	max_price=None,
	in_stock=0,
	sort="newest",
	start=0,
	page_length=PAGE_LENGTH_DEFAULT,
):
	"""One page of a supplier's products, filtered and sorted on the server."""
	store, supplier_id = _resolve(supplier)
	if not store and not supplier_id:
		return {"found": False, "items": [], "total": 0, "price_bounds": None}

	all_items = _storefront_items(store, supplier_id)
	prices = [_item_price(item) for item in all_items if _item_price(item) > 0]
	items = all_items

	if category:
		items = [item for item in items if item.get("item_group") == category]

	words = [word for word in str(search or "").lower().split() if word]
	if words:
		items = [item for item in items if _matches_search(item, words)]

	# A price filter leaves out quote-only and unpriced products, which have no price to compare.
	if min_price not in (None, ""):
		items = [item for item in items if _item_price(item) > 0 and _item_price(item) >= flt(min_price)]
	if max_price not in (None, ""):
		items = [item for item in items if _item_price(item) > 0 and _item_price(item) <= flt(max_price)]
	if _is_truthy(in_stock):
		items = [item for item in items if not _is_out_of_stock(item)]

	sort = sort if sort in SORT_ORDERS else "newest"
	# Price sorts put products without a price after the priced ones.
	if sort == "price-asc":
		items = sorted(items, key=lambda item: (_item_price(item) <= 0, _item_price(item)))
	elif sort == "price-desc":
		items = sorted(items, key=lambda item: (_item_price(item) <= 0, -_item_price(item)))

	items = _orderable_first(items)
	start = max(cint(start), 0)
	page_length = min(max(cint(page_length) or PAGE_LENGTH_DEFAULT, 1), PAGE_LENGTH_MAX)

	return {
		"found": True,
		"items": items[start : start + page_length],
		"total": len(items),
		"price_bounds": {"min": min(prices), "max": max(prices)} if prices else None,
	}


def _build_highlights(store, supplier_id):
	items = _storefront_items(store, supplier_id)

	featured = [item for item in items if _is_truthy(item.get("custom_popular_items"))]
	mode = "featured"
	if not featured:
		featured, mode = list(items), "new"
	featured = _orderable_first(featured)[:HIGHLIGHT_LIMIT]
	featured_names = {item["name"] for item in featured}

	items_by_name = {item["name"]: item for item in items}
	picks = [
		items_by_name[item_code]
		for item_code, _quantity in _recent_sales(items_by_name.keys())
		if item_code in items_by_name and item_code not in featured_names
	]
	picks = _orderable_first(picks)[:HIGHLIGHT_LIMIT]

	return {
		"featured": {"mode": mode, "items": featured},
		"picks": picks if len(picks) >= PICKS_MINIMUM else [],
	}


@frappe.whitelist(allow_guest=True)
def get_storefront_highlights(supplier=None):
	"""Featured Products (or New Arrivals) and Store Picks from this supplier's recent sales."""
	store, supplier_id = _resolve(supplier)
	if not store and not supplier_id:
		return {"found": False, "featured": {"mode": "featured", "items": []}, "picks": []}

	highlights = get_cached_catalog_value(
		"storefront_highlights",
		{"store": store.name if store else None, "supplier": supplier_id, "price_list": api._get_selling_price_list()},
		lambda: _build_highlights(store, supplier_id),
	)
	return {"found": True, **highlights}
