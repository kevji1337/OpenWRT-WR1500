# RFC 3492 Punycode / IDNA domain normalizer for POSIX / BusyBox awk
# Reads one domain / suffix / TLD per line, outputs lowercase ASCII/Punycode domain
# preserving an optional leading '.' for suffixes/TLDs, or prints "INVALID" on error.

BEGIN {
	BASE = 36
	TMIN = 1
	TMAX = 26
	SKEW = 38
	DAMP = 700
	INITIAL_BIAS = 72
	INITIAL_N = 128

	# Build ASCII ord table (1..255) without gawk-only extensions
	for (i = 0; i < 256; i++) {
		ch = sprintf("%c", i)
		ORD[ch] = i
	}
	for (i = 0; i < 26; i++)
		DIGIT[i] = sprintf("%c", 97 + i)
	for (i = 0; i < 10; i++)
		DIGIT[26 + i] = sprintf("%c", 48 + i)
}

function adapt(delta, numpoints, firsttime,    k) {
	delta = firsttime ? int(delta / DAMP) : int(delta / 2)
	delta += int(delta / numpoints)
	for (k = 0; delta > int(((BASE - TMIN) * TMAX) / 2); k += BASE)
		delta = int(delta / (BASE - TMIN))
	return k + int(((BASE - TMIN + 1) * delta) / (delta + SKEW))
}

function encode_digit(d) {
	return DIGIT[d]
}

function decode_utf8_label(lbl, cps,    len, i, b1, b2, b3, b4, cp, ncp, low) {
	len = length(lbl)
	ncp = 0
	i = 1
	while (i <= len) {
		b1 = ORD[substr(lbl, i, 1)]
		if (b1 < 128) {
			# Uppercase ASCII -> lowercase per IDNA case-folding
			if (b1 >= 65 && b1 <= 90)
				b1 += 32
			ncp++
			cps[ncp] = b1
			i += 1
		} else if (b1 >= 194 && b1 <= 223) {
			if (i + 1 > len) return -1
			b2 = ORD[substr(lbl, i + 1, 1)]
			if (b2 < 128 || b2 > 191) return -1
			cp = (b1 - 192) * 64 + (b2 - 128)
			# Cyrillic uppercase U+0410..U+042F -> lowercase +32; U+0401 (Yo) -> U+0451
			if (cp >= 1040 && cp <= 1071) cp += 32
			else if (cp == 1025) cp = 1105
			else if (cp == 1030) cp = 1110 # Cyrillic I (Belarusian) -> i
			else if (cp == 1038) cp = 1118 # Belarusian Short U -> u
			ncp++
			cps[ncp] = cp
			i += 2
		} else if (b1 >= 224 && b1 <= 239) {
			if (i + 2 > len) return -1
			b2 = ORD[substr(lbl, i + 1, 1)]
			b3 = ORD[substr(lbl, i + 2, 1)]
			if (b2 < 128 || b2 > 191 || b3 < 128 || b3 > 191) return -1
			cp = (b1 - 224) * 4096 + (b2 - 128) * 64 + (b3 - 128)
			if (cp < 2048 || (cp >= 55296 && cp <= 57343)) return -1
			ncp++
			cps[ncp] = cp
			i += 3
		} else if (b1 >= 240 && b1 <= 244) {
			if (i + 3 > len) return -1
			b2 = ORD[substr(lbl, i + 1, 1)]
			b3 = ORD[substr(lbl, i + 2, 1)]
			b4 = ORD[substr(lbl, i + 3, 1)]
			if (b2 < 128 || b2 > 191 || b3 < 128 || b3 > 191 || b4 < 128 || b4 > 191) return -1
			cp = (b1 - 240) * 262144 + (b2 - 128) * 4096 + (b3 - 128) * 64 + (b4 - 128)
			if (cp < 65536 || cp > 1114111) return -1
			ncp++
			cps[ncp] = cp
			i += 4
		} else {
			return -1
		}
	}
	return ncp
}

function valid_ascii_label(s) {
	if (length(s) < 1 || length(s) > 63) return 0
	if (s !~ /^[a-z0-9]([a-z0-9-]*[a-z0-9])?$/) return 0
	return 1
}

function encode_label(lbl,    cps, ncp, has_non_ascii, out, b, n, delta, bias, h, m, i, q, k, t) {
	ncp = decode_utf8_label(lbl, cps)
	if (ncp <= 0) return ""
	has_non_ascii = 0
	out = ""
	for (i = 1; i <= ncp; i++) {
		if (cps[i] < 128) {
			out = out sprintf("%c", cps[i])
		} else {
			has_non_ascii = 1
		}
	}
	if (!has_non_ascii) {
		return valid_ascii_label(out) ? out : ""
	}
	b = length(out)
	h = b
	if (b > 0)
		out = out "-"
	n = INITIAL_N
	delta = 0
	bias = INITIAL_BIAS
	while (h < ncp) {
		m = 2147483647
		for (i = 1; i <= ncp; i++) {
			if (cps[i] >= n && cps[i] < m)
				m = cps[i]
		}
		delta += (m - n) * (h + 1)
		n = m
		for (i = 1; i <= ncp; i++) {
			if (cps[i] < n) {
				delta++
			} else if (cps[i] == n) {
				q = delta
				for (k = BASE; ; k += BASE) {
					if (k <= bias) t = TMIN
					else if (k >= bias + TMAX) t = TMAX
					else t = k - bias
					if (q < t) break
					out = out encode_digit(t + ((q - t) % (BASE - t)))
					q = int((q - t) / (BASE - t))
				}
				out = out encode_digit(q)
				bias = adapt(delta, h + 1, (h == b))
				delta = 0
				h++
			}
		}
		delta++
		n++
	}
	out = "xn--" out
	return valid_ascii_label(out) ? out : ""
}

{
	s = $0
	gsub(/^[[:space:]]+|[[:space:]]+$/, "", s)
	sub(/^\*\./, ".", s)
	lead = ""
	if (substr(s, 1, 1) == ".") {
		lead = "."
		s = substr(s, 2)
	}
	sub(/\.$/, "", s)
	if (s == "" || length(s) > 253 || s ~ /\.\./) {
		print "INVALID"
		next
	}
	nparts = split(s, parts, ".")
	res = ""
	ok = 1
	for (p = 1; p <= nparts; p++) {
		enc = encode_label(parts[p])
		if (enc == "") {
			ok = 0
			break
		}
		res = (p == 1) ? enc : (res "." enc)
	}
	if (!ok || length(res) > 253)
		print "INVALID"
	else
		print lead res
}
