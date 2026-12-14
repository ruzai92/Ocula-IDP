frappe.pages["ocula-idp-extract"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __("Ocula IDP"), single_column: true });
	new OculaIDPExtract(page);
};

class OculaIDPExtract {
	constructor(page) {
		this.page = page;
		this.last = null;
		this.file = null;
		this.inject_style();
		this.render_shell();
		this.load_options();
		this.page.set_secondary_action(__("Clear"), () => this.reset());
		this.page.add_menu_item(__("Settings (AI model, OCR)"), () => frappe.set_route("Form", "Ocula IDP Settings"));
	}

	inject_style() {
		if (document.getElementById("ocula-idp-style")) return;
		const css = `
		.ocula_idp { padding: 8px 4px 40px; }
		.ocula_idp .o-card { background: var(--card-bg, #fff); border: 1px solid var(--border-color, #d1d8dd); border-radius: 12px; padding: 18px 20px; margin-bottom: 16px; }
		.ocula_idp .o-drop { border: 2px dashed var(--gray-400, #bbb); border-radius: 12px; padding: 30px 16px; text-align: center; cursor: pointer; transition: all .15s; }
		.ocula_idp .o-drop:hover { border-color: var(--primary, #2490ef); background: var(--control-bg, #f5f7fa); }
		.ocula_idp .o-drop .o-ico { font-size: 34px; line-height: 1; }
		.ocula_idp .o-title { font-weight: 600; font-size: 15px; margin-bottom: 10px; }
		.ocula_idp .o-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 12px; }
		.ocula_idp .o-grid label { font-size: 12px; color: var(--text-muted, #6c7680); margin-bottom: 3px; display: block; }
		.ocula_idp .o-check { display: flex; align-items: center; gap: 8px; font-size: 13px; margin-top: 4px; }
		.ocula_idp .o-badge { display: inline-block; padding: 2px 10px; border-radius: 10px; font-size: 11px; font-weight: 600; }
		.ocula_idp .o-ok { background: #e6f9ee; color: #1e8449; }
		.ocula_idp .o-warn { background: #fff5e0; color: #b9770e; }
		.ocula_idp .o-fields { display: grid; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); gap: 12px; }
		.ocula_idp .o-field { border: 1px solid var(--border-color, #e3e6e9); border-radius: 10px; padding: 12px 14px; }
		.ocula_idp .o-field .o-lab { font-size: 11px; text-transform: uppercase; letter-spacing: .04em; color: var(--text-muted, #6c7680); }
		.ocula_idp .o-field .o-val { font-size: 16px; font-weight: 600; margin: 4px 0 8px; word-break: break-word; }
		.ocula_idp .o-bar { height: 6px; background: var(--gray-200, #e8eaed); border-radius: 4px; overflow: hidden; }
		.ocula_idp .o-bar > span { display: block; height: 100%; border-radius: 4px; }
		.ocula_idp .o-pct { font-size: 12px; margin-top: 4px; color: var(--text-muted, #6c7680); }
		.ocula_idp .o-miss { color: var(--text-muted, #6c7680); font-size: 13px; margin-top: 12px; }
		.ocula_idp .o-rem { background: #fff8e6; border-left: 3px solid #f0ad4e; padding: 8px 12px; border-radius: 4px; margin-top: 8px; font-size: 13px; }
		.ocula_idp pre.o-text { max-height: 260px; overflow: auto; background: var(--control-bg, #f5f7fa); padding: 10px; border-radius: 8px; font-size: 12px; white-space: pre-wrap; }
		.ocula_idp .o-note { font-size: 12px; color: var(--text-muted, #6c7680); margin-top: 10px; }
		.ocula_idp .o-meta { font-size: 12px; color: var(--text-muted, #6c7680); }
		.ocula_idp .o-steps { display: flex; gap: 8px; margin-bottom: 14px; flex-wrap: wrap; }
		.ocula_idp .o-step { flex: 1; min-width: 140px; border: 1px solid var(--border-color, #d1d8dd); border-radius: 10px; padding: 8px 12px; font-size: 12.5px; color: var(--text-muted, #6c7680); }
		.ocula_idp .o-step b { display: block; font-size: 12px; text-transform: uppercase; letter-spacing: .04em; }
		.ocula_idp .o-step.o-now { border-color: var(--primary, #2490ef); color: var(--text-color, #1f272e); }
		.ocula_idp .o-step.o-done { color: var(--text-color, #1f272e); }
		.ocula_idp .o-step.o-done b::after { content: " \\2713"; }
		.ocula_idp .o-split { display: grid; grid-template-columns: minmax(220px, 36%) 1fr; gap: 16px; align-items: start; }
		.ocula_idp .o-split.o-nopreview { grid-template-columns: 1fr; }
		.ocula_idp .o-prev { position: sticky; top: 70px; border: 1px solid var(--border-color, #e3e6e9); border-radius: 10px; overflow: hidden; }
		.ocula_idp .o-prev img { width: 100%; display: block; max-height: 620px; object-fit: contain; }
		.ocula_idp .o-prev object { width: 100%; height: 560px; display: block; }
		.ocula_idp .o-field { cursor: pointer; }
		.ocula_idp .o-field:hover, .ocula_idp .o-field.o-on { border-color: var(--primary, #2490ef); }
		.ocula_idp .o-field .o-src { display: none; font-family: var(--font-stack-monospace, monospace); font-size: 11.5px; color: var(--text-muted, #6c7680); margin-top: 6px; word-break: break-word; }
		.ocula_idp .o-field.o-on .o-src { display: block; }
		@media (max-width: 800px) { .ocula_idp .o-split { grid-template-columns: 1fr; } .ocula_idp .o-prev { position: static; } }
		`;
		$("<style id='ocula-idp-style'>").text(css).appendTo(document.head);
	}

	render_shell() {
		this.$root = $(`
		<div class="ocula_idp">
			<div class="o-steps">
				<div class="o-step" data-s="1"><b>1 Upload</b>Choose a receipt, invoice or list</div>
				<div class="o-step" data-s="2"><b>2 Read</b>OCR, or the AI reads the picture</div>
				<div class="o-step" data-s="3"><b>3 Fields and %</b>What was found, how sure</div>
				<div class="o-step" data-s="4"><b>4 Check</b>A person confirms the values</div>
			</div>
			<div class="o-card">
				<div class="o-title">1. Choose a file</div>
				<div class="o-drop">
					<div class="o-ico">&#128196;</div>
					<div><b>Click to choose a file</b></div>
					<div class="o-meta">PDF, JPG, PNG, Excel (xlsx, xlsm, xls) or CSV. The file stays on your own server.</div>
					<div class="o-fname" style="margin-top:10px;font-weight:600"></div>
				</div>
			</div>
			<div class="o-card">
				<div class="o-title">2. Options</div>
				<div class="o-grid">
					<div><label>OCR language</label><select class="form-control o-lang"></select></div>
					<div><label>PDF scan quality (DPI)</label>
						<select class="form-control o-dpi">
							<option value="200">200 (fast)</option>
							<option value="300" selected>300 (recommended)</option>
							<option value="400">400 (slower, more detail)</option>
						</select></div>
					<div><label>Page reading mode</label>
						<select class="form-control o-psm">
							<option value="6" selected>Single block of text (normal receipt)</option>
							<option value="4">Single column, varying sizes</option>
							<option value="3">Auto (multi-section document)</option>
							<option value="11">Sparse text</option>
						</select></div>
					<div><label>Max pages to read</label><input type="number" min="1" max="20" class="form-control o-maxp" value="5"></div>
					<div><label>Auto-rotate (fix sideways photos)</label>
						<select class="form-control o-rot">
							<option value="Images only">Images only (faster)</option>
							<option value="All pages">All pages (slower)</option>
							<option value="Off">Off</option>
						</select></div>
					<div>
						<label>Extras</label>
						<label class="o-check"><input type="checkbox" class="o-pre"> Clean the image first (blurry photo/scan)</label>
						<label class="o-check"><input type="checkbox" class="o-text"> Show raw OCR text</label>
					</div>
				</div>
				<details style="margin-top:12px"><summary class="o-meta" style="cursor:pointer">Match against a list (optional, for testing only)</summary>
					<div class="o-meta" style="margin:6px 0">One entry per line: <code>name | company no.</code>. This list is not saved. Other modules (BYOD, Expense Claim) supply their own list when they call Ocula.</div>
					<textarea class="form-control o-watch" rows="3" placeholder="ACME TRADING | 123456-A"></textarea>
				</details>
				<div style="margin-top:14px">
					<button class="btn btn-primary btn-sm o-go" disabled>Extract</button>
					<button class="btn btn-default btn-sm o-direct" style="margin-left:6px;display:none" disabled title="Skips OCR. The AI reads the page image directly. The image goes to your AI provider and costs tokens.">Scan with AI (no OCR)</button>
					<span class="o-status o-meta" style="margin-left:10px"></span>
				</div>
			</div>
			<div class="o-result"></div>
		</div>`).appendTo(this.page.main);

		this.$go = this.$root.find(".o-go");
		this.$status = this.$root.find(".o-status");
		this.$result = this.$root.find(".o-result");
		this.$root.find(".o-drop").on("click", () => this.pick_file());
		this.$go.on("click", () => this.extract());
		this.$direct = this.$root.find(".o-direct");
		this.$direct.on("click", () => this.direct_scan());
		this.set_step(1);
	}

	set_step(n) {
		// n = the step in progress; earlier steps are shown as done (n = 5: all done)
		this.$root.find(".o-step").each((_i, el) => {
			const s = Number(el.dataset.s);
			$(el).toggleClass("o-now", s === n).toggleClass("o-done", s < n);
		});
	}

	direct_scan() {
		if (!this.file) return;
		const ai = this.ai || {};
		const e = frappe.utils.escape_html;
		frappe.confirm(
			`The page image will be sent to your AI provider (${e(ai.provider || "")} / ${e(ai.model || "")}) and no OCR is run first. A picture uses many tokens (about 37,000 in per page, at most 3 pages). Continue?`,
			() => {
				this.t0 = Date.now();
				this.$go.prop("disabled", true);
				this.$direct.prop("disabled", true);
				this.set_step(2);
				this.$result.html(`<div class="o-card"><div class="o-title">The AI is reading the page image&hellip;</div><div class="o-meta">About 10-30 seconds per page. There is no OCR step.</div></div>`);
				const done = () => { this.$go.prop("disabled", false); this.$direct.prop("disabled", false); };
				frappe.call({
					method: "ocula_idp.api.ai_scan_direct",
					freeze: false,
					args: { file_url: this.file.file_url },
					callback: (r) => {
						done();
						const m = r.message || {};
						m.seconds = Math.round((Date.now() - this.t0) / 1000);
						this.last = m;
						this.render_result(m);
					},
					error: () => {
						done();
						this.set_step(1);
						this.$result.html('<div class="o-card"><div class="o-rem">The AI scan failed. See the error message.</div></div>');
					},
				});
			}
		);
	}

	preview_html(p) {
		if (p.sheet_name || !this.file) return "";
		const url = frappe.utils.escape_html(this.file.file_url || "");
		const ext = (this.file.file_url || "").split("?")[0].split(".").pop().toLowerCase();
		if (["jpg", "jpeg", "png"].includes(ext)) return `<div class="o-prev"><img src="${url}" alt="Uploaded page"></div>`;
		if (ext === "pdf") return `<div class="o-prev"><object data="${url}#page=${cint(p.page) || 1}" type="application/pdf"><a href="${url}" target="_blank">Open the PDF</a></object></div>`;
		return "";
	}

	load_options() {
		frappe.call({
			method: "ocula_idp.api.get_options",
			callback: (r) => {
				const o = r.message || {};
				const $l = this.$root.find(".o-lang").empty();
				const langs = o.languages || [];
				if (langs.length > 1) $l.append(`<option value="${langs.join("+")}">All (${langs.join(" + ")})</option>`);
				langs.forEach((l) => $l.append(`<option value="${l}">${frappe.utils.escape_html(this.lang_name(l))}</option>`));
				if (!langs.length) $l.append(`<option value="">Tesseract not found</option>`);
				const d = o.defaults || {};
				if (d.lang && $l.find("option").filter((i, o) => o.value === d.lang).length) $l.val(d.lang);
				if (d.dpi) this.$root.find(".o-dpi").val(String(d.dpi));
				if (d.psm) this.$root.find(".o-psm").val(String(d.psm));
				if (d.max_pages) this.$root.find(".o-maxp").val(d.max_pages).attr("max", d.max_pages);
				if (d.auto_rotate) this.$root.find(".o-rot").val(d.auto_rotate);
				this.$root.find(".o-pre").prop("checked", !!d.preprocess);
				this.ai = o.ai || {};
				this.$direct.toggle(!!this.ai.scan_ready);
			},
		});
	}

	lang_name(code) {
		return { msa: "Malay (msa)", eng: "English (eng)" }[code] || code;
	}

	pick_file() {
		new frappe.ui.FileUploader({
			doctype: "Ocula IDP Settings", docname: "Ocula IDP Settings", folder: "Home/Attachments", make_attachments_public: false,
			method: "ocula_idp.api.upload_file",
			restrictions: { allowed_file_types: [".pdf", ".jpg", ".jpeg", ".png", ".xlsx", ".xlsm", ".xls", ".csv"] },
			allow_multiple: false,
			on_success: (file) => {
				this.file = file;
				this.$root.find(".o-fname").text(file.file_name || file.file_url);
				this.$go.prop("disabled", false);
				this.$direct.prop("disabled", false);
				this.set_step(1.5);
			},
		});
	}

	watchlist() {
		return (this.$root.find(".o-watch").val() || "").split("\n").map((l) => l.trim()).filter(Boolean).map((l) => {
			const [name, no] = l.split("|").map((x) => (x || "").trim());
			return { name: name || "", company_no: no || "" };
		});
	}

	extract() {
		if (!this.file) return;
		this.progress_id = Math.random().toString(36).slice(2) + Date.now().toString(36);
		this.set_step(2);
		this.t0 = Date.now();
		this.cancelled = false;
		this.$go.prop("disabled", true);
		this.$status.text("");
		this.$result.html(`<div class="o-card o-prog">
			<div class="o-title">Extracting&hellip; <span class="o-meta o-elapsed"></span></div>
			<div class="o-bar" style="height:12px"><span class="o-fill" style="width:2%;background:#2490ef;transition:width .5s"></span></div>
			<div style="margin-top:8px"><b class="o-ppct">2%</b> &nbsp;<span class="o-pmsg o-meta">Starting</span></div>
			<div style="margin-top:10px"><button class="btn btn-default btn-xs o-cancel">Cancel</button></div></div>`);
		this.$result.find(".o-cancel").on("click", () => {
			this.cancelled = true;
			this.$result.find(".o-cancel").prop("disabled", true).text("Cancelling...");
			frappe.call({ method: "ocula_idp.api.cancel_extract", args: { progress_id: this.progress_id }, no_spinner: true });
		});
		this.poll();
		frappe.call({
			method: "ocula_idp.api.extract_file",
			freeze: false,
			args: {
				file_url: this.file.file_url,
				lang: this.$root.find(".o-lang").val() || "msa+eng",
				dpi: this.$root.find(".o-dpi").val(),
				psm: this.$root.find(".o-psm").val(),
				preprocess: this.$root.find(".o-pre").is(":checked") ? 1 : 0,
				include_text: this.$root.find(".o-text").is(":checked") ? 1 : 0,
				watchlist: JSON.stringify(this.watchlist()),
				progress_id: this.progress_id,
				auto_rotate: this.$root.find(".o-rot").val(),
				max_pages: this.$root.find(".o-maxp").val(),
			},
			callback: (r) => {
				this.stop_poll();
					this.$go.prop("disabled", false);
					if (r.message && r.message.cancelled) {
						this.$result.html('<div class="o-card"><div class="o-rem">Extraction cancelled.</div></div>');
						return;
					}
					this.last = r.message;
					this.render_result(r.message || {});
			},
			error: () => {
				this.stop_poll();
				this.$go.prop("disabled", false);
				this.$result.html(`<div class="o-card"><div class="o-rem">${this.cancelled ? "Extraction cancelled." : "Extraction failed. See the error message."}</div></div>`);
			},
		});
	}

	poll() {
		this.stop_poll();
		const tick = () => {
			this.$result.find(".o-elapsed").text(`${Math.round((Date.now() - this.t0) / 1000)}s`);
			frappe.call({
				method: "ocula_idp.api.get_progress", args: { progress_id: this.progress_id }, no_spinner: true,
				callback: (r) => {
					const p = r.message || {};
					this.$result.find(".o-fill").css("width", (p.percent || 2) + "%");
					this.$result.find(".o-ppct").text((p.percent || 0) + "%");
					this.$result.find(".o-pmsg").text(p.message || "");
				},
			});
		};
		tick();
		this.timer = setInterval(tick, 700);
	}

	stop_poll() {
		if (this.timer) clearInterval(this.timer);
		this.timer = null;
	}

	color(pct) {
		return pct >= 80 ? "#2ecc71" : pct >= 60 ? "#f0ad4e" : "#e74c3c";
	}

	render_result(data) {
		const esc = (s) => frappe.utils.escape_html(s == null ? "" : String(s));
		const opt = data.options || {};
		let html = `<div class="o-card"><div class="o-title">3. Result</div>
			<div class="o-meta">${esc(data.page_count)} page(s) &middot; ${esc(data.seconds)}s &middot; language ${esc(opt.lang)} &middot; ${esc(opt.dpi)} DPI
			${opt.preprocess ? "&middot; image cleaned" : ""} ${opt.auto_rotate && opt.auto_rotate !== "off" ? "&middot; auto-rotate: " + esc(opt.auto_rotate) : ""}</div>
			${data.warning ? `<div class="o-rem">${esc(data.warning)}</div>` : ""}
			<div style="margin-top:10px">
				<button class="btn btn-default btn-xs o-copy">Copy JSON</button>
				<button class="btn btn-default btn-xs o-csv">Download CSV</button>
			</div></div>`;
		(data.pages || []).forEach((p) => {
			const kind_ok = p.page_kind === "receipt/invoice";
			html += `<div class="o-card"><div class="o-title">${p.sheet_name ? "Sheet " + esc(p.page) + " &middot; " + esc(p.sheet_name) : "Page " + esc(p.page)}
				<span class="o-badge ${kind_ok ? "o-ok" : "o-warn"}">${esc(p.page_kind)}</span>
				<span class="o-meta"> &nbsp; ${esc(p.detected_count)} / ${esc(p.total_fields)} fields detected</span></div>`;
			const prev = this.preview_html(p);
			html += `<div class="o-split ${prev ? "" : "o-nopreview"}">${prev}<div class="o-main">`;
			if (p.shop_match) {
				const m = p.shop_match;
				const cls = m.status === "matched" ? "o-ok" : "o-warn";
				const txt = { matched: "In your list", suggested: "Possible match", new: "Not in your list", unknown: "Cannot match" }[m.status];
				html += `<div style="margin-bottom:12px"><span class="o-badge ${cls}">${esc(txt)}</span>
					${m.shop ? `<b> &nbsp;${esc(m.shop)}</b>` : ""} <span class="o-meta">${m.match_pct ? m.match_pct + "% (" + esc(m.by || "-") + ")" : ""}</span></div>`;
			}
			const hasItems = (p.items || []).length > 0;
				const rows = Object.values(p.detected || {}).filter((r) => !(hasItems && r.label === "Items"));
			if (rows.length) {
				html += `<div class="o-fields">`;
				rows.forEach((r) => {
					const low = r.status === "low-confidence";
					const ai_read = r.confidence_pct == null || r.status === "ai";
					const pct = cint(r.confidence_pct);
					html += `<div class="o-field" title="Click to see where this value came from"><div class="o-lab">${esc(r.label)}
						${ai_read ? '<span class="o-badge o-warn">AI-read, check</span>' : low ? '<span class="o-badge o-warn">check</span>' : ""}</div>
						<div class="o-val" style="white-space:pre-line">${esc(r.value)}</div>
						${ai_read ? "" : `<div class="o-bar"><span style="width:${pct}%;background:${this.color(pct)}"></span></div>
						<div class="o-pct">${pct}% confidence</div>`}
						<div class="o-src">${r.source ? "Read from: " + esc(r.source) : "No source line recorded."}</div></div>`;
				});
				html += `</div>`;
			}
			if (hasItems) {
					const th = "style='text-align:left;padding:4px 8px;border-bottom:1px solid var(--border-color,#d1d8dd)'";
					const tdr = "style='padding:4px 8px;text-align:right;white-space:nowrap'";
					const td = "style='padding:4px 8px;vertical-align:top'";
					html += `<div style="margin-top:14px"><div class="o-lab">Items (${p.items.length}) <span class="o-badge o-warn">draft, please check</span></div>
						<div style="overflow:auto"><table style="width:100%;font-size:13px;border-collapse:collapse">
						<tr><th ${th}>No</th><th ${th}>Code</th><th ${th}>Description</th><th ${th}>Qty</th><th ${th}>Unit price</th><th ${th}>Amount</th></tr>`;
					p.items.forEach((it) => {
						html += `<tr><td ${td}>${esc(it.no || "")}</td><td ${td}>${esc(it.code || "")}</td>
							<td ${td}>${esc(it.name)}${it.detail ? `<div class="o-meta">${esc(it.detail)}</div>` : ""}</td>
							<td ${tdr}>${esc(it.qty || "")}</td><td ${tdr}>${esc(it.unit_price || "")}</td><td ${tdr}>${esc(it.amount)}</td></tr>`;
					});
					html += `</table></div></div>`;
				}
				if (p.table && (p.table.rows || []).length) {
					const t = p.table;
					const th = "style='text-align:left;padding:4px 8px;border-bottom:1px solid var(--border-color,#d1d8dd)'";
					const td = "style='padding:4px 8px;vertical-align:top'";
					const tdr = "style='padding:4px 8px;text-align:right;white-space:nowrap'";
					const hasDate = t.rows.some((r) => r.date), hasRef = t.rows.some((r) => r.receipt_no);
					const chk = t.sum_matches_total === true ? '<span class="o-badge o-ok">rows add up to the total</span>'
						: t.sum_matches_total === false ? `<span class="o-badge o-warn">rows add up to ${esc(t.sum_of_rows)}, check</span>`
						: '<span class="o-badge o-warn">no total to check against</span>';
					html += `<div style="margin-top:14px"><div class="o-lab">Table (${t.rows.length} rows) <span class="o-badge o-warn">draft, please check</span></div>
						${t.title ? `<div style="font-weight:600;margin:4px 0">${esc(t.title)}</div>` : ""}
						<div style="overflow:auto"><table style="width:100%;font-size:13px;border-collapse:collapse">
						<tr><th ${th}>No</th><th ${th}>Item</th>${hasDate ? `<th ${th}>Date</th>` : ""}${hasRef ? `<th ${th}>Receipt no.</th>` : ""}<th ${th}>Amount (RM)</th></tr>`;
					const ncol = 3 + (hasDate ? 1 : 0) + (hasRef ? 1 : 0);
					const gmap = {};
					(t.groups || []).forEach((g) => { gmap[g.name] = g; });
					const closeGroup = (g) => {
						if (!g || g.subtotal == null) return "";
						const ok = g.sum_matches_subtotal === false ? ` <span class="o-badge o-warn">rows add up to ${esc(g.sum_of_rows)}, check</span>` : "";
						return `<tr><td ${td} colspan="${ncol - 1}" style="text-align:right;padding:4px 8px"><i>Group total</i>${ok}</td><td ${tdr}><i>${esc(g.subtotal)}</i></td></tr>`;
					};
					let cur = null;
					t.rows.forEach((r) => {
						if ((r.group || null) !== cur) {
							html += closeGroup(gmap[cur]);
							cur = r.group || null;
							if (cur) {
								const g = gmap[cur] || {};
								html += `<tr><td colspan="${ncol}" style="padding:8px 8px 4px"><b>${esc(cur)}</b>${g.name_en ? ` <span class="o-meta">${esc(g.name_en)}</span>` : ""}</td></tr>`;
							}
						}
						html += `<tr><td ${td}>${esc(r.no)}</td><td ${td}>${esc(r.item)}</td>${hasDate ? `<td ${td}>${esc(r.date || "")}</td>` : ""}
							${hasRef ? `<td ${td}>${esc(r.receipt_no || "")}</td>` : ""}<td ${tdr}>${esc(r.amount)}</td></tr>`;
					});
					html += `<tr><td ${td}></td><td ${td}><b>Total in the document</b></td>${hasDate ? `<td ${td}></td>` : ""}${hasRef ? `<td ${td}></td>` : ""}
						<td ${tdr}><b>${esc(t.total == null ? "-" : t.total)}</b></td></tr></table></div>
						<div class="o-meta" style="margin-top:6px">Sum of the rows: ${esc(t.sum_of_rows)} &nbsp; ${chk}</div></div>`;
				}
				if ((p.not_detected || []).length) html += `<div class="o-miss">Not detected: ${esc(p.not_detected.join(", "))}</div>`;
			if ((p.doubtful || []).length) html += `<div class="o-rem">Doubtful: ${esc(p.doubtful.join("; "))}. ${data.ai_scan_ready && !p.sheet_name ? "Use Scan image with AI to double-check." : ""}</div>`;
			(p.remarks || []).forEach((m) => { html += `<div class="o-rem">${esc(m)}</div>`; });
			if (p.text) html += `<details style="margin-top:12px"><summary>Raw OCR text</summary><pre class="o-text">${esc(p.text)}</pre></details>`;
			if (data.direct_ai) {
				html += `<div class="o-meta" style="margin-top:12px">${esc(data.provider)} &middot; ${esc(data.model)} &middot; the page image was sent, no OCR was run${this.usage_text(data.usage)}. The AI can misread, so check each value that matters.</div>`;
			} else if (data.ai_ready) {
				html += `<div style="margin-top:14px" class="o-ai" data-page="${esc(p.page)}">
					<select class="form-control input-sm o-ai-style" style="display:inline-block;width:auto">
						<option value="brief">Brief explanation</option>
						<option value="detailed">Detailed, field by field</option>
						<option value="check">Check for mistakes</option>
					</select>
					<button class="btn btn-default btn-xs o-ai-go">Ask AI to explain</button>
					${data.ai_scan_ready && !p.sheet_name ? '<button class="btn btn-primary btn-xs o-ai-scan" style="margin-left:6px">Scan image with AI</button>' : ""}
					<div class="o-ai-out" style="margin-top:10px"></div></div>`;
			} else if (!data.direct_ai) {
				html += `<div class="o-meta" style="margin-top:12px">AI explanation is off. Set a model in the Settings menu to enable it.</div>`;
			}
			html += `<div class="o-note">${esc(p.note)}</div></div></div></div>`;
		});
		this.$result.html(html);
		this.set_step(4);
		this.$result.find(".o-field").on("click", (e) => $(e.currentTarget).toggleClass("o-on"));
		this.$result.find(".o-ai-go").on("click", (e) => {
			const $box = $(e.currentTarget).closest(".o-ai");
			const $out = $box.find(".o-ai-out").text("AI is answering...");
			frappe.call({
				method: "ocula_idp.api.explain",
				args: { result_id: this.last.result_id, page: $box.data("page"), style: $box.find(".o-ai-style").val() },
				callback: (r) => {
					const m = r.message || {};
					$out.html(`<div class="o-rem" style="white-space:pre-wrap;border-left-color:#5e64ff;background:var(--control-bg,#f5f7fa)">${esc(m.answer)}</div>
						<div class="o-meta">${esc(m.provider)} &middot; ${esc(m.model)} &middot; ${esc(m.chars_sent)} characters of text sent${this.usage_text(m.usage)}</div>`);
				},
				error: () => $out.text(""),
			});
		});
		this.$result.find(".o-ai-scan").on("click", (e) => {
			const $btn = $(e.currentTarget).prop("disabled", true);
			const $box = $btn.closest(".o-ai");
			const $out = $box.find(".o-ai-out").text("The AI is reading the page image... (about 10-30 seconds)");
			frappe.call({
				method: "ocula_idp.api.ai_scan",
				args: { result_id: this.last.result_id, page: $box.data("page") },
				callback: (r) => {
					$btn.prop("disabled", false);
					try {
						$out.html(this.render_scan(r.message || {}));
					} catch (err) {
						$out.text("The AI answered, but the page could not show it: " + err.message);
					}
				},
				error: () => { $btn.prop("disabled", false); $out.text(""); },
			});
		});
		if (data.ai_auto_scan) {
			this.$result.find(".o-ai").each((_i, el) => {
				const pg = (data.pages || []).find((x) => String(x.page) === String($(el).data("page")));
				if (pg && (pg.doubtful || []).length && !pg.sheet_name) $(el).find(".o-ai-scan").trigger("click");
			});
		}
		this.$result.find(".o-copy").on("click", () => frappe.utils.copy_to_clipboard(JSON.stringify(this.last, null, 2)));
		this.$result.find(".o-csv").on("click", () => this.download_csv());
	}

	usage_text(u) {
		if (!u) return "";
		const esc = (s) => frappe.utils.escape_html(s == null ? "" : String(s));
		let s = ` &middot; ${esc(u.input_tokens)} tokens in, ${esc(u.output_tokens)} tokens out`;
		s += u.cost == null ? " (set the prices in Ocula IDP Settings to see the cost)" : ` &middot; about ${esc(Number(u.cost).toFixed(4))} (estimate)`;
		return s;
	}

	render_scan(m) {
		const esc = (s) => frappe.utils.escape_html(s == null ? "" : String(s));
		const th = "style='text-align:left;padding:4px 8px;border-bottom:1px solid var(--border-color,#d1d8dd)'";
		const td = "style='padding:4px 8px;vertical-align:top'";
		const tdr = "style='padding:4px 8px;text-align:right;white-space:nowrap'";
		const badge = {
			"same": ["o-ok", "same"], "different": ["o-warn", "differs, check"],
			"AI only": ["o-warn", "AI found, OCR missed"], "OCR only": ["o-warn", "AI did not see it"],
			"AI unverified": ["o-warn", "not in the text, may be guessed"],
		};
		const s = m.summary || {};
		let h = `<div class="o-lab" style="margin-top:6px">AI image scan compared with OCR</div>
			<div class="o-meta">${esc(s.same || 0)} same &middot; ${esc(s["different"] || 0)} differ &middot; ${esc(s["AI only"] || 0)} only the AI found &middot; ${esc(s["AI unverified"] || 0)} AI values not in the text (may be guessed) &middot; ${esc(s["OCR only"] || 0)} only OCR found</div>
			<div style="overflow:auto"><table style="width:100%;font-size:13px;border-collapse:collapse">
			<tr><th ${th}>Field</th><th ${th}>OCR</th><th ${th}>AI (from the image)</th><th ${th}>Result</th></tr>`;
		(m.fields || []).forEach((r) => {
			const b = badge[r.status] || ["o-warn", r.status];
			h += `<tr><td ${td}>${esc(r.label)}</td><td ${td}>${esc(r.ocr || "")}</td><td ${td}>${esc(r.ai || "")}</td>
				<td ${td}><span class="o-badge ${b[0]}">${esc(b[1])}</span></td></tr>`;
		});
		h += `</table></div>`;
		if ((m.items || []).length) {
			h += `<div class="o-lab" style="margin-top:12px">Items read by the AI (${m.items.length}) <span class="o-badge o-warn">draft, please check</span></div>
				<div style="overflow:auto"><table style="width:100%;font-size:13px;border-collapse:collapse">
				<tr><th ${th}>No</th><th ${th}>Code</th><th ${th}>Description</th><th ${th}>Qty</th><th ${th}>Unit price</th><th ${th}>Amount</th></tr>`;
			m.items.forEach((it) => {
				h += `<tr><td ${td}>${esc(it.no)}</td><td ${td}>${esc(it.code)}</td><td ${td}>${esc(it.name)}</td>
					<td ${tdr}>${esc(it.qty)}</td><td ${tdr}>${esc(it.unit_price)}</td><td ${tdr}>${esc(it.amount)}</td></tr>`;
			});
			h += `</table></div>`;
		}
		h += `<div class="o-meta" style="margin-top:8px">${esc(m.provider)} &middot; ${esc(m.model)} &middot; the page image was sent${this.usage_text(m.usage)}. The OCR result above is unchanged. AI can also misread, so check any value that matters.</div>`;
		return h;
	}

	download_csv() {
		// a cell that starts with = + - @ would run as a formula in Excel: prefix it with a quote
		const q = (v) => {
			let t = String(v == null ? "" : v);
			if (/^[=+\-@\t\r]/.test(t) && !/^-?\d+(\.\d+)?$/.test(t)) t = "'" + t;
			return '"' + t.replace(/"/g, '""') + '"';
		};
		const lines = [["page", "field", "value", "percent", "status"].map(q).join(",")];
		(this.last.pages || []).forEach((p) => {
			Object.values(p.detected || {}).forEach((v) => {
				lines.push([p.page, v.label, v.value, v.confidence_pct, v.status].map(q).join(","));
			});
		});
		const blob = new Blob(["﻿" + lines.join("\n")], { type: "text/csv;charset=utf-8" });
		const a = document.createElement("a");
		a.href = URL.createObjectURL(blob);
		a.download = "ocula_idp_result.csv";
		a.click();
	}

	reset() {
		this.file = null;
		this.last = null;
		this.$root.find(".o-fname").text("");
		this.$go.prop("disabled", true);
		this.$result.empty();
		this.$status.text("");
	}
}
