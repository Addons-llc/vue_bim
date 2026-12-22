import base64
import hashlib
import hmac
import json
import math
from urllib.parse import urlencode, urlparse
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import frappe
from frappe import _
from frappe.utils import cint, flt, get_url, getdate, nowdate
from erpnext.setup.doctype.brand.brand import get_brand_defaults
from erpnext.setup.doctype.item_group.item_group import get_item_group_defaults
from erpnext.stock.doctype.item.item import get_item_defaults
from buy_in_minutes.config import adaptive_pricing


STRIPE_API_BASE_URL = "https://api.stripe.com/v1"
DEFAULT_CURRENCY = "aed"
DELIVERY_FEE = 6
DELIVERY_FEE_ITEM_CODE = "delivery-fee"
FREE_DELIVERY_MINIMUM = 60
SELLING_PRICE_LIST = "Selling Price"
BASIC_KIT_NAME = "Weekly Basic Kit"
STRIPE_SETTINGS_DOCTYPE = "Stripe Settings"
CHECKOUT_RESUME_TOKEN_TTL_SECONDS = 3 * 60 * 60
# Stripe metadata: at most 50 keys, values capped at 500 characters.
PENDING_ORDER_METADATA_KEY = "pending_order"
PENDING_ORDER_METADATA_MAX_PARTS = 45
STRIPE_METADATA_VALUE_LIMIT = 500
DELIVERY_CHARGE_TAX_TEMPLATE = "Delivery Charge"
EARTH_RADIUS_KM = 6371.0088
SUPPLIER_MINIMUM_ORDER_RULES = (
	{
		"supplier_names": ("Red Chilly Restaurant", "Red Chillies", "Red Chillies Restaurant"),
		"minimum_quantity": 20,
	},
)


def _error(message, status_code=400):
	frappe.local.response["http_status_code"] = status_code
	return {"success": False, "message": message}


def _get_conf_value(key):
	value = frappe.conf.get(key)
	return value.strip() if isinstance(value, str) else value


def _get_checkout_resume_token_key(checkout_resume_token):
	return frappe.cache.make_key(f"buy_in_minutes:checkout_resume:{checkout_resume_token}")


def _create_checkout_resume_token(user_name, sales_order_name):
	checkout_resume_token = frappe.generate_hash(length=32)
	frappe.cache.setex(
		_get_checkout_resume_token_key(checkout_resume_token),
		CHECKOUT_RESUME_TOKEN_TTL_SECONDS,
		json.dumps(
			{
				"user": user_name,
				"sales_order": sales_order_name,
			}
		),
	)
	return checkout_resume_token


def _read_checkout_resume_token(checkout_resume_token):
	checkout_resume_token = _clean_text(checkout_resume_token)
	if not checkout_resume_token:
		frappe.throw(_("Missing checkout resume token."), frappe.AuthenticationError)

	cache_key = _get_checkout_resume_token_key(checkout_resume_token)
	payload = frappe.cache.get_value(cache_key)
	if isinstance(payload, bytes):
		payload = payload.decode()

	try:
		payload = json.loads(payload or "{}")
	except Exception:
		payload = {}

	if not payload.get("user"):
		frappe.throw(_("Checkout session expired. Please sign in again."), frappe.AuthenticationError)

	frappe.cache.delete_value(cache_key)
	return payload


def _get_user_payload(user_name):
	user = frappe.get_doc("User", user_name)
	return {
		"name": user.name,
		"email": user.email,
		"mobile_no": user.mobile_no,
		"full_name": user.full_name,
		"user_type": user.user_type,
		"user_image": user.user_image,
	}


def _restore_checkout_user(user_name, sales_order_name):
	user_name = _normalize_user_name(user_name)
	sales_order_name = _clean_text(sales_order_name)
	if user_name == "Guest":
		frappe.throw(_("Unable to restore checkout session."), frappe.AuthenticationError)

	if not frappe.db.exists("User", user_name):
		frappe.throw(_("Checkout user was not found."), frappe.AuthenticationError)

	if frappe.db.get_value("User", user_name, "enabled") != 1:
		frappe.throw(_("Checkout user is disabled."), frappe.AuthenticationError)

	# Checkouts paid by card have no Sales Order until payment succeeds.
	if sales_order_name:
		sales_order_owner = frappe.db.get_value("Sales Order", sales_order_name, "owner")
		if sales_order_owner != user_name:
			frappe.throw(_("Checkout session does not match this order."), frappe.AuthenticationError)

	if _normalize_user_name(frappe.session.user) != user_name:
		from buy_in_minutes.auth import _login_user

		_login_user(user_name)

	return _get_user_payload(user_name)


def _get_stripe_settings():
	if frappe.db.exists("DocType", STRIPE_SETTINGS_DOCTYPE):
		settings = frappe.get_single(STRIPE_SETTINGS_DOCTYPE)
		secret_key = settings.get_password("secret_key") if settings.secret_key else None
		webhook_secret = settings.get_password("webhook_secret") if settings.webhook_secret else None
		if settings.enabled and secret_key:
			stripe_currency = (
				settings.get("currency")
				or settings.get("default_currency")
				or DEFAULT_CURRENCY
			)
			return {
				"publishable_key": settings.publishable_key,
				"secret_key": secret_key,
				"webhook_secret": webhook_secret,
				"currency": stripe_currency.strip().lower(),
			}

	return {
		"publishable_key": _get_conf_value("stripe_publishable_key"),
		"secret_key": _get_conf_value("stripe_secret_key"),
		"webhook_secret": _get_conf_value("stripe_webhook_secret"),
		"currency": DEFAULT_CURRENCY,
	}


def _get_stripe_secret_key():
	secret_key = _get_stripe_settings().get("secret_key")
	if secret_key and not str(secret_key).startswith(("sk_test_", "sk_live_")):
		frappe.throw(
			_("Stripe secret key is invalid. Use a key that starts with sk_test_ or sk_live_.")
		)

	return secret_key


def _get_stripe_webhook_secret():
	return _get_stripe_settings().get("webhook_secret")


def _stripe_request(path, params):
	secret_key = _get_stripe_secret_key()
	if not secret_key:
		frappe.throw(_("Stripe secret key is not configured."))

	body = urlencode(params, doseq=True).encode()
	auth = base64.b64encode(f"{secret_key}:".encode()).decode()
	request = Request(
		f"{STRIPE_API_BASE_URL}{path}",
		data=body,
		headers={
			"Authorization": f"Basic {auth}",
			"Content-Type": "application/x-www-form-urlencoded",
		},
		method="POST",
	)

	try:
		with urlopen(request, timeout=30) as response:
			return json.loads(response.read().decode())
	except HTTPError as exc:
		error_body = exc.read().decode()
		frappe.log_error(
			title="Stripe Checkout Request Failed",
			message=f"{frappe.get_traceback()}\n\nStripe response ({path}):\n{error_body}",
		)
		try:
			error_data = json.loads(error_body)
			error_message = error_data.get("error", {}).get("message")
		except ValueError:
			error_message = None

		frappe.throw(error_message or _("Unable to start Stripe checkout. Please try again."))
	except Exception:
		frappe.log_error(title="Stripe Checkout Request Failed", message=frappe.get_traceback())
		frappe.throw(_("Unable to start Stripe checkout. Please try again."))


def _stripe_get_request(path):
	secret_key = _get_stripe_secret_key()
	if not secret_key:
		frappe.throw(_("Stripe secret key is not configured."))

	auth = base64.b64encode(f"{secret_key}:".encode()).decode()
	request = Request(
		f"{STRIPE_API_BASE_URL}{path}",
		headers={
			"Authorization": f"Basic {auth}",
		},
		method="GET",
	)

	try:
		with urlopen(request, timeout=30) as response:
			return json.loads(response.read().decode())
	except HTTPError as exc:
		error_body = exc.read().decode()
		frappe.log_error(title="Stripe Checkout Session Fetch Failed", message=frappe.get_traceback())
		try:
			error_data = json.loads(error_body)
			error_message = error_data.get("error", {}).get("message")
		except ValueError:
			error_message = None

		frappe.throw(error_message or _("Unable to verify Stripe payment. Please try again."))
	except Exception:
		frappe.log_error(title="Stripe Checkout Session Fetch Failed", message=frappe.get_traceback())
		frappe.throw(_("Unable to verify Stripe payment. Please try again."))


def _normalize_cart_items(cart_items):
	if isinstance(cart_items, str):
		cart_items = json.loads(cart_items)

	if not isinstance(cart_items, list) or not cart_items:
		frappe.throw(_("Cart is empty."))

	normalized_items = []
	for cart_item in cart_items:
		item_code = (cart_item.get("item_code") or cart_item.get("itemCode") or cart_item.get("id") or "").strip()
		quantity = frappe.utils.cint(cart_item.get("quantity"))
		rate = flt(cart_item.get("rate"))
		supplier = _resolve_supplier_name(
			cart_item.get("supplier"),
			cart_item.get("supplier_name") or cart_item.get("supplierName"),
		)
		supplier_quotation = _clean_text(
			cart_item.get("supplier_quotation") or cart_item.get("supplierQuotation")
		)
		size = _clean_text(
			cart_item.get("size")
			or cart_item.get("selectedSize")
			or cart_item.get("custom_size")
			or cart_item.get("customSize")
		)

		if not item_code or quantity <= 0:
			frappe.throw(_("Cart contains an invalid item."))

		normalized_items.append(
			{
				"item_code": item_code,
				"quantity": quantity,
				"rate": rate,
				"supplier": supplier,
				"supplier_quotation": supplier_quotation,
				"size": size,
			}
		)

	return normalized_items


def _normalize_supplier_key(value):
	return str(value or "").strip().lower()


def _get_supplier_display_name(supplier):
	supplier = _clean_text(supplier)
	if not supplier:
		return ""

	if frappe.db.exists("Supplier", supplier):
		return frappe.db.get_value("Supplier", supplier, "supplier_name") or supplier

	return supplier


def _validate_supplier_minimum_order(checkout_items):
	for rule in SUPPLIER_MINIMUM_ORDER_RULES:
		rule_supplier_names = {
			_normalize_supplier_key(supplier_name)
			for supplier_name in rule.get("supplier_names", ())
			if supplier_name
		}
		supplier_quantity = 0

		for item in checkout_items:
			item_supplier = item.get("supplier")
			item_supplier_names = {
				_normalize_supplier_key(item_supplier),
				_normalize_supplier_key(_get_supplier_display_name(item_supplier)),
			}

			if rule_supplier_names.intersection(item_supplier_names):
				supplier_quantity += flt(item.get("quantity"))

		minimum_quantity = flt(rule.get("minimum_quantity"))
		if supplier_quantity and supplier_quantity < minimum_quantity:
			frappe.throw(
				_("{0} requires a minimum order of {1} items.").format(
					rule.get("supplier_names", ("Supplier",))[0],
					f"{minimum_quantity:g}",
				)
			)


def _resolve_supplier_name(supplier=None, supplier_name=None):
	for value in (supplier, supplier_name):
		value = str(value or "").strip()
		if not value or value == "Supplier not set":
			continue

		if frappe.db.exists("Supplier", value):
			return value

		matched_supplier = frappe.db.get_value("Supplier", {"supplier_name": value}, "name")
		if matched_supplier:
			return matched_supplier

	return ""


def _clean_text(value):
	return str(value or "").strip()


def _resolve_coupon_code_name(coupon_code):
	coupon_code = _clean_text(coupon_code)
	if not coupon_code or not frappe.db.exists("DocType", "Coupon Code"):
		return coupon_code

	if frappe.db.exists("Coupon Code", coupon_code):
		return coupon_code

	matched_coupon_name = frappe.db.get_value("Coupon Code", {"coupon_code": coupon_code}, "name")
	if matched_coupon_name:
		return matched_coupon_name

	case_insensitive_match = frappe.db.sql(
		"""
		select name
		from `tabCoupon Code`
		where lower(name) = lower(%s) or lower(coupon_code) = lower(%s)
		order by modified desc
		limit 1
		""",
		(coupon_code, coupon_code),
	)
	if case_insensitive_match:
		return case_insensitive_match[0][0]

	return coupon_code


def _get_coupon_pricing_rule(coupon_code_name):
	coupon_code_name = _clean_text(coupon_code_name)
	if not coupon_code_name or not frappe.db.exists("Coupon Code", coupon_code_name):
		return None

	pricing_rule_name = frappe.db.get_value("Coupon Code", coupon_code_name, "pricing_rule")
	if not pricing_rule_name or not frappe.db.exists("Pricing Rule", pricing_rule_name):
		return None

	return frappe.get_cached_doc("Pricing Rule", pricing_rule_name)


def _reset_sales_order_additional_discount(sales_order):
	_set_doc_value_if_field_exists(sales_order, "apply_discount_on", "")
	_set_doc_value_if_field_exists(sales_order, "additional_discount_percentage", 0)
	_set_doc_value_if_field_exists(sales_order, "discount_amount", 0)
	_set_doc_value_if_field_exists(sales_order, "ignore_pricing_rule", 0)


def _apply_coupon_additional_discount_to_sales_order(sales_order, coupon_code_name):
	_reset_sales_order_additional_discount(sales_order)

	pricing_rule = _get_coupon_pricing_rule(coupon_code_name)
	if not pricing_rule:
		return

	if pricing_rule.apply_on != "Transaction" or pricing_rule.price_or_product_discount != "Price":
		return

	discount_percentage = flt(pricing_rule.discount_percentage)
	discount_amount = flt(pricing_rule.discount_amount)

	# Keep delivery charges outside coupon discounts on cart/checkout flows.
	_set_doc_value_if_field_exists(sales_order, "apply_discount_on", "Net Total")

	if discount_percentage > 0:
		_set_doc_value_if_field_exists(
			sales_order,
			"additional_discount_percentage",
			discount_percentage,
		)
		_set_doc_value_if_field_exists(sales_order, "discount_amount", 0)
	elif discount_amount > 0:
		_set_doc_value_if_field_exists(sales_order, "additional_discount_percentage", 0)
		_set_doc_value_if_field_exists(sales_order, "discount_amount", discount_amount)
	else:
		return

	# Prevent ERPNext from applying the same coupon-linked transaction rule twice.
	_set_doc_value_if_field_exists(sales_order, "ignore_pricing_rule", 1)


def _normalize_delivery_fee(delivery_fee):
	if delivery_fee in (None, ""):
		return None

	return max(flt(delivery_fee), 0)


def _normalize_user_name(user_name, default="Guest"):
	user_name = _clean_text(user_name)
	if not user_name or user_name.lower() in {"guest", "none", "null"}:
		return default

	return user_name


def _get_item_selling_price(item_code, fallback_rate=0):
	selling_price_list = _get_selling_price_list()
	price_record = frappe.db.get_value(
		"Item Price",
		{
			"item_code": item_code,
			"price_list": selling_price_list,
			"selling": 1,
		},
		["price_list_rate"],
		as_dict=True,
	)

	if not price_record:
		price_record = frappe.db.get_value(
			"Item Price",
			{
				"item_code": item_code,
				"selling": 1,
			},
			["price_list_rate"],
			as_dict=True,
		)

	return flt(price_record.price_list_rate if price_record else fallback_rate)


def _get_default_company():
	company = frappe.defaults.get_user_default("Company") or frappe.defaults.get_global_default("company")
	if company:
		return company

	company = frappe.db.get_value("Company", {}, "name")
	if not company:
		frappe.throw(_("Please configure a default Company before checkout."))

	return company


def _get_company_currency(company):
	company_currency = frappe.db.get_value("Company", company, "default_currency")
	return _clean_text(company_currency) or DEFAULT_CURRENCY.upper()


def _get_selling_price_list():
	configured_price_list = (
		frappe.defaults.get_user_default("selling_price_list")
		or frappe.defaults.get_global_default("selling_price_list")
	)
	if configured_price_list and frappe.db.get_value(
		"Price List",
		{"name": configured_price_list, "enabled": 1, "selling": 1},
		"name",
	):
		return configured_price_list

	enabled_price_list = frappe.db.get_value(
		"Price List",
		{"enabled": 1, "selling": 1},
		"name",
	)
	if enabled_price_list:
		return enabled_price_list

	return SELLING_PRICE_LIST


def _get_non_group_default(doctype, setting_key, label):
	configured_value = frappe.defaults.get_global_default(setting_key)
	if configured_value:
		is_group = frappe.db.get_value(doctype, {"name": configured_value}, "is_group")
		if not is_group:
			return configured_value

	leaf_values = frappe.get_all(
		doctype,
		fields=["name"],
		filters={"is_group": 0},
		order_by="modified desc",
		limit_page_length=1,
	)
	if leaf_values:
		return leaf_values[0].name

	frappe.throw(_("Please configure a non-group {0} before checkout.").format(label))


def _get_default_customer_group():
	for candidate in ("Commercial", "Individual", "Non Profit", "Government"):
		if frappe.db.exists("Customer Group", {"name": candidate, "is_group": 0}):
			return candidate

	return _get_non_group_default("Customer Group", "customer_group", "Customer Group")


def _get_default_territory():
	return _get_non_group_default("Territory", "territory", "Territory")


def _get_default_supplier_for_item(item_code, company, preferred_supplier=None):
	preferred_supplier = _resolve_supplier_name(preferred_supplier)
	if preferred_supplier:
		return preferred_supplier

	for resolver in (get_item_defaults, get_item_group_defaults, get_brand_defaults):
		defaults = resolver(item_code, company) or {}
		supplier = defaults.get("default_supplier")
		if supplier:
			return supplier

	item_suppliers = frappe.get_all(
		"Item Supplier",
		filters={"parent": item_code, "parenttype": "Item"},
		fields=["supplier"],
		order_by="idx asc",
		limit_page_length=1,
	)
	if item_suppliers and item_suppliers[0].supplier:
		return item_suppliers[0].supplier

	return None


def _is_guest_user(user_name=None):
	user_name = frappe.session.user if user_name is None else user_name
	return _normalize_user_name(user_name) == "Guest"


def _require_checkout_user(checkout_user=None):
	# The mobile app signs every request with one shared API key, so it names
	# the signed-in buyer explicitly. Only a System User session may act for
	# another user; website users can only ever check out as themselves.
	checkout_user = _normalize_user_name(checkout_user, default=None)
	if checkout_user and checkout_user != frappe.session.user:
		if frappe.db.get_value("User", frappe.session.user, "user_type") != "System User":
			frappe.throw(_("Not permitted to check out for another user."), frappe.PermissionError)
		if frappe.db.get_value("User", checkout_user, "enabled") != 1:
			frappe.throw(_("Checkout user was not found."), frappe.AuthenticationError)
		frappe.set_user(checkout_user)

	if _is_guest_user():
		frappe.throw(_("Please sign in before checkout."), frappe.AuthenticationError)

	return frappe.session.user


def _find_customer_for_user(user_name):
	"""Return the Customer linked to a user (matched by email, then mobile), or None.

	This is the same matching checkout uses when it creates Sales Orders, so the
	orders list and checkout always agree on who the customer is.
	"""
	user_name = _normalize_user_name(user_name)
	if _is_guest_user(user_name):
		return None

	user = frappe.db.get_value("User", user_name, ["email", "mobile_no"], as_dict=True)
	if not user:
		return None

	customer_name = None
	if user.email:
		customer_name = frappe.db.get_value("Customer", {"email_id": user.email}, "name")
	if not customer_name and user.mobile_no:
		customer_name = frappe.db.get_value("Customer", {"mobile_no": user.mobile_no}, "name")

	return customer_name or None


def _get_or_create_customer_for_user(user_name):
	user_name = _normalize_user_name(user_name)
	if _is_guest_user(user_name):
		frappe.throw(_("Please sign in before checkout."), frappe.AuthenticationError)

	user = frappe.get_doc("User", user_name)
	customer_name = _find_customer_for_user(user_name)

	if customer_name:
		return customer_name

	customer_doc = frappe.get_doc(
		{
			"doctype": "Customer",
			"customer_name": user.full_name or user.email or user.mobile_no or user.name,
			"customer_type": "Individual",
			"customer_group": _get_default_customer_group(),
			"territory": _get_default_territory(),
			"email_id": user.email,
			"mobile_no": user.mobile_no,
		}
	)
	customer_doc.insert(ignore_permissions=True)

	return customer_doc.name


def _normalize_delivery_address(delivery_address):
	if isinstance(delivery_address, str):
		delivery_address = json.loads(delivery_address) if delivery_address else None

	if not isinstance(delivery_address, dict):
		return {}

	return {
		"label": _clean_text(delivery_address.get("label") or "Home") or "Home",
		"contact_name": _clean_text(delivery_address.get("contactName") or delivery_address.get("contact_name")),
		"phone": _clean_text(delivery_address.get("phone")),
		"email": _clean_text(delivery_address.get("email") or delivery_address.get("contact_email")),
		"area": _clean_text(delivery_address.get("area")),
		"apartment_office_name": _clean_text(
			delivery_address.get("apartmentOfficeName")
			or delivery_address.get("apartment_office_name")
		),
		"apartment_office_no": _clean_text(
			delivery_address.get("apartmentOfficeNo")
			or delivery_address.get("apartment_office_no")
		),
		"building": _clean_text(delivery_address.get("building")),
		"street": _clean_text(delivery_address.get("street")),
		"landmark": _clean_text(delivery_address.get("landmark")),
		"emirate": _clean_text(delivery_address.get("emirate")),
		"latitude": _clean_text(delivery_address.get("latitude") or delivery_address.get("lat")),
		"longitude": _clean_text(delivery_address.get("longitude") or delivery_address.get("lng")),
	}


def _to_finite_float(value):
	try:
		number_value = float(str(value or "").strip())
	except (TypeError, ValueError):
		return None

	return number_value if math.isfinite(number_value) else None


def _get_coordinate_pair(latitude, longitude):
	latitude = _to_finite_float(latitude)
	longitude = _to_finite_float(longitude)

	if latitude is None or longitude is None:
		return None

	return latitude, longitude


def _get_delivery_address_coordinates(delivery_address):
	address = _normalize_delivery_address(delivery_address)

	return _get_coordinate_pair(address.get("latitude"), address.get("longitude"))


def _calculate_distance_km(origin, destination):
	origin_latitude, origin_longitude = origin
	destination_latitude, destination_longitude = destination
	origin_latitude = math.radians(origin_latitude)
	origin_longitude = math.radians(origin_longitude)
	destination_latitude = math.radians(destination_latitude)
	destination_longitude = math.radians(destination_longitude)

	latitude_delta = destination_latitude - origin_latitude
	longitude_delta = destination_longitude - origin_longitude
	haversine = (
		math.sin(latitude_delta / 2) ** 2
		+ math.cos(origin_latitude)
		* math.cos(destination_latitude)
		* math.sin(longitude_delta / 2) ** 2
	)

	return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(haversine))


def _format_distance_km(distance_km):
	if distance_km >= 10:
		return f"{distance_km:.1f}".rstrip("0").rstrip(".")

	return f"{distance_km:.2f}".rstrip("0").rstrip(".")


def _validate_supplier_delivery_radius(checkout_items, delivery_address, company):
	customer_coordinates = _get_delivery_address_coordinates(delivery_address)
	if not customer_coordinates:
		return

	supplier_items = []
	for item in checkout_items or []:
		if item.get("item_code") == DELIVERY_FEE_ITEM_CODE:
			continue

		supplier = _get_default_supplier_for_item(
			item.get("item_code"),
			company,
			item.get("supplier"),
		)
		if supplier:
			supplier_items.append((supplier, item))

	if not supplier_items:
		return

	supplier_names = list(dict.fromkeys(supplier for supplier, _item in supplier_items))
	supplier_meta = frappe.get_meta("Supplier")
	supplier_has_delivery_radius = supplier_meta.has_field("custom_delivery_radius")
	item_supplier_meta = (
		frappe.get_meta("Item Supplier")
		if frappe.db.exists("DocType", "Item Supplier")
		else None
	)
	item_supplier_has_delivery_radius = (
		item_supplier_meta.has_field("custom_delivery_radius")
		if item_supplier_meta
		else False
	)
	required_fields = [
		fieldname
		for fieldname in ("supplier_name", "custom_delivery_radius", "custom_latitude", "custom_longitude")
		if supplier_meta.has_field(fieldname)
	]
	if not supplier_has_delivery_radius and not item_supplier_has_delivery_radius:
		return

	supplier_records = frappe.get_all(
		"Supplier",
		fields=["name"] + required_fields,
		filters={"name": ["in", supplier_names]},
		ignore_permissions=True,
		limit_page_length=len(supplier_names),
	)
	suppliers_by_name = {supplier.name: supplier for supplier in supplier_records}
	item_supplier_delivery_radii = {}
	if item_supplier_has_delivery_radius:
		item_codes = list(
			dict.fromkeys(
				item.get("item_code")
				for _supplier, item in supplier_items
				if item.get("item_code")
			)
		)
		item_supplier_rows = frappe.get_all(
			"Item Supplier",
			fields=["parent", "supplier", "custom_delivery_radius"],
			filters={
				"parent": ["in", item_codes],
				"parenttype": "Item",
				"supplier": ["in", supplier_names],
			},
			ignore_permissions=True,
			limit_page_length=len(item_codes) * max(len(supplier_names), 1),
		)
		item_supplier_delivery_radii = {
			(row.parent, row.supplier): row.get("custom_delivery_radius")
			for row in item_supplier_rows
			if row.parent and row.supplier
		}

	for supplier_name, item in supplier_items:
		supplier = suppliers_by_name.get(supplier_name)
		if not supplier:
			continue

		delivery_radius_km = _to_finite_float(
			item_supplier_delivery_radii.get((item.get("item_code"), supplier_name))
			or supplier.get("custom_delivery_radius")
		)
		supplier_coordinates = _get_coordinate_pair(
			supplier.get("custom_latitude"),
			supplier.get("custom_longitude"),
		)
		if not delivery_radius_km or delivery_radius_km <= 0 or not supplier_coordinates:
			continue

		distance_km = _calculate_distance_km(customer_coordinates, supplier_coordinates)
		if distance_km <= delivery_radius_km:
			continue

		frappe.throw(
			_("{0} should not deliver in this location.").format(
				item.get("item_name") or item.get("item_code"),
			)
		)


def _build_delivery_address_display(delivery_address):
	address = _normalize_delivery_address(delivery_address)
	if not address:
		return ""

	lines = []
	if address.get("label"):
		lines.append(address["label"])

	contact_line = ", ".join(filter(None, [address.get("contact_name"), address.get("phone")]))
	if contact_line:
		lines.append(contact_line)

	if address.get("email"):
		lines.append(address["email"])

	apartment_line = ", ".join(
		filter(
			None,
			[
				address.get("apartment_office_name"),
				address.get("apartment_office_no"),
			],
		)
	)
	if apartment_line:
		lines.append(apartment_line)

	building_line = ", ".join(
		filter(
			None,
			[
				address.get("building"),
				address.get("street"),
			],
		)
	)
	if building_line:
		lines.append(building_line)

	area_line = ", ".join(
		filter(
			None,
			[
				address.get("area"),
				address.get("emirate"),
			],
		)
	)
	if area_line:
		lines.append(area_line)

	if address.get("landmark"):
		lines.append(address["landmark"])

	return "\n".join(lines)


def _get_linked_customer_address(customer, address):
	if not customer or not address.get("building") or not address.get("area"):
		return None

	linked_addresses = frappe.get_all(
		"Dynamic Link",
		filters={
			"link_doctype": "Customer",
			"link_name": customer,
			"parenttype": "Address",
		},
		pluck="parent",
		ignore_permissions=True,
		limit_page_length=100,
	)
	if not linked_addresses:
		return None

	return frappe.db.get_value(
		"Address",
		{
			"name": ["in", linked_addresses],
			"address_line1": address["building"],
			"address_line2": address["area"],
		},
		"name",
	)


def _set_optional_doc_value(doc, fieldname, value):
	if value and doc.meta.has_field(fieldname):
		doc.set(fieldname, value)


def _get_or_create_customer_address(customer, delivery_address):
	address = _normalize_delivery_address(delivery_address)
	if not address:
		return None

	if not address.get("building") or not address.get("area"):
		frappe.throw(_("Please add a complete delivery address before checkout."))

	existing_address = _get_linked_customer_address(customer, address)
	if existing_address:
		return existing_address

	address_doc = frappe.get_doc(
		{
			"doctype": "Address",
			"address_title": address.get("contact_name") or customer,
			"address_type": address.get("label") if address.get("label") in ("Billing", "Shipping", "Office", "Personal") else "Shipping",
			"address_line1": ", ".join(
				filter(
					None,
					[
						address.get("apartment_office_name"),
						address.get("apartment_office_no"),
						address["building"],
					],
				)
			),
			"address_line2": ", ".join(
				filter(
					None,
					[
						address.get("street"),
						address["area"],
					],
				)
			),
			"city": address["area"],
			"country": "United Arab Emirates",
			"phone": address.get("phone"),
			"links": [
				{
					"link_doctype": "Customer",
					"link_name": customer,
				}
			],
		}
	)
	_set_optional_doc_value(address_doc, "address_line3", address.get("landmark"))
	_set_optional_doc_value(address_doc, "latitude", address.get("latitude"))
	_set_optional_doc_value(address_doc, "longitude", address.get("longitude"))
	address_doc.insert(ignore_permissions=True)

	return address_doc.name


def _get_or_create_customer_contact(customer, delivery_address):
	address = _normalize_delivery_address(delivery_address)
	if not address:
		return None

	contact_name = address.get("contact_name")
	phone = address.get("phone")
	email = address.get("email")
	if not contact_name and not phone and not email:
		return None

	linked_contacts = frappe.get_all(
		"Dynamic Link",
		filters={
			"link_doctype": "Customer",
			"link_name": customer,
			"parenttype": "Contact",
		},
		pluck="parent",
		ignore_permissions=True,
		limit_page_length=100,
	)
	if linked_contacts and phone:
		existing_contact = frappe.db.get_value(
			"Contact Phone",
			{
				"parent": ["in", linked_contacts],
				"phone": phone,
			},
			"parent",
		)
		if existing_contact:
			return existing_contact

	if linked_contacts and email:
		existing_contact = frappe.db.get_value(
			"Contact Email",
			{
				"parent": ["in", linked_contacts],
				"email_id": email,
			},
			"parent",
		)
		if existing_contact:
			return existing_contact

	contact_doc = frappe.get_doc(
		{
			"doctype": "Contact",
			"first_name": contact_name or phone or customer,
			"is_primary_contact": 1,
			"is_billing_contact": 1,
			"links": [
				{
					"link_doctype": "Customer",
					"link_name": customer,
				}
			],
		}
	)
	if phone:
		contact_doc.append(
			"phone_nos",
			{
				"phone": phone,
				"is_primary_phone": 1,
				"is_primary_mobile_no": 1,
			},
		)
	if email:
		contact_doc.append(
			"email_ids",
			{
				"email_id": email,
				"is_primary": 1,
			},
		)
	contact_doc.insert(ignore_permissions=True)

	return contact_doc.name


def _get_checkout_return_origin(return_origin=None):
	return_origin = _clean_text(return_origin)
	request_origin = (getattr(frappe.local, "request", None) and frappe.local.request.host_url or "").rstrip("/")

	if return_origin:
		parsed_return_origin = urlparse(return_origin)
		parsed_request_origin = urlparse(request_origin)
		configured_origins = _get_conf_value("buy_in_minutes_checkout_return_origins")
		if isinstance(configured_origins, str):
			allowed_origins = {
				origin.strip().rstrip("/")
				for origin in configured_origins.split(",")
				if origin.strip()
			}
		else:
			allowed_origins = {
				str(origin).strip().rstrip("/")
				for origin in configured_origins or []
				if str(origin).strip()
			}

		if (
			parsed_return_origin.scheme in {"http", "https"}
			and parsed_return_origin.netloc
			and (
				parsed_return_origin.netloc == parsed_request_origin.netloc
				or return_origin.rstrip("/") in allowed_origins
			)
		):
			return return_origin.rstrip("/")

	return get_url("").rstrip("/")


def _apply_delivery_address_to_sales_order(
	sales_order,
	customer,
	delivery_address,
	address_display=None,
):
	if not delivery_address:
		return

	customer_address = _get_or_create_customer_address(customer, delivery_address)
	contact_person = _get_or_create_customer_contact(customer, delivery_address)

	if customer_address:
		sales_order.customer_address = customer_address
		sales_order.shipping_address_name = customer_address

	if contact_person:
		sales_order.contact_person = contact_person

	sales_order.set_missing_values()

	address_display = _clean_text(address_display) or _build_delivery_address_display(
		delivery_address
	)
	if address_display:
		_set_doc_value_if_field_exists(sales_order, "address_display", address_display)
		_set_doc_value_if_field_exists(sales_order, "shipping_address", address_display)


def _apply_user_contact_to_sales_order(sales_order, customer, user_name):
	"""Fill the order's contact name/phone/email from the buyer's User when no
	delivery address contact was given."""
	user = frappe.db.get_value(
		"User", user_name, ["full_name", "email", "mobile_no"], as_dict=True
	)
	if not user:
		return

	contact_person = _get_or_create_customer_contact(
		customer,
		{
			"contact_name": user.full_name,
			"phone": user.mobile_no,
			"email": user.email,
		},
	)
	if contact_person:
		sales_order.contact_person = contact_person
	_set_doc_value_if_field_exists(sales_order, "contact_display", user.full_name)
	_set_doc_value_if_field_exists(sales_order, "contact_mobile", user.mobile_no)
	_set_doc_value_if_field_exists(sales_order, "contact_phone", user.mobile_no)
	_set_doc_value_if_field_exists(sales_order, "contact_email", user.email)


def _included_kit_codes(normalized_items):
	"""Item codes of the Weekly Basic Kit when the cart also holds a week kit.

	Kits are Product Bundles sold as a combo: the Weekly Basic Kit plus one week
	kit (Kerala Regular Kit, Avial & Curry Kit, ...). The week kit's selling
	price covers the whole combo, so the basic kit has no price of its own and
	goes on the order at 0. Alone, it still has no valid price. A week kit can't
	be ordered without the basic kit.
	"""
	codes = list({item["item_code"] for item in normalized_items})
	bundle_codes = set(
		frappe.get_all(
			"Product Bundle",
			filters={"new_item_code": ["in", codes], "disabled": 0},
			pluck="new_item_code",
		)
	)
	if not bundle_codes:
		return set()

	names = dict(
		frappe.get_all(
			"Item",
			filters={"name": ["in", list(bundle_codes)]},
			fields=["name", "item_name"],
			as_list=True,
		)
	)
	basic_codes = {
		code
		for code in bundle_codes
		if (names.get(code) or "").strip().lower() == BASIC_KIT_NAME.lower()
	}
	week_kit_codes = bundle_codes - basic_codes
	if week_kit_codes and not basic_codes:
		frappe.throw(
			_("Add the {0} to your cart to order {1}.").format(
				BASIC_KIT_NAME,
				", ".join(sorted(names.get(code) or code for code in week_kit_codes)),
			)
		)
	return basic_codes if week_kit_codes else set()


def _get_checkout_items(cart_items, delivery_fee=None, include_delivery_fee_item=True):
	checkout_items = []
	normalized_items = _normalize_cart_items(cart_items)
	included_kit_codes = _included_kit_codes(normalized_items)
	for cart_item in normalized_items:
		item = frappe.db.get_value(
			"Item",
			{"name": cart_item["item_code"], "disabled": 0},
			["name", "item_name", "standard_rate"],
			as_dict=True,
		)
		if not item:
			frappe.throw(_("Item {0} is not available.").format(cart_item["item_code"]))

		rate = flt(cart_item.get("rate"))
		if cart_item.get("supplier_quotation"):
			if rate <= 0:
				frappe.throw(_("Item {0} does not have a valid quoted price.").format(item.item_name or item.name))
		elif item.name in included_kit_codes:
			# Priced into the week kit it's paired with.
			rate = 0
		else:
			rate = _get_item_selling_price(item.name, item.standard_rate)
		if rate <= 0 and item.name not in included_kit_codes:
			frappe.throw(_("Item {0} does not have a valid price.").format(item.item_name or item.name))

		checkout_items.append(
			{
				"item_code": item.name,
				"item_name": item.item_name or item.name,
				"quantity": cart_item["quantity"],
				"rate": rate,
				"amount": rate * cart_item["quantity"],
				"supplier": cart_item.get("supplier"),
				"size": cart_item.get("size"),
			}
		)

	normalized_delivery_fee = _normalize_delivery_fee(delivery_fee)
	subtotal = sum(item["amount"] for item in checkout_items)
	effective_delivery_fee = normalized_delivery_fee
	if effective_delivery_fee is None and checkout_items and subtotal < FREE_DELIVERY_MINIMUM:
		effective_delivery_fee = DELIVERY_FEE

	if (
		include_delivery_fee_item
		and checkout_items
		and effective_delivery_fee
		and effective_delivery_fee > 0
	):
		checkout_items.append(
			{
				"item_code": DELIVERY_FEE_ITEM_CODE,
				"item_name": _("Delivery charge"),
				"quantity": 1,
				"rate": effective_delivery_fee,
				"amount": effective_delivery_fee,
			}
		)

	return checkout_items


def _get_delivery_charge_tax_template():
	if not frappe.db.exists("DocType", "Sales Taxes and Charges Template"):
		return None

	if not frappe.db.exists("Sales Taxes and Charges Template", DELIVERY_CHARGE_TAX_TEMPLATE):
		matching_templates = frappe.get_all(
			"Sales Taxes and Charges Template",
			filters={
				"name": ["like", f"{DELIVERY_CHARGE_TAX_TEMPLATE}%"],
			},
			fields=["name"],
			order_by="name asc",
			limit_page_length=1,
			ignore_permissions=True,
		)
		if not matching_templates:
			return None

		return frappe.get_doc(
			"Sales Taxes and Charges Template",
			matching_templates[0].name,
		)

	return frappe.get_doc("Sales Taxes and Charges Template", DELIVERY_CHARGE_TAX_TEMPLATE)


def _get_delivery_charge_tax_template_name():
	template = _get_delivery_charge_tax_template()
	return template.name if template else ""


def _build_sales_order_delivery_tax_rows(delivery_fee):
	template = _get_delivery_charge_tax_template()
	if not template:
		return []

	sales_tax_meta = frappe.get_meta("Sales Taxes and Charges")
	normalized_delivery_fee = _normalize_delivery_fee(delivery_fee) or 0
	tax_rows = []
	actual_row_applied = False

	for template_row in template.get("taxes") or []:
		row_data = {
			fieldname: template_row.get(fieldname)
			for fieldname in sales_tax_meta.get_valid_columns()
			if fieldname not in {"name", "parent", "parentfield", "parenttype", "idx", "owner", "creation", "modified", "modified_by", "docstatus"}
		}

		if row_data.get("charge_type") == "Actual":
			row_data["tax_amount"] = normalized_delivery_fee
			row_data["base_tax_amount"] = normalized_delivery_fee
			row_data["rate"] = 0
			actual_row_applied = True

		tax_rows.append(row_data)

	if normalized_delivery_fee > 0 and tax_rows and not actual_row_applied:
		tax_rows[0]["charge_type"] = "Actual"
		tax_rows[0]["tax_amount"] = normalized_delivery_fee
		tax_rows[0]["base_tax_amount"] = normalized_delivery_fee
		tax_rows[0]["rate"] = 0

	return tax_rows


def _build_sales_order_item_rows(checkout_items, company, delivery_date=None):
	order_items = []
	delivery_date = delivery_date or nowdate()
	company_currency = _get_company_currency(company)
	sales_order_item_meta = frappe.get_meta("Sales Order Item")
	for item in checkout_items:
		if not frappe.db.exists("Item", item["item_code"]):
			continue

		supplier = _get_default_supplier_for_item(
			item["item_code"],
			company,
			item.get("supplier"),
		)
		if not supplier and item["item_code"] != DELIVERY_FEE_ITEM_CODE:
			frappe.throw(
				_("Item {0} does not have a Supplier. Configure a default Supplier or Item Supplier before checkout.").format(
					item["item_name"] or item["item_code"]
				)
			)

		quantity = flt(item["quantity"])
		rate = flt(item["rate"])
		amount = rate * quantity
		row = {
			"item_code": item["item_code"],
			"item_name": item["item_name"],
			"qty": quantity,
			"rate": rate,
			"price_list_rate": rate,
			"base_rate": rate,
			"amount": amount,
			"base_amount": amount,
			"net_rate": rate,
			"net_amount": amount,
			"base_net_amount": amount,
			"stock_uom": frappe.db.get_value("Item", item["item_code"], "stock_uom"),
			"currency": company_currency,
			"delivery_date": delivery_date,
		}
		if item.get("size"):
			row["custom_size"] = item["size"]
			row["size"] = item["size"]
		if supplier:
			row["supplier"] = supplier
			row["delivered_by_supplier"] = 1

		row = {
			fieldname: value
			for fieldname, value in row.items()
			if sales_order_item_meta.has_field(fieldname)
		}

		order_items.append(row)

	return order_items


def _get_checkout_items_from_sales_order(sales_order):
	checkout_items = []

	for item in sales_order.items:
		if not item.item_code or flt(item.qty) <= 0:
			continue

		checkout_items.append(
			{
				"item_code": item.item_code,
				"item_name": item.item_name or item.item_code,
				"quantity": flt(item.qty),
				"rate": flt(item.rate),
				"amount": flt(item.amount),
				"supplier": getattr(item, "supplier", None),
				"size": getattr(item, "custom_size", None) or getattr(item, "size", None),
			}
		)

	return checkout_items


def _build_cart_totals_summary(sales_order, checkout_items):
	original_total = sum(
		flt(item.get("amount"))
		for item in checkout_items or []
		if item.get("item_code") != DELIVERY_FEE_ITEM_CODE
	)
	discounted_total = sum(
		flt(item.get("amount"))
		for item in _get_checkout_items_from_sales_order(sales_order)
		if item.get("item_code") != DELIVERY_FEE_ITEM_CODE
	)
	item_level_discount_amount = max(original_total - discounted_total, 0)
	document_level_discount_amount = flt(getattr(sales_order, "discount_amount", 0))
	discount_amount = max(item_level_discount_amount, document_level_discount_amount)
	discounted_total = max(original_total - discount_amount, 0)

	return {
		"coupon_code": _clean_text(getattr(sales_order, "coupon_code", "")),
		"original_total": original_total,
		"discount_amount": discount_amount,
		"discounted_total": discounted_total,
		"grand_total": flt(sales_order.grand_total or discounted_total),
	}


def _build_cart_coupon_item_pricing(sales_order, checkout_items):
	non_delivery_items = [
		item for item in (checkout_items or []) if item.get("item_code") != DELIVERY_FEE_ITEM_CODE
	]
	if not non_delivery_items:
		return []

	item_prices = []
	total_original_amount = 0

	for item in non_delivery_items:
		quantity = max(flt(item.get("quantity")), 0)
		original_amount = max(flt(item.get("amount")), 0)
		original_rate = flt(item.get("rate"))

		if quantity and not original_rate and original_amount:
			original_rate = flt(original_amount / quantity, 6)

		item_prices.append(
			{
				"item_code": item.get("item_code"),
				"supplier": item.get("supplier"),
				"size": item.get("size"),
				"quantity": quantity,
				"original_rate": original_rate,
				"original_amount": original_amount,
			}
		)
		total_original_amount += original_amount

	total_discount_amount = flt(_build_cart_totals_summary(sales_order, checkout_items).get("discount_amount"))
	total_discount_amount = min(max(total_discount_amount, 0), total_original_amount)
	if total_discount_amount <= 0 or total_original_amount <= 0:
		return [
			{
				**item_price,
				"discount_amount": 0,
				"discounted_amount": item_price["original_amount"],
				"discounted_rate": item_price["original_rate"],
			}
			for item_price in item_prices
		]

	allocated_discount = 0
	last_index = len(item_prices) - 1

	for index, item_price in enumerate(item_prices):
		if index == last_index:
			discount_amount = flt(total_discount_amount - allocated_discount, 2)
		else:
			proportional_discount = (
				(item_price["original_amount"] / total_original_amount) * total_discount_amount
				if total_original_amount
				else 0
			)
			discount_amount = flt(proportional_discount, 2)
			allocated_discount += discount_amount

		discount_amount = min(max(discount_amount, 0), item_price["original_amount"])
		discounted_amount = flt(item_price["original_amount"] - discount_amount, 2)
		discounted_rate = (
			flt(discounted_amount / item_price["quantity"], 6)
			if item_price["quantity"] > 0
			else item_price["original_rate"]
		)

		item_price.update(
			{
				"discount_amount": discount_amount,
				"discounted_amount": discounted_amount,
				"discounted_rate": discounted_rate,
			}
		)

	return item_prices


def _resolve_sales_order_item_suppliers(sales_order):
	company = sales_order.company or _get_default_company()
	for item in sales_order.items:
		if item.supplier or not item.item_code:
			continue

		supplier = _get_default_supplier_for_item(item.item_code, company)
		if not supplier:
			continue

		item.supplier = supplier
		item.delivered_by_supplier = 1
		frappe.db.set_value(
			item.doctype,
			item.name,
			{
				"supplier": supplier,
				"delivered_by_supplier": 1,
			},
			update_modified=False,
		)


def _get_purchase_orders_for_sales_order(sales_order_name):
	purchase_order_names = frappe.get_all(
		"Purchase Order Item",
		filters={"sales_order": sales_order_name, "docstatus": ["<", 2]},
		pluck="parent",
		ignore_permissions=True,
	)

	return [
		frappe.get_doc("Purchase Order", purchase_order_name)
		for purchase_order_name in dict.fromkeys(purchase_order_names)
		if purchase_order_name
	]


def _get_purchase_order_names_for_sales_order(sales_order_name):
	return [
		purchase_order.name
		for purchase_order in _get_purchase_orders_for_sales_order(sales_order_name)
	]


def _get_purchased_sales_order_item_names(sales_order_name):
	if not frappe.get_meta("Purchase Order Item").has_field("sales_order_item"):
		return set()

	return set(
		filter(
			None,
			frappe.get_all(
				"Purchase Order Item",
				filters={
					"sales_order": sales_order_name,
					"docstatus": ["<", 2],
				},
				pluck="sales_order_item",
				ignore_permissions=True,
			),
		)
	)


def _get_purchase_orderable_sales_order_items(sales_order):
	purchased_sales_order_items = _get_purchased_sales_order_item_names(sales_order.name)

	return [
		{
			"item_code": item.item_code,
			"sales_order_item": item.name,
			"supplier": item.supplier,
		}
		for item in sales_order.items
		if item.item_code
		and item.supplier
		and item.name not in purchased_sales_order_items
		and flt(item.ordered_qty) < flt(item.stock_qty)
	]


def _set_doc_value_if_field_exists(doc, fieldname, value):
	if doc.meta.has_field(fieldname):
		doc.set(fieldname, value)


def _build_manual_purchase_orders_for_sales_order(sales_order, selected_items):
	selected_item_names = {
		item.get("sales_order_item")
		for item in selected_items
		if item.get("sales_order_item")
	}
	items_by_supplier = {}

	for item in sales_order.items:
		if item.name not in selected_item_names:
			continue

		qty = flt(item.qty) - (flt(item.ordered_qty) / (flt(item.conversion_factor) or 1))
		if qty <= 0:
			continue

		items_by_supplier.setdefault(item.supplier, []).append((item, qty))

	purchase_orders = []
	purchase_order_item_meta = frappe.get_meta("Purchase Order Item")
	for supplier, supplier_items in items_by_supplier.items():
		purchase_order = frappe.new_doc("Purchase Order")
		purchase_order.supplier = supplier
		purchase_order.company = sales_order.company
		purchase_order.transaction_date = nowdate()
		_set_doc_value_if_field_exists(
			purchase_order,
			"custom_customer_pickup",
			1 if cint(getattr(sales_order, "custom_customer_pickup", 0)) else 0,
		)
		_set_doc_value_if_field_exists(purchase_order, "schedule_date", sales_order.delivery_date or nowdate())
		_set_doc_value_if_field_exists(purchase_order, "buying_price_list", "")
		_set_doc_value_if_field_exists(purchase_order, "ignore_pricing_rule", 1)

		if any(item.delivered_by_supplier for item, _qty in supplier_items):
			_set_doc_value_if_field_exists(purchase_order, "customer", sales_order.customer)
			_set_doc_value_if_field_exists(purchase_order, "customer_name", sales_order.customer_name)
			_set_doc_value_if_field_exists(
				purchase_order,
				"shipping_address",
				sales_order.shipping_address_name or sales_order.customer_address,
			)
			_set_doc_value_if_field_exists(
				purchase_order,
				"shipping_address_display",
				sales_order.shipping_address or sales_order.address_display,
			)
			_set_doc_value_if_field_exists(purchase_order, "customer_contact_person", sales_order.contact_person)
			_set_doc_value_if_field_exists(purchase_order, "customer_contact_display", sales_order.contact_display)
			_set_doc_value_if_field_exists(purchase_order, "customer_contact_mobile", sales_order.contact_mobile)
			_set_doc_value_if_field_exists(purchase_order, "customer_contact_email", sales_order.contact_email)

		for item, qty in supplier_items:
			amount = flt(qty) * flt(item.rate)
			row = {
				"item_code": item.item_code,
				"item_name": item.item_name,
				"description": item.description,
				"qty": qty,
				"schedule_date": item.delivery_date or sales_order.delivery_date or nowdate(),
				"uom": item.uom,
				"stock_uom": item.stock_uom,
				"conversion_factor": item.conversion_factor or 1,
				"rate": item.rate,
				"price_list_rate": item.rate,
				"amount": amount,
				"base_rate": item.rate,
				"base_amount": amount,
				"sales_order": sales_order.name,
				"sales_order_item": item.name,
				"project": sales_order.project,
			}
			row = {
				fieldname: value
				for fieldname, value in row.items()
				if purchase_order_item_meta.has_field(fieldname)
			}
			purchase_order.append("items", row)

		total_amount = sum(flt(item.amount) for item in purchase_order.items)
		_set_doc_value_if_field_exists(purchase_order, "net_total", total_amount)
		_set_doc_value_if_field_exists(purchase_order, "grand_total", total_amount)
		_set_doc_value_if_field_exists(purchase_order, "base_net_total", total_amount)
		_set_doc_value_if_field_exists(purchase_order, "base_grand_total", total_amount)
		_set_doc_value_if_field_exists(purchase_order, "total", total_amount)
		_set_doc_value_if_field_exists(purchase_order, "rounded_total", total_amount)
		_set_doc_value_if_field_exists(purchase_order, "base_rounded_total", total_amount)

		purchase_order.flags.ignore_validate = True
		purchase_order.flags.ignore_mandatory = True
		purchase_order.flags.ignore_permissions = True
		purchase_order.insert(ignore_permissions=True)
		purchase_order.flags.ignore_validate = True
		purchase_order.flags.ignore_mandatory = True
		purchase_orders.append(purchase_order)

	frappe.db.commit()
	return purchase_orders


def _make_purchase_orders_for_sales_order(sales_order, selected_items):
	try:
		from erpnext.selling.doctype.sales_order import sales_order as sales_order_module

		make_purchase_order_for_default_supplier = getattr(
			sales_order_module,
			"make_purchase_order_for_default_supplier",
			None,
		)
		if make_purchase_order_for_default_supplier:
			return make_purchase_order_for_default_supplier(
				sales_order.name,
				selected_items=selected_items,
			) or []
	except ImportError:
		pass

	frappe.logger("buy_in_minutes.payment").info(
		f"Using manual Purchase Order creation fallback for {sales_order.name}"
	)
	return _build_manual_purchase_orders_for_sales_order(sales_order, selected_items)


def _create_purchase_orders_for_sales_order(sales_order):
	if not sales_order or sales_order.docstatus != 1:
		frappe.logger("buy_in_minutes.payment").info(
			f"Skipping purchase order creation for {getattr(sales_order, 'name', None)}: "
			f"not submitted (docstatus={getattr(sales_order, 'docstatus', None)})"
		)
		return []

	_resolve_sales_order_item_suppliers(sales_order)

	linked_purchase_orders = _get_purchase_orders_for_sales_order(sales_order.name)
	_submit_purchase_orders(linked_purchase_orders, sales_order.name)

	if linked_purchase_orders:
		sales_order.reload()
		_resolve_sales_order_item_suppliers(sales_order)

	selected_items = _get_purchase_orderable_sales_order_items(sales_order)

	if not selected_items:
		missing_supplier_items = [item.item_code for item in sales_order.items if not item.supplier]
		frappe.logger("buy_in_minutes.payment").info(
			f"Skipping purchase order creation for {sales_order.name}: "
			f"no remaining item needs a Purchase Order "
			f"(items without a supplier: {missing_supplier_items})"
		)
		return linked_purchase_orders

	try:
		purchase_orders = _make_purchase_orders_for_sales_order(sales_order, selected_items)
	except Exception:
		frappe.log_error(
			title="Purchase Order Creation Failed",
			message=f"Sales Order: {sales_order.name}\n\n{frappe.get_traceback()}",
		)
		raise

	customer_pickup_value = 1 if cint(getattr(sales_order, "custom_customer_pickup", 0)) else 0
	for purchase_order in purchase_orders or []:
		if not purchase_order:
			continue

		_set_doc_value_if_field_exists(
			purchase_order,
			"custom_customer_pickup",
			customer_pickup_value,
		)

		if getattr(purchase_order, "name", None):
			frappe.db.set_value(
				purchase_order.doctype,
				purchase_order.name,
				{"custom_customer_pickup": customer_pickup_value},
				update_modified=False,
			)

	_submit_purchase_orders(purchase_orders, sales_order.name)

	frappe.logger("buy_in_minutes.payment").info(
		f"Created {len(purchase_orders)} purchase order(s) for {sales_order.name}: "
		f"{[po.name for po in purchase_orders]}"
	)

	return linked_purchase_orders + purchase_orders


def _submit_purchase_orders(purchase_orders, sales_order_name):
	for purchase_order in purchase_orders or []:
		if not purchase_order or purchase_order.docstatus != 0:
			continue

		try:
			purchase_order.flags.ignore_permissions = True
			purchase_order.submit()
		except Exception:
			frappe.log_error(
				title="Purchase Order Submission Failed",
				message=(
					f"Sales Order: {sales_order_name}\n"
					f"Purchase Order: {getattr(purchase_order, 'name', None)}\n\n"
					f"{frappe.get_traceback()}"
				),
			)
			raise


def on_sales_order_submit(doc, method=None):
	_create_purchase_orders_for_sales_order(doc)


def _normalize_payment_schedule_dates(sales_order):
	transaction_date = sales_order.transaction_date or nowdate()
	transaction_date_value = getdate(transaction_date)

	for payment_row in sales_order.get("payment_schedule") or []:
		if not payment_row.due_date or getdate(payment_row.due_date) < transaction_date_value:
			payment_row.due_date = transaction_date


def _persist_sales_order_address_display(sales_order, address_display):
	address_display = _clean_text(address_display)
	if not address_display:
		return

	updates = {}
	if sales_order.meta.has_field("address_display"):
		updates["address_display"] = address_display
	if sales_order.meta.has_field("shipping_address"):
		updates["shipping_address"] = address_display

	if not updates:
		return

	for fieldname, value in updates.items():
		sales_order.set(fieldname, value)

	if sales_order.name:
		frappe.db.set_value(
			sales_order.doctype,
			sales_order.name,
			updates,
			update_modified=False,
		)


def _upsert_sales_order(
	checkout_items,
	sales_order_name=None,
	submit=False,
	delivery_address=None,
	delivery_date=None,
	delivery_slot=None,
	customer_location=None,
	address_display=None,
	coupon_code=None,
	delivery_fee=None,
	customer_pickup=False,
	use_delivery_charge_tax_template=False,
	checkout_user=None,
	po_no=None,
):
	# Stripe's webhook runs as Guest, so paid orders pass the buyer explicitly.
	checkout_user = checkout_user or frappe.session.user
	customer = _get_or_create_customer_for_user(checkout_user)
	company = _get_default_company()
	order_date = nowdate()
	delivery_date = _clean_text(delivery_date) or order_date
	if not customer_pickup:
		_validate_supplier_delivery_radius(checkout_items, delivery_address, company)
	order_items = _build_sales_order_item_rows(checkout_items, company, delivery_date)

	if not order_items:
		frappe.throw(_("Cart does not contain orderable items."))

	if sales_order_name and frappe.db.exists("Sales Order", sales_order_name):
		sales_order_owner = frappe.db.sql(
			"select owner from tabSales Order where name = %s",
			(sales_order_name,),
			as_dict=True,
		)

		if not sales_order_owner or sales_order_owner[0].owner != checkout_user:
			frappe.throw(_("The linked Sales Order is no longer editable."))

		sales_order = frappe.get_doc("Sales Order", sales_order_name)

		if sales_order.docstatus != 0:
			frappe.throw(_("The linked Sales Order is no longer editable."))

		sales_order.set("items", [])
		sales_order.set("taxes", [])
		sales_order.set("payment_schedule", [])
		if sales_order.meta.has_field("pricing_rules"):
			sales_order.set("pricing_rules", [])
	else:
		sales_order = frappe.get_doc({"doctype": "Sales Order"})

	sales_order.update(
		{
			"customer": customer,
			"company": company,
			"currency": _get_company_currency(company),
			"selling_price_list": _get_selling_price_list(),
			"price_list_currency": _get_company_currency(company),
			"conversion_rate": 1,
			"plc_conversion_rate": 1,
			"transaction_date": order_date,
			"delivery_date": delivery_date,
			"order_type": "Sales",
		}
	)
	if po_no:
		sales_order.po_no = po_no
	_set_doc_value_if_field_exists(
		sales_order,
		"custom_delivery_slot",
		_clean_text(delivery_slot),
	)
	_set_doc_value_if_field_exists(
		sales_order,
		"custom_customer_location",
		_clean_text(customer_location),
	)
	_set_doc_value_if_field_exists(
		sales_order,
		"coupon_code",
		_resolve_coupon_code_name(coupon_code),
	)
	_set_doc_value_if_field_exists(
		sales_order,
		"custom_customer_pickup",
		1 if customer_pickup else 0,
	)
	_apply_coupon_additional_discount_to_sales_order(
		sales_order,
		_clean_text(getattr(sales_order, "coupon_code", "")),
	)
	if use_delivery_charge_tax_template:
		delivery_charge_tax_template_name = _get_delivery_charge_tax_template_name()
		_set_doc_value_if_field_exists(
			sales_order,
			"taxes_and_charges",
			delivery_charge_tax_template_name,
		)
	else:
		_set_doc_value_if_field_exists(sales_order, "taxes_and_charges", "")

	for item in order_items:
		sales_order.append("items", item)

	if use_delivery_charge_tax_template:
		for tax_row in _build_sales_order_delivery_tax_rows(delivery_fee):
			sales_order.append("taxes", tax_row)

	_apply_delivery_address_to_sales_order(
		sales_order,
		customer,
		delivery_address,
		address_display=address_display,
	)
	if not sales_order.contact_person:
		_apply_user_contact_to_sales_order(sales_order, customer, checkout_user)
	address_display = _clean_text(address_display) or _build_delivery_address_display(
		delivery_address
	)
	_normalize_payment_schedule_dates(sales_order)

	if sales_order.is_new():
		sales_order.owner = checkout_user
		sales_order.insert(ignore_permissions=True)
	else:
		sales_order.save(ignore_permissions=True)

	_persist_sales_order_address_display(sales_order, address_display)

	if submit:
		sales_order.flags.ignore_permissions = True
		sales_order.submit()
		_persist_sales_order_address_display(sales_order, address_display)

		# The on_submit hook creates the Purchase Orders.
		sales_order.purchase_orders = _get_purchase_orders_for_sales_order(
			sales_order.name
		)

	return sales_order


def _build_checkout_params(checkout_items, sales_order_name=None, return_origin=None):
	return_origin = _get_checkout_return_origin(return_origin)
	success_url = f"{return_origin}/buy-in-minutes/payment/success?method=stripe&session_id={{CHECKOUT_SESSION_ID}}"
	cancel_url = f"{return_origin}/buy-in-minutes/payment/cancel"
	stripe_currency = _get_stripe_settings().get("currency") or DEFAULT_CURRENCY
	checkout_user = _normalize_user_name(frappe.session.user)
	adaptive_pricing_enabled = bool((adaptive_pricing or {}).get("enabled"))
	params = {
		"mode": "payment",
		"success_url": success_url,
		"cancel_url": cancel_url,
		"client_reference_id": checkout_user,
		"metadata[user]": checkout_user,
		"metadata[payment_method]": "stripe",
		"adaptive_pricing[enabled]": "true" if adaptive_pricing_enabled else "false",
	}
	if sales_order_name:
		params["metadata[sales_order]"] = sales_order_name

	for index, item in enumerate(checkout_items):
		unit_amount = int(round(item["rate"] * 100))
		params[f"line_items[{index}][quantity]"] = item["quantity"]
		params[f"line_items[{index}][price_data][currency]"] = stripe_currency
		params[f"line_items[{index}][price_data][unit_amount]"] = unit_amount
		params[f"line_items[{index}][price_data][product_data][name]"] = item["item_name"]
		params[f"line_items[{index}][price_data][product_data][metadata][item_code]"] = item["item_code"]

	return params


# def _submit_sales_order(sales_order_name):
# 	if not sales_order_name or not frappe.db.exists("Sales Order", sales_order_name):
# 		return None

# 	with _as_administrator():
# 		sales_order = frappe.get_doc("Sales Order", sales_order_name)
# 		if sales_order.docstatus != 0:
# 			return sales_order

# 		sales_order.submit()
# 		_create_purchase_orders_for_sales_order(sales_order)
# 	return sales_order

def _submit_sales_order(sales_order_name):
	if not sales_order_name:
		frappe.throw(_("Sales Order is missing from Stripe payment."))

	if not frappe.db.exists("Sales Order", sales_order_name):
		frappe.throw(
			_("Sales Order {0} does not exist.").format(sales_order_name)
		)

	sales_order = frappe.get_doc("Sales Order", sales_order_name)

	if sales_order.docstatus == 2:
		frappe.throw(
			_("Sales Order {0} is cancelled.").format(sales_order_name)
		)

	was_draft = sales_order.docstatus == 0

	# Submit the Sales Order after successful Stripe payment.
	if sales_order.docstatus == 0:
		sales_order.flags.ignore_permissions = True
		sales_order.submit()

	# Submitted orders may come from a previous callback, so keep this path idempotent.
	if not was_draft:
		_create_purchase_orders_for_sales_order(sales_order)

	# Force the status after ERPNext completes its submit processing.
	if sales_order.docstatus == 1:
		frappe.db.set_value(
			"Sales Order",
			sales_order.name,
			{
				"status": "To Deliver",
				"billing_status": "Fully Billed",
				"per_billed": 100,
			},
			update_modified=False,
		)

		frappe.db.commit()
		sales_order.reload()

	return sales_order


# @frappe.whitelist(methods=["POST"])
# def finalize_stripe_checkout(session_id=None):
# 	if frappe.session.user == "Guest":
# 		frappe.throw(_("Please sign in before checkout."), frappe.AuthenticationError)

# 	if not session_id:
# 		frappe.throw(_("Missing Stripe session id."))

# 	session = _stripe_get_request(f"/checkout/sessions/{session_id}")
# 	if session.get("payment_status") != "paid":
# 		frappe.throw(_("Stripe payment is not complete yet."))

# 	sales_order_name = session.get("metadata", {}).get("sales_order")
# 	sales_order = _submit_sales_order(sales_order_name)

# 	return {
# 		"success": True,
# 		"sales_order": sales_order.name if sales_order else sales_order_name,
# 		"payment_status": session.get("payment_status"),
# 	}

def _validate_pending_order(
	sales_order_checkout_items,
	sales_order_name=None,
	delivery_address=None,
	delivery_date=None,
	customer_pickup=False,
):
	"""Run the checks _upsert_sales_order would, before the customer pays,
	since the Sales Order itself is only created once payment succeeds."""
	company = _get_default_company()
	if not customer_pickup:
		_validate_supplier_delivery_radius(sales_order_checkout_items, delivery_address, company)

	delivery_date = _clean_text(delivery_date) or nowdate()
	if not _build_sales_order_item_rows(sales_order_checkout_items, company, delivery_date):
		frappe.throw(_("Cart does not contain orderable items."))

	if sales_order_name and frappe.db.exists("Sales Order", sales_order_name):
		owner, docstatus = frappe.db.get_value("Sales Order", sales_order_name, ["owner", "docstatus"])
		if owner != frappe.session.user or docstatus != 0:
			frappe.throw(_("The linked Sales Order is no longer editable."))


def build_pending_order_payload(sales_order_checkout_items, order_fields):
	"""Everything needed to create the Sales Order once payment succeeds."""
	return {
		"items": [
			{
				key: item.get(key)
				for key in ("item_code", "item_name", "quantity", "rate", "supplier", "size")
			}
			for item in sales_order_checkout_items
		],
		**order_fields,
	}


def _build_pending_order_metadata(sales_order_checkout_items, order_fields):
	"""Carry everything needed to create the Sales Order in Stripe's metadata,
	so an abandoned checkout leaves no draft order behind. The JSON is split
	across numbered keys because Stripe caps each value at 500 characters."""
	payload = json.dumps(
		build_pending_order_payload(sales_order_checkout_items, order_fields),
		separators=(",", ":"),
		default=str,
	)
	parts = [
		payload[index : index + STRIPE_METADATA_VALUE_LIMIT]
		for index in range(0, len(payload), STRIPE_METADATA_VALUE_LIMIT)
	]
	if len(parts) > PENDING_ORDER_METADATA_MAX_PARTS:
		frappe.throw(_("This cart is too large to pay online. Please split it into smaller orders."))

	metadata = {f"metadata[{PENDING_ORDER_METADATA_KEY}_parts]": len(parts)}
	for index, part in enumerate(parts):
		metadata[f"metadata[{PENDING_ORDER_METADATA_KEY}_{index}]"] = part
	return metadata


def _read_pending_order_metadata(metadata):
	part_count = cint(metadata.get(f"{PENDING_ORDER_METADATA_KEY}_parts"))
	if not part_count:
		frappe.throw(_("Order details are missing from the Stripe payment."))

	return json.loads(
		"".join(metadata.get(f"{PENDING_ORDER_METADATA_KEY}_{index}") or "" for index in range(part_count))
	)


def _create_paid_sales_order(stripe_reference, metadata):
	"""Create and submit the Sales Order for a paid Stripe checkout."""
	return create_paid_sales_order_from_pending(
		stripe_reference,
		metadata.get("user"),
		lambda: _read_pending_order_metadata(metadata),
	)


def create_paid_sales_order_from_pending(payment_reference, checkout_user, get_pending_order):
	"""Create and submit the Sales Order for a paid online checkout (any gateway).

	`get_pending_order` returns the order fields captured before payment. It is
	only called when no order exists yet for `payment_reference`.

	Both the success redirect and the gateway callback call this, so a lock plus
	the po_no lookup keep it to one order per payment."""
	checkout_user = _normalize_user_name(checkout_user)
	if checkout_user == "Guest" or not frappe.db.exists("User", checkout_user):
		frappe.throw(_("Checkout user was not found."))

	lock_key = frappe.cache.make_key(f"buy_in_minutes:paid_sales_order:{payment_reference}")
	with frappe.cache.lock(lock_key, timeout=120, blocking_timeout=60):
		existing_sales_order = frappe.db.get_value(
			"Sales Order",
			{"po_no": payment_reference, "docstatus": 1},
			"name",
		)
		if existing_sales_order:
			return frappe.get_doc("Sales Order", existing_sales_order)

		pending_order = get_pending_order()

		# Reuse the web cart's draft only while it is still this buyer's draft.
		sales_order_name = pending_order.get("sales_order_name")
		if sales_order_name and frappe.db.get_value(
			"Sales Order", sales_order_name, ["owner", "docstatus"]
		) != (checkout_user, 0):
			sales_order_name = None

		frappe.db.savepoint("paid_sales_order")
		try:
			sales_order = _upsert_sales_order(
				pending_order.get("items"),
				sales_order_name=sales_order_name,
				delivery_address=pending_order.get("delivery_address"),
				delivery_date=pending_order.get("delivery_date"),
				delivery_slot=pending_order.get("delivery_slot"),
				customer_location=pending_order.get("customer_location"),
				address_display=pending_order.get("address_display"),
				coupon_code=pending_order.get("coupon_code"),
				delivery_fee=pending_order.get("delivery_fee"),
				customer_pickup=pending_order.get("customer_pickup"),
				use_delivery_charge_tax_template=True,
				checkout_user=checkout_user,
				po_no=payment_reference,
			)
			# Submits and commits, so the order is visible before the lock is released.
			return _submit_sales_order(sales_order.name)
		except Exception:
			frappe.db.rollback(save_point="paid_sales_order")
			raise


def _get_paid_sales_order(stripe_reference, metadata):
	# Checkouts started before orders were deferred already carry a draft.
	sales_order_name = metadata.get("sales_order")
	if sales_order_name:
		return _submit_sales_order(sales_order_name)

	return _create_paid_sales_order(stripe_reference, metadata)


def _get_sales_order_item_summary(sales_order):
	return [
		{
			"item_code": row.item_code,
			"item_name": row.item_name or row.item_code,
			"description": row.description,
			"qty": flt(row.qty),
			"rate": flt(row.rate),
			"amount": flt(row.amount),
			"size": getattr(row, "custom_size", None) or getattr(row, "size", None),
		}
		for row in sales_order.items
	]


@frappe.whitelist(allow_guest=True, methods=["POST"])
def finalize_stripe_checkout(session_id=None):
	if not session_id:
		frappe.throw(_("Missing Stripe session id."))

	session = _stripe_get_request(
		f"/checkout/sessions/{session_id}"
	)

	if session.get("payment_status") != "paid":
		frappe.throw(_("Stripe payment is not complete yet."))

	sales_order = _get_paid_sales_order(session_id, session.get("metadata", {}))
	restored_user = None
	checkout_user = session.get("metadata", {}).get("user")
	if frappe.session.user == "Guest" and checkout_user:
		restored_user = _restore_checkout_user(checkout_user, sales_order.name)

	return {
		"success": True,
		"sales_order": sales_order.name,
		"purchase_orders": _get_purchase_order_names_for_sales_order(sales_order.name),
		"sales_order_status": sales_order.status,
		"docstatus": sales_order.docstatus,
		"payment_status": session.get("payment_status"),
		"items": _get_sales_order_item_summary(sales_order),
		"user": restored_user,
	}


@frappe.whitelist(allow_guest=True, methods=["POST"])
def resume_checkout_session(checkout_resume_token=None):
	payload = _read_checkout_resume_token(checkout_resume_token)
	user = _restore_checkout_user(payload.get("user"), payload.get("sales_order"))

	return {
		"success": True,
		"user": user,
	}


@frappe.whitelist(methods=["POST"])
def sync_cart_sales_order(
	cart_items=None,
	sales_order_name=None,
	delivery_address=None,
	delivery_date=None,
	delivery_slot=None,
	customer_location=None,
	address_display=None,
	delivery_fee=None,
	coupon_code=None,
	customer_pickup=False,
):
	_require_checkout_user()

	checkout_items = _get_checkout_items(cart_items, delivery_fee=delivery_fee)
	sales_order_checkout_items = _get_checkout_items(
		cart_items,
		delivery_fee=delivery_fee,
		include_delivery_fee_item=False,
	)
	sales_order = _upsert_sales_order(
		sales_order_checkout_items,
		sales_order_name=sales_order_name,
		delivery_address=delivery_address,
		delivery_date=delivery_date,
		delivery_slot=delivery_slot,
		customer_location=customer_location,
		address_display=address_display,
		coupon_code=coupon_code,
		delivery_fee=delivery_fee,
		customer_pickup=customer_pickup,
		use_delivery_charge_tax_template=True,
	)

	return {
		"success": True,
		"sales_order": sales_order.name,
		"totals": _build_cart_totals_summary(sales_order, checkout_items),
		"item_pricing": _build_cart_coupon_item_pricing(sales_order, checkout_items),
	}


@frappe.whitelist(methods=["POST"])
def create_checkout_session(
	cart_items=None,
	sales_order_name=None,
	delivery_address=None,
	return_origin=None,
	delivery_date=None,
	delivery_slot=None,
	customer_location=None,
	address_display=None,
	delivery_fee=None,
	coupon_code=None,
	customer_pickup=False,
	checkout_user=None,
):
	_require_checkout_user(checkout_user)

	checkout_items = _get_checkout_items(cart_items, delivery_fee=delivery_fee)
	sales_order_checkout_items = _get_checkout_items(
		cart_items,
		delivery_fee=delivery_fee,
		include_delivery_fee_item=False,
	)
	_validate_supplier_minimum_order(sales_order_checkout_items)
	# The Sales Order is created only after payment (see _create_paid_sales_order).
	_validate_pending_order(
		sales_order_checkout_items,
		sales_order_name=sales_order_name,
		delivery_address=delivery_address,
		delivery_date=delivery_date,
		customer_pickup=customer_pickup,
	)
	checkout_params = _build_checkout_params(checkout_items, return_origin=return_origin)
	checkout_params.update(
		_build_pending_order_metadata(
			sales_order_checkout_items,
			{
				"sales_order_name": sales_order_name,
				"delivery_address": delivery_address,
				"delivery_date": delivery_date,
				"delivery_slot": delivery_slot,
				"customer_location": customer_location,
				"address_display": address_display,
				"coupon_code": coupon_code,
				"delivery_fee": delivery_fee,
				"customer_pickup": customer_pickup,
			},
		)
	)
	session = _stripe_request("/checkout/sessions", checkout_params)

	return {
		"success": True,
		"checkout_url": session.get("url"),
		"session_id": session.get("id"),
		"sales_order": None,
		"checkout_resume_token": _create_checkout_resume_token(frappe.session.user, sales_order_name),
	}


@frappe.whitelist(methods=["POST"])
def create_payment_intent(
	cart_items=None,
	sales_order_name=None,
	delivery_address=None,
	delivery_date=None,
	delivery_slot=None,
	customer_location=None,
	address_display=None,
	delivery_fee=None,
	coupon_code=None,
	customer_pickup=False,
	checkout_user=None,
):
	"""In-app PaymentSheet counterpart of create_checkout_session — same
	Sales Order upsert, but returns a PaymentIntent client_secret instead of
	a hosted Checkout Session URL, so the mobile app can collect card
	details with Stripe's native PaymentSheet instead of a browser redirect.
	"""
	_require_checkout_user(checkout_user)

	checkout_items = _get_checkout_items(cart_items, delivery_fee=delivery_fee)
	sales_order_checkout_items = _get_checkout_items(
		cart_items,
		delivery_fee=delivery_fee,
		include_delivery_fee_item=False,
	)
	_validate_supplier_minimum_order(sales_order_checkout_items)
	sales_order = _upsert_sales_order(
		sales_order_checkout_items,
		sales_order_name=sales_order_name,
		delivery_address=delivery_address,
		delivery_date=delivery_date,
		delivery_slot=delivery_slot,
		customer_location=customer_location,
		address_display=address_display,
		coupon_code=coupon_code,
		delivery_fee=delivery_fee,
		customer_pickup=customer_pickup,
		use_delivery_charge_tax_template=True,
	)

	stripe_settings = _get_stripe_settings()
	stripe_currency = stripe_settings.get("currency") or DEFAULT_CURRENCY
	checkout_user = _normalize_user_name(frappe.session.user)
	amount = sum(int(round(item["rate"] * item["quantity"] * 100)) for item in checkout_items)

	intent = _stripe_request(
		"/payment_intents",
		{
			"amount": amount,
			"currency": stripe_currency,
			"metadata[sales_order]": sales_order.name,
			"metadata[user]": checkout_user,
			"metadata[payment_method]": "stripe",
			"automatic_payment_methods[enabled]": "true",
		},
	)

	return {
		"success": True,
		"client_secret": intent.get("client_secret"),
		"payment_intent_id": intent.get("id"),
		"sales_order": sales_order.name,
		"publishable_key": stripe_settings.get("publishable_key"),
	}


@frappe.whitelist(methods=["POST"])
def finalize_payment_intent(payment_intent_id=None):
	"""Called right after presentPaymentSheet() succeeds in the app, so the
	order is submitted immediately instead of waiting on the webhook — the
	webhook (payment_intent.succeeded) still runs too and is idempotent via
	_submit_sales_order's docstatus check, same relationship as
	finalize_stripe_checkout has with checkout.session.completed.
	"""
	if not payment_intent_id:
		frappe.throw(_("Missing Stripe payment intent id."))

	intent = _stripe_get_request(f"/payment_intents/{payment_intent_id}")

	if intent.get("status") != "succeeded":
		frappe.throw(_("Stripe payment is not complete yet."))

	sales_order_name = intent.get("metadata", {}).get("sales_order")
	if not sales_order_name:
		frappe.throw(_("Sales Order is missing from Stripe payment intent metadata."))

	sales_order = _submit_sales_order(sales_order_name)

	return {
		"success": True,
		"sales_order": sales_order.name,
		"purchase_orders": _get_purchase_order_names_for_sales_order(sales_order.name),
		"sales_order_status": sales_order.status,
		"docstatus": sales_order.docstatus,
		"payment_status": intent.get("status"),
		"items": _get_sales_order_item_summary(sales_order),
	}


@frappe.whitelist(methods=["POST"])
def create_cash_on_delivery_order(
	cart_items=None,
	sales_order_name=None,
	delivery_address=None,
	delivery_date=None,
	delivery_slot=None,
	customer_location=None,
	address_display=None,
	delivery_fee=None,
	coupon_code=None,
	customer_pickup=False,
	checkout_user=None,
):
	_require_checkout_user(checkout_user)

	checkout_items = _get_checkout_items(
		cart_items,
		delivery_fee=delivery_fee,
		include_delivery_fee_item=False,
	)
	_validate_supplier_minimum_order(checkout_items)
	sales_order = _upsert_sales_order(
		checkout_items,
		sales_order_name=sales_order_name,
		submit=True,
		delivery_address=delivery_address,
		delivery_date=delivery_date,
		delivery_slot=delivery_slot,
		customer_location=customer_location,
		address_display=address_display,
		coupon_code=coupon_code,
		delivery_fee=delivery_fee,
		customer_pickup=customer_pickup,
		use_delivery_charge_tax_template=True,
	)
	purchase_orders = getattr(sales_order, "purchase_orders", None)

	if purchase_orders is None:
		purchase_orders = _get_purchase_orders_for_sales_order(sales_order.name)

	purchase_order_names = _get_purchase_order_names_for_sales_order(sales_order.name)
	if not purchase_order_names and purchase_orders:
		purchase_order_names = [purchase_order.name for purchase_order in purchase_orders]

	return {
		"success": True,
		"sales_order": sales_order.name,
		"purchase_orders": purchase_order_names,
		"payment_method": "cod",
	}


@frappe.whitelist(methods=["POST"])
def confirm_supplier_quotation_order(supplier_quotation_name=None, delivery_address=None):
	_require_checkout_user()

	supplier_quotation_name = _clean_text(supplier_quotation_name)
	if not supplier_quotation_name:
		frappe.throw(_("Supplier Quotation is required."))

	if not frappe.db.exists("Supplier Quotation", supplier_quotation_name):
		frappe.throw(_("Supplier Quotation {0} was not found.").format(supplier_quotation_name))

	supplier_quotation = frappe.get_doc("Supplier Quotation", supplier_quotation_name)
	if supplier_quotation.docstatus != 1:
		frappe.throw(_("Only submitted Supplier Quotations can be confirmed."))

	linked_rfq_names = list(
		dict.fromkeys(
			filter(None, [item.request_for_quotation for item in supplier_quotation.get("items") or []])
		)
	)
	if not linked_rfq_names:
		frappe.throw(_("This Supplier Quotation is not linked to a request for quotation."))

	allowed_rfq_names = set(
		frappe.get_all(
			"Request for Quotation",
			filters={
				"name": ["in", linked_rfq_names],
				"owner": frappe.session.user,
				"docstatus": 1,
			},
			pluck="name",
			ignore_permissions=True,
			limit_page_length=0,
		)
	)
	if not allowed_rfq_names:
		frappe.throw(_("You are not allowed to confirm this Supplier Quotation."))

	checkout_items = []
	delivery_date_candidates = []
	for item in supplier_quotation.get("items") or []:
		if item.request_for_quotation and item.request_for_quotation not in allowed_rfq_names:
			continue
		if not item.item_code or flt(item.qty) <= 0:
			continue

		checkout_items.append(
			{
				"item_code": item.item_code,
				"item_name": item.item_name or item.item_code,
				"quantity": flt(item.qty),
				"rate": flt(item.rate),
				"supplier": supplier_quotation.supplier,
			}
		)
		if item.expected_delivery_date:
			delivery_date_candidates.append(getdate(item.expected_delivery_date))

	if not checkout_items:
		frappe.throw(_("No orderable items were found in this Supplier Quotation."))

	if not delivery_date_candidates:
		rfq_schedule_dates = frappe.get_all(
			"Request for Quotation",
			fields=["schedule_date"],
			filters={"name": ["in", list(allowed_rfq_names)]},
			ignore_permissions=True,
			limit_page_length=0,
		)
		delivery_date_candidates = [
			getdate(row.schedule_date)
			for row in rfq_schedule_dates
			if row.get("schedule_date")
		]

	delivery_date = str(min(delivery_date_candidates)) if delivery_date_candidates else nowdate()
	address_display = _build_delivery_address_display(delivery_address)
	sales_order = _upsert_sales_order(
		checkout_items,
		submit=True,
		delivery_address=delivery_address,
		delivery_date=delivery_date,
		address_display=address_display,
		use_delivery_charge_tax_template=False,
	)

	return {
		"success": True,
		"sales_order": sales_order.name,
		"purchase_orders": _get_purchase_order_names_for_sales_order(sales_order.name),
		"sales_order_status": sales_order.status,
	}




def _get_signature_timestamp_and_signatures(signature_header):
	timestamp = None
	signatures = []

	for part in (signature_header or "").split(","):
		key, _, value = part.partition("=")
		if key == "t":
			timestamp = value
		elif key == "v1":
			signatures.append(value)

	return timestamp, signatures


def _verify_webhook_signature(payload, signature_header):
	webhook_secret = _get_stripe_webhook_secret()
	if not webhook_secret:
		frappe.throw(_("Stripe webhook secret is not configured."))

	timestamp, signatures = _get_signature_timestamp_and_signatures(signature_header)
	if not timestamp or not signatures:
		frappe.throw(_("Invalid Stripe webhook signature."))

	signed_payload = f"{timestamp}.{payload.decode()}".encode()
	expected_signature = hmac.new(webhook_secret.encode(), signed_payload, hashlib.sha256).hexdigest()

	if not any(hmac.compare_digest(expected_signature, signature) for signature in signatures):
		frappe.throw(_("Invalid Stripe webhook signature."))


@frappe.whitelist(allow_guest=True, methods=["POST"])
def stripe_webhook():
	payload = frappe.request.get_data()
	signature_header = frappe.get_request_header("Stripe-Signature")
	_verify_webhook_signature(payload, signature_header)

	event = json.loads(payload.decode())
	if event.get("type") == "checkout.session.completed":
		session = event.get("data", {}).get("object", {})
		if session.get("payment_status") == "paid":
			try:
				_get_paid_sales_order(session.get("id"), session.get("metadata", {}))
			except Exception:
				frappe.log_error(
					title="Stripe Checkout Sales Order Submission Failed",
					message=frappe.get_traceback(),
				)
		frappe.log_error(
			title="Stripe Checkout Completed",
			message=json.dumps(
				{
					"session_id": session.get("id"),
					"payment_status": session.get("payment_status"),
					"user": session.get("metadata", {}).get("user"),
					"payment_method": session.get("metadata", {}).get("payment_method"),
					"sales_order": session.get("metadata", {}).get("sales_order"),
				},
				indent=2,
			),
		)
	elif event.get("type") == "payment_intent.succeeded":
		# In-app PaymentSheet counterpart of checkout.session.completed above —
		# backs up finalize_payment_intent's synchronous call in case the app
		# call fails/never arrives (network drop right after payment, app
		# killed, etc). _submit_sales_order is idempotent either way.
		intent = event.get("data", {}).get("object", {})
		sales_order_name = intent.get("metadata", {}).get("sales_order")
		if sales_order_name:
			try:
				_submit_sales_order(sales_order_name)
			except Exception:
				frappe.log_error(
					title="Stripe Payment Intent Sales Order Submission Failed",
					message=frappe.get_traceback(),
				)
		frappe.log_error(
			title="Stripe Payment Intent Succeeded",
			message=json.dumps(
				{
					"payment_intent_id": intent.get("id"),
					"user": intent.get("metadata", {}).get("user"),
					"payment_method": intent.get("metadata", {}).get("payment_method"),
					"sales_order": intent.get("metadata", {}).get("sales_order"),
				},
				indent=2,
			),
		)

	return {"success": True}
