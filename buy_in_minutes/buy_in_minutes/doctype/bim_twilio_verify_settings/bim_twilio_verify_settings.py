import re

import frappe
from frappe import _
from frappe.model.document import Document


class BIMTwilioVerifySettings(Document):
	def validate(self):
		self.validate_test_login()

	def validate_test_login(self):
		self.test_otp = (self.test_otp or "").strip()
		numbers = [
			re.sub(r"[\s()-]", "", number) for number in re.split(r"[,\n]", self.test_phone_numbers or "")
		]
		numbers = [number for number in numbers if number]
		self.test_phone_numbers = ", ".join(numbers)

		if bool(numbers) != bool(self.test_otp):
			frappe.throw(_("Enter both Test Phone Numbers and Test OTP, or leave both empty."))

		# The mobile app only accepts 6-digit codes.
		if self.test_otp and not re.fullmatch(r"[0-9]{6}", self.test_otp):
			frappe.throw(_("Test OTP must be exactly 6 digits."))

		for number in numbers:
			if not re.fullmatch(r"\+[0-9]{8,15}", number):
				frappe.throw(
					_("Test phone number {0} must include the country code, for example +971500000000.").format(
						frappe.bold(frappe.utils.escape_html(number))
					)
				)
