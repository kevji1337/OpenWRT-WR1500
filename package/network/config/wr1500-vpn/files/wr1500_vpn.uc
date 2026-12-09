'use strict';

import { popen, readfile, writefile } from 'fs';
import { connect } from 'ubus';
import { cursor } from 'uci';

const APPLY_SCRIPT = '/usr/libexec/wr1500-vpn/apply.sh';
const RUN_DIR = '/var/run/wr1500-vpn';

function safe_ifname(name) {
	return replace(name || '', /[^A-Za-z0-9_.-]/g, '');
}

function run_cmd(argv) {
	let p = popen(join(' ', map(argv, a => "'" + replace('' + a, "'", "'\\''") + "'")), 'r');
	if (!p)
		return { rc: -1, out: '' };
	let out = p.read('all');
	let rc = p.close();
	return { rc: rc, out: out };
}

function read_trimmed(path) {
	let d = readfile(path);
	return d ? trim(d) : '';
}

function get_wg_stats(wg_if, stale_sec) {
	let st = {
		up: false,
		rx_bytes: 0,
		tx_bytes: 0,
		latest_handshake: 0,
		handshake_age: -1,
		handshake_stale: false,
		endpoints: []
	};

	let safe_wg = safe_ifname(wg_if);
	if (!safe_wg)
		return st;

	let lp = popen('ip link show dev ' + safe_wg + ' 2>/dev/null', 'r');
	if (lp) {
		let lout = lp.read('all');
		lp.close();
		if (index(lout, 'UP') >= 0)
			st.up = true;
	}

	let wp = popen('wg show ' + safe_wg + ' dump 2>/dev/null', 'r');
	if (!wp)
		return st;
	let lines = split(trim(wp.read('all')), '\n');
	wp.close();

	let now = time();
	// Note: NEVER parse or return private_key or preshared_key columns!
	for (let i = 1; i < length(lines); i++) {
		let cols = split(lines[i], '\t');
		if (length(cols) < 8)
			continue;
		if (cols[2] && cols[2] != '(none)')
			push(st.endpoints, cols[2]);
		let hs = +cols[4];
		let rx = +cols[5];
		let tx = +cols[6];
		st.rx_bytes += rx;
		st.tx_bytes += tx;
		if (hs > st.latest_handshake)
			st.latest_handshake = hs;
	}
	if (st.latest_handshake > 0) {
		st.handshake_age = now - st.latest_handshake;
		st.handshake_stale = st.handshake_age > stale_sec;
	}
	return st;
}

const methods = {
	status: {
		call: function() {
			let c = cursor();
			c.load('wr1500_vpn');
			let enabled = c.get('wr1500_vpn', 'main', 'enabled') || '0';
			let mode = c.get('wr1500_vpn', 'main', 'mode') || 'split';
			let wg_if = safe_ifname(c.get('wr1500_vpn', 'main', 'wg_interface') || 'wg0') || 'wg0';
			let wan_if = safe_ifname(c.get('wr1500_vpn', 'main', 'wan_interface') || 'wan') || 'wan';
			let stale_sec = +(c.get('wr1500_vpn', 'main', 'handshake_stale_sec') || '180');

			let wg = get_wg_stats(wg_if, stale_sec);

			let ks_loaded = false;
			let np = popen('nft list table inet wr1500_vpn_ks >/dev/null 2>&1 && echo YES', 'r');
			if (np) {
				ks_loaded = (trim(np.read('all')) == 'YES');
				np.close();
			}

			let wan_devs = [];
			let u = connect();
			if (u) {
				let ws = u.call('network.interface.' + wan_if, 'status', {});
				if (ws && ws.l3_device)
					push(wan_devs, ws.l3_device);
				u.disconnect();
			}

			let rule_count = 0;
			c.foreach('wr1500_vpn', 'rule', function() { rule_count++; });

			let tunnel_state = 'disabled';
			if (enabled == '1') {
				if (mode == 'direct')
					tunnel_state = 'manual_off';
				else if (!wg.up)
					tunnel_state = 'tunnel_down_blocked';
				else if (wg.latest_handshake == 0 || wg.handshake_stale)
					tunnel_state = 'handshake_stale_blocked';
				else
					tunnel_state = 'connected';
			}

			let conflicts_raw = read_trimmed(RUN_DIR + '/conflicts.txt');
			let conflicts = conflicts_raw ? split(conflicts_raw, '\n') : [];

			return {
				enabled: (enabled == '1'),
				mode: mode,
				active_mode: read_trimmed(RUN_DIR + '/active_mode'),
				wg_interface: wg_if,
				wan_interface: wan_if,
				wan_devs: wan_devs,
				ks_loaded: ks_loaded,
				tunnel_state: tunnel_state,
				wg_up: wg.up,
				endpoints: wg.endpoints,
				rx_bytes: wg.rx_bytes,
				tx_bytes: wg.tx_bytes,
				handshake_age: wg.handshake_age,
				handshake_stale: wg.handshake_stale,
				rule_count: rule_count,
				conflicts: conflicts,
				last_error: read_trimmed(RUN_DIR + '/last_error')
			};
		}
	},

	set_mode: {
		args: { mode: '' },
		call: function(req) {
			let m = req.args.mode;
			if (m != 'split' && m != 'full' && m != 'direct')
				return { ok: false, error: 'Invalid mode (must be split, full, or direct)' };

			let c = cursor();
			c.load('wr1500_vpn');
			let old_enabled = c.get('wr1500_vpn', 'main', 'enabled') || '0';
			let old_mode = c.get('wr1500_vpn', 'main', 'mode') || 'split';

			c.set('wr1500_vpn', 'main', 'enabled', '1');
			c.set('wr1500_vpn', 'main', 'mode', m);
			c.commit('wr1500_vpn');

			let res = run_cmd([APPLY_SCRIPT, 'apply']);
			if (res.rc != 0) {
				c.set('wr1500_vpn', 'main', 'enabled', old_enabled);
				c.set('wr1500_vpn', 'main', 'mode', old_mode);
				c.commit('wr1500_vpn');
				return { ok: false, error: read_trimmed(RUN_DIR + '/last_error') || res.out };
			}
			return { ok: true, mode: m };
		}
	},

	apply: {
		call: function() {
			let res = run_cmd([APPLY_SCRIPT, 'apply']);
			if (res.rc != 0)
				return { ok: false, error: read_trimmed(RUN_DIR + '/last_error') || res.out };
			let cr = read_trimmed(RUN_DIR + '/conflicts.txt');
			return { ok: true, conflicts: cr ? split(cr, '\n') : [] };
		}
	},

	validate: {
		call: function() {
			let res = run_cmd([APPLY_SCRIPT, 'validate']);
			if (res.rc != 0)
				return { ok: false, error: read_trimmed(RUN_DIR + '/last_error') || res.out };
			let cr = read_trimmed(RUN_DIR + '/conflicts.txt');
			return { ok: true, conflicts: cr ? split(cr, '\n') : [] };
		}
	},

	export_config: {
		call: function() {
			let c = cursor();
			c.load('wr1500_vpn');
			let out = {
				version: 1,
				globals: {
					mode: c.get('wr1500_vpn', 'main', 'mode') || 'split',
					dns_intercept: c.get('wr1500_vpn', 'main', 'dns_intercept') || '1',
					block_dot_doq: c.get('wr1500_vpn', 'main', 'block_dot_doq') || '1',
					block_ipv6_wan: c.get('wr1500_vpn', 'main', 'block_ipv6_wan') || '1',
					block_known_doh: c.get('wr1500_vpn', 'main', 'block_known_doh') || '0',
					vpn_dns: c.get('wr1500_vpn', 'main', 'vpn_dns') || '',
					direct_dns: c.get('wr1500_vpn', 'main', 'direct_dns') || ''
				},
				rules: []
			};
			c.foreach('wr1500_vpn', 'rule', function(s) {
				push(out.rules, {
					enabled: s.enabled || '1',
					priority: s.priority || '100',
					action: s.action || 'direct',
					type: s.type || 'domain_suffix',
					value: s.value || '',
					proto: s.proto || 'any',
					dport: s.dport || '',
					src_ip: s.src_ip || '',
					src_mac: s.src_mac || '',
					comment: s.comment || ''
				});
			});
			return out;
		}
	},

	import_config: {
		args: { config: {} },
		call: function(req) {
			let cfg = req.args.config;
			if (type(cfg) != 'object' || type(cfg.rules) != 'array')
				return { ok: false, error: 'Invalid JSON configuration object' };

			let backup = readfile('/etc/config/wr1500_vpn');
			let c = cursor();
			c.load('wr1500_vpn');
			let existing = [];
			c.foreach('wr1500_vpn', 'rule', function(s) { push(existing, s['.name']); });
			for (let name in existing)
				c.delete('wr1500_vpn', name);

			if (cfg.globals) {
				let m = cfg.globals.mode;
				if (m == 'split' || m == 'full' || m == 'direct')
					c.set('wr1500_vpn', 'main', 'mode', m);
				for (let k in ['dns_intercept', 'block_dot_doq', 'block_ipv6_wan', 'block_known_doh', 'vpn_dns', 'direct_dns']) {
					if (exists(cfg.globals, k))
						c.set('wr1500_vpn', 'main', k, '' + cfg.globals[k]);
				}
			}

			for (let r in cfg.rules) {
				let sec = c.add('wr1500_vpn', 'rule');
				for (let k in ['enabled', 'priority', 'action', 'type', 'value', 'proto', 'dport', 'src_ip', 'src_mac', 'comment']) {
					if (exists(r, k) && ('' + r[k]) != '')
						c.set('wr1500_vpn', sec, k, '' + r[k]);
				}
			}
			c.commit('wr1500_vpn');

			let res = run_cmd([APPLY_SCRIPT, 'apply']);
			if (res.rc != 0) {
				if (backup)
					writefile('/etc/config/wr1500_vpn', backup);
				return { ok: false, error: read_trimmed(RUN_DIR + '/last_error') || res.out };
			}
			return { ok: true };
		}
	}
};

return { 'wr1500.vpn': methods };
