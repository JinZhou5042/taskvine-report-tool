/* Small functions on text that every line goes through. */

#ifndef VINE_REPORT_TEXT_H
#define VINE_REPORT_TEXT_H

#include <stdint.h>
#include <string.h>

/* Up to 8 letters as one number, with nothing read at or after end */
static inline uint64_t first_letters(const char *p, int64_t n, const char *end)
{
	uint64_t v = 0;
	if (end - p >= 8) memcpy(&v, p, 8);
	else for (int64_t i = 0; i < end - p; i++) ((char *)&v)[i] = p[i];
	uint64_t mask = 0;
	static const unsigned char ones[16] = {255, 255, 255, 255, 255, 255, 255, 255};
	memcpy(&mask, ones + 8 - (n < 8 ? n : 8), 8);
	return v & mask;
}

static inline int is_digit(char c) { return c >= '0' && c <= '9'; }
static inline int is_blank(char c) { return c == ' ' || (c >= '\t' && c <= '\r'); }
static inline int is_name(char c)
{
	return is_digit(c) || (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || c == '_' || c == '-' || c == '.';
}

/* memcmp() == 0 for the short texts here, where the call would take longer than the work */
static inline int equal(const char *a, const char *b, int64_t n)
{
	uint64_t x, y, u, v;
	if (n >= 8) {
		for (int64_t i = 0; i + 8 < n; i += 8) {
			memcpy(&x, a + i, 8); memcpy(&y, b + i, 8);
			if (x != y) return 0;
		}
		memcpy(&x, a + n - 8, 8); memcpy(&y, b + n - 8, 8);
		return x == y;
	}
	if (n >= 4) {
		uint32_t p, q, r, s;
		memcpy(&p, a, 4); memcpy(&q, b, 4); memcpy(&r, a + n - 4, 4); memcpy(&s, b + n - 4, 4);
		return p == q && r == s;
	}
	u = v = 0;
	for (int64_t i = 0; i < n; i++) { u = u << 8 | (unsigned char)a[i]; v = v << 8 | (unsigned char)b[i]; }
	return u == v;
}

/* Looking at 8 characters at once needs a machine where the first one is the lowest byte */
#if defined(__GNUC__) && defined(__BYTE_ORDER__) && __BYTE_ORDER__ == __ORDER_LITTLE_ENDIAN__
#define EIGHT 1
#endif
#define ALL(c) (0x0101010101010101ull * (unsigned char)(c))

/* The first of a character that is mostly near, or the end */
static inline const char *next_char(const char *p, const char *end, char c)
{
#ifdef EIGHT
	for (const char *far = p + 64; end - p >= 8 && p < far; p += 8) {
		uint64_t v;
		memcpy(&v, p, 8);
		v ^= ALL(c);
		if ((v = (v - ALL(1)) & ~v & ALL(0x80))) return p + (__builtin_ctzll(v) >> 3);
	}
#endif
	if (end - p >= 8) { p = memchr(p, c, end - p); return p ? p : end; }
	while (p < end && *p != c) p++;
	return p;
}

static inline uint64_t hash_text(const char *p, int64_t n, uint64_t h)
{
	h ^= 1469598103934665603ull + (uint64_t)n;
	for (; n >= 8; p += 8, n -= 8) {
		uint64_t v;
		memcpy(&v, p, 8);
		h = (h ^ v) * 0x9E3779B97F4A7C15ull;
		h ^= h >> 32;
	}
	for (; n > 0; p++, n--) h = (h ^ (unsigned char)*p) * 1099511628211ull;
	h ^= h >> 29;
	return h * 0xBF58476D1CE4E5B9ull;
}

/* How many there are */
static inline int64_t newlines(const char *p, const char *end)
{
	int64_t n = 0;
	/* A sum of bytes that stays below 256, which compilers do with 16 or more at a time */
	while (end - p >= 240) {
		unsigned char some = 0;
		for (int i = 0; i < 240; i++) some += p[i] == '\n';
		n += some;
		p += 240;
	}
	for (; p < end; p++) n += *p == '\n';
	return n;
}

#endif
