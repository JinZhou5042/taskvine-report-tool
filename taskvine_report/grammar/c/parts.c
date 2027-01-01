/* Begins a part, and adds what it has found to the whole log. */

#include <unistd.h>

#include "scan.h"
#include "text.h"

/* A reader for parts, with the rules of the whole log */
Scan *new_reader(const Scan *all)
{
	Scan *s = malloc(sizeof(Scan));
	if (!s) return NULL;
	*s = (Scan){.rule = all->rule, .rules = all->rules, .kinds = all->kinds, .witnesses = all->witnesses,
		.text_limit = all->text_limit, .raw_limit = all->raw_limit, .message_limit = all->message_limit,
		.index_step = all->index_step};
	memcpy(s->first_rule, all->first_rule, sizeof(s->first_rule));
	memcpy(s->any_word, all->any_word, sizeof(s->any_word));
	memcpy(s->witness, all->witness, sizeof(s->witness));
	memcpy(s->witness_of_letter, all->witness_of_letter, sizeof(s->witness_of_letter));
	s->kind = calloc(s->kinds, sizeof(Kind));
	s->rule_lines = calloc(s->rules, sizeof(int64_t));
	s->suspects = calloc(s->rules, sizeof(int64_t));
	s->rule_after = calloc(s->rules, sizeof(int));
	if (!s->kind || !s->rule_lines || !s->suspects || !s->rule_after) { free_scan(s); return NULL; }
	for (int i = 0; i < s->kinds; i++) {
		Kind *k = &s->kind[i];
		k->columns = all->kind[i].columns;
		memcpy(k->type, all->kind[i].type, sizeof(k->type));
		memcpy(k->width, all->kind[i].width, sizeof(k->width));
		memcpy(k->blank, all->kind[i].blank, sizeof(k->blank));
	}
	return s;
}

static void empty_table(Table *t)
{
	for (size_t i = 0; i < t->room; i++) t->slot[i].id = -1;
	t->used = 0;
}

/* Forgets the part before, and keeps its memory */
void begin_part(Scan *s, const File *f, const Part *part)
{
	Buffer *used[] = {&s->word_data, &s->word_ends, &s->word_hashes, &s->sessions, &s->session_hashes, &s->index,
		&s->unknown, &s->alike, &s->jumps, &s->processes, &s->broken, &s->word_map, &s->session_map};
	for (size_t i = 0; i < sizeof(used) / sizeof(*used); i++) used[i]->size = 0;
	for (int i = 0; i < s->kinds; i++) s->kind[i].rows = 0;
	for (int i = 0; i < s->witnesses; i++) s->witness[i].lines = 0;
	memset(s->rule_lines, 0, s->rules * sizeof(int64_t));
	memset(s->suspects, 0, s->rules * sizeof(int64_t));
	memset(s->rule_after, 0, s->rules * sizeof(int));
	memset(s->process_at, 0, sizeof(s->process_at));
	memset(s->stamp, 0, STAMP);
	empty_table(&s->words);
	empty_table(&s->addresses);
	s->word_count = s->session_count = 0;
	s->unknown_lines = s->cut_lines = s->broken_count = 0;
	s->blocks = 0;
	s->last_rule = -1;
	s->address_size = -1;
	s->risen = s->fallen = 0;
	s->no_step_yet = 1;
	s->timed = part->timed;
	s->last_time = s->time = part->last_time;
	s->lines = part->lines_before;
	use_part(s, f, part);
}

/* ---- a part and the whole log ---- */

static Text word_at(const Scan *s, int64_t word)
{
	const int64_t *ends = (const int64_t *)s->word_ends.data;
	int64_t from = word ? ends[word - 1] : 0;
	return (Text){s->word_data.data + from, ends[word] - from};
}

/* Gives the words of the part their numbers in the whole log, which word_map has then */
static void add_words(Scan *all, Scan *s)
{
	const uint64_t *hash = (const uint64_t *)s->word_hashes.data;
	for (int32_t i = 0; i < s->word_count; i++) {
#ifdef __GNUC__
		if (i + 8 < s->word_count && all->words.room)
			__builtin_prefetch(&all->words.slot[hash[i + 8] & (all->words.room - 1)]);
#endif
		int32_t id = intern_hashed(all, word_at(s, i), hash[i]);
		append(s, &s->word_map, &id, 4);
	}
}

/* The same for the connections.  One that the log knows already is the same, unless its worker said hello in this
 * part. */
static void add_sessions(Scan *all, Scan *s)
{
	const int32_t *word = (const int32_t *)s->word_map.data;
	const int64_t *session = (const int64_t *)s->sessions.data, *more = (const int64_t *)s->session_hashes.data;
	for (int32_t i = 0; i < s->session_count; i++, session += 3, more += 2) {
		int32_t process = (int32_t)session[1];
		const int64_t *known = (const int64_t *)all->sessions.data;
		Slot *slot = find_slot(all, &all->addresses, (uint64_t)more[0], process, word_at(s, session[0]), known);
		if (!slot) return;
		if (slot->id < 0 || more[1]) {
			if (slot->id < 0) all->addresses.used++;
			slot->id = all->session_count++;
			int64_t row[3] = {word[session[0]], session[1], session[2]};
			append(all, &all->sessions, row, sizeof(row));
		}
		append(s, &s->session_map, &slot->id, 4);
	}
}

/* A part keeps at least the lines that the whole log keeps, and here the limits hold for all parts together */
static void add_what_did_not_fit(Scan *all, Scan *s)
{
	const int64_t *row = (const int64_t *)s->unknown.data, *alike = (const int64_t *)s->alike.data;
	for (size_t i = 0; i < s->unknown.size / 24; i++) {
		int64_t before = alike[i] < 0 ? MAX_KEPT_OF_A_WORD : all->suspects[alike[i]]++;
		if (alike[i] >= 0) s->suspects[alike[i]]--;
		if (all->unknown.size < MAX_KEPT * 24 || before < MAX_KEPT_OF_A_WORD) append(all, &all->unknown, row + 3 * i, 24);
	}
	for (int i = 0; i < s->rules; i++) all->suspects[i] += s->suspects[i];		/* the lines that were not kept */
	all->unknown_lines += s->unknown_lines;
	all->cut_lines += s->cut_lines;
	size_t room = MAX_KEPT * 16 - all->broken.size;
	append(all, &all->broken, s->broken.data, s->broken.size < room ? s->broken.size : room);
	all->broken_count += s->broken_count;
}

/* A part that begins with a fall of the clock asks for the rise before it, with the line -1 */
static void add_jumps(Scan *all, const Scan *s)
{
	const int64_t *jump = (const int64_t *)s->jumps.data;
	for (size_t i = 0; i < s->jumps.size / 24; i++, jump += 3) {
		if (jump[0] >= 0) append(all, &all->jumps, jump, 24);
		else if (all->risen && jump[1] >= all->rise[1] - JUMP_BACK) append(all, &all->jumps, all->rise, 24);
	}
	if (!s->no_step_yet) { all->risen = s->risen; memcpy(all->rise, s->rise, sizeof(s->rise)); }
}

/* Every kind of message gets a place in the temporary file, which write_rows() fills later */
static void add_chunks(Scan *all, Scan *s)
{
	for (int i = 0; i < s->kinds; i++) {
		Kind *k = &s->kind[i];
		if (!k->rows) continue;
		int64_t chunk[2] = {k->offset = all->stored, k->rows};
		append(all, &all->kind[i].chunks, chunk, sizeof(chunk));
		for (int c = 0; c < k->columns; c++) all->stored += k->rows * k->width[c];
	}
}

/* Adds what a part has found to the whole log.  The parts come one after the other, in the order of the log. */
void add_part(Scan *all, Scan *s)
{
	add_words(all, s);
	if (s->failed || all->failed) return;
	add_sessions(all, s);
	add_what_did_not_fit(all, s);
	add_jumps(all, s);
	add_chunks(all, s);
	append(all, &all->index, s->index.data, s->index.size);
	for (size_t i = 0; i < s->processes.size / sizeof(Process); i++) note_process(all, ((Process *)s->processes.data)[i]);
	for (int i = 0; i < s->rules; i++) all->rule_lines[i] += s->rule_lines[i];
	for (int i = 0; i < s->witnesses; i++) all->witness[i].lines += s->witness[i].lines;
	all->lines = s->lines;
}

static int write_all(int store, const char *data, int64_t size, int64_t to)
{
	while (size > 0) {
		ssize_t wrote = pwrite(store, data, size, to);
		if (wrote < 0 && errno == EINTR) continue;
		if (wrote < 0) return errno;
		data += wrote;
		size -= wrote;
		to += wrote;
	}
	return 0;
}

/* Writes the rows of a part, with the numbers that its words and connections have in the whole log */
void write_rows(Scan *s, int store)
{
	const int32_t *word = (const int32_t *)s->word_map.data, *session = (const int32_t *)s->session_map.data;
	for (int i = 0; i < s->kinds; i++) {
		Kind *k = &s->kind[i];
		int64_t to = k->offset;
		for (int c = 0; k->rows && c < k->columns; c++) {
			if (k->width[c] == 4 && k->type[c] != 'p') {
				const int32_t *map = k->type[c] == 'w' ? session : word;
				int32_t *v = (int32_t *)k->data[c];
				for (int64_t n = 0; n < k->rows; n++) if (v[n] >= 0) v[n] = map[v[n]];
			}
			int64_t size = k->rows * k->width[c];
			if ((s->failed = write_all(store, k->data[c], size, to))) return;
			to += size;
		}
	}
}

void free_scan(Scan *s)
{
	Buffer *used[] = {&s->word_data, &s->word_ends, &s->word_hashes, &s->sessions, &s->session_hashes, &s->index,
		&s->unknown, &s->alike, &s->jumps, &s->processes, &s->broken, &s->word_map, &s->session_map};
	for (size_t i = 0; i < sizeof(used) / sizeof(*used); i++) free(used[i]->data);
	for (int i = 0; s->kind && i < s->kinds; i++) {
		for (int c = 0; c < s->kind[i].columns; c++) free(s->kind[i].data[c]);
		free(s->kind[i].chunks.data);
	}
	free(s->kind);
	free(s->rule_lines);
	free(s->suspects);
	free(s->rule_after);
	free(s->block);
	free(s->words.slot);
	free(s->addresses.slot);
	free(s);
}
