"""Botim Money (PayBy) hosted payment page checkout.

Flow:
1. `create_botim_checkout` validates the cart, stores it on a BIM Payment
   Transaction and places a PAYPAGE order. The buyer is sent to its tokenUrl.
2. Botim Money posts the result to `botim_notify`. The buyer is also sent back
   to /buy-in-minutes/payment/success?method=botim&order=<merchant_order_no>,
   where the frontend calls `finalize_botim_checkout`.
3. `reconcile_pending_botim_payments` (scheduler) queries any transaction still
   open, so a lost notification never loses an order.

Every path ends in `_apply_acquire_order`, which is idempotent; the Sales Order
itself is created by payment.create_paid_sales_order_from_pending.

Spec: https://developers.botim.money/docs/integration-guide
"""

import base64
import json
import re
import time
from datetime import timedelta
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import frappe
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from frappe import _
from frappe.utils import add_to_date, cint, flt, get_datetime, get_url, now_datetime
from werkzeug.wrappers import Response

from buy_in_minutes import payment

SETTINGS_DOCTYPE = "BIM Botim Money Settings"
TRANSACTION_DOCTYPE = "BIM Payment Transaction"
GATEWAY_NAME = "Botim Money"

SANDBOX_BASE_URL = "https://uat.test2pay.com"
PRODUCTION_BASE_URL = "https://api.payby.com"
PLACE_ORDER_PATH = "/sgs/api/acquire2/placeOrder"
GET_ORDER_PATH = "/sgs/api/acquire2/getOrder"
NOTIFY_METHOD_PATH = "/api/method/buy_in_minutes.botim_payment.botim_notify"

PAID_STATUSES = {"PAID_SUCCESS", "SETTLED"}
FAILED_STATUSES = {"FAILURE", "VOID"}
ORDER_NOT_FOUND_CODE = "62004"  # MERCHANT_ORDER_NO_NOT_EXIST

ORDER_SUBJECT = "Buy In Minutes order"
DEFAULT_EXPIRY_MINUTES = 60
MAX_EXPIRY_MINUTES = 48 * 60
RECONCILE_MIN_AGE_MINUTES = 5
RECONCILE_MAX_AGE_DAYS = 3


class BotimMoneyError(frappe.ValidationError):
	def __init__(self, message, code=None):
		super().__init__(message)
		self.code = str(code) if code is not None else None


# ---------------------------------------------------------------------------
# Settings and keys
# ---------------------------------------------------------------------------


def _key_der_bytes(key_text):
	"""Accept PEM, or bare base64 (what most key generators and portals show),
	with any line breaks a single-line Password field may have mangled."""
	text = re.sub(r"-----(BEGIN|END)[^-]*-----", "", key_text or "")
	text = re.sub(r"\s+", "", text)
	try:
		return base64.b64decode(text, validate=True)
	except (ValueError, TypeError):
		frappe.throw(_("The key is not valid base64 or PEM text."))


def load_private_key(key_text):
	try:
		key = serialization.load_der_private_key(_key_der_bytes(key_text), password=None)
	except ValueError:
		frappe.throw(_("Merchant Private Key could not be read. Paste an unencrypted RSA private key."))
	if not isinstance(key, rsa.RSAPrivateKey):
		frappe.throw(_("Merchant Private Key must be an RSA key."))
	return key


def load_public_key(key_text):
	try:
		key = serialization.load_der_public_key(_key_der_bytes(key_text))
	except ValueError:
		frappe.throw(_("Botim Money Public Key could not be read. Paste the public key from the merchant portal."))
	if not isinstance(key, rsa.RSAPublicKey):
		frappe.throw(_("Botim Money Public Key must be an RSA key."))
	return key


def is_botim_money_enabled():
	return bool(
		frappe.db.exists("DocType", SETTINGS_DOCTYPE)
		and cint(frappe.db.get_single_value(SETTINGS_DOCTYPE, "enabled"))
	)


def _get_settings():
	if not is_botim_money_enabled():
		frappe.throw(_("Botim Money payments are not enabled."))

	settings = frappe.get_cached_doc(SETTINGS_DOCTYPE)
	private_key_text = settings.get_password("merchant_private_key", raise_exception=False)
	if not settings.partner_id or not private_key_text or not settings.botim_public_key:
		frappe.throw(_("Botim Money is not fully configured."))

	return frappe._dict(
		base_url=SANDBOX_BASE_URL if cint(settings.sandbox_mode) else PRODUCTION_BASE_URL,
		partner_id=settings.partner_id.strip(),
		currency=(settings.currency or "AED").strip().upper(),
		private_key=load_private_key(private_key_text),
		public_key=load_public_key(settings.botim_public_key),
		notify_url=(settings.notify_url or "").strip() or get_url(NOTIFY_METHOD_PATH),
		ack_format=settings.notification_ack_format or "JSON",
		expiry_minutes=min(
			max(cint(settings.order_expiry_minutes) or DEFAULT_EXPIRY_MINUTES, 1),
			MAX_EXPIRY_MINUTES,
		),
	)


# ---------------------------------------------------------------------------
# Signed API calls
# ---------------------------------------------------------------------------


def _sign(private_key, body_bytes):
	# SHA256withRSA over the exact body bytes sent, base64 encoded.
	signature = private_key.sign(body_bytes, padding.PKCS1v15(), hashes.SHA256())
	return base64.b64encode(signature).decode()


def _verify(public_key, body_bytes, signature):
	if not signature:
		return False
	try:
		public_key.verify(base64.b64decode(signature), body_bytes, padding.PKCS1v15(), hashes.SHA256())
		return True
	except (InvalidSignature, ValueError, TypeError):
		return False


def _now_ms():
	return int(time.time() * 1000)


def _botim_request(path, biz_content, settings=None):
	"""POST a signed request and return the verified response `body`.

	Raises BotimMoneyError when Botim Money rejects the request."""
	settings = settings or _get_settings()
	body_bytes = json.dumps(
		{"requestTime": _now_ms(), "bizContent": biz_content},
		separators=(",", ":"),
		ensure_ascii=False,
	).encode("utf-8")
	request = Request(
		f"{settings.base_url}{path}",
		data=body_bytes,
		headers={
			"Content-Type": "application/json",
			"Content-Language": "en",
			"Partner-Id": settings.partner_id,
			"sign": _sign(settings.private_key, body_bytes),
		},
		method="POST",
	)

	try:
		with urlopen(request, timeout=30) as response:
			response_bytes = response.read()
			response_sign = response.headers.get("sign")
	except HTTPError as exc:
		error_body = exc.read().decode(errors="replace")
		frappe.log_error(
			title="Botim Money Request Failed",
			message=f"{path}\nHTTP {exc.code}\n{error_body}",
		)
		raise BotimMoneyError(_("Botim Money is not reachable right now. Please try again."), code=exc.code)
	except Exception:
		frappe.log_error(title="Botim Money Request Failed", message=frappe.get_traceback())
		raise BotimMoneyError(_("Botim Money is not reachable right now. Please try again."))

	try:
		data = json.loads(response_bytes.decode("utf-8"))
	except ValueError:
		frappe.log_error(title="Botim Money Invalid Response", message=response_bytes[:2000])
		raise BotimMoneyError(_("Botim Money sent an unexpected response."))

	head = data.get("head") or {}
	if head.get("applyStatus") != "SUCCESS" or str(head.get("code")) != "0":
		frappe.log_error(
			title="Botim Money Request Rejected",
			message=json.dumps({"path": path, "head": head}, indent=2),
		)
		raise BotimMoneyError(head.get("msg") or _("Botim Money rejected the request."), code=head.get("code"))

	if not _verify(settings.public_key, response_bytes, response_sign):
		frappe.log_error(
			title="Botim Money Response Signature Invalid",
			message=f"{path}\n{response_bytes[:2000]!r}",
		)
		raise BotimMoneyError(_("Could not verify Botim Money's response."))

	return data.get("body") or {}


def _get_botim_order(merchant_order_no, settings=None):
	body = _botim_request(GET_ORDER_PATH, {"merchantOrderNo": merchant_order_no}, settings=settings)
	return body.get("acquireOrder") or {}


# ---------------------------------------------------------------------------
# Transaction state
# ---------------------------------------------------------------------------


def _to_minor_units(amount):
	return int(round(flt(amount) * 100))


def _apply_acquire_order(merchant_order_no, acquire_order):
	"""Move a transaction to the state Botim Money reports, creating the Sales
	Order once it is paid. Safe to call any number of times."""
	if isinstance(acquire_order, str):
		acquire_order = json.loads(acquire_order)
	acquire_order = acquire_order or {}

	if acquire_order.get("merchantOrderNo") != merchant_order_no:
		frappe.throw(_("Botim Money order does not match this payment."))

	transaction = frappe.get_doc(TRANSACTION_DOCTYPE, merchant_order_no, for_update=True)
	botim_status = acquire_order.get("status")
	updates = {"last_gateway_response": json.dumps(acquire_order, indent=1, default=str)}
	if acquire_order.get("orderNo"):
		updates["gateway_order_no"] = acquire_order["orderNo"]

	if botim_status in PAID_STATUSES and transaction.status != "Paid":
		total = acquire_order.get("totalAmount") or {}
		if _to_minor_units(total.get("amount")) != _to_minor_units(transaction.amount) or (
			(total.get("currency") or "").upper() != (transaction.currency or "").upper()
		):
			# Should never happen: we set the amount. Flag it for a person instead of shipping.
			updates.update(status="Failed", fail_code="AMOUNT_MISMATCH", fail_reason=json.dumps(total))
			frappe.db.set_value(TRANSACTION_DOCTYPE, merchant_order_no, updates)
			frappe.db.commit()
			frappe.log_error(
				title="Botim Money Amount Mismatch",
				message=f"{merchant_order_no}: expected {transaction.amount} {transaction.currency}, got {total}",
			)
			return frappe.get_doc(TRANSACTION_DOCTYPE, merchant_order_no)

		updates.update(status="Paid", paid_at=now_datetime(), fail_code=None, fail_reason=None)
	elif botim_status in FAILED_STATUSES and transaction.status == "Pending":
		updates.update(
			status="Failed",
			fail_code=acquire_order.get("failCode"),
			fail_reason=acquire_order.get("failDes"),
		)

	frappe.db.set_value(TRANSACTION_DOCTYPE, merchant_order_no, updates)
	frappe.db.commit()
	transaction.reload()

	if transaction.status == "Paid" and not transaction.sales_order:
		sales_order = payment.create_paid_sales_order_from_pending(
			transaction.merchant_order_no,
			transaction.user,
			lambda: json.loads(transaction.pending_order_json),
		)
		frappe.db.set_value(TRANSACTION_DOCTYPE, merchant_order_no, "sales_order", sales_order.name)
		frappe.db.commit()
		transaction.reload()

	return transaction


def _sync_from_botim(merchant_order_no, settings=None):
	return _apply_acquire_order(merchant_order_no, _get_botim_order(merchant_order_no, settings=settings))


# ---------------------------------------------------------------------------
# Whitelisted endpoints
# ---------------------------------------------------------------------------


@frappe.whitelist(methods=["POST"])
def create_botim_checkout(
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
	"""Same inputs and checks as payment.create_checkout_session (Stripe)."""
	settings = _get_settings()
	payment._require_checkout_user(checkout_user)

	checkout_items = payment._get_checkout_items(cart_items, delivery_fee=delivery_fee)
	sales_order_checkout_items = payment._get_checkout_items(
		cart_items,
		delivery_fee=delivery_fee,
		include_delivery_fee_item=False,
	)
	payment._validate_supplier_minimum_order(sales_order_checkout_items)
	payment._validate_pending_order(
		sales_order_checkout_items,
		sales_order_name=sales_order_name,
		delivery_address=delivery_address,
		delivery_date=delivery_date,
		customer_pickup=customer_pickup,
	)

	# Charge exactly what Stripe would: each line rounded to fils, times quantity.
	total_minor_units = sum(
		_to_minor_units(item["rate"]) * cint(item["quantity"]) for item in checkout_items
	)
	if total_minor_units <= 0:
		frappe.throw(_("Order total must be greater than zero."))
	amount = total_minor_units / 100

	checkout_user = payment._normalize_user_name(frappe.session.user)
	merchant_order_no = f"BIM{frappe.generate_hash(length=24).upper()}"
	request_time_ms = _now_ms()
	expired_time_ms = request_time_ms + settings.expiry_minutes * 60 * 1000
	redirect_url = (
		f"{payment._get_checkout_return_origin(return_origin)}"
		f"/buy-in-minutes/payment/success?method=botim&order={merchant_order_no}"
	)

	pending_order = payment.build_pending_order_payload(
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
	frappe.get_doc(
		{
			"doctype": TRANSACTION_DOCTYPE,
			"gateway": GATEWAY_NAME,
			"status": "Pending",
			"merchant_order_no": merchant_order_no,
			"user": checkout_user,
			"amount": amount,
			"currency": settings.currency,
			"expires_at": add_to_date(now_datetime(), minutes=settings.expiry_minutes),
			"pending_order_json": json.dumps(pending_order, default=str),
		}
	).insert(ignore_permissions=True)
	# Commit first, so a notification that races the response finds the transaction.
	frappe.db.commit()

	try:
		body = _botim_request(
			PLACE_ORDER_PATH,
			{
				"merchantOrderNo": merchant_order_no,
				"subject": ORDER_SUBJECT,
				"totalAmount": {"amount": amount, "currency": settings.currency},
				"paySceneCode": "PAYPAGE",
				"paySceneParams": {"redirectUrl": redirect_url},
				"notifyUrl": settings.notify_url,
				"expiredTime": expired_time_ms,
			},
			settings=settings,
		)
	except BotimMoneyError as exc:
		frappe.db.set_value(
			TRANSACTION_DOCTYPE,
			merchant_order_no,
			{"status": "Failed", "fail_code": exc.code, "fail_reason": str(exc)},
		)
		frappe.db.commit()
		frappe.throw(_("Unable to start Botim Money payment. Please try again."))

	acquire_order = body.get("acquireOrder") or {}
	# The payment link comes back beside acquireOrder in the body, spelled
	# interActionParams. Also look inside acquireOrder and accept camel case.
	interaction = (
		body.get("interActionParams")
		or body.get("interactionParams")
		or acquire_order.get("interActionParams")
		or acquire_order.get("interactionParams")
		or {}
	)
	token_url = interaction.get("tokenUrl")
	frappe.db.set_value(
		TRANSACTION_DOCTYPE,
		merchant_order_no,
		{
			"gateway_order_no": acquire_order.get("orderNo"),
			"last_gateway_response": json.dumps(acquire_order, indent=1, default=str),
		},
	)
	frappe.db.commit()

	if not token_url:
		frappe.log_error(
			title="Botim Money Order Has No Payment Link",
			message=json.dumps(body, indent=2, default=str),
		)
		frappe.throw(_("Unable to start Botim Money payment. Please try again."))

	return {
		"success": True,
		"checkout_url": token_url,
		"merchant_order_no": merchant_order_no,
		"sales_order": None,
		"checkout_resume_token": payment._create_checkout_resume_token(frappe.session.user, sales_order_name),
	}


@frappe.whitelist(allow_guest=True, methods=["POST"])
def finalize_botim_checkout(merchant_order_no=None):
	"""Called from the success page after Botim Money redirects the buyer back."""
	merchant_order_no = payment._clean_text(merchant_order_no)
	if not merchant_order_no or not frappe.db.exists(TRANSACTION_DOCTYPE, merchant_order_no):
		frappe.throw(_("Payment was not found."))

	transaction = frappe.get_doc(TRANSACTION_DOCTYPE, merchant_order_no)
	if transaction.status == "Pending" or (transaction.status == "Paid" and not transaction.sales_order):
		try:
			transaction = _sync_from_botim(merchant_order_no)
		except BotimMoneyError:
			# The notification or the reconcile job will settle it.
			pass

	if transaction.status != "Paid" or not transaction.sales_order:
		return {
			"success": False,
			"payment_status": transaction.status.lower(),
			"message": {
				"Pending": _("Your payment is still being confirmed. This page will update shortly."),
				"Failed": _("Your payment did not go through. You have not been charged."),
				"Expired": _("This payment link expired. Please check out again."),
			}.get(transaction.status, _("Your payment is being processed.")),
		}

	sales_order = frappe.get_doc("Sales Order", transaction.sales_order)
	restored_user = None
	# Like the Stripe flow, log the buyer back in if the redirect lost their
	# session, but only shortly after paying, not from an old link.
	recently_paid = transaction.paid_at and get_datetime(transaction.paid_at) > add_to_date(
		now_datetime(), seconds=-payment.CHECKOUT_RESUME_TOKEN_TTL_SECONDS
	)
	if frappe.session.user == "Guest" and transaction.user and recently_paid:
		restored_user = payment._restore_checkout_user(transaction.user, sales_order.name)

	return {
		"success": True,
		"sales_order": sales_order.name,
		"purchase_orders": payment._get_purchase_order_names_for_sales_order(sales_order.name),
		"sales_order_status": sales_order.status,
		"docstatus": sales_order.docstatus,
		"payment_status": "paid",
		"items": payment._get_sales_order_item_summary(sales_order),
		"user": restored_user,
	}


def _notification_ack(settings):
	if settings.ack_format == "Plain Text":
		return Response("success", status=200, content_type="text/plain; charset=UTF-8")
	return Response(
		json.dumps({"response": "SUCCESS"}),
		status=200,
		content_type="application/json; charset=UTF-8",
	)


@frappe.whitelist(allow_guest=True, methods=["POST"])
def botim_notify():
	"""Payment result notification. Without an acknowledgement Botim Money
	retries (2, 10, 10, 60, 120, 360, 900 minutes), so only acknowledge once the
	order is safely handled."""
	settings = _get_settings()
	raw_body = frappe.request.get_data()

	if not _verify(settings.public_key, raw_body, frappe.get_request_header("sign")):
		frappe.log_error(title="Botim Money Notification Signature Invalid", message=raw_body[:2000])
		return Response("invalid signature", status=401, content_type="text/plain")

	try:
		notification = json.loads(raw_body.decode("utf-8"))
		acquire_order = notification.get("acquireOrder") or {}
		if isinstance(acquire_order, str):
			acquire_order = json.loads(acquire_order)
	except ValueError:
		frappe.log_error(title="Botim Money Notification Unreadable", message=raw_body[:2000])
		return Response("bad request", status=400, content_type="text/plain")

	merchant_order_no = acquire_order.get("merchantOrderNo")
	if not merchant_order_no or not frappe.db.exists(TRANSACTION_DOCTYPE, merchant_order_no):
		# Not one of ours: acknowledge so Botim Money stops retrying.
		frappe.log_error(title="Botim Money Notification For Unknown Order", message=raw_body[:2000])
		return _notification_ack(settings)

	try:
		_apply_acquire_order(merchant_order_no, acquire_order)
	except Exception:
		frappe.db.rollback()
		frappe.log_error(title="Botim Money Notification Processing Failed", message=frappe.get_traceback())
		return Response("retry", status=500, content_type="text/plain")

	return _notification_ack(settings)


# ---------------------------------------------------------------------------
# Scheduler
# ---------------------------------------------------------------------------


def reconcile_pending_botim_payments():
	"""Settle transactions whose notification never arrived, and retry paid
	transactions whose Sales Order could not be created."""
	if not is_botim_money_enabled():
		return

	settings = _get_settings()
	now = now_datetime()
	transactions = frappe.get_all(
		TRANSACTION_DOCTYPE,
		filters=[
			["gateway", "=", GATEWAY_NAME],
			["status", "in", ["Pending", "Paid"]],
			["sales_order", "is", "not set"],
			["creation", "<", now - timedelta(minutes=RECONCILE_MIN_AGE_MINUTES)],
			["creation", ">", now - timedelta(days=RECONCILE_MAX_AGE_DAYS)],
		],
		fields=["name", "status", "expires_at"],
		order_by="creation asc",
		limit=200,
	)

	for row in transactions:
		try:
			_sync_from_botim(row.name, settings=settings)
		except BotimMoneyError as exc:
			# Botim Money never recorded the order (placeOrder failed midway).
			expired = row.expires_at and get_datetime(row.expires_at) < now
			if exc.code == ORDER_NOT_FOUND_CODE and row.status == "Pending" and expired:
				frappe.db.set_value(TRANSACTION_DOCTYPE, row.name, "status", "Expired")
				frappe.db.commit()
		except Exception:
			frappe.db.rollback()
			frappe.log_error(
				title="Botim Money Reconcile Failed",
				message=f"{row.name}\n{frappe.get_traceback()}",
			)
			continue

		# Botim Money reports FAILURE once an order expires; this covers the gap.
		status = frappe.db.get_value(TRANSACTION_DOCTYPE, row.name, "status")
		if status == "Pending" and row.expires_at and get_datetime(row.expires_at) < now - timedelta(hours=1):
			frappe.db.set_value(TRANSACTION_DOCTYPE, row.name, "status", "Expired")
			frappe.db.commit()
