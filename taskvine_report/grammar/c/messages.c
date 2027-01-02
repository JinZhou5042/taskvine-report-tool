/* What belongs to one message, and what its rule stores. */

#include <math.h>

#include "scan.h"
#include "text.h"

/* Something is wrong with the message that began at this line */
static void note_broken(Scan *s, int64_t line, int64_t what)
{
	int64_t row[2] = {line, what};
	if (s->broken_count++ < MAX_KEPT) append(s, &s->broken, row, sizeof(row));
}

/* Lines that no rule explains.  When a rule begins with the same word, which is the last argument, the form of its
 * message may have changed. */
static void note_unknown(Scan *s, int64_t line, const char *p, int64_t length, int64_t lines, int same_word)
{
	s->unknown_lines += lines;
	if (same_word >= 0) s->suspects[same_word]++;
	if (s->unknown.size < MAX_KEPT * 24 || (same_word >= 0 && s->suspects[same_word] <= MAX_KEPT_OF_A_WORD)) {
		int64_t row[3] = {line, p - s->file_start, length}, rule = same_word;
		append(s, &s->unknown, row, sizeof(row));
		append(s, &s->alike, &rule, 8);
	}
}

/* ---- the rule of a message ---- */

static int is_blank_cell(Cell cell, char type)
{
	if (type == 'f') return isnan(cell.f);
	return cell.i == (type == 'i' || type == 'l' ? NO_INT : -1);
}

/* Puts the fields of a message into a row, and tells whether another value stood there already */
static int store_fields(Scan *s, const Rule *r, const Text *value, int64_t line, Cell *row)
{
	const char *type = s->kind[r->kind].type;
	int changed = 0;
	for (int f = 0; f < r->fields; f++) {
		int c = r->column[f];
		if (c < 0) continue;
		Text v = value[f];
		Cell old = row[c];
		switch (r->type[f]) {
		case 'i': row[c].i = s->cell[f].i; break;
		case 'f': row[c].f = s->cell[f].f; break;
		case 'w': row[c].i = find_session(s, v, line, r->opens == OPENS_WORKER); break;
		default: if (v.n > s->text_limit) v.n = s->text_limit; row[c].i = intern(s, v);
		}
		changed += old.i != row[c].i && !is_blank_cell(old, type[c]);
	}
	return changed;
}

/* Does what the rule of a message says.  The message is a row of its own, or a part of the open block, or it opens
 * one. */
static void store_message(Scan *s, int number, const Text *value, int64_t line, int32_t worker)
{
	const Rule *r = &s->rule[number];
	const Kind *k = &s->kind[r->kind];
	Block *b = open_block(s);
	s->rule_lines[number]++;
	/* No part of the open block, so that has lost its end.  What the layers below say in between closes nothing. */
	if (b && r->into == NO_BLOCK && b->subsystem == s->subsystem) {
		note_broken(s, b->row[LINE].i, NO_END);
		close_block(s, b);
		b = NULL;
	}
	if (r->into >= 0) {
		int changed = store_fields(s, r, value, line, b->row);
		while (changed--) note_broken(s, b->row[LINE].i, TWO_VALUES);
		if (r->closes) close_block(s, b);
		return;
	}
	Cell row[MAX_COLUMNS];
	memcpy(row, k->blank, k->columns * sizeof(Cell));
	row[LINE].i = line;
	row[TIME].i = s->time;
	row[PROCESS].i = s->process;
	row[SESSION].i = worker;
	if (r->into == ANY_BLOCK) row[PARENT].i = b->row[LINE].i;
	store_fields(s, r, value, line, row);
	if (r->opens == OPENS_BLOCK) {
		if (r->into == NO_BLOCK) close_block(s, b);
		if (!(b = add_block(s))) return;
		*b = (Block){.process = s->process, .subsystem = s->subsystem, .kind = r->kind, .stored = r->stored, .raw_rule = -1};
		memcpy(b->row, row, k->columns * sizeof(Cell));
	} else if (r->stored) add_row(s, &s->kind[r->kind], row);
	if (r->closes) close_block(s, open_block(s));
}

/* ---- messages to a worker ---- */

/* The message that begins at p goes on until the next line with a header.  Returns the start of that line. */
const char *end_of_message(Scan *s, const char *p, int64_t *lines)
{
	for (;;) {
		const char *q = memchr(p, '\n', s->file_end - p);
		++*lines;
		if (!q) return s->file_end;
		p = q + 1;
		if (p >= s->file_end) return s->file_end;
		if (read_next_header(s, p)) return p;
		if (is_digit(*p)) s->looks_like_header = 1;
	}
}

static const char *without_newline(const char *next) { return next[-1] == '\n' ? next - 1 : next; }

/* The end of the message when its raw text at p goes on over lines with a time stamp.  That is so when the next
 * part of the message or its end stands right behind the text.  Else the result is NULL, and no line after it
 * belongs to it. */
static const char *end_of_raw_text(
	Scan *s, const char *start, const char *p, int64_t length, const char *next, int64_t *lines, int32_t worker)
{
	Text value[MAX_FIELDS];
	int64_t more = 0;
	const char *stop = p;
	while (length > stop - p && stop - start < s->message_limit && next < s->file_end) {
		next = end_of_message(s, next, &more);
		stop = without_newline(next);
	}
	if (length > stop - p) return NULL;
	const char *at = p + length;
	if (at < stop) {
		if (*at == '\n') at++;
		const char *q = memchr(at, '\n', stop - at);
		if (find_rule(s, TX, (Text){at, (q ? q : stop) - at}, value, worker) < 0) return NULL;
	}
	*lines += more;
	return next;
}

/* The length of the raw text that follows a line like "cmd 22" */
static int64_t raw_length(Text text)
{
	const char *blank = memchr(text.p, ' ', text.n);
	Text digits = {blank + 1, text.p + text.n - blank - 1};
	int64_t length = is_integer(digits) ? to_integer(digits) : 0;
	return length < 0 ? 0 : length;
}

static Text at_most(const char *p, int64_t length, int64_t limit) { return (Text){p, length < limit ? length : limit}; }

/* Lines of one message to a worker.  Raw text inside may look like anything, so its length counts. */
static const char *read_sent(
	Scan *s, const char *start, const char *p, const char *next, int64_t line, int64_t *lines, int32_t worker)
{
	Text value[MAX_FIELDS];
	for (int64_t first = line;;) {
		const char *stop = without_newline(next);
		if (p > stop) return next;
		const char *q = memchr(p, '\n', stop - p);
		if (!q) q = stop;
		Text text = {p, q - p};
		int number = find_rule(s, TX, text, value, worker);
		if (number < 0) {
			note_unknown(s, line++, p, q - p, 1, rule_with_word(s, TX, text));
			p = q + 1;
			continue;
		}
		store_message(s, number, value, line, worker);
		p = q + 1;
		line++;
		int column = s->rule[number].follows;
		if (column == NO_RAW_TEXT || s->failed) continue;

		int64_t length = raw_length(text);
		const char *far = NULL;		/* the end of the message when the text goes on over lines with a time stamp */
		if (p > stop) {			/* the text is a message of its own, or it begins with something like a time stamp */
			if (length && line - first > 1) far = end_of_raw_text(s, start, p, length, next, lines, worker);
			if (!far) {
				Block *b = open_block(s);
				if (column >= 0) { b->raw_rule = number; b->raw_column = column; b->raw_length = length; }
				continue;
			}
		} else if (length > stop - p) {
			far = end_of_raw_text(s, start, p, length, next, lines, worker);
			if (!far) {		/* the message was cut, or the length is wrong */
				note_broken(s, line - 1, WRONG_LENGTH);
				length = stop - p;
			}
		}
		if (far) {
			next = far;
			stop = without_newline(next);
		}
		if (column >= 0) open_block(s)->row[column].i = intern(s, at_most(p, length, s->raw_limit));
		int64_t count = newlines(p, p + length);
		s->rule_lines[number] += count;
		p += length;
		line += count;
		if (p >= stop) {		/* nothing after the text, its last line is part of it */
			s->rule_lines[number]++;
			return next;
		}
		if (*p == '\n') { s->rule_lines[number]++; p++; line++; }
	}
}

/* ---- any message ---- */

static Text without_blanks_in_front(Text text)
{
	while (text.n && *text.p == ' ') { text.p++; text.n--; }
	return text;
}

/* The place of a message that is not from or to a worker.  It is ABOUT one when it begins with "HOST (ADDRESS) ". */
static Place find_place(const Header *h, Text text)
{
	text = without_blanks_in_front(text);
	const char *q = text.p, *stop = text.p + text.n;
	while (q < stop && !is_blank(*q) && *q != '(') q++;
	if (q > text.p && stop - q > 4 && q[0] == ' ' && q[1] == '(') {
		const char *a = q + 2;
		for (q = a; q < stop && !is_blank(*q) && *q != '(' && *q != ')'; q++);
		Text address = {a, q - a};
		if (q + 1 < stop && *q == ')' && q[1] == ' ' && is_address(address)) {
			return (Place){ABOUT, {q + 2, stop - q - 2}, address};
		}
	}
	return (Place){h->is_dns ? DNS : PLAIN, text, {NULL, 0}};
}

/* The first rule that explains the message.  The text with the worker is tried when the one behind it has no rule. */
static int find_rule_and_place(Scan *s, const Header *h, Text text, Place *place, Text *value)
{
	*place = find_place(h, text);
	int number = find_rule(s, place->where, place->text, value, -1);
	if (number < 0 && place->where == ABOUT) {
		Text all = without_blanks_in_front(text);
		int plain = h->is_dns ? DNS : PLAIN;
		number = find_rule(s, plain, all, value, -1);
		if (number >= 0) place->address.n = 0;
		else if (rule_with_word(s, ABOUT, place->text) < 0) *place = (Place){plain, all, {NULL, 0}};
	}
	return number;
}

/* Whether the message is one from or to a worker, which begins with "rx from HOST (ADDRESS): " or "tx to HOST
 * (ADDRESS): ". Gives RX or TX, with the text behind it, or -1. */
static int read_worker(Text text, Text *address, Text *rest)
{
	int to_worker = text.n > 6 && !memcmp(text.p, "tx to ", 6);
	if (!to_worker && !(text.n > 8 && !memcmp(text.p, "rx from ", 8))) return -1;
	const char *stop = text.p + text.n, *q = next_char(text.p + (to_worker ? 6 : 8), stop, '(');
	if (q < stop && memchr(text.p, '\n', q - text.p)) return -1;
	const char *a = q + 1;
	if (q >= stop || *q != '(') return -1;
	for (q = a; q < stop && !is_blank(*q) && *q != '(' && *q != ')'; q++);
	if (q == a || q + 1 >= stop || *q != ')' || q[1] != ':' || (q + 2 != stop && q[2] != ' ')) return -1;
	*address = (Text){a, q - a};
	q += q + 2 == stop ? 2 : 3;
	*rest = (Text){q, stop - q};
	return to_worker ? TX : RX;
}

/* The raw text that the open block waits for, which came as a message of its own.  Gives 0 when this message is
 * another one. The end of the text can be missing, since blanks at the end of a message are not written.  Then it
 * must not look like a message.  It is never longer, so the lines after it are something else. */
static int read_awaited_text(
	Scan *s, const Header *h, Block *b, Text text, int is_talk, int64_t line, int64_t lines)
{
	Text value[MAX_FIELDS];
	Place place;
	int number = b->raw_rule;
	int64_t mine = lines;
	b->raw_rule = -1;
	if (text.n != b->raw_length && (is_talk || find_rule_and_place(s, h, text, &place, value) >= 0)) {
		note_broken(s, b->row[LINE].i, WRONG_LENGTH);
		return 0;
	}
	if (text.n > b->raw_length) {
		if (text.p[b->raw_length] == '\n') {
			const char *q = text.p + b->raw_length + 1;
			mine = newlines(text.p, q);
			note_unknown(s, line + mine, q, text.p + text.n - q, lines - mine, -1);
			text.n = b->raw_length;
		} else note_broken(s, b->row[LINE].i, WRONG_LENGTH);
	}
	b->row[b->raw_column].i = intern(s, at_most(text.p, text.n, s->raw_limit));
	s->rule_lines[number] += mine;
	return 1;
}

static void enter_message(Scan *s, const Header *h, const char *p, int64_t line)
{
	set_time(s, p, line);
	s->process = h->process;
	s->subsystem = h->subsystem;
	note_process(s, (Process){s->process, line, s->time, line, s->time});
}

/* Reads the message at p, which goes on until next.  Returns where the next one begins, and lines says how many it
 * had.  That is more than the caller knew when raw text goes on over lines with a time stamp. */
const char *read_message(Scan *s, const Header *h, const char *p, const char *next, int64_t line, int64_t *lines)
{
	Text value[MAX_FIELDS], address, rest;
	const char *stop = without_newline(next);
	Text text = {h->text, stop - h->text};
	int with_worker = read_worker(text, &address, &rest), is_talk = with_worker >= 0;
	enter_message(s, h, p, line);
	Block *b = open_block(s);
	int is_awaited = b && b->raw_rule >= 0 && b->subsystem == s->subsystem;
	if (is_awaited && read_awaited_text(s, h, b, text, is_talk, line, *lines)) return next;
	int32_t worker = is_talk ? find_session(s, address, line, 0) : -1;
	if (with_worker == TX) return read_sent(s, p, rest.p, next, line, lines, worker);

	Place place = {RX, is_talk ? rest : text, {NULL, 0}};
	int64_t mine = *lines;
	int number = is_talk ? find_rule(s, RX, place.text, value, -1) : find_rule_and_place(s, h, text, &place, value);
	if (number < 0 && *lines > 1) {		/* its first line alone */
		const char *q = memchr(text.p, '\n', text.n);
		text.n = q - text.p;
		if (is_talk) place.text.n = q - rest.p;
		number = is_talk ? find_rule(s, RX, place.text, value, -1) : find_rule_and_place(s, h, text, &place, value);
		mine = 1;
		if (number >= 0) note_unknown(s, line + 1, q + 1, stop - q - 1, *lines - 1, -1);
	}
	if (number < 0) {
		note_unknown(s, line, p, stop - p, *lines, rule_with_word(s, place.where, place.text));
		return next;
	}
	store_message(s, number, value, line, place.address.n ? find_session(s, place.address, line, 0) : worker);
	s->rule_lines[number] += mine - 1;
	return next;
}
