#ifndef ANRG_STATERIGHT_H
#define ANRG_STATERIGHT_H
#include <stddef.h>
#include <stdint.h>
#ifdef __cplusplus
extern "C" {
#endif
/* States are immutable canonical UTF-8 strings. The library copies emitted
 * states and action names immediately. Return 0 for success, -1 for failure
 * from next. Predicates return 0 or 1, or -1 on failure. */
typedef struct sr_model sr_model;
typedef struct sr_row sr_row;
typedef int (*sr_next)(void *, const char *, sr_row *);
typedef int (*sr_pred)(void *, const char *);
typedef int (*sr_transition)(void *, const char *, const char *, const char *);
typedef int sr_formula;
typedef enum { SR_TL, SR_UPSTREAM, SR_BOTH } sr_backend;
typedef enum { SR_TERMINAL, SR_TLC } sr_mode;
typedef enum { SR_INVARIANT, SR_REACH, SR_RECOVER, SR_LTL, SR_CTLSTAR } sr_kind;
typedef enum {
  SR_NOT,
  SR_NEXT,
  SR_ALWAYS,
  SR_EVENTUALLY,
  SR_AND,
  SR_OR,
  SR_IMPLIES,
  SR_UNTIL,
  SR_WEAK_UNTIL,
  SR_RELEASE,
  SR_LEADS_TO,
  SR_EXISTS,
  SR_FORALL
} sr_op;
typedef struct {
  sr_formula step;
  int strong;
} sr_fair;
typedef struct {
  sr_backend backend;
  sr_mode mode;
  const char *engine;
  uint64_t states, edges, depth, product_nodes, product_edges;
} sr_options;
typedef struct {
  int slot;
  const char *action, *to;
} sr_hop;
typedef struct {
  const char *start;
  const sr_hop *prefix, *cycle;
  size_t prefix_len, cycle_len;
} sr_trace;
typedef struct {
  const char *name, *verdict, *reason;
  const sr_trace *trace;
} sr_result;
typedef struct {
  const char *backend;
  sr_mode mode;
  int complete;
  size_t states, edges, depth, count;
  const sr_result *results;
} sr_report;
sr_model *sr_new(sr_next, void *context);
void sr_free(sr_model *);
const char *sr_error(const sr_model *);
int sr_initial(sr_model *, const char *state);
int sr_emit(sr_row *, const char *action, const char *state);
sr_formula sr_atom(sr_model *, const char *, sr_pred, void *);
sr_formula sr_step(sr_model *, const char *, sr_transition, void *);
/* For unary operators, pass 0 as the last argument. */
sr_formula sr_apply(sr_model *, sr_op, sr_formula, sr_formula);
/* SR_CTLSTAR takes a state formula. Quantify temporal subexpressions
 * with SR_EXISTS or SR_FORALL. Step atoms are LTL-only. SR_LTL and SR_CTLSTAR
 * accept fairness, which then restricts every path quantifier. */
int sr_query(sr_model *, const char *, sr_kind, sr_formula, const sr_fair *,
             size_t);
/* Reports belong to the model and last until the next check or sr_free.
 * A null report indicates an execution error. Read sr_error for details. */
const sr_report *sr_check(sr_model *, sr_options);
int sr_replay(sr_model *, sr_mode, const sr_trace *);
#ifdef __cplusplus
}
#endif
#endif
