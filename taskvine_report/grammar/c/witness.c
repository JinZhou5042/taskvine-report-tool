/* The second count of important lines, see witness.py.  It knows nothing of the rules, the blocks and the messages. */

#include "scan.h"
#include "text.h"

static int is_seen(const Witness *w, uint64_t head, const char *text, const char *end)
{
	if ((head ^ w->head) & w->mask || end - text < w->first.n) return 0;
	if (w->first.n > 8 && !equal(text + 8, w->first.p + 8, w->first.n - 8)) return 0;
	const char *p = text + w->first.n;
	if (w->place == AFTER_WORD) p = next_char(p, end, ' ');
	if (!w->then.n) return w->place == AT_END || p < end;
	if (end - p < w->then.n) return 0;
	return equal(w->place == AFTER_WORD ? p : end - w->then.n, w->then.p, w->then.n);
}

/* Counts the text of a line, which begins behind its header */
void count_witnesses(Scan *s, const char *text, const char *end)
{
	int where = 0;
	if (text >= end) return;
	if (*text == 'r' && end - text >= 8 && !memcmp(text, "rx from ", 8)) where = 1;
	else if (*text == 't' && end - text >= 6 && !memcmp(text, "tx to ", 6)) where = 2;
	if (where) {
		for (const char *p = text;; p++) {
			if (end - (p = next_char(p, end, ')')) <= 3) return;
			if (p[1] == ':' && p[2] == ' ') { text = p + 3; break; }
		}
	}
	int n = s->witness_of_letter[where][(unsigned char)*text];
	if (!n) return;
	const uint64_t head = first_letters(text, end - text, end);
	for (; n; n = s->witness[n - 1].next) s->witness[n - 1].lines += is_seen(&s->witness[n - 1], head, text, end);
}

/* The same for a whole line that begins like one with a time stamp, and whose header is not known to be a good
 * one.  Its text begins behind the first ": " after the process. */
void count_witnesses_of_line(Scan *s, const char *line, const char *end)
{
	const char *p = line + STAMP;
	if (end - line <= STAMP || !is_digit(*line) || line[4] != '/' || !(p = memchr(p, ']', end - p))) return;
	for (; p + 1 < end; p++) if (p[0] == ':' && p[1] == ' ') { count_witnesses(s, p + 2, end); return; }
}
