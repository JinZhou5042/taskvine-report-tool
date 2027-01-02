/* Lets several threads read the parts.
 *
 * A thread takes the next part, counts its lines, and with that the first line of the part behind it is known.  Then it
 * reads the messages of its part.  When all parts before it have been added to the whole log it adds its own, which is
 * its turn, and at last it writes its rows, while the next thread has its turn. */

#include <sys/mman.h>
#include <unistd.h>

#include "scan.h"
#include "text.h"

/* Lets the memory of a part of a file go, or asks for it.  Only whole pages count. */
static void advise(const Part *part, int advice)
{
	const uintptr_t page = (uintptr_t)sysconf(_SC_PAGESIZE);
	uintptr_t from = ((uintptr_t)part->from + page - 1) / page * page, to = (uintptr_t)part->to / page * page;
	if (to > from) madvise((void *)from, to - from, advice);
}

static void fail(Work *w, int error)
{
	pthread_mutex_lock(&w->lock);
	if (!w->failed) w->failed = error;
	pthread_cond_broadcast(&w->change);
	pthread_mutex_unlock(&w->lock);
}

/* The number of the next part, or -1 when there is none */
static int take_part(Work *w)
{
	pthread_mutex_lock(&w->lock);
	int i = !w->failed && w->next_part < w->parts ? w->next_part++ : -1;
	pthread_mutex_unlock(&w->lock);
	return i;
}

/* Whether nobody has read the part.  The reader of a part before it may have gone on through it. */
static int is_unread(Work *w, int i)
{
	pthread_mutex_lock(&w->lock);
	int unread = !w->failed && i >= w->parts_read;
	pthread_mutex_unlock(&w->lock);
	return unread;
}

/* Says how many lines are in front of a file.  Others may read the number when it is right, so it is not written
 * again. */
static void set_lines_before(File *f, int64_t before)
{
	if (f->lines_before != before) f->lines_before = before;
}

/* Needs the lock */
static void set_first_line(Work *w, int i, int64_t before)
{
	if (i < w->parts) {
		w->part[i].lines_before = before;
		if (!i || w->part[i].file != w->part[i - 1].file) set_lines_before(&w->file[w->part[i].file], before);
	}
	w->first_lines_known = i + 1;
	pthread_cond_broadcast(&w->change);
}

/* Waits until the first line of the part is known, and says that of the next one.  With one thread the reader knows
 * it at the end of its part, so nothing is counted. */
static void number_lines(Work *w, int i)
{
	const Part *part = &w->part[i];
	const File *f = &w->file[part->file];
	int64_t lines = 0;
	if (w->threads > 1) lines = newlines(part->from, part->to) + (part->to == f->end && !f->ends_with_newline);
	pthread_mutex_lock(&w->lock);
	while (!w->failed && w->first_lines_known <= i) pthread_cond_wait(&w->change, &w->lock);
	if (w->threads > 1 && !w->failed) set_first_line(w, i + 1, part->lines_before + lines);
	pthread_mutex_unlock(&w->lock);
}

/* Whether the next part began in the state in which this reader has come there.  That is not so when a message or a
 * block goes on, or when the time is another one. */
static int may_stop(const Scan *s, const Part *now)
{
	const Part *next = now + 1;
	if (s->next_message != now->to || s->blocks || s->fallen || s->timed != next->timed) return 0;
	return !s->timed || s->last_time == next->last_time;
}

/* Reads on through the next parts as long as that is needed.  Gives the last part that was read. */
static int read_on(Work *w, Scan *s, int i)
{
	while (!s->failed && i + 1 < w->parts && !may_stop(s, &w->part[i])) {
		const Part *now = &w->part[i], *next = now + 1;
		if (next->file != now->file) {
			pthread_mutex_lock(&w->lock);		/* the thread that has the next part may not have said it yet */
			set_lines_before(&w->file[next->file], s->lines);
			pthread_mutex_unlock(&w->lock);
			use_part(s, &w->file[next->file], next);
		}
		read_until(s, next->to);
		i++;
	}
	return i;
}

static void wait_for_turn(Work *w, int i)
{
	pthread_mutex_lock(&w->lock);
	while (!w->failed && w->turn < i) pthread_cond_wait(&w->change, &w->lock);
	pthread_mutex_unlock(&w->lock);
}

static void end_turn(Work *w, int i)
{
	pthread_mutex_lock(&w->lock);
	w->turn = i + 1;
	pthread_cond_broadcast(&w->change);
	pthread_mutex_unlock(&w->lock);
}

/* The part is read, and maybe some behind it, up to the last one */
static void set_read(Work *w, const Scan *s, int last)
{
	pthread_mutex_lock(&w->lock);
	w->parts_read = last + 1;
	if (w->threads == 1) set_first_line(w, last + 1, s->lines);
	pthread_mutex_unlock(&w->lock);
}

static void *read_parts(void *arg)
{
	Work *w = arg;
	Scan *s = new_reader(w->all);
	if (!s) { fail(w, ENOMEM); return NULL; }
	for (int i; (i = take_part(w)) >= 0;) {
		const Part *part = &w->part[i];
		const File *f = &w->file[part->file];
		if (!f->had_returns) advise(part, MADV_WILLNEED);
		number_lines(w, i);
		if (is_unread(w, i)) {
			begin_part(s, f, part);
			read_until(s, part->to);
		}
		wait_for_turn(w, i);
		int mine = is_unread(w, i);
		if (mine) {
			int last = read_on(w, s, i);
			if (last + 1 == w->parts) while (s->blocks) close_block(s, &s->block[0]);
			if (!s->failed) add_part(w->all, s);
			if (s->failed || w->all->failed) { fail(w, s->failed ? s->failed : w->all->failed); break; }
			set_read(w, s, last);
		}
		end_turn(w, i);
		if (mine) write_rows(s, w->store);
		if (s->failed) fail(w, s->failed);
		if (!f->had_returns) advise(part, MADV_DONTNEED);
	}
	free_scan(s);
	return NULL;
}

/* The caller works too, and when the user has no thread left it does so alone. */
void read_all_parts(Work *w)
{
	pthread_t thread[MAX_THREADS];
	int more = 0, most = w->threads < w->parts ? w->threads : w->parts;
	pthread_mutex_init(&w->lock, NULL);
	pthread_cond_init(&w->change, NULL);
	set_first_line(w, 0, 0);
	w->threads = most > 1 ? most : 1;
	while (more < most - 1 && !pthread_create(&thread[more], NULL, read_parts, w)) more++;
	read_parts(w);
	for (int i = 0; i < more; i++) pthread_join(thread[i], NULL);
	pthread_cond_destroy(&w->change);
	pthread_mutex_destroy(&w->lock);
}
