/* The scanner of TaskVine debug logs, which grammar/reference.py does the same way in plain and slow Python.
 *
 *   header.c    the time, the process and the subsystem in front of a message, and the leaps of the clock
 *   match.c     which rule of messages.py explains a text
 *   messages.c  what belongs to one message, and what its rule stores
 *   storage.c   words, connections of workers, rows and open blocks
 *   witness.c   a second count of important lines, without the rules
 *   files.c     opens the files, cuts them into parts, and reads the messages of a part
 *   parts.c     begins a part and adds what it has found to the whole log
 *   threads.c   lets several threads read the parts
 *   python.c    takes the rules from Python and gives the result back
 *
 * A log is read in parts of some MB.  Every part has words, connections and rows of its own, numbered from 0.  The
 * parts are added to the whole in the order of the log, so all numbers are those that one reader of the whole log would
 * give.  A part begins as if nothing was open and with the time that the lines before it show.  When the part before it
 * ends in another way, that one reads on through the next part.
 *
 * Rows go to a temporary file in chunks, one for each part and each kind of message, column after column. */

#ifndef VINE_REPORT_SCAN_H
#define VINE_REPORT_SCAN_H

#include <errno.h>
#include <pthread.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#define MAX_FIELDS 16		/* of one rule */
#define MAX_COLUMNS 32		/* of one kind of message */
#define MAX_WITNESSES 32
#define MAX_THREADS 64
#define BUCKETS 4096		/* chains of rules, by the first word of their text */
#define PROCESSES (1 << 16)	/* places in process_at, by the low bits of a process number */
#define STAMP 23		/* bytes of the date and the time in front of a message */
#define MAX_KEPT 2000		/* unknown lines that are written down, and after them the first ones of each known word */
#define MAX_KEPT_OF_A_WORD 3
#define NO_INT INT64_MIN	/* a number that the message does not have, while a word has -1 and a decimal has NAN */
#define JUMP_BACK 1000000ll	/* microseconds */
#define JUMP_AHEAD 600000000ll

/* These numbers are also in grammar/__init__.py */
enum { PLAIN, RX, TX, ABOUT, DNS, PLACES };			/* where the text of a rule stands */
enum { OPENS_WORKER = 1, OPENS_BLOCK = 2 };
enum { NO_BLOCK = -1, ANY_BLOCK = -2 };				/* the block that a line is a part of, else the number of its kind */
enum { NO_RAW_TEXT = -1, SKIP_RAW_TEXT = -2 };			/* where the raw text after a line goes, else its column */
enum { LINE, TIME, PROCESS, SESSION, PARENT };			/* the first columns, with PARENT in a row of a block */
enum { NO_END, WRONG_LENGTH, TWO_VALUES };			/* what can be wrong with a message of several parts */
enum { AFTER_WORD, AT_END };					/* the place of the second text of a witness, see witness.py */

typedef struct { const char *p; int64_t n; } Text;
typedef union { int64_t i; double f; } Cell;
typedef struct { char *data; size_t size, room; } Buffer;

/* ---- what comes from the table in messages.py ---- */

typedef struct {
	int where;			/* PLAIN, RX, TX, ABOUT or DNS */
	Text word;			/* the first word of the text, when it is always the same */
	int has_word;
	int fields;
	Text text[MAX_FIELDS + 1];	/* in front of each field, and after the last one */
	char type[MAX_FIELDS + 1];	/* i integer, f decimal, s word, w address of a worker, x any text */
	int column[MAX_FIELDS];		/* where the value goes, or -1 */
	int simple[MAX_FIELDS];		/* a number whose end can be seen without the text after it */
	int kind, stored;
	int opens, into, closes, follows;
	int next;			/* the next rule in the same bucket, or -1 */
	int first_of_word;		/* no other rule for this word comes before it */
} Rule;

/* A kind of message, which is a table with one row for each message */
typedef struct {
	int columns;
	char type[MAX_COLUMNS + 1];	/* as above, with l for a line and p for a process */
	int width[MAX_COLUMNS];		/* bytes of a value */
	Cell blank[MAX_COLUMNS];	/* a row without values */
	char *data[MAX_COLUMNS];
	int64_t rows, room;
	int64_t offset;			/* of the rows of this part in the temporary file */
	Buffer chunks;			/* offset and rows of every part */
} Kind;

typedef struct {
	int where, place;
	Text first, then;
	uint64_t head, mask;		/* the first 8 letters */
	int next;			/* another one with the same first letter, counted from 1 */
	int64_t lines;
} Witness;

/* ---- what is read ---- */

/* A message of several lines that is not at its end.  A process has at most one. */
typedef struct {
	int process, kind, stored;
	uint64_t subsystem;
	int raw_rule, raw_column;	/* the rule whose raw text comes as the next message, or -1 */
	int64_t raw_length;
	Cell row[MAX_COLUMNS];
} Block;

typedef struct { int64_t number, first_line, first_time, last_line, last_time; } Process;

typedef struct { uint64_t hash; int32_t id, process; } Slot;
typedef struct { Slot *slot; size_t room, used; } Table;

typedef struct {
	int process;
	uint64_t subsystem;		/* its first 8 letters */
	int is_dns;
	const char *text;		/* where the message begins */
} Header;

typedef struct {
	const char *path;
	char *map, *end;
	int64_t size;
	int64_t lines_before;		/* lines of the files in front of this one */
	int ends_with_newline;
	int had_returns;		/* its lines end with CR and LF, and map has the text without the CR */
	Buffer index;			/* where lines begin, only for a file with returns */
} File;

typedef struct {
	int file;
	const char *from, *to;
	int64_t lines_before;
	int timed;			/* a time is known before its first line, which is last_time */
	int64_t last_time;
} Part;

/* Where the text of a message stands, what of it the rules see, and the address of the worker that it is about */
typedef struct { int where; Text text, address; } Place;

/* The state of one reader and all that it has found.  There is one for each thread, and one for the whole log. */
typedef struct {
	int failed;			/* the errno of the first failure */

	/* The rules and the limits, which never change */
	Rule *rule; int rules;
	int first_rule[BUCKETS], any_word[PLACES];	/* the chains of rules */
	int64_t text_limit, raw_limit, message_limit, index_step;

	/* Found in this part, or in the whole log */
	int64_t lines;			/* also those in front of the part */
	Kind *kind; int kinds;
	int64_t *rule_lines;		/* lines that each rule explained */
	Table words, addresses;
	int32_t word_count, session_count;
	Buffer word_data, word_ends, word_hashes;
	Buffer sessions, session_hashes;		/* (address, process, line), and (hash, a new connection) */
	Buffer processes;
	int32_t process_at[PROCESSES];	/* number of the newest process with these low bits, counted from 1 */
	Buffer index;			/* where every so many lines begin in their file */
	Buffer jumps;			/* (line, time before, time after) */
	Buffer unknown, alike;		/* (line, offset, length), and the first rule with the same word */
	int64_t unknown_lines, cut_lines;
	int64_t *suspects;		/* unknown lines that begin with a known word, at the first rule with this word */
	Buffer broken; int64_t broken_count;		/* (line, what is wrong) */
	Witness witness[MAX_WITNESSES]; int witnesses;
	unsigned char witness_of_letter[3][256];	/* the first witness that begins with a letter, counted from 1 */

	/* Only in the whole log, the bytes in the temporary file.  Only in a part, the numbers in the whole log. */
	int64_t stored;
	Buffer word_map, session_map;

	/* Where the reader is */
	const File *file;
	const char *file_start, *file_end, *next_message;
	Block *block; int blocks, block_room;

	/* The message that is read now */
	int process;
	uint64_t subsystem;
	int64_t time;
	int looks_like_header;		/* one of its lines begins with a digit */
	Cell cell[MAX_FIELDS];		/* its numbers, from the rule that was tried last */

	/* The clock, see check_clock() */
	int timed; int64_t last_time;
	int risen; int64_t rise[3];	/* the last step ahead of a second or more */
	int fallen; int64_t fall;	/* the time from which the clock fell back */
	int no_step_yet;		/* a rise before this part would not be known here */

	/* What was read last, since the next message is mostly alike */
	char header_text[128]; size_t header_size;
	Header header; const char *header_at;
	char stamp[STAMP], day[10]; int64_t day_start;
	int last_rule, *rule_after;	/* and the rule that came after each rule */
	char address[64]; int64_t address_size; int32_t address_session; int address_process;
} Scan;

/* The work that the threads share */
typedef struct {
	Scan *all;
	File *file;
	Part *part; int parts;
	int store, threads;
	pthread_mutex_t lock;		/* for all below */
	pthread_cond_t change;
	int next_part;			/* the next one to take */
	int first_lines_known;		/* so many parts know the number of their first line */
	int turn;			/* the part that is added next */
	int parts_read;			/* also those that a part before them read */
	int failed;
} Work;

/* The functions are for the other files here, and nothing outside of this library sees them */
#ifdef __GNUC__
#pragma GCC visibility push(hidden)
#endif

/* header.c */
int read_next_header(Scan *s, const char *p);
void set_time(Scan *s, const char *p, int64_t line);
void note_process(Scan *s, Process seen);

/* match.c */
int is_integer(Text t);
int is_address(Text t);
int64_t to_integer(Text t);
int bucket_of(int where, Text word);
int rule_with_word(const Scan *s, int where, Text text);
int find_rule(Scan *s, int where, Text text, Text *value, int32_t worker);

/* messages.c */
const char *end_of_message(Scan *s, const char *p, int64_t *lines);
const char *read_message(Scan *s, const Header *h, const char *p, const char *next, int64_t line, int64_t *lines);

/* storage.c */
int append(Scan *s, Buffer *b, const void *data, size_t size);
Slot *find_slot(Scan *s, Table *t, uint64_t hash, int32_t process, Text text, const int64_t *session);
int32_t intern_hashed(Scan *s, Text text, uint64_t hash);
int32_t intern(Scan *s, Text text);
int32_t find_session(Scan *s, Text address, int64_t line, int is_new);
void add_row(Scan *s, Kind *k, const Cell *row);
Block *open_block(Scan *s);
Block *add_block(Scan *s);
void close_block(Scan *s, Block *b);

/* witness.c */
void count_witnesses(Scan *s, const char *text, const char *end);
void count_witnesses_of_line(Scan *s, const char *line, const char *end);

/* files.c */
int open_file(Scan *all, File *f, int64_t size);
void use_part(Scan *s, const File *f, const Part *part);
Part *cut_into_parts(const File *file, int files, int64_t size, int *parts);
void read_until(Scan *s, const char *stop);

/* parts.c */
Scan *new_reader(const Scan *all);
void begin_part(Scan *s, const File *f, const Part *part);
void add_part(Scan *all, Scan *s);
void write_rows(Scan *s, int store);
void free_scan(Scan *s);

/* threads.c */
void read_all_parts(Work *w);

/* python.c */
double python_decimal(const char *text);

#ifdef __GNUC__
#pragma GCC visibility pop
#endif
#endif
