/* Finds the rule of messages.py that explains a text. */

#include "scan.h"
#include "text.h"

int is_integer(Text t)
{
	if (t.n && *t.p == '-') { t.p++; t.n--; }
	if (t.n < 1 || t.n > 18) return 0;
	for (int64_t i = 0; i < t.n; i++) if (!is_digit(t.p[i])) return 0;
	return 1;
}

static int is_decimal(Text t)
{
	int64_t i = t.n && *t.p == '-', whole = i;
	while (i < t.n && is_digit(t.p[i])) i++;
	if (i == whole || i - whole > 18) return 0;
	if (i == t.n) return 1;
	if (t.p[i++] != '.') return 0;
	int64_t part = i;
	while (i < t.n && is_digit(t.p[i])) i++;
	return i == t.n && i - part <= 18;
}

static int is_word(Text t)
{
#ifdef EIGHT
	if (t.n >= 8) {			/* mostly no character is below 33 */
		uint64_t low = 0, v;
		for (int64_t i = 0; i < t.n; i += 8) {
			memcpy(&v, t.p + (i + 8 < t.n ? i : t.n - 8), 8);
			low |= (v - ALL(33)) & ~v;
		}
		if (!(low & ALL(0x80))) return 1;
	}
#endif
	for (int64_t i = 0; i < t.n; i++) if (is_blank(t.p[i])) return 0;
	return t.n > 0;
}

int is_address(Text t)
{
	int64_t i = t.n;
	while (i > 0 && is_digit(t.p[i - 1])) i--;
	if (i == t.n || i < 2 || t.p[i - 1] != ':') return 0;
	for (int64_t j = 0; j < i; j++) if (is_blank(t.p[j]) || t.p[j] == '(' || t.p[j] == ')') return 0;
	return 1;
}

int64_t to_integer(Text t)
{
	int negative = *t.p == '-';
	int64_t v = 0;
	for (int64_t i = negative; i < t.n; i++) v = v * 10 + (t.p[i] - '0');
	return negative ? -v : v;
}

static const double tens[] = {1, 1e1, 1e2, 1e3, 1e4, 1e5, 1e6, 1e7, 1e8, 1e9, 1e10, 1e11, 1e12, 1e13, 1e14, 1e15};

static double to_decimal(Text t)
{
	if (t.n <= 16) {		/* at most 15 digits, so one division gives the nearest double */
		int64_t v = 0;
		int point = -1, negative = *t.p == '-';
		for (int64_t i = negative; i < t.n; i++) {
			if (t.p[i] == '.') point = (int)(t.n - i - 1);
			else v = v * 10 + (t.p[i] - '0');
		}
		if (v < 1000000000000000ll) {
			double d = point > 0 ? v / tens[point] : (double)v;
			return negative ? -d : d;
		}
	}
	char copy[64];
	memcpy(copy, t.p, t.n);
	copy[t.n] = 0;
	return python_decimal(copy);
}

static const char *find(const char *p, const char *end, Text what)
{
	const char *last = end - what.n + 1;
	while (p < last && (p = next_char(p, last, *what.p)) < last) {
		if (equal(p, what.p, what.n)) return p;
		p++;
	}
	return NULL;
}

/* A number that begins at p, for which is_integer() or is_decimal() holds.  Gives its end, or NULL when there is
 * none. */
static inline const char *read_number(const char *p, const char *end, char type, Cell *cell)
{
	const char *q = p, *first;
	int negative = q < end && *q == '-', point = 0;
	int64_t v = 0;
	first = q += negative;
	for (; q < end && is_digit(*q); q++) if (q - first < 18) v = v * 10 + (*q - '0');
	int64_t digits = q - first;
	if (digits < 1 || digits > 18) return NULL;
	if (type == 'i') { cell->i = negative ? -v : v; return q; }
	if (q < end && *q == '.') {
		for (first = ++q; q < end && is_digit(*q); q++) if (digits + (q - first) < 18) v = v * 10 + (*q - '0');
		if (q - first > 18) return NULL;
		digits += point = (int)(q - first);
	}
	if (digits > 15) cell->f = to_decimal((Text){p, q - p});
	else cell->f = negative ? -(v / tens[point]) : v / tens[point];
	return q;
}

/* Whether the text has the form of the rule.  Then value has the text of each field, and cell its number. */
static int fits_rule(const Rule *r, Text text, Text *value, Cell *cell)
{
	if (text.n < r->text[0].n || !equal(text.p, r->text[0].p, r->text[0].n)) return 0;
	const char *p = text.p + r->text[0].n, *end = text.p + text.n;
	if (!r->fields) return p == end;
	for (int f = 0; f < r->fields; f++) {
		Text after = r->text[f + 1];
		const char *stop;
		if (r->simple[f]) {
			if (!(stop = read_number(p, end, r->type[f], &cell[f]))) return 0;
			if (f == r->fields - 1 ? end - stop != after.n : end - stop < after.n) return 0;
			if (!equal(stop, after.p, after.n)) return 0;
			value[f] = (Text){p, stop - p};
			p = stop + after.n;
			continue;
		}
		if (f == r->fields - 1) {
			stop = end - after.n;
			if (stop < p || !equal(stop, after.p, after.n)) return 0;
		} else if (!(stop = find(p, end, after))) return 0;
		Text v = {p, stop - p};
		switch (r->type[f]) {
		case 'i': if (!is_integer(v)) return 0; cell[f].i = to_integer(v); break;
		case 'f': if (!is_decimal(v)) return 0; cell[f].f = to_decimal(v); break;
		case 's': if (!is_word(v)) return 0; break;
		case 'w': if (!is_address(v)) return 0; break;
		}
		value[f] = v;
		p = stop + after.n;
	}
	return 1;
}

/* The chain of rules that begin with this word */
int bucket_of(int where, Text word) { return (int)(hash_text(word.p, word.n, where + 1) & (BUCKETS - 1)); }

static inline Text first_word(Text text)
{
	Text word = {text.p, 0};
	while (word.n < text.n && text.p[word.n] != ' ' && text.p[word.n] != '\n') word.n++;
	return word;
}

/* The first rule of a message that begins with the same word */
int rule_with_word(const Scan *s, int where, Text text)
{
	Text word = first_word(text);
	for (int n = s->first_rule[bucket_of(where, word)]; n >= 0; n = s->rule[n].next) {
		const Rule *r = &s->rule[n];
		if (r->where == where && r->word.n == word.n && !memcmp(r->word.p, word.p, word.n)) return n;
	}
	return -1;
}

/* A rule for a line of an open block needs that block, and to a worker the same worker */
static inline int may_come_now(const Rule *r, const Block *b, int where, int32_t worker)
{
	if (r->into == NO_BLOCK) return 1;
	if (!b || (r->into != ANY_BLOCK && r->into != b->kind)) return 0;
	return where != TX || b->row[SESSION].i == worker;
}

/* The first rule in the table that explains the text, or -1.  Puts its fields into value and s->cell.  The worker
 * is that of a message to one, or -1.  Messages mostly come in the same order as before, so the rule that came
 * after this one is tried first. */
int find_rule(Scan *s, int where, Text text, Text *value, int32_t worker)
{
	const Block *b = open_block(s);
	if (s->last_rule >= 0) {
		int n = s->rule_after[s->last_rule];
		const Rule *r = &s->rule[n];
		if (r->first_of_word && r->where == where && may_come_now(r, b, where, worker) && fits_rule(r, text, value, s->cell))
			return s->last_rule = n;
	}
	const Text word = first_word(text);
	for (int pass = 0; pass < 2; pass++) {
		for (int n = pass ? s->any_word[where] : s->first_rule[bucket_of(where, word)]; n >= 0; n = s->rule[n].next) {
			const Rule *r = &s->rule[n];
			if (r->where != where || (r->has_word && (r->word.n != word.n || !equal(r->word.p, word.p, word.n)))) continue;
			if (!may_come_now(r, b, where, worker) || !fits_rule(r, text, value, s->cell)) continue;
			if (s->last_rule >= 0) s->rule_after[s->last_rule] = n;
			return s->last_rule = n;
		}
	}
	return -1;
}
