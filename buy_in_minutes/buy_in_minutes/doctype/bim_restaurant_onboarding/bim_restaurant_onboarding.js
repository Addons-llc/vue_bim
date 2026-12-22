// WhatsApp-like view of the onboarding conversation, drawn from the Messages table.

frappe.ui.form.on("BIM Restaurant Onboarding", {
	refresh(frm) {
		bim_wa_render(frm);
	},
});

// New messages from the webhook show up by themselves: Frappe reloads an open, unchanged form on doc_update.

function bim_wa_render(frm) {
	bim_wa_add_styles();
	const field = frm.get_field("conversation_html");
	if (!field) return;

	const messages = [...(frm.doc.messages || [])].sort((a, b) => {
		const by_time = (a.sent_at || "").localeCompare(b.sent_at || "");
		return by_time || a.idx - b.idx;
	});
	const title = frm.doc.restaurant_name || frm.doc.proposed_name || frm.doc.whatsapp_number || __("Restaurant");
	const avatar = frm.doc.logo
		? `<img src="${encodeURI(frm.doc.logo)}" alt="">`
		: frappe.utils.escape_html(title.trim().charAt(0).toUpperCase() || "?");

	let body = "";
	let last_day = null;
	for (const row of messages) {
		const day = row.sent_at ? row.sent_at.slice(0, 10) : null;
		if (day && day !== last_day) {
			body += `<div class="bim-wa-day"><span>${bim_wa_day_label(day)}</span></div>`;
			last_day = day;
		}
		body += bim_wa_bubble(row);
	}
	if (!messages.length) {
		body = `<div class="bim-wa-empty">${__("No messages yet.")}</div>`;
	}

	field.$wrapper.html(`
		<div class="bim-wa-chat">
			<div class="bim-wa-header">
				<div class="bim-wa-avatar">${avatar}</div>
				<div>
					<div class="bim-wa-title">${frappe.utils.escape_html(title)}</div>
					<div class="bim-wa-subtitle">${frappe.utils.escape_html(frm.doc.whatsapp_number || "")}</div>
				</div>
			</div>
			<div class="bim-wa-body">${body}</div>
		</div>
	`);
	const scroller = field.$wrapper.find(".bim-wa-body")[0];
	if (scroller) scroller.scrollTop = scroller.scrollHeight;
}

function bim_wa_bubble(row) {
	const outgoing = row.direction === "Outgoing";
	let text = row.message || "";
	let button = "";

	// The items list is logged as "<message>\n[<button>: <items>]"
	const list = outgoing && text.match(/\n\[([^\]:]+): [^\]]*\]$/);
	if (list) {
		text = text.slice(0, list.index);
		button = `<div class="bim-wa-button">☰ ${frappe.utils.escape_html(list[1])}</div>`;
	}

	const time = row.sent_at ? frappe.datetime.str_to_user(row.sent_at, true).replace(/(\d+:\d+):\d+/, "$1") : "";
	return `
		<div class="bim-wa-row ${outgoing ? "bim-wa-out" : "bim-wa-in"}">
			<div class="bim-wa-bubble">
				<div class="bim-wa-text">${bim_wa_format(text)}</div>
				<div class="bim-wa-meta">${time}${outgoing ? ' <span class="bim-wa-ticks">✓✓</span>' : ""}</div>
				${button}
			</div>
		</div>`;
}

// Escapes the text, then applies WhatsApp's *bold*, _italic_, ~strike~ and the logged attachments
function bim_wa_format(text) {
	let html = frappe.utils.escape_html(text);
	html = html
		.replace(/\[Location (-?[\d.]+), (-?[\d.]+)\]/g, (_, lat, lng) => {
			const url = `https://www.google.com/maps?q=${lat},${lng}`;
			return `<a class="bim-wa-attachment" href="${url}" target="_blank" rel="noopener">📍 ${__("Location")} (${lat}, ${lng})</a>`;
		})
		.replace(/\[image\/[^\]]+ attached\]/g, `<span class="bim-wa-attachment">📷 ${__("Photo")}</span>`)
		.replace(/\[([^\]]+) attached\]/g, `<span class="bim-wa-attachment">📎 $1</span>`)
		.replace(/\[Form submitted: [\s\S]*$/, `<span class="bim-wa-attachment">📋 ${__("Form submitted")}</span>`)
		.replace(/(^|[\s(])\*([^*\n]+)\*/g, "$1<b>$2</b>")
		.replace(/(^|[\s(])_([^_\n]+)_/g, "$1<i>$2</i>")
		.replace(/(^|[\s(])~([^~\n]+)~/g, "$1<s>$2</s>");
	return html.replace(/\n/g, "<br>");
}

function bim_wa_day_label(day) {
	const today = frappe.datetime.get_today();
	if (day === today) return __("Today");
	if (day === frappe.datetime.add_days(today, -1)) return __("Yesterday");
	return frappe.datetime.str_to_user(day);
}

function bim_wa_add_styles() {
	if (document.getElementById("bim-wa-styles")) return;
	const style = document.createElement("style");
	style.id = "bim-wa-styles";
	style.textContent = `
		.bim-wa-chat {
			--bim-wa-bg: #efeae2; --bim-wa-in: #ffffff; --bim-wa-out: #d9fdd3; --bim-wa-text: #111b21;
			--bim-wa-muted: #667781; --bim-wa-header: #f0f2f5; --bim-wa-link: #027eb5; --bim-wa-tick: #53bdeb;
			border: 1px solid var(--border-color); border-radius: 10px; overflow: hidden; max-width: 720px;
		}
		[data-theme="dark"] .bim-wa-chat {
			--bim-wa-bg: #0b141a; --bim-wa-in: #202c33; --bim-wa-out: #005c4b; --bim-wa-text: #e9edef;
			--bim-wa-muted: #8696a0; --bim-wa-header: #202c33; --bim-wa-link: #53bdeb;
		}
		.bim-wa-header { display: flex; align-items: center; gap: 10px; padding: 10px 14px; background: var(--bim-wa-header); color: var(--bim-wa-text); }
		.bim-wa-avatar {
			width: 38px; height: 38px; border-radius: 50%; overflow: hidden; flex: none; display: flex; align-items: center;
			justify-content: center; background: #25d366; color: #fff; font-weight: 600;
		}
		.bim-wa-avatar img { width: 100%; height: 100%; object-fit: cover; }
		.bim-wa-title { font-weight: 600; }
		.bim-wa-subtitle { font-size: 12px; color: var(--bim-wa-muted); }
		.bim-wa-body { background: var(--bim-wa-bg); padding: 12px 16px; max-height: 560px; overflow-y: auto; }
		.bim-wa-day { text-align: center; margin: 8px 0; }
		.bim-wa-day span {
			display: inline-block; padding: 4px 12px; border-radius: 8px; font-size: 12px;
			background: var(--bim-wa-in); color: var(--bim-wa-muted); box-shadow: 0 1px 0.5px rgba(11,20,26,.13);
		}
		.bim-wa-row { display: flex; margin: 3px 0; }
		.bim-wa-out { justify-content: flex-end; }
		.bim-wa-bubble {
			max-width: 75%; padding: 6px 8px 4px 9px; border-radius: 8px; color: var(--bim-wa-text);
			background: var(--bim-wa-in); box-shadow: 0 1px 0.5px rgba(11,20,26,.13); font-size: 14px; line-height: 1.4;
		}
		.bim-wa-in .bim-wa-bubble { border-top-left-radius: 0; }
		.bim-wa-out .bim-wa-bubble { background: var(--bim-wa-out); border-top-right-radius: 0; }
		.bim-wa-text { white-space: normal; overflow-wrap: anywhere; }
		.bim-wa-meta { text-align: right; font-size: 11px; color: var(--bim-wa-muted); margin-top: 2px; }
		.bim-wa-ticks { color: var(--bim-wa-tick); }
		.bim-wa-attachment { color: var(--bim-wa-link); }
		.bim-wa-button {
			margin: 6px -8px -4px -9px; padding: 8px; text-align: center; color: var(--bim-wa-link);
			border-top: 1px solid rgba(134,150,160,.25); font-weight: 500;
		}
		.bim-wa-empty { text-align: center; color: var(--bim-wa-muted); padding: 24px 0; }
	`;
	document.head.appendChild(style);
}
