/* Opens the files, cuts them into parts, and reads the messages of a part. */

#include <fcntl.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

#include "scan.h"
#include "text.h"

#define TIME_BEFORE (64 << 10)	/* bytes in front of a part that show its time */

/* A log that was copied through Windows has a CR before the end of each line, which its first line shows.  Puts the
 * text without them in the place of the file, since the length of raw text was counted without them too, and writes
 * down where lines begin in the file. */
static int remove_returns(Scan *all, File *f)
{
	char *text = mmap(NULL, f->size, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0), *out = text;
	if (text == MAP_FAILED) { all->failed = errno; return 0; }
	const char *p = f->map, *end = f->end;
	for (int64_t line = 0; p < end; line++) {
		const char *q = memchr(p, '\n', end - p);
		size_t n = (q ? q : end) - p, kept = q && n && p[n - 1] == '\r' ? n - 1 : n;
		if (line % all->index_step == 0) { int64_t at = p - f->map; append(all, &f->index, &at, 8); }
		memcpy(out, p, kept);
		out += kept;
		if (q) *out++ = '\n';
		p += n + (q != NULL);
	}
	munmap(f->map, f->size);
	f->map = text;
	f->end = out;
	return !all->failed;
}

/* Maps a file into memory up to a size, since a manager can still write to it.  An empty one has no map. */
int open_file(Scan *all, File *f, int64_t size)
{
	int fd = open(f->path, O_RDONLY);
	struct stat info;
	if (fd < 0 || fstat(fd, &info)) {
		all->failed = errno;
		if (fd >= 0) close(fd);
		return 0;
	}
	if (info.st_size < size) size = info.st_size;
	if (!size) { close(fd); return 1; }
	char *map = mmap(NULL, size, PROT_READ, MAP_PRIVATE, fd, 0);
	close(fd);
	if (map == MAP_FAILED) { all->failed = errno; return 0; }
	f->map = map;
	f->size = size;
	f->end = map + size;
	const char *first = memchr(map, '\n', f->size);
	f->had_returns = first && first > map && first[-1] == '\r';
	if (f->had_returns && !remove_returns(all, f)) return 0;
	f->ends_with_newline = f->end[-1] == '\n';
	return 1;
}

static void use_file(Scan *s, const File *f)
{
	s->file = f;
	s->file_start = f->map;
	s->file_end = f->end;
	s->header_at = NULL;
}

void use_part(Scan *s, const File *f, const Part *part)
{
	use_file(s, f);
	s->next_message = part->from;
	if (f->had_returns && part->from == f->map) append(s, &s->index, f->index.data, f->index.size);
}

/* ---- the parts of the files ---- */

/* Puts the time that the lines right before a place in a file show into the part */
static void find_time_before(Scan *s, const File *f, const char *place, Part *part)
{
	const char *p = place - f->map > TIME_BEFORE ? place - TIME_BEFORE : f->map;
	if (p > f->map) { p = memchr(p, '\n', place - p); p = p ? p + 1 : place; }
	use_file(s, f);
	s->timed = 0;
	while (p < place) {
		if (read_next_header(s, p)) set_time(s, p, 0);
		p = memchr(p, '\n', place - p);
		p = p ? p + 1 : place;
	}
	s->jumps.size = 0;
	part->timed = s->timed;
	part->last_time = s->last_time;
}

/* Cuts the files where a line has a header.  Mostly a message begins there, and when it does not, that shows later. */
Part *cut_into_parts(const File *file, int files, int64_t size, int *parts)
{
	Buffer all = {0};
	Scan *s = calloc(1, sizeof(Scan));
	const File *last = NULL;
	*parts = 1;
	if (!s) return NULL;
	for (int n = 0; n < files; n++) {
		const File *f = &file[n];
		for (const char *p = f->map; p < f->end;) {
			Part part = {.file = n, .from = p, .to = f->end};
			if (p > f->map) find_time_before(s, f, p, &part);
			else if (last) find_time_before(s, last, last->end, &part);
			if (part.to - p > size) {
				use_file(s, f);
				for (const char *q = p + size; (q = memchr(q, '\n', f->end - q)) && ++q < f->end;)
					if (read_next_header(s, q)) { part.to = q; break; }
			}
			append(s, &all, &part, sizeof(part));
			p = part.to;
		}
		if (f->map) last = f;
	}
	*parts = (int)(all.size / sizeof(Part));
	if (s->failed) { free(all.data); all.data = NULL; *parts = 1; }
	free(s->jumps.data);
	free(s);
	return (Part *)all.data;
}

/* ---- the messages of a part ---- */

/* Writes down where every so many lines begin, for the message at p */
static void add_to_index(Scan *s, const char *p, int64_t lines)
{
	int64_t in_file = s->lines - s->file->lines_before, step = s->index_step;
	int64_t line = (in_file + step - 1) / step * step - in_file;
	for (int64_t n = 0; line < lines; line += step) {
		for (; n < line; n++) p = (const char *)memchr(p, '\n', s->file_end - p) + 1;
		int64_t at = p - s->file_start;
		append(s, &s->index, &at, 8);
	}
}

/* Reads messages until one begins at or after the place.  A log that is written still can have a last line that is
 * cut. */
void read_until(Scan *s, const char *stop)
{
	while (s->next_message < stop && !s->failed) {
		const char *p = s->next_message;
		int has_header = s->header_at == p || read_next_header(s, p);
		const Header header = s->header;
		int64_t lines = 0;
		s->looks_like_header = !has_header;
		const char *next = end_of_message(s, p, &lines);
		const int64_t seen = lines;
		if (!has_header || (next == s->file_end && !s->file->ends_with_newline)) s->cut_lines += lines;
		else next = read_message(s, &header, p, next, s->lines + 1, &lines);
		if (!s->file->had_returns) add_to_index(s, p, lines);
		const char *q = p;
		if (has_header) {
			const char *end = lines == 1 ? next : (const char *)memchr(header.text - 1, '\n', next - header.text + 1) + 1;
			if (end[-1] == '\n') count_witnesses(s, header.text, end - 1);
			q = end;
		}
		if (s->looks_like_header || lines != seen) {	/* a line inside looks like the begin of a message */
			for (const char *end; q < next && (end = memchr(q, '\n', next - q)); q = end + 1)
				count_witnesses_of_line(s, q, end);
		}
		s->lines += lines;
		s->next_message = next;
	}
}
