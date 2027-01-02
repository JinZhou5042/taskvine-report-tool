/* Takes the rules from Python and gives the result back.  No other file here knows Python.
 *
 * What scan() takes and gives is made in Compiled and used in Events of grammar/__init__.py. */

#define PY_SSIZE_T_CLEAN
#include <Python.h>
#include <math.h>
#include <sys/mman.h>

#include "scan.h"
#include "text.h"

#define PART_SIZE (64ll << 20)

/* The nearest decimal, as Python reads it.  The threads that read the log do not have the lock of Python. */
double python_decimal(const char *text)
{
	PyGILState_STATE lock = PyGILState_Ensure();
	double d = PyOS_string_to_double(text, NULL, NULL);
	PyErr_Clear();
	PyGILState_Release(lock);
	return d;
}

/* ---- from Python ---- */

static int read_text(PyObject *o, Text *t)
{
	char *p;
	Py_ssize_t n;
	if (PyBytes_AsStringAndSize(o, &p, &n)) return 0;
	t->p = p;
	t->n = n;
	return 1;
}

static int read_witnesses(Scan *s, PyObject *witnesses)
{
	s->witnesses = (int)PyTuple_GET_SIZE(witnesses);
	if (s->witnesses > MAX_WITNESSES) { PyErr_SetString(PyExc_ValueError, "there are too many witnesses"); return 0; }
	for (int i = 0; i < s->witnesses; i++) {
		Witness *w = &s->witness[i];
		PyObject *first, *then;
		if (!PyArg_ParseTuple(PyTuple_GET_ITEM(witnesses, i), "iOiO", &w->where, &first, &w->place, &then)) return 0;
		if (!read_text(first, &w->first) || !read_text(then, &w->then)) return 0;
		int64_t n = w->first.n < 8 ? w->first.n : 8;
		w->head = w->mask = 0;
		memcpy(&w->head, w->first.p, n);
		memset(&w->mask, 0xff, n);
		unsigned char *newest = &s->witness_of_letter[w->where][(unsigned char)*w->first.p];
		w->next = *newest;
		*newest = (unsigned char)(i + 1);
	}
	return 1;
}

/* The types of the columns of one kind of message */
static int read_kind(Kind *k, PyObject *types)
{
	k->columns = (int)PyList_Size(types);
	if (k->columns > MAX_COLUMNS) { PyErr_SetString(PyExc_ValueError, "a message has too many columns"); return 0; }
	for (int c = 0; c < k->columns; c++) {
		const char *type = PyUnicode_AsUTF8(PyList_GET_ITEM(types, c));
		if (!type) return 0;
		k->type[c] = *type;
		k->width[c] = strchr("lif", *type) ? 8 : 4;
		if (*type == 'f') k->blank[c].f = NAN;
		else k->blank[c].i = k->width[c] == 8 ? NO_INT : -1;
	}
	return 1;
}

/* Whether a field is a number whose end can be seen, since the text after it cannot be a part of the number */
static int is_simple(const Rule *r, int field)
{
	const Text after = r->text[field + 1];
	if (!strchr("if", r->type[field])) return 0;
	return after.n ? !is_digit(*after.p) && !strchr("-.", *after.p) : field == r->fields - 1;
}

static int read_rule(Rule *r, PyObject *rule)
{
	PyObject *word, *texts, *columns;
	const char *types;
	if (!PyArg_ParseTuple(rule, "iOO!sO!iiiiii", &r->where, &word, &PyTuple_Type, &texts, &types, &PyTuple_Type, &columns,
			&r->kind, &r->stored, &r->opens, &r->into, &r->closes, &r->follows)) return 0;
	r->fields = (int)PyTuple_GET_SIZE(columns);
	if (r->fields > MAX_FIELDS) { PyErr_SetString(PyExc_ValueError, "a message has too many fields"); return 0; }
	strncpy(r->type, types, MAX_FIELDS);
	for (int f = 0; f <= r->fields; f++) if (!read_text(PyTuple_GET_ITEM(texts, f), &r->text[f])) return 0;
	for (int f = 0; f < r->fields; f++) {
		r->column[f] = (int)PyLong_AsLong(PyTuple_GET_ITEM(columns, f));
		r->simple[f] = is_simple(r, f);
	}
	r->has_word = word != Py_None;
	return !r->has_word || read_text(word, &r->word);
}

/* Puts the rules into chains, one for each first word and one for each place of the rules without one.  They are taken
 * backwards, so that every chain is in the order of the table. */
static void chain_rules(Scan *s)
{
	for (int i = 0; i < BUCKETS; i++) s->first_rule[i] = -1;
	for (int i = 0; i < PLACES; i++) s->any_word[i] = -1;
	for (int i = s->rules - 1; i >= 0; i--) {
		Rule *r = &s->rule[i];
		int *chain = r->has_word ? &s->first_rule[bucket_of(r->where, r->word)] : &s->any_word[r->where];
		r->next = *chain;
		*chain = i;
	}
	for (int i = 0; i < s->rules; i++) {
		Rule *r = &s->rule[i];
		r->first_of_word = r->has_word && rule_with_word(s, r->where, r->word) == i;
	}
}

static int read_rules(Scan *s, PyObject *rules, PyObject *columns)
{
	s->rules = (int)PyList_GET_SIZE(rules);
	s->kinds = (int)PyList_GET_SIZE(columns);
	s->rule = calloc(s->rules, sizeof(Rule));
	s->kind = calloc(s->kinds, sizeof(Kind));
	s->rule_lines = calloc(s->rules, sizeof(int64_t));
	s->suspects = calloc(s->rules, sizeof(int64_t));
	if (!s->rule || !s->kind || !s->rule_lines || !s->suspects) { PyErr_NoMemory(); return 0; }
	for (int i = 0; i < s->kinds; i++) if (!read_kind(&s->kind[i], PyList_GET_ITEM(columns, i))) return 0;
	for (int i = 0; i < s->rules; i++) if (!read_rule(&s->rule[i], PyList_GET_ITEM(rules, i))) return 0;
	chain_rules(s);
	return !PyErr_Occurred();
}

/* ---- to Python ---- */

static PyObject *bytes_of(const Buffer *b) { return PyBytes_FromStringAndSize(b->data, b->size); }

static PyObject *counts_of(const int64_t *v, Py_ssize_t n)
{
	PyObject *list = PyList_New(n);
	for (Py_ssize_t i = 0; list && i < n; i++) {
		PyObject *one = PyLong_FromLongLong(v[i]);
		if (!one) { Py_DECREF(list); return NULL; }
		PyList_SET_ITEM(list, i, one);
	}
	return list;
}

/* A buffer with 2 or 3 numbers in a row as a list of tuples */
static PyObject *rows_of(const Buffer *b, int width)
{
	const int64_t *v = (const int64_t *)b->data;
	Py_ssize_t n = b->size / 8 / width;
	PyObject *list = PyList_New(n);
	for (Py_ssize_t i = 0; list && i < n; i++, v += width) {
		PyObject *row = width == 2 ? Py_BuildValue("LL", v[0], v[1]) : Py_BuildValue("LLL", v[0], v[1], v[2]);
		if (!row) { Py_DECREF(list); return NULL; }
		PyList_SET_ITEM(list, i, row);
	}
	return list;
}

/* The number of the first line of each file, and at last that behind the end.  An empty file has that of the next. */
static PyObject *first_lines_of(const File *file, int files, int64_t lines)
{
	PyObject *list = PyList_New(files + 1);
	for (int64_t i = files, before = lines; list && i >= 0; i--) {
		if (i < files && file[i].map) before = file[i].lines_before;
		PyObject *first = PyLong_FromLongLong(before + 1);
		if (!first) { Py_DECREF(list); return NULL; }
		PyList_SET_ITEM(list, i, first);
	}
	return list;
}

static PyObject *chunks_of(const Scan *s)
{
	PyObject *list = PyList_New(s->kinds);
	for (int i = 0; list && i < s->kinds; i++) {
		PyObject *chunks = rows_of(&s->kind[i].chunks, 2);
		if (!chunks) { Py_DECREF(list); return NULL; }
		PyList_SET_ITEM(list, i, chunks);
	}
	return list;
}

static PyObject *result_of(const Scan *s, const File *file, int files)
{
	int64_t seen[MAX_WITNESSES];
	for (int i = 0; i < s->witnesses; i++) seen[i] = s->witness[i].lines;
	return Py_BuildValue("{sL sN sN sN sN sN sN sN sL sL sN sN sL sN sN sN sN}",
		"lines", s->lines,
		"file_lines", first_lines_of(file, files, s->lines),
		"chunks", chunks_of(s),
		"rule_lines", counts_of(s->rule_lines, s->rules),
		"processes", bytes_of(&s->processes),
		"jumps", rows_of(&s->jumps, 3),
		"index", bytes_of(&s->index),
		"unknown", rows_of(&s->unknown, 3),
		"unknown_lines", s->unknown_lines,
		"cut_lines", s->cut_lines,
		"suspects", counts_of(s->suspects, s->rules),
		"broken", rows_of(&s->broken, 2),
		"broken_count", s->broken_count,
		"witnesses", counts_of(seen, s->witnesses),
		"sessions", bytes_of(&s->sessions),
		"string_ends", bytes_of(&s->word_ends),
		"string_data", bytes_of(&s->word_data));
}

/* ---- scan() ---- */

static int fail_with(int error, const char *path)
{
	errno = error;
	PyErr_SetFromErrnoWithFilename(PyExc_OSError, path);
	return 0;
}

static int open_files(Scan *s, File *file, PyObject *paths, PyObject *sizes)
{
	if (PyList_GET_SIZE(sizes) != PyList_GET_SIZE(paths)) {
		PyErr_SetString(PyExc_ValueError, "each file needs a size");
		return 0;
	}
	for (int i = 0; i < (int)PyList_GET_SIZE(paths); i++) {
		if (!(file[i].path = PyUnicode_AsUTF8(PyList_GET_ITEM(paths, i)))) return 0;
		int64_t size = PyLong_AsLongLong(PyList_GET_ITEM(sizes, i));
		if (PyErr_Occurred()) return 0;
		Py_BEGIN_ALLOW_THREADS
		open_file(s, &file[i], size);
		Py_END_ALLOW_THREADS
		if (s->failed) return fail_with(s->failed, file[i].path);
	}
	return 1;
}

static int read_files(Work *w, int files, int64_t part_size)
{
	Py_BEGIN_ALLOW_THREADS
	w->part = cut_into_parts(w->file, files, part_size, &w->parts);
	if (w->part) read_all_parts(w);
	else if (w->parts) w->failed = ENOMEM;
	Py_END_ALLOW_THREADS
	return !w->failed || fail_with(w->failed, w->file[files - 1].path);
}

static PyObject *scan(PyObject *self, PyObject *args)
{
	PyObject *paths, *sizes, *rules, *columns, *witnesses, *result = NULL;
	Work w = {.threads = 1};
	long long text_limit, raw_limit, message_limit, index_step, part_size = PART_SIZE;
	if (!PyArg_ParseTuple(args, "O!O!O!O!i(LLLL)O!|iL", &PyList_Type, &paths, &PyList_Type, &sizes, &PyList_Type, &rules,
			&PyList_Type, &columns, &w.store, &text_limit, &raw_limit, &message_limit, &index_step, &PyTuple_Type, &witnesses,
			&w.threads, &part_size)) return NULL;
	if (w.threads > MAX_THREADS) w.threads = MAX_THREADS;
	if (part_size < 1) part_size = 1;
	int files = (int)PyList_GET_SIZE(paths);
	Scan *s = w.all = calloc(1, sizeof(Scan));
	w.file = calloc(files + 1, sizeof(File));
	if (!s || !w.file) { PyErr_NoMemory(); goto done; }
	s->text_limit = text_limit;
	s->raw_limit = raw_limit;
	s->message_limit = message_limit;
	s->index_step = index_step;
	if (read_witnesses(s, witnesses) && read_rules(s, rules, columns) && open_files(s, w.file, paths, sizes)
			&& read_files(&w, files, part_size))
		result = result_of(s, w.file, files);
done:
	for (int i = 0; w.file && i < files; i++) {
		if (w.file[i].map) munmap(w.file[i].map, w.file[i].size);
		free(w.file[i].index.data);
	}
	free(w.file);
	free(w.part);
	if (s) {
		free(s->rule);
		free_scan(s);
	}
	return result;
}

static PyMethodDef methods[] = {
	{"scan", scan, METH_VARARGS, "Scan the files of one debug log."},
	{NULL, NULL, 0, NULL}};
static struct PyModuleDef module = {PyModuleDef_HEAD_INIT, "_scan", NULL, -1, methods, NULL, NULL, NULL, NULL};

PyMODINIT_FUNC PyInit__scan(void)
{
	PyObject *m = PyModule_Create(&module);
	if (m && PyModule_AddStringConstant(m, "source_hash", SOURCE_HASH)) { Py_DECREF(m); return NULL; }
	return m;
}
