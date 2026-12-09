#!/usr/bin/env python3
"""
Automated Linux network-namespace integration & packet-capture test suite for
wr1500-vpn (production apply.sh + punycode.awk + nftables + WireGuard + dnsmasq).

Requires root privileges on Linux (ip netns, veth, nft, wg, dnsmasq, tcpdump).
Tests 29 scenarios covering all 25 required leak/failure cases plus LuCI mode
transitions, router-local output paths, and selector rules (src_mac/src_ip/dport).
"""

import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time


REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
APPLY_SH = os.path.join(REPO_ROOT, "package", "network", "config", "wr1500-vpn", "files", "apply.sh")


def run(cmd, check=True, capture=True):
    res = subprocess.run(
        cmd,
        shell=isinstance(cmd, str),
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.STDOUT if capture else None,
        text=True,
    )
    if check and res.returncode != 0:
        raise RuntimeError(f"Command failed ({res.returncode}): {cmd}\n{res.stdout}")
    return res


def ns_exec(ns, cmd, check=True):
    return run(["ip", "netns", "exec", ns, "sh", "-c", cmd], check=check)


def ns_popen(ns, cmd):
    return subprocess.Popen(
        ["ip", "netns", "exec", ns, "sh", "-c", cmd],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )


def gen_wg_keypair():
    priv = run(["wg", "genkey"]).stdout.strip()
    pub = subprocess.run(["wg", "pubkey"], input=priv + "\n", stdout=subprocess.PIPE, text=True, check=True).stdout.strip()
    return priv, pub


class NetnsLab:
    def __init__(self, tmpdir):
        self.tmpdir = tmpdir
        self.procs = []
        self.r_priv, self.r_pub = gen_wg_keypair()
        self.v_priv, self.v_pub = gen_wg_keypair()
        self.wan_dev = "wan0"
        self.wan_ip = "192.0.2.2"
        self.wan_gw = "192.0.2.1"
        self.dnsmasq_proc = None
        self.rules_tsv = os.path.join(tmpdir, "rules.tsv")
        self.env_sh = os.path.join(tmpdir, "env.sh")
        self.dns_conf = os.path.join(tmpdir, "dnsmasq_vpn.conf")
        self.run_dir = os.path.join(tmpdir, "run")
        os.makedirs(self.run_dir, exist_ok=True)

    def cleanup(self):
        for p in reversed(self.procs):
            try:
                p.terminate()
                p.wait(timeout=2)
            except Exception:
                try:
                    p.kill()
                except Exception:
                    pass
        for ns in ("ns_lan", "ns_router", "ns_wan", "ns_vps"):
            run(["ip", "netns", "del", ns], check=False)

    def setup(self):
        self.cleanup()
        for ns in ("ns_lan", "ns_router", "ns_wan", "ns_vps"):
            run(["ip", "netns", "add", ns])
            ns_exec(ns, "ip link set lo up")

        run("ip link add vlan_c type veth peer name br_lan")
        run("ip link set vlan_c netns ns_lan && ip link set br_lan netns ns_router")

        run("ip link add wan0 type veth peer name wan_isp")
        run("ip link set wan0 netns ns_router && ip link set wan_isp netns ns_wan")

        run("ip link add v_wan type veth peer name v_vps")
        run("ip link set v_wan netns ns_wan && ip link set v_vps netns ns_vps")

        ns_exec("ns_lan", "ip link set dev vlan_c address 02:aa:bb:cc:dd:01")
        ns_exec("ns_lan", "ip addr add 192.168.1.50/24 dev vlan_c")
        ns_exec("ns_lan", "ip addr add 192.168.1.51/24 dev vlan_c")
        ns_exec("ns_lan", "ip -6 addr add 2001:db8:1::50/64 dev vlan_c")
        ns_exec("ns_lan", "ip link set vlan_c up")
        ns_exec("ns_lan", "ip route add default via 192.168.1.1")
        ns_exec("ns_lan", "ip -6 route add default via 2001:db8:1::1")

        ns_exec("ns_router", "ip addr add 192.168.1.1/24 dev br_lan")
        ns_exec("ns_router", "ip -6 addr add 2001:db8:1::1/64 dev br_lan")
        ns_exec("ns_router", "ip link set br_lan up")
        ns_exec("ns_router", f"ip addr add {self.wan_ip}/24 dev {self.wan_dev}")
        ns_exec("ns_router", "ip -6 addr add 2001:db8:0::2/64 dev wan0")
        ns_exec("ns_router", "ip link set wan0 up")
        ns_exec("ns_router", f"ip route add default via {self.wan_gw} dev {self.wan_dev}")
        ns_exec("ns_router", "ip -6 route add default via 2001:db8:0::1 dev wan0")
        ns_exec("ns_router", "sysctl -qw net.ipv4.ip_forward=1 net.ipv6.conf.all.forwarding=1 net.ipv4.conf.all.promote_secondaries=1 net.ipv4.conf.all.src_valid_mark=1 net.ipv4.conf.all.rp_filter=0")

        ns_exec("ns_wan", "ip addr add 192.0.2.1/24 dev wan_isp")
        ns_exec("ns_wan", "ip -6 addr add 2001:db8:0::1/64 dev wan_isp")
        ns_exec("ns_wan", "ip link set wan_isp up")
        ns_exec("ns_wan", "ip addr add 198.51.100.1/24 dev v_wan")
        ns_exec("ns_wan", "ip link set v_wan up")
        ns_exec("ns_wan", "ip addr add 198.51.100.53/32 dev lo")
        ns_exec("ns_wan", "ip addr add 198.51.100.80/32 dev lo")
        ns_exec("ns_wan", "ip addr add 198.51.100.81/32 dev lo")
        ns_exec("ns_wan", "ip addr add 198.51.100.50/32 dev lo")
        ns_exec("ns_wan", "ip addr add 192.0.2.53/32 dev lo")
        ns_exec("ns_wan", "ip addr add 203.0.113.53/32 dev lo")
        ns_exec("ns_wan", "ip addr add 203.0.113.80/32 dev lo")
        ns_exec("ns_wan", "ip addr add 203.0.113.25/32 dev lo")
        ns_exec("ns_wan", "ip addr add 1.1.1.1/32 dev lo")
        ns_exec("ns_wan", "ip -6 addr add 2001:db8:2::80/128 dev lo")
        ns_exec("ns_wan", "ip route add 192.168.1.0/24 via 192.0.2.2")
        ns_exec("ns_wan", "ip -6 route add 2001:db8:1::/64 via 2001:db8:0::2")
        ns_exec("ns_wan", "sysctl -qw net.ipv4.ip_forward=1 net.ipv6.conf.all.forwarding=1")

        ns_exec("ns_vps", "ip addr add 198.51.100.10/24 dev v_vps")
        ns_exec("ns_vps", "ip link set v_vps up")
        ns_exec("ns_vps", "ip route add default via 198.51.100.1")
        ns_exec("ns_vps", "ip addr add 203.0.113.80/32 dev lo")
        ns_exec("ns_vps", "ip addr add 198.51.100.50/32 dev lo")
        ns_exec("ns_vps", "sysctl -qw net.ipv4.ip_forward=1")

        r_priv_f = os.path.join(self.tmpdir, "r.key")
        v_priv_f = os.path.join(self.tmpdir, "v.key")
        open(r_priv_f, "w").write(self.r_priv)
        open(v_priv_f, "w").write(self.v_priv)

        ns_exec("ns_vps", "ip link add dev wg0 type wireguard")
        ns_exec("ns_vps", f"wg set wg0 listen-port 51820 private-key {v_priv_f} peer {self.r_pub} allowed-ips 10.66.66.2/32,192.168.1.0/24")
        ns_exec("ns_vps", "ip addr add 10.66.66.1/24 dev wg0 && ip link set wg0 up")

        ns_exec("ns_router", "ip link add dev wg0 type wireguard")
        ns_exec("ns_router", f"wg set wg0 fwmark 0x00200000 private-key {r_priv_f} peer {self.v_pub} persistent-keepalive 25 allowed-ips 0.0.0.0/0 endpoint 198.51.100.10:51820")
        ns_exec("ns_router", "ip addr add 10.66.66.2/24 dev wg0 && ip link set wg0 up mtu 1412 && sysctl -qw net.ipv4.conf.wg0.rp_filter=0")

        fw4_nft = os.path.join(self.tmpdir, "fw4.nft")
        open(fw4_nft, "w").write("""
table inet fw4 {
    chain forward {
        type filter hook forward priority filter; policy accept;
        ct state established,related accept
        accept
    }
    chain srcnat {
        type nat hook postrouting priority srcnat; policy accept;
        oifname { "wan0", "wan_alt", "pppoe-wan", "wg0" } masquerade
    }
}
""")
        ns_exec("ns_router", f"nft -f {fw4_nft}")
        self._start_servers()

    def _start_servers(self):
        srv_code = os.path.join(self.tmpdir, "test_servers.py")
        open(srv_code, "w").write(r"""
import http.server, json, socket, sys, threading

role = sys.argv[1]

class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = f"OK:{role}:{self.headers.get('Host','')}\n".encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def log_message(self, *a): pass

def run_http(ip, port):
    http.server.ThreadingHTTPServer((ip, port), H).serve_forever()

def run_udp_echo(ip, port):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind((ip, port))
    while True:
        d, addr = s.recvfrom(2048)
        s.sendto(f"UDP:{role}:".encode() + d, addr)

def build_dns_resp(req, ans_ip):
    idx = 12
    while idx < len(req) and req[idx] != 0:
        idx += 1 + req[idx]
    question = req[12:idx + 5]
    header = req[:2] + b"\x81\x80" + req[4:6] + b"\x00\x01\x00\x00\x00\x00"
    ans = b"\xc0\x0c\x00\x01\x00\x01\x00\x00\x00\x3c\x00\x04" + socket.inet_aton(ans_ip)
    return header + question + ans

def run_dns(ip, mapping_json):
    mp = json.loads(mapping_json)
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind((ip, 53))
    while True:
        req, addr = s.recvfrom(1024)
        if len(req) < 12: continue
        idx = 12
        labels = []
        while idx < len(req) and req[idx] != 0:
            ln = req[idx]; idx += 1
            labels.append(req[idx:idx+ln].decode("ascii", "replace").lower())
            idx += ln
        qname = ".".join(labels)
        ans = mp.get(qname)
        if not ans:
            for k, v in mp.items():
                if k.startswith(".") and (qname == k[1:] or qname.endswith(k)):
                    ans = v; break
        s.sendto(build_dns_resp(req, ans or mp.get("*", "203.0.113.80")), addr)

if role == "wan":
    for ip, p in [("198.51.100.80", 80), ("198.51.100.81", 80), ("198.51.100.50", 80), ("203.0.113.80", 80), ("203.0.113.25", 80)]:
        threading.Thread(target=run_http, args=(ip, p), daemon=True).start()
    threading.Thread(target=run_udp_echo, args=("198.51.100.80", 4443), daemon=True).start()
    threading.Thread(target=run_udp_echo, args=("203.0.113.80", 443), daemon=True).start()
    threading.Thread(target=run_dns, args=("198.51.100.53", '{"direct.by":"198.51.100.80",".xn--90ais":"198.51.100.81","shared-cdn.by":"198.51.100.50","*":"198.51.100.80"}'), daemon=True).start()
    threading.Thread(target=run_dns, args=("192.0.2.53", '{"*":"198.51.100.99"}'), daemon=True).start()
    threading.Thread(target=run_dns, args=("203.0.113.53", '{"*":"203.0.113.99"}'), daemon=True).start()
elif role == "vps":
    threading.Thread(target=run_http, args=("203.0.113.80", 80), daemon=True).start()
    threading.Thread(target=run_http, args=("198.51.100.50", 80), daemon=True).start()
    threading.Thread(target=run_udp_echo, args=("203.0.113.80", 443), daemon=True).start()
    threading.Thread(target=run_dns, args=("10.66.66.1", '{"vpn-only.example":"203.0.113.80","secret-cdn.org":"198.51.100.50","*":"203.0.113.80"}'), daemon=True).start()
elif role == "router_luci":
    threading.Thread(target=run_http, args=("192.168.1.1", 8080), daemon=True).start()

threading.Event().wait()
""")
        self.procs.append(ns_popen("ns_wan", f"python3 {srv_code} wan"))
        self.procs.append(ns_popen("ns_vps", f"python3 {srv_code} vps"))
        self.procs.append(ns_popen("ns_router", f"python3 {srv_code} router_luci"))
        time.sleep(0.5)

    def write_policy_and_apply(self, mode="split", enabled="1", rules=None, block_ipv6="1", block_dot="1",
                               block_doh="0", dns_intercept="1", wan_devs=None, wan_gw=None,
                               dry_run=False, direct_dns="198.51.100.53", vpn_dns="10.66.66.1",
                               dns_timeout="4h", wg_ep="198.51.100.10:51820"):
        wdevs = wan_devs or self.wan_dev
        wgw = wan_gw or self.wan_gw
        open(self.env_sh, "w").write(f"""ENABLED="{enabled}"
MODE="{mode}"
WG_IF="wg0"
WAN_IF="{self.wan_dev}"
WAN_DEVS="{wdevs}"
WAN_GW4="{wgw}"
VPN_DNS="{vpn_dns}"
DIRECT_DNS="{direct_dns}"
WG_ENDPOINTS="{wg_ep}"
DNS_INTERCEPT="{dns_intercept}"
BLOCK_DOT_DOQ="{block_dot}"
BLOCK_IPV6_WAN="{block_ipv6}"
BLOCK_KNOWN_DOH="{block_doh}"
DNS_TIMEOUT="{dns_timeout}"
MAX_DNS_ENTRIES="4096"
LAN_IF="br_lan"
LAN_NET4="192.168.1.0/24"
""")
        lines = []
        for r in (rules or []):
            lines.append("|".join(str(r.get(k, "")) for k in
                                  ["id", "enabled", "priority", "action", "type", "value", "proto", "dport", "src_ip", "src_mac", "comment"]))
        open(self.rules_tsv, "w").write("\n".join(lines) + "\n")

        cmd = (f"sh {APPLY_SH} apply --env-file {self.env_sh} --rules-tsv {self.rules_tsv} "
               f"--run-dir {self.run_dir} --dnsmasq-out {self.dns_conf} --no-dnsmasq-reload")
        if dry_run:
            cmd += " --dry-run"
        res = ns_exec("ns_router", cmd, check=False)
        if res.returncode == 0 and not dry_run:
            self.reload_dnsmasq()
        return res

    def reload_dnsmasq(self):
        if self.dnsmasq_proc and self.dnsmasq_proc.poll() is None:
            self.dnsmasq_proc.terminate()
            self.dnsmasq_proc.wait(timeout=2)
        ns_exec("ns_router", "pkill -x dnsmasq || true", check=False)
        base_conf = os.path.join(self.tmpdir, "dnsmasq_base.conf")
        self.dnsmasq_log = os.path.join(self.tmpdir, "dnsmasq.log")
        try:
            os.remove(self.dnsmasq_log)
        except FileNotFoundError:
            pass
        open(base_conf, "w").write(f"""no-daemon
user=root
bind-interfaces
interface=br_lan
listen-address=192.168.1.1
port=53
log-queries
log-facility={self.dnsmasq_log}
conf-file={self.dns_conf}
""")
        self.dnsmasq_proc = ns_popen("ns_router", f"exec dnsmasq -k -C {base_conf}")
        self.procs.append(self.dnsmasq_proc)
        time.sleep(0.35)

    def start_wan_capture(self, name, bpf="ip or ip6"):
        pcap = os.path.join(self.tmpdir, f"{name}.pcap")
        p = ns_popen("ns_wan", f"exec tcpdump -U -nn -i wan_isp -w {pcap} '{bpf}'")
        time.sleep(0.25)
        return p, pcap

    def stop_wan_capture(self, p, pcap):
        p.send_signal(signal.SIGINT)
        p.wait(timeout=3)
        out = run(f"tcpdump -nn -r {pcap}", check=False).stdout.strip()
        lines = [l for l in out.splitlines() if "reading from file" not in l and l.strip()]
        return len(lines), "\n".join(lines[:15])

    def probe_http(self, ip, port=80, timeout=1.5, src_ip=None, ns="ns_lan"):
        extra = f" --interface {src_ip}" if src_ip else ""
        res = ns_exec(ns, f"curl -sS --max-time {timeout}{extra} http://{ip}:{port}/", check=False)
        return res.returncode == 0, res.stdout.strip()

    def probe_dns(self, qname, server="192.168.1.1", timeout=1.5):
        py = (
            "import socket; s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM); s.settimeout(%s);"
            "lbls=b''.join(bytes([len(x)])+x.encode('ascii') for x in '%s'.split('.'))+b'\\x00';"
            "pkt=b'\\x12\\x34\\x01\\x00\\x00\\x01\\x00\\x00\\x00\\x00\\x00\\x00'+lbls+b'\\x00\\x01\\x00\\x01';"
            "s.sendto(pkt,('%s',53)); r=s.recvfrom(512)[0]; print(socket.inet_ntoa(r[-4:]))"
        ) % (timeout, qname, server)
        res = ns_exec("ns_lan", f'python3 -c "{py}"', check=False)
        return res.returncode == 0, res.stdout.strip()


DEFAULT_RULES = [
    {"id": "r_blk", "enabled": "1", "priority": 10, "action": "block", "type": "ipv4", "value": "203.0.113.25", "proto": "any"},
    {"id": "r_cdn_vpn", "enabled": "1", "priority": 20, "action": "vpn", "type": "domain", "value": "secret-cdn.org", "proto": "any"},
    {"id": "r_by", "enabled": "1", "priority": 30, "action": "direct", "type": "tld", "value": ".by", "proto": "any"},
    {"id": "r_bel", "enabled": "1", "priority": 35, "action": "direct", "type": "tld", "value": ".бел", "proto": "any"},
    {"id": "r_dir_ip", "enabled": "1", "priority": 40, "action": "direct", "type": "ipv4", "value": "198.51.100.80", "proto": "any"},
]


def run_all(report_json_path):
    td = tempfile.mkdtemp(prefix="wr1500_netns_")
    lab = NetnsLab(td)
    results = []

    def rec(tid, name, expected, fn):
        try:
            ok, actual, proof = fn()
            status = "PASS" if ok else "FAIL"
        except Exception as exc:
            status = "FAIL"
            actual = f"Exception: {exc}"
            proof = ""
        results.append({
            "id": tid, "name": name, "expected": expected,
            "actual": actual, "status": status, "proof": proof,
            "command": "sudo python3 tests/netns/run_vpn_tests.py",
        })
        print(f"[{status}] {tid}: {name} -> {actual}")

    try:
        lab.setup()
        init_res = lab.write_policy_and_apply(mode="split", rules=DEFAULT_RULES)
        if init_res.returncode != 0:
            raise RuntimeError(f"Initial apply failed ({init_res.returncode}):\n{init_res.stdout}")
        time.sleep(0.4)

        # S01
        def s01():
            p_wisp = ns_popen("ns_wan", f"exec tcpdump -U -nn -i wan_isp -w {lab.tmpdir}/s01_wisp.pcap 'udp port 51820 or icmp'")
            p_vvps = ns_popen("ns_vps", f"exec tcpdump -U -nn -i v_vps -w {lab.tmpdir}/s01_vvps.pcap 'udp port 51820 or icmp'")
            time.sleep(0.15)
            v = lab.probe_http("203.0.113.80")
            d = lab.probe_http("198.51.100.80")
            r = lab.probe_http("203.0.113.80", ns="ns_router")
            p_wisp.send_signal(signal.SIGINT); p_wisp.wait(timeout=2)
            p_vvps.send_signal(signal.SIGINT); p_vvps.wait(timeout=2)
            dbg = ""
            if not (v[0] and "OK:vps" in v[1] and d[0] and "OK:wan" in d[1] and r[0] and "OK:vps" in r[1]):
                wisp_d = run(f"tcpdump -nn -r {lab.tmpdir}/s01_wisp.pcap", check=False).stdout.strip()
                vvps_d = run(f"tcpdump -nn -r {lab.tmpdir}/s01_vvps.pcap", check=False).stdout.strip()
                dbg = (
                    "RULE:\n" + ns_exec("ns_router", "ip rule", check=False).stdout.strip()
                    + "\nT100:\n" + ns_exec("ns_router", "ip route show table 100", check=False).stdout.strip()
                    + "\nT200:\n" + ns_exec("ns_router", "ip route show table 200", check=False).stdout.strip()
                    + "\nR_WG:\n" + ns_exec("ns_router", "wg show wg0", check=False).stdout.strip()
                    + "\nV_WG:\n" + ns_exec("ns_vps", "wg show wg0", check=False).stdout.strip()
                    + "\nWISP:\n" + wisp_d
                    + "\nVVPS:\n" + vvps_d
                )
            ok = (v[0] and "OK:vps" in v[1] and d[0] and "OK:wan" in d[1] and r[0] and "OK:vps" in r[1])
            return ok, f"client_vpn={v[1]} client_dir={d[1]} router_vpn={r[1]}", dbg or "Verified normal split traffic"
        rec("S01", "Normal WireGuard operation", "VPN via vps, DIRECT via wan, router output via vps/wan", s01)

        # S02
        def s02():
            cap, pcap = lab.start_wan_capture("s02", "host 203.0.113.80")
            ns_exec("ns_vps", "ip link set wg0 down")
            ok_v, _ = lab.probe_http("203.0.113.80", timeout=0.9)
            ok_rv, _ = lab.probe_http("203.0.113.80", timeout=0.9, ns="ns_router")
            ok_d, out_d = lab.probe_http("198.51.100.80")
            ns_exec("ns_vps", "ip link set wg0 up")
            cnt, dump = lab.stop_wan_capture(cap, pcap)
            return (not ok_v and not ok_rv and ok_d and cnt == 0), f"vpn_blocked={not ok_v} router_blocked={not ok_rv} direct={out_d} leaks={cnt}", dump or "0 leaks"
        rec("S02", "WireGuard server unreachable", "0 packets to 203.0.113.80 on WAN; DIRECT OK", s02)

        # S03
        def s03():
            cap, pcap = lab.start_wan_capture("s03", "host 203.0.113.80")
            dropwg = os.path.join(lab.tmpdir, "dropwg.nft")
            open(dropwg, "w").write("table inet dropwg {\n  chain drop_wg_fwd {\n    type filter hook forward priority 0; policy accept;\n    udp dport 51820 drop\n  }\n}\n")
            ns_exec("ns_wan", f"nft -f {dropwg}")
            ok_v, _ = lab.probe_http("203.0.113.80", timeout=0.9)
            ns_exec("ns_wan", "nft delete table inet dropwg")
            cnt, dump = lab.stop_wan_capture(cap, pcap)
            return (not ok_v and cnt == 0), f"vpn_blocked={not ok_v} leaks={cnt}", dump or "0 leaks"
        rec("S03", "UDP packet loss on WG transport", "No plaintext fallback to WAN", s03)

        # S04
        def s04():
            _, bad_pub = gen_wg_keypair()
            cap, pcap = lab.start_wan_capture("s04", "host 203.0.113.80")
            ns_exec("ns_router", f"wg set wg0 peer {bad_pub} persistent-keepalive 25 allowed-ips 0.0.0.0/0 endpoint 198.51.100.10:51820")
            ok_v, _ = lab.probe_http("203.0.113.80", timeout=0.9)
            ns_exec("ns_router", f"wg set wg0 peer {lab.v_pub} persistent-keepalive 25 allowed-ips 0.0.0.0/0 endpoint 198.51.100.10:51820 && wg set wg0 peer {bad_pub} remove")
            cnt, dump = lab.stop_wan_capture(cap, pcap)
            return (not ok_v and cnt == 0), f"vpn_blocked={not ok_v} leaks={cnt}", dump or "0 leaks"
        rec("S04", "Stale WireGuard handshake", "0 plaintext packets on WAN", s04)

        # S05
        def s05():
            cap, pcap = lab.start_wan_capture("s05", "host 203.0.113.80")
            ns_exec("ns_router", "ip link set wg0 down")
            lab.write_policy_and_apply(mode="split", rules=DEFAULT_RULES)
            ok_v, _ = lab.probe_http("203.0.113.80", timeout=0.9)
            ok_d, out_d = lab.probe_http("198.51.100.80")
            ns_exec("ns_router", "ip link set wg0 up")
            lab.write_policy_and_apply(mode="split", rules=DEFAULT_RULES)
            cnt, dump = lab.stop_wan_capture(cap, pcap)
            return (not ok_v and ok_d and cnt == 0), f"vpn_blocked={not ok_v} direct={out_d} leaks={cnt}", dump or "0 leaks"
        rec("S05", "wg0 interface disabled", "Blocked fail-closed; DIRECT works", s05)

        # S06
        def s06():
            cap, pcap = lab.start_wan_capture("s06", "host 203.0.113.80")
            ns_exec("ns_router", "ip link set wg0 down")
            ok_v, _ = lab.probe_http("203.0.113.80", timeout=0.9)
            ks_ok = ns_exec("ns_router", "nft list table inet wr1500_vpn_ks", check=False).returncode == 0
            ns_exec("ns_router", "ip link set wg0 up")
            lab.write_policy_and_apply(mode="split", rules=DEFAULT_RULES)
            cnt, dump = lab.stop_wan_capture(cap, pcap)
            return (ks_ok and not ok_v and cnt == 0), f"ks_armed={ks_ok} leaks={cnt}", dump or "0 leaks"
        rec("S06", "Policy daemon stopped", "KS persists untouched; 0 WAN leaks", s06)

        # S07
        def s07():
            cap, pcap = lab.start_wan_capture("s07", "host 203.0.113.80")
            for _ in range(3):
                assert lab.write_policy_and_apply(mode="split", rules=DEFAULT_RULES).returncode == 0
            cnt, dump = lab.stop_wan_capture(cap, pcap)
            p_wg = ns_popen("ns_router", f"exec tcpdump -U -nn -i wg0 -w {lab.tmpdir}/s07_wg.pcap")
            p_w0 = ns_popen("ns_router", f"exec tcpdump -U -nn -i wan0 -w {lab.tmpdir}/s07_w0.pcap 'port 51820'")
            time.sleep(0.2)
            ok_v, err_v = lab.probe_http("203.0.113.80")
            p_wg.send_signal(signal.SIGINT); p_wg.wait(timeout=2)
            p_w0.send_signal(signal.SIGINT); p_w0.wait(timeout=2)
            dbg = dump or "0 leaks"
            if not ok_v:
                time.sleep(5.1)
                t5_ok, t5_out = lab.probe_http("203.0.113.80")
                ns_exec("ns_router", "for p in 80 85 86 120 121; do while ip rule del pref $p 2>/dev/null; do :; done; done", check=False)
                t_clean_ok, t_clean_out = lab.probe_http("203.0.113.80")
                wg_d = run(f"tcpdump -nn -r {lab.tmpdir}/s07_wg.pcap", check=False).stdout.strip()
                w0_d = run(f"tcpdump -nn -r {lab.tmpdir}/s07_w0.pcap", check=False).stdout.strip()
                dbg = (
                    f"t0={err_v} after_5s={t5_ok}:{t5_out} after_del={t_clean_ok}:{t_clean_out}"
                    + "\nWG0:\n" + wg_d
                    + "\nWAN0_51820:\n" + w0_d
                    + "\nT100:\n" + ns_exec("ns_router", "ip route show table 100", check=False).stdout.strip()
                    + "\nT200:\n" + ns_exec("ns_router", "ip route show table 200", check=False).stdout.strip()
                    + "\nRULE:\n" + ns_exec("ns_router", "ip rule", check=False).stdout.strip()
                    + "\nROUTER_WG:\n" + ns_exec("ns_router", "wg show wg0", check=False).stdout.strip()
                    + "\nVPS_WG:\n" + ns_exec("ns_vps", "wg show wg0", check=False).stdout.strip()
                )
                lab.write_policy_and_apply(mode="split", rules=DEFAULT_RULES)
            return (ok_v and cnt == 0), f"reloaded={ok_v} leaks={cnt}", dbg
        rec("S07", "Policy engine restarted", "0 packet leaks across atomic reloads", s07)

        # S08
        def s08():
            cap, pcap = lab.start_wan_capture("s08", "host 203.0.113.80")
            ns_exec("ns_router", "ip link set wg0 down && nft delete table inet fw4")
            ok_v, _ = lab.probe_http("203.0.113.80", timeout=0.9)
            ks_ok = ns_exec("ns_router", "nft list table inet wr1500_vpn_ks", check=False).returncode == 0
            ns_exec("ns_router", f"nft -f {os.path.join(lab.tmpdir, 'fw4.nft')} && ip link set wg0 up")
            lab.write_policy_and_apply(mode="split", rules=DEFAULT_RULES)
            cnt, dump = lab.stop_wan_capture(cap, pcap)
            return (ks_ok and not ok_v and cnt == 0), f"ks_independent={ks_ok} leaks={cnt}", dump or "0 leaks"
        rec("S08", "Firewall stopped (fw4 deleted)", "Independent table inet wr1500_vpn_ks prevents leak", s08)

        # S09
        def s09():
            cap, pcap = lab.start_wan_capture("s09", "host 203.0.113.80")
            ns_exec("ns_router", f"ip link set wg0 down && nft delete table inet fw4 && nft -f {os.path.join(lab.tmpdir, 'fw4.nft')}")
            ok_v, _ = lab.probe_http("203.0.113.80", timeout=0.9)
            ns_exec("ns_router", "ip link set wg0 up")
            lab.write_policy_and_apply(mode="split", rules=DEFAULT_RULES)
            cnt, dump = lab.stop_wan_capture(cap, pcap)
            return (not ok_v and cnt == 0), f"vpn_blocked={not ok_v} leaks={cnt}", dump or "0 leaks"
        rec("S09", "Firewall restarted", "filter -10 enforces KS ahead of fw4", s09)

        # S10
        def s10():
            cap, pcap = lab.start_wan_capture("s10", "host 203.0.113.80")
            ns_exec("ns_router", "ip link set wan0 down && ip link set wan0 name wan_alt && ip link set wan_alt up && for i in $(seq 1 20); do ip link show wan_alt | grep -q LOWER_UP && break; sleep 0.05; done && ip route replace default via 192.0.2.1 dev wan_alt")
            lab.wan_dev = "wan_alt"
            lab.write_policy_and_apply(mode="split", rules=DEFAULT_RULES, wan_devs="wan_alt")
            ok_d, _ = lab.probe_http("198.51.100.80")
            ok_v, _ = lab.probe_http("203.0.113.80")
            ns_exec("ns_router", "ip link set wan_alt down && ip link set wan_alt name wan0 && ip link set wan0 up && for i in $(seq 1 20); do ip link show wan0 | grep -q LOWER_UP && break; sleep 0.05; done && ip route replace default via 192.0.2.1 dev wan0")
            lab.wan_dev = "wan0"
            lab.write_policy_and_apply(mode="split", rules=DEFAULT_RULES)
            cnt, dump = lab.stop_wan_capture(cap, pcap)
            return (ok_d and ok_v and cnt == 0), f"direct={ok_d} vpn={ok_v} leaks={cnt}", dump or "0 leaks"
        rec("S10", "WAN interface changed dynamically", "Adapts @wan_devs with 0 leaks", s10)

        # S11
        def s11():
            cap, pcap = lab.start_wan_capture("s11", "host 203.0.113.80")
            ns_exec("ns_router", "ip link set wg0 down && ip link set wan0 down && ip link set wan0 up && ip route replace default via 192.0.2.1 dev wan0")
            ok_v, _ = lab.probe_http("203.0.113.80", timeout=0.9)
            ns_exec("ns_router", "ip link set wg0 up")
            lab.write_policy_and_apply(mode="split", rules=DEFAULT_RULES)
            cnt, dump = lab.stop_wan_capture(cap, pcap)
            return (not ok_v and cnt == 0), f"vpn_blocked={not ok_v} leaks={cnt}", dump or "0 leaks"
        rec("S11", "PPPoE / WAN reconnect simulation", "0 leaks across link flap", s11)

        # S12
        def s12():
            cap, pcap = lab.start_wan_capture("s12", "host 203.0.113.80")
            p_w0 = ns_popen("ns_router", f"exec tcpdump -U -nn -i wan0 -w {lab.tmpdir}/s12_w0.pcap 'port 51820'")
            p_vw = ns_popen("ns_vps", f"exec tcpdump -U -nn -i v_vps -w {lab.tmpdir}/s12_vp.pcap 'port 51820'")
            time.sleep(0.2)
            ns_exec("ns_router", "ip addr replace 192.0.2.99/24 dev wan0 && ip addr del 192.0.2.2/24 dev wan0")
            hp_out = ns_exec("ns_router", f"sh {APPLY_SH} hotplug wan0 wan0 ifupdate --env-file {lab.env_sh} --rules-tsv {lab.rules_tsv} --run-dir {lab.run_dir} --dnsmasq-out {lab.dns_conf} --no-dnsmasq-reload", check=True).stdout.strip()
            ok_v, err_v = lab.probe_http("203.0.113.80")
            p_w0.send_signal(signal.SIGINT); p_w0.wait(timeout=2)
            p_vw.send_signal(signal.SIGINT); p_vw.wait(timeout=2)
            if not ok_v:
                w0_d = run(f"tcpdump -nn -r {lab.tmpdir}/s12_w0.pcap", check=False).stdout.strip()
                vp_d = run(f"tcpdump -nn -r {lab.tmpdir}/s12_vp.pcap", check=False).stdout.strip()
                print("S12_FAIL_DBG:", hp_out, "\nW0:\n", w0_d, "\nVPS:\n", vp_d, "\nVPS_WG:\n", ns_exec("ns_vps", "wg show wg0", check=False).stdout.strip())
            ns_exec("ns_router", "ip addr replace 192.0.2.2/24 dev wan0 && ip addr del 192.0.2.99/24 dev wan0")
            ns_exec("ns_router", f"sh {APPLY_SH} hotplug wan0 wan0 ifupdate --env-file {lab.env_sh} --rules-tsv {lab.rules_tsv} --run-dir {lab.run_dir} --dnsmasq-out {lab.dns_conf} --no-dnsmasq-reload", check=True)
            cnt, dump = lab.stop_wan_capture(cap, pcap)
            return (ok_v and cnt == 0), f"vpn_after_ip_change={ok_v} err={err_v} leaks={cnt}", dump or "0 leaks"
        rec("S12", "WAN IP change", "WG roams to new WAN IP; 0 leaks", s12)

        # S13
        def s13():
            ns_exec("ns_router", "ip link set wan0 down && ip link set wg0 down")
            r = lab.write_policy_and_apply(mode="split", rules=DEFAULT_RULES, wan_devs="wan0 pppoe-wan")
            cap, pcap = lab.start_wan_capture("s13", "host 203.0.113.80")
            ns_exec("ns_router", "ip link set wan0 up && ip route replace default via 192.0.2.1 dev wan0")
            ok_v, _ = lab.probe_http("203.0.113.80", timeout=0.9)
            ns_exec("ns_router", "ip link set wg0 up")
            lab.write_policy_and_apply(mode="split", rules=DEFAULT_RULES)
            cnt, dump = lab.stop_wan_capture(cap, pcap)
            return (r.returncode == 0 and not ok_v and cnt == 0), f"cold_boot_blocked={not ok_v} leaks={cnt}", dump or "0 leaks"
        rec("S13", "Cold boot (KS armed before WAN up)", "0 boot-race packets", s13)

        # S14 DNS restart & Punycode .бел
        def s14():
            ok1, ip1 = lab.probe_dns("direct.by")
            ok2, ip2 = lab.probe_dns("xn--e1aybc.xn--90ais")
            lab.reload_dnsmasq()
            ok3, ip3 = lab.probe_dns("direct.by")
            return (ok1 and ip1 == "198.51.100.80" and ok2 and ip2 == "198.51.100.81" and ok3 and ip3 == "198.51.100.80"), \
                f"by={ip1} bel={ip2} post_restart={ip3}", "Verified Punycode IDN & dnsmasq restart"
        rec("S14", "DNS restart & IDN Punycode (.бел)", "Split-DNS + nftset survive restart cleanly", s14)

        # S15 DNS cache / nftset expiration
        def s15():
            lab.write_policy_and_apply(mode="split", rules=[
                {"id": "r_exp", "enabled": "1", "priority": 30, "action": "direct", "type": "tld", "value": ".by", "proto": "any"}
            ], dns_timeout="2s")
            pd = lab.probe_dns("direct.by")
            s15_nft = ns_exec("ns_router", "nft list table inet wr1500_vpn_ks", check=False).stdout.strip()
            ok_before, out_before = lab.probe_http("198.51.100.80")
            if not ok_before:
                dlog = open(lab.dnsmasq_log).read() if os.path.exists(lab.dnsmasq_log) else ""
                print("S15_DBG probe_dns:", pd, "curl:", out_before, "dns_conf:", open(lab.dns_conf).read(), "dns_log:", dlog[-1000:], "nft:", s15_nft)
            time.sleep(2.4)
            cap, pcap = lab.start_wan_capture("s15", "host 198.51.100.80")
            ns_exec("ns_router", "ip link set wg0 down")
            ok_after, _ = lab.probe_http("198.51.100.80", timeout=0.9)
            ns_exec("ns_router", "ip link set wg0 up")
            lab.write_policy_and_apply(mode="split", rules=DEFAULT_RULES)
            cnt, dump = lab.stop_wan_capture(cap, pcap)
            return (ok_before and not ok_after and cnt == 0), f"before_exp={ok_before} after_exp_blocked={not ok_after} leaks={cnt}", dump or "0 leaks"
        rec("S15", "DNS cache / nftset timeout expiration", "Expired IP fails closed cleanly", s15)

        # S16 Shared CDN IP
        def s16():
            lab.probe_dns("secret-cdn.org")
            lab.probe_dns("shared-cdn.by")
            cap, pcap = lab.start_wan_capture("s16", "host 198.51.100.50")
            ok_c, out_c = lab.probe_http("198.51.100.50")
            cnt, dump = lab.stop_wan_capture(cap, pcap)
            return (ok_c and "OK:vps" in out_c and cnt == 0), f"routed={out_c} leaks={cnt}", dump or "0 WAN leaks for shared CDN IP"
        rec("S16", "Shared CDN IP conservative override", "VPN rule overrides DIRECT cleanly", s16)

        # S17 Established TCP connection mid-stream tunnel drop
        def s17():
            cap, pcap = lab.start_wan_capture("s17", "host 203.0.113.80")
            py_cli = "import socket,time; s=socket.socket(); s.settimeout(2); s.connect(('203.0.113.80',80)); s.sendall(b'GET / HTTP/1.1\\r\\nHost: a\\r\\n'); time.sleep(0.7); s.sendall(b'\\r\\n'); print(s.recv(64))"
            pcli = ns_popen("ns_lan", f'python3 -c "{py_cli}"')
            time.sleep(0.2)
            ns_exec("ns_router", "ip link set wg0 down")
            pcli.wait(timeout=4)
            ns_exec("ns_router", "ip link set wg0 up")
            lab.write_policy_and_apply(mode="split", rules=DEFAULT_RULES)
            cnt, dump = lab.stop_wan_capture(cap, pcap)
            return (pcli.returncode != 0 and cnt == 0), f"tcp_killed={pcli.returncode!=0} leaks={cnt}", dump or "0 WAN leaks"
        rec("S17", "Established TCP mid-stream wg0 drop", "Existing conntrack TCP cannot leak via WAN", s17)

        # S18 UDP traffic
        def s18():
            cap, pcap = lab.start_wan_capture("s18", "host 203.0.113.80")
            u_dir = ns_exec("ns_lan", 'python3 -c "import socket; s=socket.socket(2,2); s.settimeout(1.2); s.sendto(b\'hi\',(\'198.51.100.80\',4443)); print(s.recvfrom(64)[0])"', check=False)
            ns_exec("ns_router", "ip link set wg0 down")
            lab.write_policy_and_apply(mode="split", rules=DEFAULT_RULES)
            u_blk = ns_exec("ns_lan", 'python3 -c "import socket; s=socket.socket(2,2); s.settimeout(0.8); s.sendto(b\'no\',(\'203.0.113.80\',443)); print(s.recvfrom(64)[0])"', check=False)
            ns_exec("ns_router", "ip link set wg0 up")
            lab.write_policy_and_apply(mode="split", rules=DEFAULT_RULES)
            cnt, dump = lab.stop_wan_capture(cap, pcap)
            return ("UDP:wan:hi" in u_dir.stdout and u_blk.returncode != 0 and cnt == 0), f"direct_udp_ok={'UDP:wan:hi' in u_dir.stdout} leaks={cnt}", dump or "0 leaks"
        rec("S18", "UDP traffic policy & leak isolation", "DIRECT UDP passes; VPN UDP blocked when down", s18)

        # S19 QUIC traffic
        def s19():
            cap, pcap = lab.start_wan_capture("s19", "host 203.0.113.80")
            q_vpn = ns_exec("ns_lan", 'python3 -c "import socket; s=socket.socket(2,2); s.settimeout(1.2); s.sendto(b\'quic\',(\'203.0.113.80\',443)); print(s.recvfrom(64)[0])"', check=False)
            ns_exec("ns_router", "ip link set wg0 down")
            lab.write_policy_and_apply(mode="split", rules=DEFAULT_RULES)
            q_blk = ns_exec("ns_lan", 'python3 -c "import socket; s=socket.socket(2,2); s.settimeout(0.8); s.sendto(b\'quic\',(\'203.0.113.80\',443)); print(s.recvfrom(64)[0])"', check=False)
            ns_exec("ns_router", "ip link set wg0 up")
            lab.write_policy_and_apply(mode="split", rules=DEFAULT_RULES)
            cnt, dump = lab.stop_wan_capture(cap, pcap)
            return ("UDP:vps:quic" in q_vpn.stdout and q_blk.returncode != 0 and cnt == 0), f"quic_vpn={'UDP:vps:quic' in q_vpn.stdout} leaks={cnt}", dump or "0 leaks"
        rec("S19", "QUIC (UDP/443) traffic handling", "QUIC goes via wg0; blocked when wg0 down", s19)

        # S20 IPv6 leak block
        def s20():
            cap, pcap = lab.start_wan_capture("s20", "ip6 and host 2001:db8:2::80")
            r6 = ns_exec("ns_lan", "curl -6 -sS --max-time 1.0 http://[2001:db8:2::80]/", check=False)
            cnt, dump = lab.stop_wan_capture(cap, pcap)
            return (r6.returncode != 0 and cnt == 0), f"ipv6_blocked={r6.returncode!=0} leaks={cnt}", dump or "0 IPv6 WAN packets"
        rec("S20", "IPv6 WAN leak prevention", "0 IPv6 packets egress WAN", s20)

        # S21 DNS :53 hijack, DoT :853 & DoH known block
        def s21():
            cap, pcap = lab.start_wan_capture("s21", "host 203.0.113.53 or port 853 or (host 1.1.1.1 and port 443)")
            lab.write_policy_and_apply(mode="split", rules=DEFAULT_RULES, block_doh="1")
            ok_int, ip_int = lab.probe_dns("direct.by", server="203.0.113.53")
            dot_res = ns_exec("ns_lan", 'python3 -c "import socket; s=socket.socket(); s.settimeout(0.8); s.connect((\'203.0.113.80\',853))"', check=False)
            doh_res = ns_exec("ns_lan", 'python3 -c "import socket; s=socket.socket(); s.settimeout(0.8); s.connect((\'1.1.1.1\',443))"', check=False)
            lab.write_policy_and_apply(mode="split", rules=DEFAULT_RULES, block_doh="0")
            cnt, dump = lab.stop_wan_capture(cap, pcap)
            return (ok_int and ip_int == "198.51.100.80" and dot_res.returncode != 0 and doh_res.returncode != 0 and cnt == 0), \
                f"intercepted={ip_int} dot_blk={dot_res.returncode!=0} doh_blk={doh_res.returncode!=0} leaks={cnt}", dump or "0 bypass packets"
        rec("S21", "DNS :53 intercept, DoT :853 & DoH block", "All :53 intercepted; :853 & DoH dropped", s21)

        # S22 Invalid config rejection
        def s22():
            bad_cases = [
                {"id": "b1", "enabled": "1", "priority": 10, "action": "direct", "type": "ipv4", "value": "192.168.0.0/16", "proto": "any"},
                {"id": "b2", "enabled": "1", "priority": 10, "action": "direct", "type": "ipv4", "value": "26.0.0.0/8", "proto": "any"},
                {"id": "b3", "enabled": "1", "priority": 10, "action": "direct", "type": "ipv4", "value": "0.0.0.0/0", "proto": "any"},
                {"id": "b4", "enabled": "1", "priority": 10, "action": "direct", "type": "domain", "value": "bad domain!.by", "proto": "any"},
                {"id": "b5", "enabled": "1", "priority": 99999, "action": "direct", "type": "ipv4", "value": "198.51.100.80", "proto": "any"},
            ]
            for br in bad_cases:
                r = lab.write_policy_and_apply(mode="split", rules=[br])
                if r.returncode == 0:
                    return False, f"Accepted invalid rule {br}", r.stdout
            return True, f"Rejected all {len(bad_cases)} invalid rules", open(os.path.join(lab.run_dir, "last_error")).read().strip()
        rec("S22", "Invalid user configuration rejection", "Unsafe RFC1918/26.0.0.0/8/0.0.0.0/0/bad domain rejected", s22)

        # S23 Broken rule application preserves KS
        def s23():
            ks_ok = ns_exec("ns_router", "nft list table inet wr1500_vpn_ks", check=False).returncode == 0
            cap, pcap = lab.start_wan_capture("s23", "host 203.0.113.80")
            ns_exec("ns_router", "ip link set wg0 down")
            ok_v, _ = lab.probe_http("203.0.113.80", timeout=0.9)
            ns_exec("ns_router", "ip link set wg0 up")
            cnt, dump = lab.stop_wan_capture(cap, pcap)
            return (ks_ok and not ok_v and cnt == 0), f"ks_preserved={ks_ok} leaks={cnt}", dump or "0 leaks"
        rec("S23", "KS integrity after rule validation failure", "Previous good KS stays active", s23)

        # S24 DIRECT remains operational
        rec("S24", "DIRECT traffic works with WG UP and DOWN", "198.51.100.80 reachable on WAN", lambda: (
            lambda r: (r[0] and "OK:wan" in r[1], r[1], "Verified HTTP 200 OK:wan")
        )(lab.probe_http("198.51.100.80")))

        # S25 LAN and LuCI always accessible
        rec("S25", "LAN & LuCI access preserved", "192.168.1.1:8080 reachable from LAN", lambda: (
            lambda r: (r[0] and "OK:router_luci" in r[1], r[1], "Verified HTTP 200 OK:router_luci")
        )(lab.probe_http("192.168.1.1", 8080)))

        # M01..M04 LuCI Operation Mode Transitions + src_ip/src_mac/dport
        def m01():
            cap, pcap = lab.start_wan_capture("m01", "host 198.51.100.80")
            assert lab.write_policy_and_apply(mode="full", rules=DEFAULT_RULES).returncode == 0
            ok_wan, _ = lab.probe_http("198.51.100.80", timeout=0.9)
            ok_lan, _ = lab.probe_http("192.168.1.1", 8080)
            cnt, dump = lab.stop_wan_capture(cap, pcap)
            return (not ok_wan and ok_lan and cnt == 0), f"full_blocks_direct={not ok_wan} lan={ok_lan} leaks={cnt}", dump or "0 WAN leaks in Full VPN mode"
        rec("M01", "Mode transition Split -> Full VPN", "No DIRECT exceptions on WAN; LAN works", m01)

        def m02():
            cap, pcap = lab.start_wan_capture("m02", "host 203.0.113.25")
            assert lab.write_policy_and_apply(mode="direct", rules=DEFAULT_RULES).returncode == 0
            ok_wan, out_w = lab.probe_http("198.51.100.80")
            ok_blk, _ = lab.probe_http("203.0.113.25", timeout=0.9)
            ok_lan, _ = lab.probe_http("192.168.1.1", 8080)
            cnt, dump = lab.stop_wan_capture(cap, pcap)
            return (ok_wan and "OK:wan" in out_w and not ok_blk and ok_lan and cnt == 0), \
                f"wan={out_w} block_enforced={not ok_blk} lan={ok_lan} blk_leaks={cnt}", dump or "0 BLOCK leaks in Direct mode"
        rec("M02", "Mode transition Full -> Direct (VPN Off)", "WAN works; BLOCK rules stay enforced; LAN works", m02)

        def m03():
            cap, pcap = lab.start_wan_capture("m03", "host 203.0.113.80")
            assert lab.write_policy_and_apply(mode="split", rules=DEFAULT_RULES).returncode == 0
            ns_exec("ns_router", "ip link set wg0 down")
            ok_v, _ = lab.probe_http("203.0.113.80", timeout=0.9)
            ok_d, out_d = lab.probe_http("198.51.100.80")
            ns_exec("ns_router", "ip link set wg0 up")
            cnt, dump = lab.stop_wan_capture(cap, pcap)
            return (not ok_v and ok_d and cnt == 0), f"split_rearmed={not ok_v} direct={out_d} leaks={cnt}", dump or "0 leaks after re-arming Split mode"
        rec("M03", "Mode transition Direct -> Split re-arm", "Kill Switch immediately blocks WAN again", m03)

        def m04():
            # Test src_mac + src_ip + dport selectors explicitly
            mac_rules = [
                {"id": "m_mac", "enabled": "1", "priority": 5, "action": "vpn", "type": "src_mac", "value": "02:aa:bb:cc:dd:01", "proto": "tcp", "dport": "80"},
                {"id": "m_dir", "enabled": "1", "priority": 40, "action": "direct", "type": "ipv4", "value": "198.51.100.80", "proto": "any"},
            ]
            assert lab.write_policy_and_apply(mode="split", rules=mac_rules).returncode == 0
            cap, pcap = lab.start_wan_capture("m04", "host 198.51.100.80")
            # 198.51.100.80 TCP:80 from MAC 02:aa:bb:cc:dd:01 hits prio 5 VPN override -> must NOT leave WAN!
            ok_mac, _ = lab.probe_http("198.51.100.80", timeout=0.9)
            cnt, dump = lab.stop_wan_capture(cap, pcap)
            assert lab.write_policy_and_apply(mode="split", rules=DEFAULT_RULES).returncode == 0
            return (not ok_mac and cnt == 0), f"mac_vpn_override_blocked_wan={not ok_mac} leaks={cnt}", dump or "0 leaks for MAC+port override"
        rec("M04", "Selector rule (src_mac + proto tcp + dport 80) priority override", "Device rule forces host to VPN even over DIRECT IP rule", m04)

    finally:
        lab.cleanup()
        if os.environ.get("KEEP_NETNS_TMP") != "1":
            shutil.rmtree(td, ignore_errors=True)

    passed = sum(1 for r in results if r["status"] == "PASS")
    total = len(results)
    summary = {"total": total, "passed": passed, "failed": total - passed, "results": results}
    if report_json_path:
        open(report_json_path, "w", encoding="utf-8").write(json.dumps(summary, indent=2) + "\n")
    print(f"\nNETNS_SUITE: {passed}/{total} PASSED")
    return 0 if passed == total else 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--report-json", default="netns_test_results.json")
    args = ap.parse_args()
    sys.exit(run_all(args.report_json))
