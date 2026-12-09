'use strict';
'require view';
'require form';
'require rpc';
'require ui';
'require uci';
'require poll';

var callVpnStatus = rpc.declare({
	object: 'wr1500.vpn',
	method: 'status',
	expect: {}
});

var callSetMode = rpc.declare({
	object: 'wr1500.vpn',
	method: 'set_mode',
	params: ['mode'],
	expect: {}
});

var callVpnApply = rpc.declare({
	object: 'wr1500.vpn',
	method: 'apply',
	expect: {}
});

var callExportConfig = rpc.declare({
	object: 'wr1500.vpn',
	method: 'export_config',
	expect: {}
});

var callImportConfig = rpc.declare({
	object: 'wr1500.vpn',
	method: 'import_config',
	params: ['config'],
	expect: {}
});

function formatBytes(n) {
	n = Number(n) || 0;
	if (n < 1024) return n + ' B';
	if (n < 1048576) return (n / 1024).toFixed(1) + ' KiB';
	if (n < 1073741824) return (n / 1048576).toFixed(2) + ' MiB';
	return (n / 1073741824).toFixed(2) + ' GiB';
}

function isUnsafeDirectCidr(val) {
	var parts = (val || '').trim().split('/');
	var ip = parts[0];
	var mask = parts.length > 1 ? parseInt(parts[1], 10) : 32;
	if (!isNaN(mask) && mask < 8)
		return true;
	return /^(0\.|10\.|127\.|169\.254\.|192\.168\.|26\.|100\.(6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.|172\.(1[6-9]|2\d|3[01])\.|224\.|239\.|240\.|255\.)/.test(ip);
}

function renderStatusContent(st, box) {
	var badgeColor = '#666';
	var badgeText = _('Disabled');
	var detail = _('Protection is currently disabled (initial setup state). Configure WireGuard and select Split Tunneling or Full VPN.');

	if (st && st.enabled) {
		switch (st.tunnel_state) {
		case 'connected':
			badgeColor = '#2e7d32';
			badgeText = st.mode === 'full' ? _('PROTECTED — Full VPN Active') : _('PROTECTED — Split Tunneling Active');
			detail = _('WireGuard tunnel is up and Kill Switch (inet wr1500_vpn_ks) is enforced fail-closed.');
			break;
		case 'tunnel_down_blocked':
			badgeColor = '#c62828';
			badgeText = _('FAIL-CLOSED — Tunnel Down (Non-DIRECT WAN Blocked)');
			detail = _('WireGuard interface is down. Automatic fallback to WAN is strictly blocked; configured DIRECT and LAN traffic continues working.');
			break;
		case 'handshake_stale_blocked':
			badgeColor = '#d84315';
			badgeText = _('FAIL-CLOSED — Handshake Stale / Unreachable');
			detail = _('WireGuard handshake is missing or stale. Non-DIRECT traffic remains isolated from WAN; no plaintext leak allowed.');
			break;
		case 'manual_off':
			badgeColor = '#f57c00';
			badgeText = _('MANUAL DIRECT — VPN Intentionally Disabled');
			detail = _('Operator selected Direct / VPN Off. Saved WireGuard config and rules are preserved; explicit BLOCK rules remain active.');
			break;
		}
	}

	var hsStr = (st && st.handshake_age >= 0) ? (st.handshake_age + 's ago') : _('none');
	var wanStr = (st && st.wan_devs && st.wan_devs.length) ? st.wan_devs.join(', ') : (st ? st.wan_interface : 'wan');

	L.dom.content(box, [
		E('div', { style: 'padding:12px;border-left:4px solid ' + badgeColor + ';background:#f8f9fa;margin-bottom:12px;' }, [
			E('div', { style: 'font-weight:700;font-size:1.05em;color:' + badgeColor + ';' }, badgeText),
			E('div', { style: 'margin-top:4px;' }, detail),
			E('div', { style: 'margin-top:8px;font-family:monospace;font-size:0.92em;' },
				'mode=' + (st.mode || '?') +
				' | ks=' + (st.ks_loaded ? 'ARMED' : 'INACTIVE') +
				' | wg=' + (st.wg_interface || 'wg0') + (st.wg_up ? '(UP)' : '(DOWN)') +
				' | handshake=' + hsStr +
				' | rx=' + formatBytes(st.rx_bytes) +
				' tx=' + formatBytes(st.tx_bytes) +
				' | wan=' + wanStr +
				' | rules=' + (st.rule_count || 0)
			),
			(st.last_error ? E('div', { style: 'margin-top:6px;color:#b71c1c;font-weight:600;' }, _('Last error: ') + st.last_error) : ''),
			(st.conflicts && st.conflicts.length ? E('div', { style: 'margin-top:6px;color:#e65100;' }, _('Rule conflicts: ') + st.conflicts.join('; ')) : '')
		])
	]);
}

return view.extend({
	load: function() {
		return Promise.all([
			uci.load('wr1500_vpn'),
			L.resolveDefault(callVpnStatus(), {})
		]);
	},

	switchMode: function(targetMode, statusBox) {
		var perform = function() {
			ui.showModal(_('Applying VPN Mode'), [
				E('p', { class: 'spinning' }, _('Atomically updating nftables Kill Switch, policy routing, and split-DNS...'))
			]);
			return callSetMode(targetMode).then(function(res) {
				ui.hideModal();
				if (!res || !res.ok) {
					ui.addNotification(null, E('p', _('Mode switch failed (existing protection retained): ') + ((res && res.error) || 'unknown')), 'error');
					return;
				}
				ui.addNotification(null, E('p', _('Switched VPN mode to: ') + targetMode), 'info');
				return callVpnStatus().then(function(st) { renderStatusContent(st, statusBox); });
			}).catch(function(err) {
				ui.hideModal();
				ui.addNotification(null, E('p', _('RPC error: ') + err.message), 'error');
			});
		};

		if (targetMode === 'direct') {
			ui.showModal(_('Confirm Disabling VPN Protection'), [
				E('p', {}, _('Switching to Direct / VPN Off will intentionally disable WireGuard tunneling and the WAN Kill Switch, routing general internet traffic through your ISP WAN.')),
				E('p', {}, _('Your WireGuard keys, split-tunneling rules, and explicit BLOCK rules will remain saved cleanly.')),
				E('div', { class: 'right' }, [
					E('button', { class: 'btn', click: ui.hideModal }, _('Cancel')),
					' ',
					E('button', { class: 'btn cbi-button-negative', click: function() { ui.hideModal(); perform(); } }, _('Disable VPN (Direct Mode)'))
				])
			]);
			return;
		}
		return perform();
	},

	handleImportExport: function(statusBox) {
		return callExportConfig().then(function(cfg) {
			var ta = E('textarea', {
				style: 'width:100%;height:260px;font-family:monospace;font-size:12px;'
			}, JSON.stringify(cfg, null, 2));

			ui.showModal(_('Import / Export Split-Tunneling Rules (Sanitized JSON)'), [
				E('p', {}, _('Note: WireGuard private keys reside only in /etc/config/network and are never included in rule exports.')),
				ta,
				E('div', { class: 'right', style: 'margin-top:10px;' }, [
					E('button', { class: 'btn', click: ui.hideModal }, _('Close')),
					' ',
					E('button', {
						class: 'btn cbi-button-apply',
						click: function() {
							var parsed;
							try {
								parsed = JSON.parse(ta.value);
							} catch (e) {
								ui.addNotification(null, E('p', _('Invalid JSON: ') + e.message), 'error');
								return;
							}
							callImportConfig(parsed).then(function(res) {
								if (!res || !res.ok) {
									ui.addNotification(null, E('p', _('Import rejected: ') + ((res && res.error) || 'validation error')), 'error');
									return;
								}
								ui.hideModal();
								window.location.reload();
							});
						}
					}, _('Import & Apply Atomically'))
				])
			]);
		});
	},

	render: function(data) {
		var status = data[1] || {};
		var statusBox = E('div', {});
		renderStatusContent(status, statusBox);

		var self = this;
		var modeBar = E('div', { style: 'margin-bottom:14px;display:flex;gap:8px;flex-wrap:wrap;' }, [
			E('button', {
				class: 'btn cbi-button-action',
				click: function() { self.switchMode('split', statusBox); }
			}, _('Split Tunneling')),
			E('button', {
				class: 'btn cbi-button-apply',
				click: function() { self.switchMode('full', statusBox); }
			}, _('Full VPN')),
			E('button', {
				class: 'btn cbi-button-negative',
				click: function() { self.switchMode('direct', statusBox); }
			}, _('Direct / VPN Off')),
			E('button', {
				class: 'btn',
				click: function() { self.handleImportExport(statusBox); }
			}, _('Import / Export Rules (JSON)'))
		]);

		poll.add(function() {
			return callVpnStatus().then(function(st) {
				renderStatusContent(st || {}, statusBox);
			});
		}, 5);

		var m, s, o;
		m = new form.Map('wr1500_vpn', _('WR1500 WireGuard & Fail-Closed Split Tunneling'),
			_('Centralized WireGuard policy routing, split-DNS (via dnsmasq-full nftset), and independent inet wr1500_vpn_ks Kill Switch.'));

		s = m.section(form.NamedSection, 'main', 'globals', _('Global Policy & Leak Protection'));
		s.anonymous = true;

		o = s.option(form.Flag, 'enabled', _('Enable VPN Policy Engine'));
		o.rmempty = false;

		o = s.option(form.ListValue, 'mode', _('Operation Mode'));
		o.value('split', _('Split Tunneling (DIRECT rules + VPN default, Fail-Closed)'));
		o.value('full', _('Full VPN (All Internet traffic via WireGuard, Fail-Closed)'));
		o.value('direct', _('Direct / VPN Off (Manual disable; BLOCK rules kept active)'));

		o = s.option(form.Value, 'wg_interface', _('WireGuard Interface'));
		o.default = 'wg0';
		o.datatype = 'uciname';

		o = s.option(form.Value, 'wan_interface', _('Logical WAN Interface'));
		o.default = 'wan';
		o.datatype = 'uciname';

		o = s.option(form.Value, 'vpn_dns', _('VPN Upstream DNS (IPv4)'));
		o.datatype = 'ip4addr';
		o.optional = true;
		o.placeholder = '10.64.0.1';

		o = s.option(form.Value, 'direct_dns', _('Direct Split-DNS Server (IPv4, optional)'));
		o.datatype = 'ip4addr';
		o.optional = true;

		o = s.option(form.Flag, 'dns_intercept', _('Intercept LAN DNS (:53 -> router dnsmasq)'));
		o.default = '1';

		o = s.option(form.Flag, 'block_dot_doq', _('Block DoT / DoQ Bypass (TCP/UDP :853)'));
		o.default = '1';

		o = s.option(form.Flag, 'block_ipv6_wan', _('Block IPv6 WAN Egress (Prevent Happy Eyeballs Leaks)'));
		o.default = '1';

		o = s.option(form.Flag, 'block_known_doh', _('Block Known Public DoH Endpoints (Non-exhaustive)'));
		o.default = '0';

		s = m.section(form.GridSection, 'rule', _('Split Tunneling & Access Rules'));
		s.anonymous = true;
		s.addremove = true;
		s.sortable = false;

		o = s.option(form.Flag, 'enabled', _('On'));
		o.default = '1';
		o.editable = true;

		o = s.option(form.Value, 'priority', _('Priority'));
		o.datatype = 'range(1,65535)';
		o.default = '100';

		o = s.option(form.ListValue, 'action', _('Action'));
		o.value('direct', 'DIRECT (WAN)');
		o.value('vpn', 'VPN (wg0)');
		o.value('block', 'BLOCK (Drop always)');
		o.default = 'direct';

		o = s.option(form.ListValue, 'type', _('Match Type'));
		o.value('domain', _('Exact Domain'));
		o.value('domain_suffix', _('Domain Suffix'));
		o.value('tld', _('TLD Suffix (.by / .ru / .бел)'));
		o.value('ipv4', _('IPv4 CIDR'));
		o.value('ipv6', _('IPv6 CIDR'));
		o.value('src_ip', _('Source IP'));
		o.value('src_mac', _('Source MAC'));
		o.value('dport', _('Destination Port'));
		o.value('proto', _('Protocol'));
		o.value('device', _('Device (MAC / IP / Hostname)'));
		o.default = 'domain_suffix';

		o = s.option(form.Value, 'value', _('Value'));
		o.rmempty = false;
		o.validate = function(section_id, value) {
			var actionEl = this.map.lookupOption('action', section_id);
			var typeEl = this.map.lookupOption('type', section_id);
			var act = actionEl && actionEl[0] ? actionEl[0].formvalue(section_id) : 'direct';
			var rtype = typeEl && typeEl[0] ? typeEl[0].formvalue(section_id) : 'domain';
			if (!value || !value.trim())
				return _('Value must not be empty');
			if (rtype === 'ipv4' && act === 'direct' && isUnsafeDirectCidr(value))
				return _('Refusing RFC1918 / 26.0.0.0/8 / broad CIDR as DIRECT WAN rule');
			return true;
		};

		o = s.option(form.ListValue, 'proto', _('Proto'));
		o.value('any', 'Any');
		o.value('tcp', 'TCP');
		o.value('udp', 'UDP');
		o.value('icmp', 'ICMP');
		o.value('quic', 'QUIC (UDP 443)');
		o.default = 'any';

		o = s.option(form.Value, 'dport', _('Port(s)'));
		o.optional = true;
		o.placeholder = '443 or 80,443';

		o = s.option(form.Value, 'comment', _('Comment'));
		o.optional = true;

		m.handleSaveApply = function(ev, mode) {
			return form.Map.prototype.handleSaveApply.call(this, ev, mode).then(function() {
				return callVpnApply().then(function(res) {
					if (res && !res.ok)
						ui.addNotification(null, E('p', _('Rule compilation failed: ') + (res.error || 'unknown')), 'error');
					return callVpnStatus().then(function(st) { renderStatusContent(st || {}, statusBox); });
				});
			});
		};

		return m.render().then(function(formEl) {
			return E('div', {}, [statusBox, modeBar, formEl]);
		});
	}
});
