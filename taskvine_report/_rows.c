/* The loops of rows.py that need the result of an earlier row, so that Polars and NumPy cannot do them at once.
 * Every array comes in as a buffer of 8 byte numbers without gaps, and rows.py says what each function does. */

#define PY_SSIZE_T_CLEAN
#include <Python.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

/* The Arrow C data interface, through which Polars takes a column from C without a copy. */

struct ArrowSchema {
	const char *format, *name, *metadata;
	int64_t flags, n_children;
	struct ArrowSchema **children, *dictionary;
	void (*release)(struct ArrowSchema *);
	void *private_data;
};

struct ArrowArray {
	int64_t length, null_count, offset, n_buffers, n_children;
	const void **buffers;
	struct ArrowArray **children, *dictionary;
	void (*release)(struct ArrowArray *);
	void *private_data;
};

static void release_schema(struct ArrowSchema *s) { s->release = NULL; }

static void drop_schema(PyObject *capsule)
{
	struct ArrowSchema *s = PyCapsule_GetPointer(capsule, "arrow_schema");
	if (s && s->release) s->release(s);
	free(s);
}

static void drop_array(PyObject *capsule)
{
	struct ArrowArray *a = PyCapsule_GetPointer(capsule, "arrow_array");
	if (a && a->release) a->release(a);
	free(a);
}

/* ---- the copies of files at workers ---- */

typedef struct { const int64_t *key, *line, *time; int64_t n, at; } Stream;
typedef struct { int64_t key, open; } Pair;		/* open is the copy that is there times 2, or -2, plus 1 when the manager asked for one */
enum { BROUGHT, REPORTED, GONE, ASKED };		/* the first four streams, and all after them are like the fourth */
#define STREAMS 12

typedef struct { Pair *slot; size_t room, used; } Pairs;

static size_t pair_at(const Pairs *p, int64_t key)
{
	uint64_t h = (uint64_t)key * 0x9E3779B97F4A7C15ull;
	return (h ^ (h >> 32)) & (p->room - 1);
}

static Pair *pair_of(Pairs *p, int64_t key)
{
	if (p->used * 5 >= p->room * 3) {
		Pairs wide = {malloc(p->room * 2 * sizeof(Pair)), p->room * 2, p->used};
		if (!wide.slot) return NULL;
		memset(wide.slot, 0xff, wide.room * sizeof(Pair));
		for (size_t i = 0; i < p->room; i++) {
			if (p->slot[i].key < 0) continue;
			size_t at = pair_at(&wide, p->slot[i].key);
			while (wide.slot[at].key >= 0) at = (at + 1) & (wide.room - 1);
			wide.slot[at] = p->slot[i];
		}
		free(p->slot);
		*p = wide;
	}
	size_t at = pair_at(p, key);
	while (p->slot[at].key != key && p->slot[at].key >= 0) at = (at + 1) & (p->room - 1);
	if (p->slot[at].key < 0) {
		p->slot[at] = (Pair){key, -2};
		p->used++;
	}
	return &p->slot[at];
}

/* All streams are walked once in the order of their lines, and in one line a file is asked for first.  For each copy out
 * gets the place in its stream, doubled and with 1 added for a report, and then the time, the line and the kind of its end,
 * which are left alone when it has none.  A report about a copy that is there, or in a line that brought a file, is none. */
static int64_t find_copies(Stream *s, int streams, int64_t *row, int64_t *end, int64_t *end_line, int8_t *why, int8_t *asked)
{
	Pairs pairs = {malloc(4096 * sizeof(Pair)), 4096, 0};
	int64_t found = 0, brought = -1;
	if (!pairs.slot) return -1;
	memset(pairs.slot, 0xff, 4096 * sizeof(Pair));
	for (;;) {
		int which = -1;
		int64_t line = INT64_MAX;
		for (int k = 0; k < streams; k++)
			if (s[k].at < s[k].n && (s[k].line[s[k].at] < line || (k >= ASKED && s[k].line[s[k].at] == line))) { which = k; line = s[k].line[s[k].at]; }
		if (which < 0) break;
		Stream *of = &s[which];
		int64_t i = of->at++;
		if (i + 12 < of->n) __builtin_prefetch(&pairs.slot[pair_at(&pairs, of->key[i + 12])], 1);
		if (which == BROUGHT) brought = line;
		if (which == REPORTED && brought == line) continue;
		Pair *pair = pair_of(&pairs, of->key[i]);
		if (!pair) { found = -1; break; }
		int64_t open = pair->open >> 1, had = pair->open & 1;
		if (which >= ASKED) { pair->open |= 1; continue; }
		if (which == REPORTED && open >= 0) continue;
		if (open >= 0) {
			end[open] = of->time[i];
			end_line[open] = line;
			why[open] = which == BROUGHT;
		}
		if (which == GONE) { pair->open = -2 | had; continue; }
		row[found] = i << 1 | which;
		asked[found] = (int8_t)had;
		pair->open = found++ << 1 | had;
	}
	free(pairs.slot);
	return found;
}

static PyObject *copies(PyObject *self, PyObject *args)
{
	PyObject *list, *out[5] = {NULL, NULL, NULL, NULL, NULL}, *result = NULL;
	if (!PyArg_ParseTuple(args, "O!", &PyList_Type, &list)) return NULL;
	int streams = (int)PyList_GET_SIZE(list), got = 0, good = streams >= 3 && streams <= STREAMS;
	Py_buffer b[STREAMS][3];
	Stream s[STREAMS];
	if (!good) PyErr_SetString(PyExc_ValueError, "a wrong number of lists");
	for (; good && got < streams; got++) {
		if (!PyArg_ParseTuple(PyList_GET_ITEM(list, got), "y*y*y*", &b[got][0], &b[got][1], &b[got][2])) { good = 0; break; }
		s[got] = (Stream){b[got][0].buf, b[got][1].buf, b[got][2].buf, b[got][0].len / 8, 0};
		if (b[got][1].len != b[got][0].len || (got < ASKED && b[got][2].len != b[got][0].len)) { PyErr_SetString(PyExc_ValueError, "columns differ in length"); good = 0; got++; break; }
	}
	if (good) {
		int64_t most = s[BROUGHT].n + s[REPORTED].n, found = -1;
		for (int i = 0; good && i < 5; i++) good = (out[i] = PyBytes_FromStringAndSize(NULL, most * (i < 3 ? 8 : 1))) != NULL;
		if (good) {
			void *to[5];
			for (int i = 0; i < 5; i++) to[i] = PyBytes_AS_STRING(out[i]);
			Py_BEGIN_ALLOW_THREADS
			for (int64_t i = 0; i < most; i++) { ((int64_t *)to[1])[i] = INT64_MIN; ((int64_t *)to[2])[i] = INT64_MIN; ((int8_t *)to[3])[i] = -1; }
			found = find_copies(s, streams, to[0], to[1], to[2], to[3], to[4]);
			Py_END_ALLOW_THREADS
			if (found < 0) PyErr_NoMemory();
			else result = Py_BuildValue("LOOOOO", (long long)found, out[0], out[1], out[2], out[3], out[4]);
		}
	}
	for (int i = 0; i < 5; i++) Py_XDECREF(out[i]);
	for (int k = 0; k < got; k++) for (int i = 0; i < 3; i++) PyBuffer_Release(&b[k][i]);
	return result;
}

/* ---- words as a column of text, through the Arrow C data interface that Polars reads ---- */

typedef struct { PyObject_HEAD Py_buffer data, stops; } Texts;


static void release_array(struct ArrowArray *a)
{
	free((void *)a->buffers[1]);
	free((void *)a->buffers[2]);
	free(a->buffers);
	a->release = NULL;
}

/* The memory is a copy that needs no Python, since Polars may let go of it in a thread of its own. */
static PyObject *texts_array(Texts *self, PyObject *args, PyObject *names)
{
	struct ArrowSchema *s = calloc(1, sizeof(*s));
	struct ArrowArray *a = calloc(1, sizeof(*a));
	const void **buffers = calloc(3, sizeof(void *));
	void *stops = malloc(self->stops.len), *data = malloc(self->data.len + 1);
	PyObject *one = NULL, *two = NULL;
	if (!s || !a || !buffers || !stops || !data) {
		free(s); free(a); free(buffers); free(stops); free(data);
		return PyErr_NoMemory();
	}
	memcpy(stops, self->stops.buf, self->stops.len);
	memcpy(data, self->data.buf, self->data.len);
	buffers[1] = stops;
	buffers[2] = data;
	*s = (struct ArrowSchema){.format = "U", .name = "text", .release = release_schema};
	*a = (struct ArrowArray){.length = self->stops.len / 8 - 1, .n_buffers = 3, .buffers = buffers, .release = release_array};
	if (!(one = PyCapsule_New(s, "arrow_schema", drop_schema))) free(s);
	if (!(two = PyCapsule_New(a, "arrow_array", drop_array))) { release_array(a); free(a); }
	if (one && two) return Py_BuildValue("(NN)", one, two);
	Py_XDECREF(one);
	Py_XDECREF(two);
	return NULL;
}

static PyObject *texts_new(PyTypeObject *type, PyObject *args, PyObject *names)
{
	Texts *self = (Texts *)type->tp_alloc(type, 0);
	if (self && !PyArg_ParseTuple(args, "y*y*", &self->data, &self->stops)) { Py_DECREF(self); return NULL; }
	if (!self) return NULL;
	const int64_t *stops = self->stops.buf;
	Py_ssize_t n = self->stops.len / 8;
	int good = n > 0 && !stops[0] && stops[n - 1] == self->data.len;
	for (Py_ssize_t i = 1; good && i < n; i++) good = stops[i] >= stops[i - 1];
	if (!good) { Py_DECREF(self); PyErr_SetString(PyExc_ValueError, "the words do not fill the text"); return NULL; }
	return (PyObject *)self;
}

static void texts_free(Texts *self)
{
	PyBuffer_Release(&self->data);
	PyBuffer_Release(&self->stops);
	Py_TYPE(self)->tp_free((PyObject *)self);
}

static PyMethodDef texts_methods[] = {{"__arrow_c_array__", (PyCFunction)(void (*)(void))texts_array, METH_VARARGS | METH_KEYWORDS, "The words for a reader of Arrow data."}, {NULL, NULL, 0, NULL}};
static PyTypeObject TextsType = {
	PyVarObject_HEAD_INIT(NULL, 0).tp_name = "taskvine_report._rows.Texts", .tp_basicsize = sizeof(Texts), .tp_flags = Py_TPFLAGS_DEFAULT,
	.tp_new = texts_new, .tp_dealloc = (destructor)texts_free, .tp_methods = texts_methods};

/* How often there is each change from one of a few states to another, and the word that stands with each number, or None when
 * a number is no state or has two words. */
static PyObject *changes(PyObject *self, PyObject *args)
{
	enum { STATES = 16 };
	Py_buffer b[4];
	int states, good = 1;
	if (!PyArg_ParseTuple(args, "y*y*y*y*i", &b[0], &b[1], &b[2], &b[3], &states)) return NULL;
	int64_t count[STATES * STATES] = {0}, word[STATES];
	const int64_t n = b[0].len / 8, *old = b[0].buf, *new = b[1].buf;
	const int32_t *said_old = b[2].buf, *said_new = b[3].buf;
	PyObject *out = NULL;
	if (states < 1 || states > STATES || b[1].len != n * 8 || b[2].len != n * 4 || b[3].len != n * 4) {
		PyErr_SetString(PyExc_ValueError, "the columns differ in length or there are too many states");
		goto done;
	}
	for (int i = 0; i < STATES; i++) word[i] = -1;
	Py_BEGIN_ALLOW_THREADS
	for (int64_t i = 0; i < n; i++) {
		if ((uint64_t)old[i] >= (uint64_t)states || (uint64_t)new[i] >= (uint64_t)states) { good = 0; break; }
		if (word[old[i]] != said_old[i]) { if (word[old[i]] != -1) { good = 0; break; } word[old[i]] = said_old[i]; }
		if (word[new[i]] != said_new[i]) { if (word[new[i]] != -1) { good = 0; break; } word[new[i]] = said_new[i]; }
		count[old[i] * states + new[i]]++;
	}
	Py_END_ALLOW_THREADS
	out = good ? Py_BuildValue("(y#y#)", (char *)count, (Py_ssize_t)states * states * 8, (char *)word, (Py_ssize_t)states * 8) : Py_NewRef(Py_None);
done:
	for (int i = 0; i < 4; i++) PyBuffer_Release(&b[i]);
	return out;
}

/* For changes in the order of their tasks, the number of tasks, of changes that do not begin where the last one of the task
 * ended, and of first ones that do not begin with the state 0. */
static PyObject *chain(PyObject *self, PyObject *args)
{
	Py_buffer b[3];
	if (!PyArg_ParseTuple(args, "y*y*y*", &b[0], &b[1], &b[2])) return NULL;
	const int64_t n = b[0].len / 8, *task = b[0].buf, *old = b[1].buf, *new = b[2].buf;
	int64_t tasks = 0, broken = 0, late = 0;
	PyObject *out = NULL;
	if (b[1].len != b[0].len || b[2].len != b[0].len) PyErr_SetString(PyExc_ValueError, "the columns differ in length");
	else {
		Py_BEGIN_ALLOW_THREADS
		for (int64_t i = 0; i < n; i++) {
			const int first = !i || task[i] != task[i - 1];
			tasks += first;
			if (first) late += old[i] != 0;
			else broken += old[i] != new[i - 1];
		}
		Py_END_ALLOW_THREADS
		out = Py_BuildValue("(LLL)", (long long)tasks, (long long)broken, (long long)late);
	}
	for (int i = 0; i < 3; i++) PyBuffer_Release(&b[i]);
	return out;
}

static PyMethodDef methods[] = {
	{"changes", changes, METH_VARARGS, "How often there is each change of a state."},
	{"chain", chain, METH_VARARGS, "Whether each change of a state begins where the last one ended."},
	{"copies", copies, METH_VARARGS, "The copies of files at workers, from what was brought, reported, deleted and asked for."},
	{NULL, NULL, 0, NULL}};
static struct PyModuleDef module = {PyModuleDef_HEAD_INIT, "_rows", NULL, -1, methods, NULL, NULL, NULL, NULL};

PyMODINIT_FUNC PyInit__rows(void)
{
	PyObject *m = PyModule_Create(&module);
	if (m && (PyModule_AddType(m, &TextsType) || PyModule_AddStringConstant(m, "source_hash", SOURCE_HASH))) {
		Py_DECREF(m);
		return NULL;
	}
	return m;
}
