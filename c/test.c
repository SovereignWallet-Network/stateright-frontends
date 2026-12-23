#include "stateright.h"
#include <assert.h>
#include <string.h>
static int next(void *ctx, const char *s, sr_row *row) {
  if (*(int *)ctx)
    return -1;
  if (strcmp(s, "0"))
    return 0;
  return sr_emit(row, "send Δ", "1") || sr_emit(row, "send Δ", "2");
}
static int once(void *ctx, const char *s, sr_row *row) {
  if (*s == '2' && ++*(int *)ctx == 1)
    return -1;
  char to[2] = {(char)(*s + 1), 0};
  return *s == '4' ? 0 : sr_emit(row, "step", to);
}
// Fails past the state where the limits below stop the search.
static int chain(void *ctx, const char *s, sr_row *row) {
  (void)ctx;
  char to[2] = {(char)(s[0] + 1), 0};
  if (s[0] == '6')
    return -1;
  return sr_emit(row, s[0] == '0' ? "start" : "go", to) ||
         sr_emit(row, "stay", s);
}
static int any(void *ctx, const char *s) { return ctx == NULL && *s; }
static int target(void *ctx, const char *s) { return !strcmp(s, ctx); }
static int retry(void *ctx, const char *s, sr_row *row) {
  (void)ctx;
  if (strcmp(s, "0"))
    return 0;
  return sr_emit(row, "wait", "0") || sr_emit(row, "recover", "1");
}
static int took(void *ctx, const char *s, const char *a, const char *t) {
  (void)s;
  (void)t;
  return !strcmp(a, ctx);
}
static void fair_branching(void) {
  sr_model *m = sr_new(retry, NULL);
  sr_initial(m, "0");
  sr_formula af = sr_apply(
      m, SR_FORALL,
      sr_apply(m, SR_EVENTUALLY, sr_atom(m, "done", target, "1"), 0), 0);
  sr_fair recover = {.step = sr_step(m, "recover", took, "recover")};
  sr_fair wait = {.step = sr_step(m, "wait", took, "wait")};
  assert(!sr_query(m, "unfair", SR_CTLSTAR, af, NULL, 0));
  assert(!sr_query(m, "fair", SR_CTLSTAR, af, &recover, 1));
  assert(!sr_query(m, "irrelevant", SR_CTLSTAR, af, &wait, 1));
  const sr_report *r = sr_check(m, (sr_options){.backend = SR_TL});
  assert(r && !strcmp(r->results[0].verdict, "Violated") &&
         !r->results[0].trace->cycle_len);
  assert(!strcmp(r->results[1].verdict, "Verified"));
  assert(!strcmp(r->results[2].verdict, "Violated") &&
         r->results[2].trace->cycle_len == 1);
  sr_free(m);
}
int main(void) {
  fair_branching();
  int broken = 0;
  sr_model *m = sr_new(next, &broken);
  sr_initial(m, "0");
  sr_initial(m, "0");
  sr_initial(m, "1");
  sr_query(m, "target", SR_REACH, sr_atom(m, "target", target, "2"), NULL, 0);
  sr_query(m, "missing", SR_REACH, sr_atom(m, "target", target, "3"), NULL, 0);
  sr_formula p = sr_atom(m, "target", target, "2");
  sr_formula ef = sr_apply(m, SR_EXISTS, sr_apply(m, SR_EVENTUALLY, p, 0), 0);
  sr_formula agef = sr_apply(m, SR_FORALL, sr_apply(m, SR_ALWAYS, ef, 0), 0);
  assert(!sr_query(m, "recovery", SR_CTLSTAR, agef, NULL, 0));
  assert(!sr_query(m, "recover atom", SR_RECOVER, p, NULL, 0));
  for (int i = 0; i < 2; i++) {
    const sr_report *r = sr_check(m, (sr_options){.backend = (sr_backend)i});
    assert(r && r->states == 3 &&
           !strcmp(r->results[1].verdict, "Unreachable"));
    assert(!strcmp(r->results[2].verdict,
                   i == SR_TL ? "Violated" : "Inconclusive"));
    assert(!strcmp(r->results[3].verdict, "Violated"));
    if (i == SR_TL)
      assert(!sr_replay(m, SR_TERMINAL, r->results[2].trace));
    sr_trace t = *r->results[0].trace;
    assert(t.prefix_len == 1 && t.prefix[0].slot == 1);
    t.cycle = t.prefix;
    t.cycle_len = 1;
    t.prefix_len = 0;
    assert(sr_replay(m, SR_TERMINAL, &t));
    t.cycle = (sr_hop[]){{0, "send Δ", "2"}};
    assert(sr_replay(m, SR_TERMINAL, &t));
    t.start = "9";
    t.cycle_len = 0;
    assert(sr_replay(m, SR_TERMINAL, &t));
  }
  broken = 1;
  assert(!sr_check(m, (sr_options){0}));
  assert(strstr(sr_error(m), "callback"));
  assert(!sr_check(m, (sr_options){.engine = "missing-checker-7fd1"}));
  assert(sr_apply(m, SR_AND, 0, 999) == -1);
  assert(!sr_check(m, (sr_options){0}));
  sr_free(m);

  m = sr_new(next, &broken);
  p = sr_atom(m, "target", target, "2");
  assert(sr_query(m, "path", SR_CTLSTAR, sr_apply(m, SR_NEXT, p, 0), NULL, 0));
  assert(sr_query(m, "wrong logic", SR_LTL, sr_apply(m, SR_EXISTS, p, 0),
                  NULL, 0));
  sr_free(m);

  int attempts = 0;
  m = sr_new(once, &attempts);
  sr_initial(m, "0");
  sr_query(m, "ok", SR_INVARIANT, sr_atom(m, "ok", any, NULL), NULL, 0);
  for (int i = 0; i < 2; i++) {
    sr_options o = {.backend = (sr_backend)i};
    attempts = 0;
    assert(!sr_check(m, o));
    assert(attempts == 1 && strstr(sr_error(m), "callback"));
    const sr_report *r = sr_check(m, o);
    assert(r && !strcmp(r->results[0].verdict, "Verified"));
  }
  sr_free(m);

  m = sr_new(chain, NULL);
  sr_initial(m, "0");
  sr_query(m, "ok", SR_INVARIANT, sr_atom(m, "ok", any, NULL), NULL, 0);
  for (int i = 0; i < 2; i++) {
    sr_options limits[] = {{.states = 5}, {.depth = 5}, {.edges = 11}};
    for (int j = 0; j < 3; j++) {
      limits[j].backend = (sr_backend)i;
      const sr_report *r = sr_check(m, limits[j]);
      assert(r && !r->complete);
      assert(!strcmp(r->results[0].verdict, "Inconclusive"));
    }
    assert(!sr_check(m, (sr_options){.backend = (sr_backend)i}));
    assert(strstr(sr_error(m), "callback"));
  }
  sr_free(m);
}
