#define _GNU_SOURCE
#include "stateright.h"
#include <errno.h>
#include <json-c/json.h>
#include <limits.h>
#include <signal.h>

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#include <windows.h>
typedef HANDLE Channel;
#else
#include <fcntl.h>
#include <spawn.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <unistd.h>
typedef int Channel;
#endif

typedef struct json_object J;
#define put json_object_object_add
#define append json_object_array_add
#define at json_object_array_get_idx
#define len json_object_array_length
#define obj json_object_new_object
#define array json_object_new_array
#define str json_object_new_string
#define num json_object_new_int
#define drop json_object_put
#define VERSION "stateright/2"
static J *field(J *j, const char *k) { return json_object_object_get(j, k); }
static const char *text(J *j) {
  return json_object_is_type(j, json_type_string) ? json_object_get_string(j)
                                                  : NULL;
}
static int integer(J *j, int *v) {
  if (!json_object_is_type(j, json_type_int))
    return -1;
  int64_t n = json_object_get_int64(j);
  if (n < INT_MIN || n > INT_MAX)
    return -1;
  *v = (int)n;
  return 0;
}
static int eq(const char *a, const char *b) { return a && b && !strcmp(a, b); }
enum { HAS_STEP = 1, HAS_QUANTIFIER = 2, NEEDS_PATH = 4 };
struct predicate {
  sr_pred state;
  sr_transition step;
  void *ctx;
  unsigned flags;
};
struct bytes {
  unsigned char *data;
  size_t size, room;
};
// Distinct byte strings, numbered in first-seen order. Entries never move, so
// callers can keep a pointer to the data, which is also NUL-terminated.
struct entry {
  char *data;
  size_t size;
  uint64_t hash;
};
struct table {
  struct entry *entries;
  uint32_t *slots; // Entry number plus one. Zero is free.
  size_t count, room, mask;
};
struct sr_model {
  sr_next next;
  void *ctx;
  J *initial, *nodes, *queries, *names;
  struct predicate *preds;
  struct table states;
  // Rows name an action with its truth values by number, and likewise a state.
  struct table state_kinds, action_kinds;
  J *new_states, *new_actions; // Kinds the engine has not seen.
  struct bytes key, body;
  J *response;
  sr_result *results;
  sr_report report;
  char error[256];
  int invalid;
};
struct sr_row {
  sr_model *m;
  const char *source;
  const sr_hop *expected;
  size_t count;
  int matched, failed;
};
static int fail(sr_model *m, const char *s) {
  snprintf(m->error, sizeof m->error, "%s", s);
  return -1;
}
static int invalid(sr_model *m, const char *s) {
  m->invalid = 1;
  return fail(m, s);
}
const char *sr_error(const sr_model *m) {
  return m ? m->error : "invalid model or allocation failed";
}
sr_model *sr_new(sr_next next, void *ctx) {
  if (!next)
    return NULL;
  sr_model *m = calloc(1, sizeof *m);
  if (!m)
    return NULL;
  m->next = next;
  m->ctx = ctx;
  m->initial = array();
  m->nodes = array();
  m->queries = array();
  m->names = array();
  return m;
}
static int extend(struct bytes *b, const void *data, size_t n) {
  if (n > b->room - b->size) {
    size_t room = 2 * b->room + n + 64;
    void *p = realloc(b->data, room);
    if (!p)
      return -1;
    b->data = p;
    b->room = room;
  }
  if (n)
    memcpy(b->data + b->size, data, n);
  b->size += n;
  return 0;
}
static void encode(unsigned char *p, uint32_t v) {
  for (int i = 0; i < 4; i++)
    p[i] = (unsigned char)(v >> (8 * i));
}
static uint32_t word_at(const unsigned char *p) {
  return p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 |
         (uint32_t)p[3] << 24;
}
static int extend_word(struct bytes *b, uint32_t v) {
  unsigned char word[4];
  encode(word, v);
  return extend(b, word, sizeof word);
}
static void clear(struct table *t) {
  for (size_t i = 0; i < t->count; i++)
    free(t->entries[i].data);
  free(t->entries);
  free(t->slots);
  *t = (struct table){0};
}
static int grow(struct table *t) {
  size_t room = t->room ? 2 * t->room : 64;
  struct entry *e = realloc(t->entries, room * sizeof *e);
  if (!e)
    return -1;
  t->entries = e;
  uint32_t *slots = calloc(2 * room, sizeof *slots);
  if (!slots)
    return -1;
  free(t->slots);
  t->slots = slots;
  t->room = room;
  t->mask = 2 * room - 1;
  for (size_t i = 0; i < t->count; i++) {
    size_t j = e[i].hash & t->mask;
    while (slots[j])
      j = (j + 1) & t->mask;
    slots[j] = (uint32_t)i + 1;
  }
  return 0;
}
// Return the number of a byte string, adding it if needed, or -1.
static int number(struct table *t, const void *data, size_t size) {
  const unsigned char *p = data;
  uint64_t h = 14695981039346656037u; // FNV-1a
  for (size_t i = 0; i < size; i++)
    h = (h ^ p[i]) * 1099511628211u;
  h ^= h >> 32;
  if (t->count == t->room && (t->count >= INT_MAX || grow(t)))
    return -1;
  size_t j = h & t->mask;
  for (; t->slots[j]; j = (j + 1) & t->mask) {
    struct entry *e = t->entries + t->slots[j] - 1;
    if (e->hash == h && e->size == size && !memcmp(e->data, data, size))
      return (int)t->slots[j] - 1;
  }
  char *copy = malloc(size + 1);
  if (!copy)
    return -1;
  memcpy(copy, data, size);
  copy[size] = 0;
  t->entries[t->count] = (struct entry){copy, size, h};
  t->slots[j] = (uint32_t)++t->count;
  return (int)t->count - 1;
}
static void reset(sr_model *m) {
  for (size_t i = 0; i < m->report.count; i++) {
    const sr_trace *t = m->results[i].trace;
    if (t) {
      free((void *)t->prefix);
      free((void *)t->cycle);
      free((void *)t);
    }
  }
  free(m->results);
  m->results = NULL;
  m->report = (sr_report){0};
  drop(m->response);
  drop(m->new_states);
  drop(m->new_actions);
  m->response = m->new_states = m->new_actions = NULL;
  clear(&m->states);
  clear(&m->state_kinds);
  clear(&m->action_kinds);
  free(m->key.data);
  free(m->body.data);
  m->key = m->body = (struct bytes){0};
}
void sr_free(sr_model *m) {
  if (!m)
    return;
  reset(m);
  drop(m->initial);
  drop(m->nodes);
  drop(m->queries);
  drop(m->names);
  free(m->preds);
  free(m);
}
int sr_initial(sr_model *m, const char *s) {
  if (!m)
    return -1;
  if (!s)
    return invalid(m, "null initial state");
  append(m->initial, str(s));
  return 0;
}
static int node(sr_model *m, const char *op, const char *name, int l, int r,
                struct predicate p) {
  if (!m)
    return -1;
  if (!name || (!*name && (p.state || p.step)))
    return invalid(m, "invalid atom name");
  size_t i = len(m->nodes);
  if (i >= INT_MAX)
    return invalid(m, "too many nodes");
  void *v = realloc(m->preds, (i + 1) * sizeof *m->preds);
  if (!v)
    return invalid(m, "out of memory");
  m->preds = v;
  m->preds[i] = p;
  J *j = obj();
  put(j, "op", str(op));
  put(j, "name", str(name));
  put(j, "left", num(l));
  put(j, "right", num(r));
  append(m->nodes, j);
  return (int)i;
}
sr_formula sr_atom(sr_model *m, const char *name, sr_pred f, void *ctx) {
  if (m && !f)
    return invalid(m, "missing predicate");
  return node(m, "state", name, 0, 0, (struct predicate){f, NULL, ctx, 0});
}
sr_formula sr_step(sr_model *m, const char *name, sr_transition f, void *ctx) {
  if (m && !f)
    return invalid(m, "missing step predicate");
  return node(m, "step", name, 0, 0, (struct predicate){NULL, f, ctx, HAS_STEP});
}
static int valid(sr_model *m, int i) {
  return i >= 0 && (size_t)i < len(m->nodes);
}
sr_formula sr_apply(sr_model *m, sr_op op, int l, int r) {
  static const char *const ops[] = {
      "not",     "next",  "always",     "eventually", "and",     "or",
      "implies", "until", "weak_until", "release",    "leads_to",
      "exists",  "forall"};
  if (!m)
    return -1;
  int binary = op >= SR_AND && op <= SR_LEADS_TO;
  if ((unsigned)op > SR_FORALL || !valid(m, l) || (binary && !valid(m, r)))
    return invalid(m, "invalid formula");
  unsigned flags = m->preds[l].flags;
  if (binary)
    flags |= m->preds[r].flags;
  if (op == SR_EXISTS || op == SR_FORALL)
    flags = (flags & ~NEEDS_PATH) | HAS_QUANTIFIER;
  else if (op != SR_NOT && op != SR_AND && op != SR_OR && op != SR_IMPLIES)
    flags |= NEEDS_PATH;
  return node(m, ops[op], "", l, binary ? r : 0,
              (struct predicate){.flags = flags});
}
int sr_query(sr_model *m, const char *name, sr_kind k, int root,
             const sr_fair *fs, size_t n) {
  static const char *const kinds[] = {"invariant", "reach", "recover", "ltl",
                                      "ctlstar"};
  if (!m)
    return -1;
  if (!name || !*name || (unsigned)k > SR_CTLSTAR || !valid(m, root) ||
      (k < SR_LTL && !m->preds[root].state) || (n && (!fs || k < SR_LTL)) ||
      (k == SR_LTL && (m->preds[root].flags & HAS_QUANTIFIER)) ||
      (k == SR_CTLSTAR && (m->preds[root].flags & (HAS_STEP | NEEDS_PATH))))
    return invalid(m, "invalid query");
  for (size_t i = 0; i < len(m->names); i++)
    if (eq(text(at(m->names, i)), name))
      return invalid(m, "duplicate query");
  J *fair = array();
  for (size_t i = 0; i < n; i++) {
    if (!valid(m, fs[i].step) || !m->preds[fs[i].step].step) {
      drop(fair);
      return invalid(m, "invalid fairness class");
    }
    J *a = obj();
    put(a, "id", num(fs[i].step));
    put(a, "strong", json_object_new_boolean(fs[i].strong));
    append(fair, a);
  }
  J *q = obj();
  put(q, "kind", str(kinds[k]));
  put(q, "root", num(root));
  put(q, "fair", fair);
  append(m->queries, q);
  append(m->names, str(name));
  return 0;
}
static int intern(sr_model *m, const char *s) {
  return number(&m->states, s, strlen(s));
}
static const char *state(sr_model *m, J *id) {
  int i;
  if (integer(id, &i) || i < 0 || (size_t)i >= m->states.count)
    return NULL;
  return m->states.entries[i].data;
}
// Number the atoms that hold on state s, or on its step to t with action a.
static int kind(sr_model *m, const char *s, const char *a, const char *t) {
  struct bytes *key = &m->key;
  uint32_t count = 0;
  key->size = 0;
  if (extend_word(key, 0))
    return -1;
  for (size_t i = 0; i < len(m->nodes); i++) {
    struct predicate p = m->preds[i];
    int b = 0;
    if (a && p.step)
      b = p.step(p.ctx, s, a, t);
    if (!a && p.state)
      b = p.state(p.ctx, s);
    if (b != 0 && b != 1)
      return -1;
    if (b && (count++, extend_word(key, (uint32_t)i)))
      return -1;
  }
  encode(key->data, count);
  if (a && extend(key, a, strlen(a)))
    return -1;
  struct table *kinds = a ? &m->action_kinds : &m->state_kinds;
  size_t known = kinds->count;
  int id = number(kinds, key->data, key->size);
  if (id < 0 || kinds->count == known)
    return id;
  J *truth = array();
  for (uint32_t i = 1; i <= count; i++)
    append(truth, num((int)word_at(key->data + 4 * i)));
  if (a) {
    J *j = obj();
    put(j, "name", str(a));
    put(j, "truth", truth);
    append(m->new_actions, j);
  } else
    append(m->new_states, truth);
  return id;
}
int sr_emit(sr_row *r, const char *action, const char *to) {
  if (!r)
    return -1;
  if (r->failed || !action || !*action || !to)
    return r->failed = -1;
  if (r->expected) {
    const sr_hop *h = r->expected;
    if (h->slot >= 0 && (size_t)h->slot == r->count)
      r->matched = eq(h->action, action) && eq(h->to, to);
  } else {
    int id = intern(r->m, to), k = kind(r->m, r->source, action, to);
    if (id < 0 || k < 0 || extend_word(&r->m->body, (uint32_t)k) ||
        extend_word(&r->m->body, (uint32_t)id))
      return r->failed = -1;
  }
  r->count++;
  return 0;
}
int sr_replay(sr_model *m, sr_mode mode, const sr_trace *t) {
  if (!m)
    return -1;
  if (!t || !t->start || (unsigned)mode > SR_TLC ||
      (t->prefix_len && !t->prefix) || (t->cycle_len && !t->cycle))
    return fail(m, "invalid trace");
  const char *s = NULL;
  for (size_t i = 0; i < len(m->initial); i++)
    if (eq(t->start, text(at(m->initial, i))))
      s = t->start;
  if (!s)
    return fail(m, "invalid initial state");
  for (int part = 0; part < 2; part++) {
    const char *entry = s;
    size_t n = part ? t->cycle_len : t->prefix_len;
    for (size_t i = 0; i < n; i++) {
      const sr_hop *h = (part ? t->cycle : t->prefix) + i;
      sr_row row = {.m = m, .source = s, .expected = h};
      if (m->next(m->ctx, s, &row) || row.failed)
        return fail(m, "replay callback failed");
      if (h->slot == -1)
        row.matched =
            (mode == SR_TLC || !row.count) && eq(h->action, "") && eq(h->to, s);
      if (!row.matched)
        return fail(m, "invalid slot, action or target");
      s = h->to;
    }
    if (part && !eq(entry, s))
      return fail(m, "open cycle");
  }
  return 0;
}
static int decode_hops(sr_model *m, J *a, const sr_hop **out, size_t *n) {
  if (!json_object_is_type(a, json_type_array))
    return -1;
  *n = len(a);
  sr_hop *h = calloc(*n, sizeof *h);
  *out = h;
  if (*n && !h)
    return -1;
  for (size_t i = 0; i < *n; i++) {
    J *j = at(a, i);
    h[i].action = text(field(j, "action"));
    h[i].to = state(m, field(j, "to"));
    if (integer(field(j, "slot"), &h[i].slot) || !h[i].action || !h[i].to)
      return -1;
  }
  return 0;
}
static int decode(sr_model *m, sr_options o) {
  J *msg = m->response, *results = field(msg, "results"),
    *g = field(msg, "complete");
  const char *backend = text(field(msg, "backend"));
  if (!eq(backend, o.backend == SR_BOTH ? "both"
                   : o.backend == SR_TL ? "stateright-tl"
                                        : "stateright") ||
      !json_object_is_type(results, json_type_array) ||
      len(results) != len(m->queries))
    return fail(m, "wrong backend or result count");
  sr_report *r = &m->report;
  r->backend = backend;
  r->mode = o.mode;
  if (g) {
    int s, e, d;
    if (integer(field(g, "states"), &s) || integer(field(g, "edges"), &e) ||
        integer(field(g, "depth"), &d) || s <= 0 ||
        (size_t)s != m->states.count || e < s || d < 0 || d >= s)
      return fail(m, "invalid graph stats");
    r->complete = 1;
    r->states = s;
    r->edges = e;
    r->depth = d;
  }
  m->results = calloc(len(results), sizeof *m->results);
  if (!m->results)
    return fail(m, "out of memory");
  r->count = len(results);
  r->results = m->results;
  for (size_t i = 0; i < r->count; i++) {
    J *x = at(results, i), *j = field(x, "trace");
    sr_result *y = m->results + i;
    y->name = text(at(m->names, i));
    y->verdict = text(field(x, "verdict"));
    y->reason = text(field(x, "reason"));
    if (!y->reason)
      y->reason = "";
    const char *kind = text(field(at(m->queries, i), "kind"));
    int reach = eq(kind, "reach");
    // A fair CTL* violation may include a path. Other branching ones do not.
    int fair = eq(kind, "ctlstar") && len(field(at(m->queries, i), "fair"));
    if (eq(y->verdict, "Inconclusive")) {
      if (j || !*y->reason)
        return fail(m, "missing inconclusive reason");
      continue;
    }
    if (!g || !eq(y->verdict, j ? (reach ? "Witness" : "Violated")
                                : (reach ? "Unreachable" : "Verified")))
      return fail(m, "invalid verdict");
    if (j) {
      sr_trace *t = calloc(1, sizeof *t);
      if (!t)
        return fail(m, "out of memory");
      y->trace = t;
      t->start = state(m, field(j, "start"));
      if (decode_hops(m, field(j, "prefix"), &t->prefix, &t->prefix_len) ||
          decode_hops(m, field(j, "cycle"), &t->cycle, &t->cycle_len) ||
          (t->cycle_len ? !eq(kind, "ltl") && !fair : eq(kind, "ltl")))
        return fail(m, "malformed trace");
      if (sr_replay(m, o.mode, t))
        return -1;
    }
  }
  return 0;
}
// A full-duplex socket gives each check a private channel. MSG_NOSIGNAL
// avoids changing the host program's process-wide SIGPIPE disposition.
#ifdef _WIN32
static int send_all(Channel fd, const void *data, size_t left) {
  const char *p = data;
  DWORD sent;
  while (left) {
    if (!WriteFile(fd, p, (DWORD)(left > 65536 ? 65536 : left), &sent, NULL) ||
        !sent)
      return -1;
    p += sent;
    left -= sent;
  }
  return 0;
}
static int line_read(char **line, size_t *cap, FILE *stream) {
  size_t n = 0;
  int ch;
  while ((ch = getc(stream)) != EOF) {
    if (n + 2 > *cap) {
      size_t size = *cap ? 2 * (*cap) : 512;
      char *tmp = realloc(*line, size);
      if (!tmp)
        return -1;
      *line = tmp;
      *cap = size;
    }
    (*line)[n++] = (char)ch;
    if (ch == '\n') {
      (*line)[n] = 0;
      return 1;
    }
  }
  return -1;
}
#else
#define line_read getline
#ifdef __APPLE__
#ifndef MSG_NOSIGNAL
#define MSG_NOSIGNAL 0
#endif
#endif
static int send_all(int fd, const void *data, size_t left) {
  const char *p = data;
  while (left) {
    ssize_t n = send(fd, p, left, MSG_NOSIGNAL);
    if (n < 0 && errno == EINTR)
      continue;
    if (n <= 0)
      return -1;
    p += n;
    left -= n;
  }
  return 0;
}
#endif
static const char *plain(J *j) {
  return json_object_to_json_string_ext(j, JSON_C_TO_STRING_PLAIN);
}
static int expand(sr_model *m, size_t id) {
  const char *s = m->states.entries[id].data;
  sr_row row = {.m = m, .source = s};
  size_t start = m->body.size;
  int k = kind(m, s, NULL, NULL);
  if (k < 0 || extend_word(&m->body, (uint32_t)k) || extend_word(&m->body, 0) ||
      m->next(m->ctx, s, &row) || row.failed)
    return -1;
  encode(m->body.data + start + 4, (uint32_t)row.count);
  return 0;
}
// A block ends early at this many bytes, so large rows do not pile up.
#define BLOCK_BYTES (1 << 20)
// Send the row of from and of the known states after it, at most count.
static int send_rows(sr_model *m, Channel fd, size_t from, size_t count,
                     size_t *failed_row) {
  size_t n = 0;
  m->body.size = 0;
  for (; n < count && from + n < m->states.count && m->body.size < BLOCK_BYTES;
       n++) {
    size_t end = m->body.size;
    if (from + n == *failed_row || expand(m, from + n)) {
      if (!n)
        return fail(m, "state or transition callback failed");
      // C++ retains the original exception. Never retry this callback.
      *failed_row = from + n;
      m->body.size = end;
      break;
    }
  }
  const char *kinds = "";
  J *j = NULL;
  if (len(m->new_states) || len(m->new_actions)) {
    j = obj();
    put(j, "states", m->new_states);
    put(j, "actions", m->new_actions);
    m->new_states = array();
    m->new_actions = array();
    kinds = plain(j);
  }
  unsigned char head[12];
  encode(head, (uint32_t)n);
  encode(head + 4, (uint32_t)strlen(kinds));
  encode(head + 8, (uint32_t)(m->body.size / 4));
  int rc = send_all(fd, head, sizeof head) ||
           send_all(fd, kinds, strlen(kinds)) ||
           send_all(fd, m->body.data, m->body.size);
  drop(j);
  return rc ? fail(m, "engine write error") : 0;
}
static J *request(sr_model *m, sr_options o) {
  J *j = obj(), *initial = array(), *bounds = obj();
  put(j, "initial", initial);
  for (size_t i = 0; i < len(m->initial); i++)
    append(initial, num(intern(m, text(at(m->initial, i)))));
  put(j, "version", str(VERSION));
  put(j, "mode", str(o.mode == SR_TLC ? "Tlc" : "Terminal"));
  put(j, "limits", bounds);
  const char *keys[] = {"states", "edges", "depth", "product_nodes",
                        "product_edges"};
  const uint64_t limits[] = {o.states, o.edges, o.depth, o.product_nodes,
                             o.product_edges};
  for (size_t i = 0; i < 5; i++)
    if (limits[i])
      put(bounds, keys[i], json_object_new_uint64(limits[i]));
  put(j, "nodes", json_object_get(m->nodes));
  put(j, "queries", json_object_get(m->queries));
  return j;
}
static int exchange(sr_model *m, sr_options o, FILE *stream, Channel fd) {
  J *req = request(m, o);
  const char *line_out = plain(req);
  int rc = send_all(fd, line_out, strlen(line_out)) || send_all(fd, "\n", 1);
  drop(req);
  if (rc)
    return fail(m, "could not write request");
  char *line = NULL;
  size_t cap = 0;
  size_t failed_row = SIZE_MAX;
  while (line_read(&line, &cap, stream) > 0) {
    J *msg = json_tokener_parse(line);
    if (!eq(text(field(msg, "version")), VERSION)) {
      drop(msg);
      free(line);
      return fail(m, "malformed engine message");
    }
    J *id = field(msg, "expand");
    if (!id) {
      m->response = msg;
      free(line);
      return 0;
    }
    int from, count;
    rc = integer(id, &from) || integer(field(msg, "count"), &count) ||
         from < 0 || (size_t)from >= m->states.count || count < 1;
    drop(msg);
    if (rc)
      fail(m, "unknown state or count");
    else
      rc = send_rows(m, fd, (size_t)from, (size_t)count, &failed_row);
    if (rc) {
      free(line);
      return -1;
    }
  }
  free(line);
  return fail(m, "engine closed without a report");
}
#ifdef _WIN32
// Windows uses separate anonymous pipes. Restrict inheritance to the three
// standard streams so a checker cannot keep unrelated host handles alive.
static const sr_report *run_native(sr_model *m, sr_options o, const char *exe) {
  SECURITY_ATTRIBUTES sa = {sizeof(sa), NULL, TRUE};
  HANDLE rd = NULL, wr = NULL, child_in = NULL, child_out = NULL, err = NULL;
  STARTUPINFOEXW si = {0};
  PROCESS_INFORMATION pi = {0};
  FILE *f = NULL;
  int rc = -1;
  DWORD status = 1;
  SIZE_T bytes = 0;
  int length =
      MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, exe, -1, NULL, 0);
  wchar_t *cmd = calloc((size_t)length + 2, sizeof(wchar_t));
  if (length <= 1 || !cmd || strchr(exe, '"'))
    goto finish;
  cmd[0] = L'"';
  MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, exe, -1, cmd + 1, length);
  cmd[length] = L'"';
  if (!CreatePipe(&child_in, &wr, &sa, 0) ||
      !CreatePipe(&rd, &child_out, &sa, 0) ||
      !SetHandleInformation(wr, HANDLE_FLAG_INHERIT, 0) ||
      !SetHandleInformation(rd, HANDLE_FLAG_INHERIT, 0))
    goto finish;
  if (!DuplicateHandle(GetCurrentProcess(), GetStdHandle(STD_ERROR_HANDLE),
                       GetCurrentProcess(), &err, 0, TRUE,
                       DUPLICATE_SAME_ACCESS))
    goto finish;
  HANDLE pass[] = {child_in, child_out, err};
  InitializeProcThreadAttributeList(NULL, 1, 0, &bytes);
  si.lpAttributeList = malloc(bytes);
  if (!si.lpAttributeList)
    goto finish;
  if (!InitializeProcThreadAttributeList(si.lpAttributeList, 1, 0, &bytes)) {
    free(si.lpAttributeList);
    si.lpAttributeList = NULL;
    goto finish;
  }
  if (!UpdateProcThreadAttribute(si.lpAttributeList, 0,
                                 PROC_THREAD_ATTRIBUTE_HANDLE_LIST, pass,
                                 sizeof(pass), NULL, NULL))
    goto finish;
  si.StartupInfo.cb = sizeof(si);
  si.StartupInfo.dwFlags = STARTF_USESTDHANDLES;
  si.StartupInfo.hStdInput = child_in;
  si.StartupInfo.hStdOutput = child_out;
  si.StartupInfo.hStdError = err;
  if (!CreateProcessW(NULL, cmd, NULL, NULL, TRUE, EXTENDED_STARTUPINFO_PRESENT,
                      NULL, NULL, &si.StartupInfo, &pi))
    goto finish;
  CloseHandle(pi.hThread);
  CloseHandle(child_in);
  child_in = NULL;
  CloseHandle(child_out);
  child_out = NULL;
  int fd = _open_osfhandle((intptr_t)rd, _O_RDONLY | _O_BINARY);
  if (fd < 0)
    goto finish;
  rd = NULL;
  f = _fdopen(fd, "rb");
  if (!f) {
    _close(fd);
    goto finish;
  }
  rc = exchange(m, o, f, wr);
finish:
  if (si.lpAttributeList) {
    DeleteProcThreadAttributeList(si.lpAttributeList);
    free(si.lpAttributeList);
  }
  free(cmd);
  if (f)
    fclose(f);
  if (rd)
    CloseHandle(rd);
  if (wr)
    CloseHandle(wr);
  if (child_in)
    CloseHandle(child_in);
  if (child_out)
    CloseHandle(child_out);
  if (err)
    CloseHandle(err);
  if (pi.hProcess) {
    if (rc)
      TerminateProcess(pi.hProcess, 1);
    WaitForSingleObject(pi.hProcess, INFINITE);
    GetExitCodeProcess(pi.hProcess, &status);
    CloseHandle(pi.hProcess);
  }
  if (rc || status) {
    if (!m->error[0])
      fail(m, "unable to start or run Windows checker");
    return NULL;
  }
  return decode(m, o) ? NULL : &m->report;
}
#else
extern char **environ;
static const sr_report *run_native(sr_model *m, sr_options o, const char *exe) {
  int fd[2];
#ifdef __APPLE__
  int one = 1;
  if (socketpair(AF_UNIX, SOCK_STREAM, 0, fd)) {
    fail(m, strerror(errno));
    return NULL;
  }
  if (fcntl(fd[0], F_SETFD, FD_CLOEXEC) || fcntl(fd[1], F_SETFD, FD_CLOEXEC) ||
      setsockopt(fd[0], SOL_SOCKET, SO_NOSIGPIPE, &one, sizeof one)) {
    close(fd[0]);
    close(fd[1]);
    fail(m, "socket setup failed");
    return NULL;
  }
#else
  if (socketpair(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0, fd)) {
    fail(m, strerror(errno));
    return NULL;
  }
#endif
  posix_spawn_file_actions_t actions;
  int err = posix_spawn_file_actions_init(&actions);
  pid_t pid;
  if (!err) {
    err = posix_spawn_file_actions_adddup2(&actions, fd[1], STDIN_FILENO);
    if (!err)
      err = posix_spawn_file_actions_adddup2(&actions, fd[1], STDOUT_FILENO);
    if (!err)
      err = posix_spawnp(&pid, exe, &actions, NULL,
                         (char *[]){(char *)exe, NULL}, environ);
    posix_spawn_file_actions_destroy(&actions);
  }
  close(fd[1]);
  if (err) {
    close(fd[0]);
    fail(m, strerror(err));
    return NULL;
  }
  FILE *f = fdopen(fd[0], "r");
  int rc = f ? exchange(m, o, f, fd[0]) : fail(m, strerror(errno));
  if (f)
    fclose(f);
  else
    close(fd[0]);
  if (rc)
    kill(pid, SIGKILL);
  int status;
  pid_t w;
  do {
    w = waitpid(pid, &status, 0);
  } while (w < 0 && errno == EINTR);
  if (rc)
    return NULL;
  if (w < 0 || !WIFEXITED(status) || WEXITSTATUS(status)) {
    fail(m, "engine failed");
    return NULL;
  }
  return decode(m, o) ? NULL : &m->report;
}
#endif
const sr_report *sr_check(sr_model *m, sr_options o) {
  if (!m || m->invalid)
    return NULL;
  reset(m);
  m->error[0] = 0;
  if (!len(m->initial) || !len(m->queries) || (unsigned)o.backend > SR_BOTH ||
      (unsigned)o.mode > SR_TLC) {
    fail(m, "invalid model or options");
    return NULL;
  }
  m->new_states = array();
  m->new_actions = array();
  const char *exe = o.engine ? o.engine
                             : (o.backend == SR_BOTH ? "stateright-both"
                                : o.backend == SR_TL ? "stateright-engine"
                                                     : "stateright-upstream");
  return run_native(m, o, exe);
}
