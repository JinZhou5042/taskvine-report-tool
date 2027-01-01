/* The header of a message, which has the time, the process and the subsystem. */

#include "scan.h"
#include "text.h"

/* Days since 1970 */
static int64_t day_number(int64_t year, int64_t month, int64_t day)
{
	year -= month <= 2;
	int64_t era = year / 400, of_era = year - era * 400;
	int64_t of_year = (153 * (month + (month > 2 ? -3 : 9)) + 2) / 5 + day - 1;
	return era * 146097 + of_era * 365 + of_era / 4 - of_era / 100 + of_year - 719468;
}

static int two_digits(const char *p) { return (p[0] - '0') * 10 + p[1] - '0'; }

/* Whether "2026/02/23 10:49:01.09 " stands here, with a time that can be */
static int is_time_stamp(const char *p)
{
	/* 8 bytes at once.  With the shape taken off, a digit is at most 9 and all else is 0 */
	static const char shape[] = "0000/00/00 00:00:00.00 ", most[] = "vvvv\177vv\177vv\177vv\177vv\177vv\177vv\177";
	uint64_t bad = 0;
	for (int i = 0; i < 24; i += 8) {
		uint64_t text, form, room;
		int at = i < 16 ? i : STAMP - 8;
		memcpy(&text, p + at, 8); memcpy(&form, shape + at, 8); memcpy(&room, most + at, 8);
		text ^= form;
		bad |= text | (text + room);
	}
	if (bad & 0x8080808080808080ull) return 0;
	int month = two_digits(p + 5), day = two_digits(p + 8);
	if (month < 1 || month > 12 || day < 1 || day > 31) return 0;
	return two_digits(p + 11) <= 23 && two_digits(p + 14) <= 59 && two_digits(p + 17) <= 60;
}

/* The header of "2026/02/23 10:49:01.09 vine_manager[2624410]vine: ", which has "<child:12> " behind the process when
 * Parrot writes it.  The name of the program is the last part of a path, so it has no slash. */
static int read_header(const char *p, const char *end, Header *h)
{
	if (end - p < STAMP || !is_time_stamp(p)) return 0;
	const char *name = p + STAMP;
	for (const char *q = name; q < end && (q = memchr(q, '[', end - q)); q++) {
		if (memchr(name, '/', q - name)) return 0;
		const char *r = q + 1;
		int process = 0;
		while (r < end && is_digit(*r) && r - q <= 9) process = process * 10 + (*r++ - '0');
		if (r == q + 1 || r >= end || *r != ']') continue;
		r++;
		if (end - r > 7 && !memcmp(r, "<child:", 7)) {
			const char *c = r + 7;
			while (c < end && is_digit(*c)) c++;
			if (c == r + 7 || c >= end || *c != '>') continue;
			r = c + 1;
			if (r < end && *r == ' ') r++;
		}
		const char *flag = r;
		while (r < end && is_name(*r)) r++;
		if (r == flag || r >= end || *r != ':' || (r + 1 < end && r[1] != ' ')) continue;
		h->process = process;
		h->subsystem = first_letters(flag, r - flag, end);
		h->is_dns = r - flag == 3 && !memcmp(flag, "dns", 3);
		h->text = r + 1 < end ? r + 2 : r + 1;
		return 1;
	}
	return 0;
}

/* Reads the header of the line at p, whose end need not be known, into s->header.  Gives 0 when it has none.  Most
 * headers differ from the one before in the time alone. */
int read_next_header(Scan *s, const char *p)
{
	if (p >= s->file_end || !is_digit(*p)) return 0;
	size_t n = s->header_size;
	if (n && (size_t)(s->file_end - p) >= n && equal(p + STAMP, s->header_text + STAMP, n - STAMP)) {
		if (!equal(p, s->header_text, STAMP)) {
			if (!is_time_stamp(p)) return 0;
			memcpy(s->header_text, p, STAMP);
		}
		s->header.text = p + n;
		s->header_at = p;
		return 1;
	}
	const char *q = memchr(p, '\n', s->file_end - p);
	Header h;
	if (!read_header(p, q ? q : s->file_end, &h)) return 0;
	s->header = h;
	s->header_at = p;
	n = h.text - p;
	s->header_size = 0;
	if (n <= sizeof(s->header_text) && h.text[-1] == ' ') {
		memcpy(s->header_text, p, n);
		s->header_size = n;
	}
	return 1;
}

/* The clock goes from last_time to time.  When a line has a wrong time and the next one a right one, both steps are
 * written down.  So a step ahead waits in rise, and it counts when the clock falls back to the time before it. */
static void check_clock(Scan *s, int64_t line)
{
	int64_t step = s->time - s->last_time, row[3] = {line, s->last_time, s->time};
	if (s->fallen && s->last_time >= s->fall) s->fallen = 0;
	if (step < -JUMP_BACK) {
		int64_t ask[3] = {-1, s->time, 0};
		if (s->no_step_yet) append(s, &s->jumps, ask, sizeof(ask));		/* add_part() knows the rise before this part */
		if (s->risen && s->time >= s->rise[1] - JUMP_BACK) append(s, &s->jumps, s->rise, sizeof(row));
		append(s, &s->jumps, row, sizeof(row));
		s->risen = s->no_step_yet = 0;
		s->fallen = 1;
		s->fall = s->last_time;
	} else if (step > JUMP_AHEAD || (step >= JUMP_BACK && s->fallen && s->time >= s->fall - JUMP_BACK)) {
		append(s, &s->jumps, row, sizeof(row));
		s->risen = s->fallen = s->no_step_yet = 0;
	} else if (step >= JUMP_BACK) {
		memcpy(s->rise, row, sizeof(row));
		s->risen = 1;
		s->no_step_yet = 0;
	} else if (step < 0) s->time = s->last_time;		/* lines of two processes may be out of order by a moment */
}

/* Reads the time of a message, when it is not the one of the message before */
void set_time(Scan *s, const char *p, int64_t line)
{
	if (s->timed && equal(s->stamp, p, STAMP)) return;
	memcpy(s->stamp, p, STAMP);
	if (memcmp(s->day, p, 10)) {
		memcpy(s->day, p, 10);
		s->day_start = day_number(two_digits(p) * 100 + two_digits(p + 2), two_digits(p + 5), two_digits(p + 8)) * 86400;
	}
	int64_t second = s->day_start + two_digits(p + 11) * 3600 + two_digits(p + 14) * 60 + two_digits(p + 17);
	s->time = second * 1000000 + two_digits(p + 20) * 10000;
	if (s->timed) check_clock(s, line);
	s->timed = 1;
	s->last_time = s->time;
}

/* Every process of the log with its first and its last line */
void note_process(Scan *s, Process seen)
{
	int32_t *at = &s->process_at[seen.number & (PROCESSES - 1)];
	Process *all = (Process *)s->processes.data;
	int32_t n = *at;
	if (!n || all[n - 1].number != seen.number) {		/* new, or its place was taken by another one */
		int32_t count = (int32_t)(s->processes.size / sizeof(Process));
		for (n = n ? count : 0; n && all[n - 1].number != seen.number; n--);
		if (!n) {
			if (!append(s, &s->processes, &seen, sizeof(seen))) return;
			all = (Process *)s->processes.data;
			n = count + 1;
		}
		*at = n;
	}
	all[n - 1].last_line = seen.last_line;
	all[n - 1].last_time = seen.last_time;
}
