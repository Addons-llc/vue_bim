import frappe
from frappe import _
from frappe.model.document import Document


class BIMBotimMoneySettings(Document):
	def validate(self):
		if not self.enabled:
			return

		if not self.partner_id:
			frappe.throw(_("Partner ID is required to enable Botim Money."))

		from buy_in_minutes.botim_payment import load_private_key, load_public_key

		# Fail on save rather than on the first customer checkout.
		private_key = self.get_password("merchant_private_key", raise_exception=False)
		if not private_key:
			frappe.throw(_("Merchant Private Key is required to enable Botim Money."))
		load_private_key(private_key)

		if not self.botim_public_key:
			frappe.throw(_("Botim Money Public Key is required to enable Botim Money."))
		load_public_key(self.botim_public_key)
