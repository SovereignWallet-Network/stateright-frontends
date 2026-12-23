export type Mode = "Terminal" | "Tlc";
export type Backend = "both" | "stateright" | "stateright-tl";
export type Verdict =
  | "Verified"
  | "Violated"
  | "Witness"
  | "Unreachable"
  | "Inconclusive";
export interface Options {
  backend?: Backend;
  mode?: Mode;
  engine?: string;
  signal?: AbortSignal;
  timeout?: number;
  limits?: Partial<
    Record<
      "states" | "edges" | "depth" | "product_nodes" | "product_edges",
      number
    >
  >;
}
export interface Transition<S> {
  action: string;
  to: S;
}
export type Transitions<S> = Iterable<Transition<S>>;
export interface Hop<S> extends Transition<S> {
  slot: number;
}
export interface Trace<S> {
  start: S;
  prefix: Hop<S>[];
  cycle: Hop<S>[];
}
export interface Result<S> {
  name: string;
  verdict: Verdict;
  reason: string;
  trace: Trace<S> | null;
}
export interface Report<S> {
  backend: Backend;
  mode: Mode;
  complete: { states: number; edges: number; depth: number } | null;
  results: Result<S>[];
}
export class Formula<S> {
  private constructor();
  private predicate: (s: S) => boolean;
  not(): Formula<S>;
  next(): Formula<S>;
  always(): Formula<S>;
  eventually(): Formula<S>;
  exists(): Formula<S>;
  forAll(): Formula<S>;
  and(f: Formula<S>): Formula<S>;
  or(f: Formula<S>): Formula<S>;
  implies(f: Formula<S>): Formula<S>;
  until(f: Formula<S>): Formula<S>;
  weakUntil(f: Formula<S>): Formula<S>;
  release(f: Formula<S>): Formula<S>;
  leadsTo(f: Formula<S>): Formula<S>;
}
export interface Step<S> extends Formula<S> {
  readonly op: "step";
}
export interface Fairness<S> {
  taken: Step<S>;
  strong: boolean;
}
export interface Property<S> {
  name: string;
  kind: "invariant" | "reach" | "recover" | "ltl" | "ctlstar";
  formula: Formula<S>;
  fair?: Fairness<S>[];
}
export function atom<S>(name: string, p: (s: S) => boolean): Formula<S>;
export function step<S>(
  name: string,
  p: (s: S, a: string, t: S) => boolean,
): Step<S>;
export function weak<S>(a: Step<S>): Fairness<S>;
export function strong<S>(a: Step<S>): Fairness<S>;
export function invariant<S>(name: string, p: (s: S) => boolean): Property<S>;
export function reachable<S>(name: string, p: (s: S) => boolean): Property<S>;
export function alwaysReachable<S>(
  name: string,
  p: (s: S) => boolean,
): Property<S>;
export function ctlStar<S>(
  name: string,
  f: Formula<S>,
  ...fair: Fairness<S>[]
): Property<S>;
export function ltl<S>(
  name: string,
  f: Formula<S>,
  ...fair: Fairness<S>[]
): Property<S>;
export class Model<S> {
  constructor(
    initial: Iterable<S>,
    next: (s: S) => Transitions<S> | PromiseLike<Transitions<S>>,
    key?: (s: S) => unknown,
  );
  /** Throws if `next` returns a promise. Use replayAsync for those models. */
  replay(trace: Trace<S>, mode?: Mode): void;
  /** `signal` and `timeout` (milliseconds) interrupt a pending promise. */
  replayAsync(
    trace: Trace<S>,
    mode?: Mode,
    options?: { signal?: AbortSignal; timeout?: number },
  ): Promise<void>;
  check(props: Property<S>[], options?: Options): Promise<Report<S>>;
}
