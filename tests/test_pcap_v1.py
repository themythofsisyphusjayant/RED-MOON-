"""Top-500 #218: packet capture v1 (tests/test_pcap_v1.py).
Pure Qasida in forge_lang/stdlib/pcap.fg: libpcap file-format parsing
+ Ethernet/IPv4/IPv6/TCP/UDP/ICMP header decode over [int] byte
arrays. Live capture is NOT in v1 (needs raw sockets + root + a
compiler builtin) — the slice is model/framing only, like STUN.
All expected values were hand-computed before the first Qasida run.
Every case runs under BOTH compilers (hosted + python).
"""

import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

IMP = 'import "pcap.fg";\n'

DEMO_EXPECTED = ("true\nethernet\n65535\n2\n1700000000\n123456\n54\n54\n"
                 "2\n1\n2\n2048\nipv4\nfalse\n192.168.1.10\n10.0.0.1\n6\n"
                 "tcp\n40\n54321\n80\n1000\n0\n2\n5\n1700000001\n0\n50\n50\n"
                 "10.0.0.1\n192.168.1.10\n17\nudp\n36\n53\n12345\n16\n")

TCP_PKT = ("[2, 0, 0, 0, 0, 1, 2, 0, 0, 0, 0, 2, 8, 0, "
           "69, 0, 0, 40, 0, 0, 64, 0, 64, 6, 0, 0, 192, 168, 1, 10, 10, 0, 0, 1, "
           "212, 49, 0, 80, 0, 0, 3, 232, 0, 0, 0, 0, 80, 2, 255, 255, 0, 0, 0, 0]")

# (name, program, expected stdout) — must run clean, both modes.
OK_CASES = [
    ("parse same-order microsecond header",
     IMP + "fn main() {\n"
     "  let h = pcap_parse(pcap_build_header(1, 65535));\n"
     "  println(h.ok);\n"
     "  println(h.swapped);\n"
     "  println(h.nano);\n"
     "  println(h.major);\n"
     "  println(h.minor);\n"
     "  println(h.snaplen);\n"
     "  println(h.linktype);\n"
     "  println(pcap_linktype_name(h.linktype));\n}\n",
     "true\nfalse\nfalse\n2\n4\n65535\n1\nethernet\n"),
    ("parse swapped-order header",
     IMP + "fn main() {\n"
     "  let b: [int] = [212, 195, 178, 161, 2, 0, 4, 0, 0, 0, 0, 0, "
     "0, 0, 0, 0, 100, 0, 0, 0, 1, 0, 0, 0];\n"
     "  let h = pcap_parse(b);\n"
     "  println(h.ok);\n"
     "  println(h.swapped);\n"
     "  println(h.nano);\n"
     "  println(h.major);\n"
     "  println(h.minor);\n"
     "  println(h.snaplen);\n"
     "  println(h.linktype);\n}\n",
     "true\ntrue\nfalse\n2\n4\n100\n1\n"),
    ("parse nanosecond headers, both byte orders",
     IMP + "fn main() {\n"
     "  let a: [int] = [161, 178, 60, 77, 0, 2, 0, 4, 0, 0, 0, 0, "
     "0, 0, 0, 0, 0, 0, 255, 255, 0, 0, 0, 1];\n"
     "  let ha = pcap_parse(a);\n"
     "  println(ha.ok);\n"
     "  println(ha.swapped);\n"
     "  println(ha.nano);\n"
     "  println(ha.snaplen);\n"
     "  let b: [int] = [77, 60, 178, 161, 2, 0, 4, 0, 0, 0, 0, 0, "
     "0, 0, 0, 0, 100, 0, 0, 0, 113, 0, 0, 0];\n"
     "  let hb = pcap_parse(b);\n"
     "  println(hb.ok);\n"
     "  println(hb.swapped);\n"
     "  println(hb.nano);\n"
     "  println(hb.snaplen);\n"
     "  println(pcap_linktype_name(hb.linktype));\n}\n",
     "true\nfalse\ntrue\n65535\ntrue\ntrue\ntrue\n100\nlinux-cooked\n"),
    ("bad magic and truncated header rejected",
     IMP + "fn main() {\n"
     "  let b: [int] = [0, 0, 0, 0, 0, 2, 0, 4, 0, 0, 0, 0, "
     "0, 0, 0, 0, 0, 0, 255, 255, 0, 0, 0, 1];\n"
     "  println(pcap_parse(b).ok);\n"
     "  let trunc: [int] = [161, 178, 195, 212, 0, 2, 0, 4, 0, 0, 0, 0, "
     "0, 0, 0, 0, 0, 0, 255, 255, 0, 0, 0];\n"
     "  println(pcap_parse(trunc).ok);\n"
     "  println(pcap_count(b, pcap_parse(b)));\n}\n",
     "false\nfalse\n0\n"),
    ("record walk, count and payload",
     IMP + "fn main() {\n"
     "  let mut file: [int] = pcap_build_header(1, 65535);\n"
     "  let a = pcap_build_record(10, 20, [1, 2, 3]);\n"
     "  let b = pcap_build_record(11, 0, [4, 5]);\n"
     "  let mut i: int = 0;\n"
     "  while i < len(a) { push(file, a[i]); i = i + 1; }\n"
     "  i = 0;\n"
     "  while i < len(b) { push(file, b[i]); i = i + 1; }\n"
     "  let h = pcap_parse(file);\n"
     "  println(pcap_count(file, h));\n"
     "  let r1 = pcap_next(file, 24, h);\n"
     "  println(r1.ok);\n"
     "  println(r1.ts_sec);\n"
     "  println(r1.ts_usec);\n"
     "  println(r1.incl_len);\n"
     "  println(r1.orig_len);\n"
     "  println(r1.off);\n"
     "  println(r1.next_off);\n"
     "  let p1 = pcap_payload(file, r1);\n"
     "  println(len(p1));\n"
     "  println(p1[0]);\n"
     "  println(p1[2]);\n"
     "  let r2 = pcap_next(file, r1.next_off, h);\n"
     "  println(r2.ts_sec);\n"
     "  println(r2.incl_len);\n"
     "  println(r2.off);\n"
     "  println(r2.next_off);\n"
     "  println(pcap_next(file, r2.next_off, h).ok);\n"
     "  println(len(pcap_payload(file, pcap_next(file, r2.next_off, h))));\n}\n",
     "2\ntrue\n10\n20\n3\n3\n40\n43\n3\n1\n3\n11\n2\n59\n61\nfalse\n0\n"),
    ("truncated and over-long records stop the walk",
     IMP + "fn main() {\n"
     "  let mut f1: [int] = pcap_build_header(1, 65535);\n"
     "  let mut i: int = 0;\n"
     "  while i < 10 { push(f1, 0); i = i + 1; }\n"
     "  println(pcap_count(f1, pcap_parse(f1)));\n"
     "  let mut f2: [int] = pcap_build_header(1, 65535);\n"
     "  let a = pcap_build_record(10, 20, [1, 2, 3]);\n"
     "  i = 0;\n"
     "  while i < len(a) { push(f2, a[i]); i = i + 1; }\n"
     "  i = 0;\n"
     "  while i < 5 { push(f2, 0); i = i + 1; }\n"
     "  println(pcap_count(f2, pcap_parse(f2)));\n"
     "  let mut f3: [int] = pcap_build_header(1, 65535);\n"
     "  let rh: [int] = [0, 0, 0, 10, 0, 0, 0, 20, 0, 0, 0, 100, 0, 0, 0, 100, 1, 2, 3];\n"
     "  i = 0;\n"
     "  while i < len(rh) { push(f3, rh[i]); i = i + 1; }\n"
     "  println(pcap_count(f3, pcap_parse(f3)));\n"
     "  println(pcap_next(f3, 24, pcap_parse(f3)).ok);\n}\n",
     "0\n1\n0\nfalse\n"),
    ("ethernet plain, vlan and arp",
     IMP + "fn main() {\n"
     "  let pkt: [int] = " + TCP_PKT + ";\n"
     "  let e = eth_parse(pkt);\n"
     "  println(e.ok);\n"
     "  println(e.dst[0]);\n"
     "  println(e.dst[5]);\n"
     "  println(e.src[5]);\n"
     "  println(e.ethertype);\n"
     "  println(e.vlan);\n"
     "  println(e.payload_off);\n"
     "  let v: [int] = [2, 0, 0, 0, 0, 1, 2, 0, 0, 0, 0, 2, 129, 0, 0, 5, 8, 0, "
     "0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0];\n"
     "  let ev = eth_parse(v);\n"
     "  println(ev.ok);\n"
     "  println(ev.ethertype);\n"
     "  println(ev.vlan);\n"
     "  println(ev.payload_off);\n"
     "  let a: [int] = [2, 0, 0, 0, 0, 1, 2, 0, 0, 0, 0, 2, 8, 6, "
     "0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0];\n"
     "  let ea = eth_parse(a);\n"
     "  println(ea.ethertype);\n"
     "  println(ethertype_name(ea.ethertype));\n"
     "  println(ethertype_name(34525));\n"
     "  println(ethertype_name(999));\n"
     "  let trunc: [int] = [2, 0, 0, 0, 0, 1, 2, 0, 0, 0, 0, 2, 8];\n"
     "  println(eth_parse(trunc).ok);\n"
     "  let vtrunc: [int] = [2, 0, 0, 0, 0, 1, 2, 0, 0, 0, 0, 2, 129, 0, 0, 5, 8];\n"
     "  println(eth_parse(vtrunc).ok);\n}\n",
     "true\n2\n1\n2\n2048\nfalse\n14\ntrue\n2048\ntrue\n18\n2054\narp\nipv6\nunknown\nfalse\nfalse\n"),
    ("ipv4 good, bad version, bad ihl, bad lengths, options",
     IMP + "fn main() {\n"
     "  let pkt: [int] = " + TCP_PKT + ";\n"
     "  let ip = ip4_parse(pkt, 14);\n"
     "  println(ip.ok);\n"
     "  println(ip.version);\n"
     "  println(ip.ihl);\n"
     "  println(ip.total_len);\n"
     "  println(ip.protocol);\n"
     "  println(pcap_ip4_str(ip.src));\n"
     "  println(pcap_ip4_str(ip.dst));\n"
     "  println(ip.payload_off);\n"
     "  println(ip_proto_name(ip.protocol));\n"
     "  let badv: [int] = [2, 0, 0, 0, 0, 1, 2, 0, 0, 0, 0, 2, 8, 0, "
     "101, 0, 0, 40, 0, 0, 64, 0, 64, 6, 0, 0, 192, 168, 1, 10, 10, 0, 0, 1, "
     "212, 49, 0, 80, 0, 0, 3, 232, 0, 0, 0, 0, 80, 2, 255, 255, 0, 0, 0, 0];\n"
     "  println(ip4_parse(badv, 14).ok);\n"
     "  let badi: [int] = [2, 0, 0, 0, 0, 1, 2, 0, 0, 0, 0, 2, 8, 0, "
     "68, 0, 0, 40, 0, 0, 64, 0, 64, 6, 0, 0, 192, 168, 1, 10, 10, 0, 0, 1, "
     "212, 49, 0, 80, 0, 0, 3, 232, 0, 0, 0, 0, 80, 2, 255, 255, 0, 0, 0, 0];\n"
     "  println(ip4_parse(badi, 14).ok);\n"
     "  let big: [int] = [2, 0, 0, 0, 0, 1, 2, 0, 0, 0, 0, 2, 8, 0, "
     "69, 0, 0, 100, 0, 0, 64, 0, 64, 6, 0, 0, 192, 168, 1, 10, 10, 0, 0, 1, "
     "212, 49, 0, 80, 0, 0, 3, 232, 0, 0, 0, 0, 80, 2, 255, 255, 0, 0, 0, 0];\n"
     "  println(ip4_parse(big, 14).ok);\n"
     "  let small: [int] = [2, 0, 0, 0, 0, 1, 2, 0, 0, 0, 0, 2, 8, 0, "
     "69, 0, 0, 10, 0, 0, 64, 0, 64, 6, 0, 0, 192, 168, 1, 10, 10, 0, 0, 1, "
     "212, 49, 0, 80, 0, 0, 3, 232, 0, 0, 0, 0, 80, 2, 255, 255, 0, 0, 0, 0];\n"
     "  println(ip4_parse(small, 14).ok);\n"
     "  let opt: [int] = [2, 0, 0, 0, 0, 1, 2, 0, 0, 0, 0, 2, 8, 0, "
     "70, 0, 0, 44, 0, 0, 64, 0, 64, 17, 0, 0, 10, 0, 0, 1, 192, 168, 1, 10, 1, 2, 3, 4, "
     "0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0];\n"
     "  let ipo = ip4_parse(opt, 14);\n"
     "  println(ipo.ok);\n"
     "  println(ipo.ihl);\n"
     "  println(ipo.total_len);\n"
     "  println(ipo.payload_off);\n"
     "  println(ip_proto_name(17));\n"
     "  println(ip_proto_name(99));\n}\n",
     "true\n4\n5\n40\n6\n192.168.1.10\n10.0.0.1\n34\ntcp\nfalse\nfalse\nfalse\nfalse\ntrue\n6\n44\n38\nudp\nunknown\n"),
    ("ipv6 good, bad version, truncated",
     IMP + "fn main() {\n"
     "  let pkt: [int] = [2, 0, 0, 0, 0, 1, 2, 0, 0, 0, 0, 2, 134, 221, "
     "96, 0, 0, 0, 0, 20, 6, 64, 32, 1, 13, 184, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, "
     "32, 1, 13, 184, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 2, "
     "0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0];\n"
     "  let ip = ip6_parse(pkt, 14);\n"
     "  println(ip.ok);\n"
     "  println(ip.payload_len);\n"
     "  println(ip.next);\n"
     "  println(ip.src[0]);\n"
     "  println(ip.src[15]);\n"
     "  println(ip.dst[15]);\n"
     "  println(ip.payload_off);\n"
     "  let badv: [int] = [2, 0, 0, 0, 0, 1, 2, 0, 0, 0, 0, 2, 134, 221, "
     "64, 0, 0, 0, 0, 20, 6, 64, 32, 1, 13, 184, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, "
     "32, 1, 13, 184, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 2, "
     "0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0];\n"
     "  println(ip6_parse(badv, 14).ok);\n"
     "  let trunc: [int] = [96, 0, 0, 0, 0, 20, 6, 64, 32, 1, 13, 184, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, "
     "32, 1, 13, 184, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0];\n"
     "  println(ip6_parse(trunc, 0).ok);\n}\n",
     "true\n20\n6\n32\n1\n2\n54\nfalse\nfalse\n"),
    ("tcp good, bad data offset, truncated, options",
     IMP + "fn main() {\n"
     "  let pkt: [int] = " + TCP_PKT + ";\n"
     "  let t = tcp_parse(pkt, 34);\n"
     "  println(t.ok);\n"
     "  println(t.src_port);\n"
     "  println(t.dst_port);\n"
     "  println(t.seq);\n"
     "  println(t.ack);\n"
     "  println(t.flags);\n"
     "  println(t.data_off);\n"
     "  println(t.payload_off);\n"
     "  let bad: [int] = [0, 80, 212, 49, 0, 0, 0, 5, 0, 0, 0, 0, 64, 2, 255, 255, 0, 0, 0, 0];\n"
     "  println(tcp_parse(bad, 0).ok);\n"
     "  let trunc: [int] = [0, 80, 212, 49, 0, 0, 0, 5, 0, 0, 0, 0, 80, 2, 255, 255, 0, 0, 0];\n"
     "  println(tcp_parse(trunc, 0).ok);\n"
     "  let opt: [int] = [0, 80, 212, 49, 0, 0, 0, 5, 0, 0, 0, 0, 96, 2, 255, 255, 0, 0, 0, 0, 1, 2, 3, 4];\n"
     "  let to = tcp_parse(opt, 0);\n"
     "  println(to.ok);\n"
     "  println(to.src_port);\n"
     "  println(to.dst_port);\n"
     "  println(to.seq);\n"
     "  println(to.data_off);\n"
     "  println(to.payload_off);\n}\n",
     "true\n54321\n80\n1000\n0\n2\n5\n54\nfalse\nfalse\ntrue\n80\n54321\n5\n6\n24\n"),
    ("udp good and truncated",
     IMP + "fn main() {\n"
     "  let pkt: [int] = [2, 0, 0, 0, 0, 1, 2, 0, 0, 0, 0, 2, 8, 0, "
     "69, 0, 0, 36, 0, 0, 64, 0, 64, 17, 0, 0, 10, 0, 0, 1, 192, 168, 1, 10, "
     "0, 53, 48, 57, 0, 16, 0, 0, 104, 101, 108, 108, 111, 33, 33, 33];\n"
     "  let u = udp_parse(pkt, 34);\n"
     "  println(u.ok);\n"
     "  println(u.src_port);\n"
     "  println(u.dst_port);\n"
     "  println(u.len);\n"
     "  println(u.payload_off);\n"
     "  let trunc: [int] = [0, 53, 48, 57, 0, 16, 0];\n"
     "  println(udp_parse(trunc, 0).ok);\n}\n",
     "true\n53\n12345\n16\n42\nfalse\n"),
    ("icmp echo and unreachable",
     IMP + "fn main() {\n"
     "  let e: [int] = [8, 0, 0, 0, 1, 2, 3, 4];\n"
     "  let i1 = icmp_parse(e, 0);\n"
     "  println(i1.ok);\n"
     "  println(i1.typ);\n"
     "  println(i1.code);\n"
     "  let u: [int] = [3, 1, 0, 0];\n"
     "  let i2 = icmp_parse(u, 0);\n"
     "  println(i2.typ);\n"
     "  println(i2.code);\n"
     "  let trunc: [int] = [0, 0];\n"
     "  println(icmp_parse(trunc, 0).ok);\n}\n",
     "true\n8\n0\n3\n1\nfalse\n"),
    ("readers honour byte order and bounds",
     IMP + "fn main() {\n"
     "  let b: [int] = [0, 1, 2, 3];\n"
     "  println(pcap_u16be(b, 0));\n"
     "  println(pcap_u32be(b, 0));\n"
     "  println(pcap_u16(b, 0, true));\n"
     "  println(pcap_u16(b, 0, false));\n"
     "  println(pcap_u32(b, 0, true));\n"
     "  println(pcap_u32(b, 0, false));\n"
     "  println(pcap_u16be(b, 3));\n"
     "  println(pcap_u32be(b, 1));\n"
     "  println(pcap_u16(b, 0 - 1, false));\n}\n",
     "1\n66051\n256\n1\n50462976\n66051\n0\n0\n0\n"),
    ("ip4 dotted strings and builder round-trip",
     IMP + "fn main() {\n"
     "  println(pcap_ip4_str([192, 168, 1, 10]));\n"
     "  println(pcap_ip4_str([0, 0, 0, 0]));\n"
     "  println(pcap_ip4_str([255, 255, 255, 255]));\n"
     "  println(pcap_ip4_str([10, 0, 0, 1]));\n"
     "  println(pcap_ip4_str([1, 2, 3]));\n"
     "  println(pcap_linktype_name(101));\n"
     "  println(pcap_linktype_name(108));\n"
     "  println(pcap_linktype_name(999));\n"
     "  let h = pcap_parse(pcap_build_header(113, 100));\n"
     "  println(h.ok);\n"
     "  println(h.snaplen);\n"
     "  println(h.linktype);\n"
     "  let rec = pcap_build_record(5, 6, [9, 8, 7]);\n"
     "  println(len(rec));\n"
     "  let hdr = pcap_parse(pcap_build_header(1, 65535));\n"
     "  let mut file: [int] = pcap_build_header(1, 65535);\n"
     "  let mut i: int = 0;\n"
     "  while i < len(rec) { push(file, rec[i]); i = i + 1; }\n"
     "  let r = pcap_next(file, 24, hdr);\n"
     "  println(r.ts_sec);\n"
     "  println(r.ts_usec);\n"
     "  println(r.incl_len);\n"
     "  println(r.orig_len);\n"
     "  let p = pcap_payload(file, r);\n"
     "  println(p[0]);\n"
     "  println(p[1]);\n"
     "  println(p[2]);\n}\n",
     "192.168.1.10\n0.0.0.0\n255.255.255.255\n10.0.0.1\n?\nraw\nloop\nunknown\ntrue\n100\n113\n19\n5\n6\n3\n3\n9\n8\n7\n"),
]

# Decoders report errors as values (ok: bool / -1 codes), never fail().
FAIL_CASES = []

MODES = (("hosted", []), ("python", ["--python"]))


def run(args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'} {name} {detail}")
    return ok


def main():
    failures = []
    demo = os.path.join(ROOT, "examples", "pcap_demo.fg")
    outs = {}
    for mode, prefix in MODES:
        r = run([sys.executable, os.path.join(ROOT, "forge.py")] + prefix +
                ["run", demo], ROOT)
        outs[mode] = r.stdout
        if not check(f"pcap demo ({mode})",
                     r.returncode == 0 and r.stdout == DEMO_EXPECTED,
                     f"(rc={r.returncode} out={r.stdout!r} "
                     f"err={r.stderr[:200]!r})"):
            failures.append(f"pcap demo ({mode})")
    if not check("pcap demo parity hosted == python",
                 outs["hosted"] == outs["python"]):
        failures.append("pcap demo parity")
    for name, prog, expected in OK_CASES:
        for mode, prefix in MODES:
            with tempfile.NamedTemporaryFile("w", suffix=".fg",
                                            delete=False, dir=ROOT) as f:
                f.write(prog)
                path = f.name
            try:
                r = run([sys.executable, os.path.join(ROOT, "forge.py")] +
                        prefix + ["run", path], ROOT)
                ok = r.returncode == 0 and r.stdout == expected
                if not check(f"{name} ({mode})", ok,
                             f"(rc={r.returncode} out={r.stdout!r} "
                             f"err={r.stderr[:200]!r})"):
                    failures.append(f"{name} ({mode})")
            finally:
                os.unlink(path)
    for name, prog in FAIL_CASES:
        for mode, prefix in MODES:
            with tempfile.NamedTemporaryFile("w", suffix=".fg",
                                            delete=False, dir=ROOT) as f:
                f.write(prog)
                path = f.name
            try:
                r = run([sys.executable, os.path.join(ROOT, "forge.py")] +
                        prefix + ["run", path], ROOT)
                ok = r.returncode != 0
                if not check(f"{name} ({mode})", ok,
                             f"(rc={r.returncode} out={r.stdout!r} "
                             f"err={r.stderr[:200]!r})"):
                    failures.append(f"{name} ({mode})")
            finally:
                os.unlink(path)
    # fmt idempotent on both new files.
    for rel in ("forge_lang/stdlib/pcap.fg",
                "examples/pcap_demo.fg"):
        p = os.path.join(ROOT, rel)
        rf = run([sys.executable, os.path.join(ROOT, "forge.py"),
                  "fmt", p], ROOT)
        if not check(f"fmt runs ({rel})", rf.returncode == 0,
                     rf.stderr.strip()):
            failures.append(f"fmt runs ({rel})")
            continue
        rf2 = run([sys.executable, os.path.join(ROOT, "forge.py"),
                   "fmt", "--check", p], ROOT)
        if not check(f"fmt idempotent ({rel})", rf2.returncode == 0,
                     rf2.stderr.strip()):
            failures.append(f"fmt idempotent ({rel})")
    # ASan: the demo runs clean.
    with tempfile.TemporaryDirectory() as td:
        c_path = os.path.join(td, "pcap.c")
        bin_path = os.path.join(td, "pcap_asan")
        r = run([sys.executable, os.path.join(ROOT, "forge.py"), "emit",
                 demo], ROOT)
        with open(c_path, "w") as f:
            f.write(r.stdout)
        cc = run(["cc", "-g", "-fsanitize=address", "-o", bin_path, c_path,
                  "-lssl", "-lcrypto", "-lm"], ROOT)
        if cc.returncode != 0:
            check("ASan build", False, f"(cc err={cc.stderr[:300]!r})")
            failures.append("ASan build")
        else:
            r = run([bin_path], ROOT)
            ok = (r.returncode == 0 and r.stdout == DEMO_EXPECTED
                  and "ERROR" not in r.stderr)
            if not check("ASan run clean", ok,
                         f"(rc={r.returncode} out={r.stdout!r} "
                         f"err={r.stderr[:300]!r})"):
                failures.append("ASan run")
    if failures:
        print(f"FAILURES: {len(failures)}: {failures}")
        return 1
    total = (2 + 1 + len(OK_CASES) * 2 + len(FAIL_CASES) * 2 + 4 + 1)
    print(f"ALL PASS ({total} checks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
