/* What a reader keeps, which is words, connections of workers, rows and open blocks. */

#include "scan.h"
#include "text.h"

/* Puts bytes at the end of a buffer.  Gives 0 when there is no memory. */
int append(Scan *s, Buffer *b, const void *data, size_t size)
{
	if (b->size + size > b->room) {
		size_t room = (b->size + size) * 2 + 256;
		char *grown = realloc(b->data, room);
		if (!grown) { s->failed = ENOMEM; return 0; }
		b->data = grown;
		b->room = room;
	}
	if (size) memcpy(b->data + b->size, data, size);
	b->size += size;
	return 1;
}

/* ---- words and connections of workers ---- */

static int grow_table(Scan *s, Table *t)
{
	size_t room = t->room ? t->room * 2 : 4096;
	Slot *grown = malloc(room * sizeof(Slot));
	if (!grown) { s->failed = ENOMEM; return 0; }
	for (size_t i = 0; i < room; i++) grown[i].id = -1;
	for (size_t i = 0; i < t->room; i++) {
		if (t->slot[i].id < 0) continue;
		size_t at = t->slot[i].hash & (room - 1);
		while (grown[at].id >= 0) at = (at + 1) & (room - 1);
		grown[at] = t->slot[i];
	}
	free(t->slot);
	t->slot = grown;
	t->room = room;
	return 1;
}

/* The slot of a word, or with the rows of all sessions that of a connection, whose word is its address.  A new one has
 * the id -1, and the caller has to give it one. */
Slot *find_slot(Scan *s, Table *t, uint64_t hash, int32_t process, Text text, const int64_t *session)
{
	if (t->used * 2 >= t->room && !grow_table(s, t)) return NULL;
	const int64_t *ends = (const int64_t *)s->word_ends.data;
	for (size_t at = hash & (t->room - 1);; at = (at + 1) & (t->room - 1)) {
		Slot *slot = &t->slot[at];
		if (slot->id < 0) { slot->hash = hash; slot->process = process; return slot; }
		if (slot->hash != hash || slot->process != process) continue;
		int64_t word = session ? session[3 * slot->id] : slot->id;
		int64_t from = word ? ends[word - 1] : 0;
		if (ends[word] - from == text.n && equal(s->word_data.data + from, text.p, text.n)) return slot;
	}
}

int32_t intern_hashed(Scan *s, Text text, uint64_t hash)
{
	Slot *slot = find_slot(s, &s->words, hash, 0, text, NULL);
	if (!slot) return -1;
	if (slot->id < 0) {
		if (s->word_count == INT32_MAX) { s->failed = EOVERFLOW; return -1; }
		slot->id = s->word_count++;
		s->words.used++;
		append(s, &s->word_data, text.p, text.n);
		int64_t end = s->word_data.size;
		append(s, &s->word_ends, &end, 8);
		append(s, &s->word_hashes, &hash, 8);
	}
	return slot->id;
}

/* The number of a word, which is written down once */
int32_t intern(Scan *s, Text text) { return intern_hashed(s, text, hash_text(text.p, text.n, 0)); }

/* The number of the connection that has this address in this process.  A worker that says hello has a new one. */
int32_t find_session(Scan *s, Text address, int64_t line, int is_new)
{
	int is_alike = s->address_size == address.n && s->address_process == s->process;
	if (!is_new && is_alike && equal(s->address, address.p, address.n)) return s->address_session;
	uint64_t hash = hash_text(address.p, address.n, (uint64_t)s->process);
	Slot *slot = find_slot(s, &s->addresses, hash, s->process, address, (const int64_t *)s->sessions.data);
	if (!slot) return -1;
	if (slot->id < 0 || is_new) {
		if (slot->id < 0) s->addresses.used++;
		slot->id = s->session_count++;
		int64_t row[3] = {intern(s, address), s->process, line}, more[2] = {(int64_t)hash, is_new};
		append(s, &s->sessions, row, sizeof(row));
		append(s, &s->session_hashes, more, sizeof(more));
	}
	if (address.n <= (int64_t)sizeof(s->address)) {
		memcpy(s->address, address.p, address.n);
		s->address_size = address.n;
		s->address_process = s->process;
		s->address_session = slot->id;
	}
	return slot->id;
}

/* ---- rows and open blocks ---- */

void add_row(Scan *s, Kind *k, const Cell *row)
{
	if (k->rows == k->room) {
		int64_t room = k->room ? k->room * 2 : 256;
		for (int c = 0; c < k->columns; c++) {
			char *grown = realloc(k->data[c], room * k->width[c]);
			if (!grown) { s->failed = ENOMEM; return; }
			k->data[c] = grown;
		}
		k->room = room;
	}
	for (int c = 0; c < k->columns; c++) {
		if (k->width[c] == 8) ((int64_t *)k->data[c])[k->rows] = row[c].i;
		else ((int32_t *)k->data[c])[k->rows] = (int32_t)row[c].i;
	}
	k->rows++;
}

/* The open block of the process that writes now, or NULL */
Block *open_block(Scan *s)
{
	for (int i = 0; i < s->blocks; i++) if (s->block[i].process == s->process) return &s->block[i];
	return NULL;
}

/* A place for one more, or NULL when there is no memory */
Block *add_block(Scan *s)
{
	if (s->blocks == s->block_room) {
		int room = s->block_room * 2 + 8;
		Block *grown = realloc(s->block, room * sizeof(Block));
		if (!grown) { s->failed = ENOMEM; return NULL; }
		s->block = grown;
		s->block_room = room;
	}
	return &s->block[s->blocks++];
}

void close_block(Scan *s, Block *b)
{
	if (!b) return;
	if (b->stored) add_row(s, &s->kind[b->kind], b->row);
	/* keep the order, so that blocks left open at the end of the log come out in the order they began */
	memmove(b, b + 1, (char *)(s->block + s->blocks) - (char *)(b + 1));
	s->blocks--;
}
