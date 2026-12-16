# Implementation plan

[PLAN.md](../PLAN.md) says what each milestone delivers and what evidence ends it. This file says how the software is built: the architecture, the design decisions, the order of work and the task issues.

Status: written 2026-12-15. Only the layout stage exists. Everything below it in section 2 is planned, not built.

## 1. Constraints the design must meet

These come from [SPEC.md](../SPEC.md) and PLAN.md. Each one shapes the code.

| Constraint | Source | Consequence |
|---|---|---|
| A sentence is accepted only if it has exactly one parse. | SPEC.md 6.3, PLAN.md M1 exit | The parser returns every parse. Uniqueness is tested, not assumed. |
| Golden values are reproduced exactly. | SPEC.md 13, condition 4 | Exact rational arithmetic. No floating point in the compiler. |
| Formatting preserves the model hash. | SPEC.md 13, condition 3 | The hash covers meaning only. Spans, whitespace and notes are outside it. |
| Nothing is dropped silently. | PLAN.md M1 exit | Every layout item ends as a model node or a diagnostic. A test counts them. |
| One model, many tools. | SPEC.md 8 | Every stage after the compiler reads the model. None reads source text. |
| Each diagnostic has a span, a class, a message and a rewrite where possible. | SPEC.md 13 | Diagnostics are values produced by every stage, not exceptions. |
| The agent cannot approve. | SPEC.md 11, PLAN.md M3 exit | The tool interface has no operation that sets `Approved`. |

## 2. Architecture

### 2.1 Compiler pipeline

Each stage is a pure function. Each takes the previous stage's output and returns its own output plus diagnostics. A stage that reports an error for one item does not stop the other items.

| # | Stage | Input → output | SPEC.md | Module | State |
|---|---|---|---|---|---|
| 1 | Layout | text → items with tokens | 4 | `vse.layout` | Built |
| 2 | Document structure | items → block tree with kinds and layer | 5.1, 5.2 | `vse.document` | Planned, #32 |
| 3 | Declarations | block tree → symbol table | 5.3 | `vse.names` | Planned, #33 |
| 4 | Term recognition | tokens → terms, by longest match | 5.3, 9 | `vse.terms` | Planned, #33 |
| 5 | Sentence parsing | terms → all parses per sentence | 6.3 | `vse.grammar` | Planned, #34 |
| 6 | Force | parse and block kind → force | 6.2 | `vse.force` | Planned, #39 |
| 7 | Model building | parses → typed nodes, references resolved | 8 | `vse.model` | Planned, #35 |
| 8 | Checks | model → type, completeness and conflict diagnostics | 7, 13 | `vse.checks` | Planned, with each form |
| 9 | Serialization | model → canonical JSON and hash | 8 | `vse.serialize` | Planned, #35 |

Supporting modules: `vse.diagnostics` (#29), `vse.units` (#30), `vse.modules` with the vocabulary files (#31), `vse.format` (#41), `vse.compile` as the entry point, `vse.cli`.

### 2.2 Consumers of the model

Each consumer is a separate package that imports `vse.model` and nothing from the parser.

| Package | Milestone | Reads | Produces |
|---|---|---|---|
| `vse.derive` | M2 | Definitions, edges, requirements | Derived quantities with derivation chains, `Finding` diagnostics |
| `vse.ledger`, `vse.agent` | M3 | Requirements, source text | Ledger file, tool interface, change explanations |
| `vse.backends.quint` | M4 | Steps, transitions, invariants | A Quint model, rendered counterexamples, result records |
| `vse.monitor`, `vse.stats`, `vse.evidence` | M5 | Measures, requirements, profile | Verdicts from event logs, statistical decisions, result records |
| `vse.views` | M6 | Entities, edges | Static diagrams linked to source sentences |

### 2.3 Design decisions

Each decision is a recommendation. The task that implements it may overturn it with a reason recorded in its pull request.

| # | Decision | Reason | Alternative not taken |
|---|---|---|---|
| I1 | The parser is a set of generator-based combinators that yield every parse. | The forms are flat templates, not a recursive language. All parses come for free. No dependency. About 150 lines. | An Earley library with explicit ambiguity. It adds a dependency and its ambiguity trees need unpacking. Revisit if expressions in S6 make the combinators slow or unclear. |
| I2 | Term recognition runs before parsing and is deterministic. | SPEC.md 5.3 defines longest match and rejects ties. The parser then sees terms, not words, and stays small. | Parsing over words and letting the grammar pick segmentations. It hides the rule the spec states. |
| I3 | Values are `fractions.Fraction`. Units are a factor and a dimension vector. | Exact reproduction of the golden table. | `Decimal`. It cannot represent 1/3 and several golden values divide. |
| I4 | Typed counts are separate base dimensions. | SPEC.md 7: requests and tokens do not convert without a named mean. | One "count" dimension with tags. It would let requests/second equal tokens/second. |
| I5 | The content hash is SHA-256 over canonical JSON: sorted keys, no insignificant whitespace, quantities as numerator, denominator and canonical unit. | Stable across platforms and formatting. | Hashing source text. Formatting would change it. |
| I6 | Model nodes are frozen dataclasses. Node IDs derive from block name and position among siblings of the same kind. | Immutable values are safe to share between tools. IDs stay stable when unrelated text changes. | Sequential integers. Inserting a sentence would renumber everything after it. |
| I7 | Vocabulary modules are TOML files inside the package. | Data, not code. Read by the standard library. Reviewable in a diff. | Writing modules in VSE itself. It needs the parser to parse its own vocabulary first. Reconsider after M1. |
| I8 | Runtime dependencies stay at zero through M1. Test dependencies may be added (`hypothesis` for property tests). | A compiler that defines a language should be easy to install and audit. | — |
| I9 | The browser playground keeps mirroring the layout stage only. | A second parser in JavaScript would need its own conformance run. | Running the Python compiler in the browser. Decide after M1 if the site needs it (SPEC.md Q2). |
| I10 | Requirement IDs in the ledger are assigned once and never derived from text. | SPEC.md 10: a reworded requirement keeps its identity. | Hash of wording. Every edit would create a new requirement. |

### 2.4 Tests

- **Unit tests** per stage, one case per spec rule, named after the rule.
- **Conformance tests** driven by `conformance/`: `forms.json` (#28) says which form each example sentence matches, `reject.json` says which class each bad text gets, `golden.json` holds the calculations, `outcomes.json` holds the verdicts.
- **Accounting test**: for each example, modeled sentences plus `Unsupported` sentences plus diagnostics equals the item count.
- **Property tests** for the formatter and the hash, over documents generated from the productions.
- **Snapshot tests** for accepted listings. A snapshot changes only in a pull request that says why.

Every pull request keeps `ruff`, `pytest` and `vse check` on the examples green.

## 3. M1 — Language core

### 3.1 Order of work

M1 starts with a specification task, not code. SPEC.md 6.3 gives each form as a template with one example. The examples contain 223 items. Nobody has checked that each sentence fits a form. Task #28 does that on paper and writes the productions. It is the cheapest place to find out that the forms are too narrow.

After that the work is a walking skeleton, then widening. S1 and S16 go through every stage to `vse model` before any other form is added.

```mermaid
graph LR
  T1["#28 productions"] --> T4["#31 modules"]
  T1 --> T5["#32 document structure"]
  T2["#29 diagnostics, vse check"] --> T5
  T4 --> T6["#33 names, terms"]
  T5 --> T6
  T6 --> T7["#34 parser, S1, S16"]
  T7 --> T8["#35 model, hash, vse model"]
  T3["#30 units"] --> T9["#36 S6"]
  T8 --> T9
  T8 --> T10["#37 S2, S5"]
  T3 --> T11["#38 S3, S4"]
  T8 --> T11
  T10 --> T12["#39 force, rejected words"]
  T11 --> T12
  T9 --> T13["#40 Unsupported"]
  T12 --> T13
  T12 --> T14["#41 formatter"]
  T13 --> T15["#42 exit"]
  T14 --> T15
```

### 3.2 Tasks

| Issue | Task | Depends on | Can run in parallel with |
|---|---|---|---|
| #28 | Productions for headers and S1 to S6, S16. `conformance/forms.json`. | — | #29, #30 |
| #29 | Diagnostics core and `vse check`. | — | #28, #30 |
| #30 | Quantities, units and dimensions. | — | #28, #29 |
| #31 | Module format, loader, four modules. | #28 | #32 |
| #32 | Document structure: headers, kinds, nesting. | #28, #29 | #31 |
| #33 | Names, scope, term recognizer. | #31, #32 | — |
| #34 | Parser engine with S1 and S16, end to end. | #33 | — |
| #35 | Semantic model, serialization, hash, `vse model`. | #34 | — |
| #36 | S6: definitions and expressions. | #35, #30 | #37, #38 |
| #37 | S2 and S5: relations and state constraints. | #35 | #36, #38 |
| #38 | S3 and S4: thresholds and attainment. | #35, #30 | #36, #37 |
| #39 | Force assignment and rejected words. | #37, #38 | — |
| #40 | Later-milestone sentences reported as `Unsupported`. | #36, #39 | #41 |
| #41 | Canonical formatter and `vse format`. | #39 | #40 |
| #42 | Exit: accept corpus, uniqueness test, report. | all | — |

The longest chain is #28, #32, #33, #34, #35, a form task, #39, #40, #42: nine pull requests. PLAN.md estimates M1 at three to four weeks. That estimate is unverified.

### 3.3 Known unknowns in M1

Each is resolved by the task named, and the answer is written into SPEC.md.

| Question | Why it matters | Resolved in |
|---|---|---|
| Do all example sentences fit a form? | If many do not, the forms change before any parser exists. | #28 |
| Where do verb phrases come from? S2 and S5 need verbs such as "belongs to" and "access". | If verbs are module terms, modules grow large. If any word may be a verb, parsing is ambiguous. Recommendation: verbs are module terms. | #28, #31 |
| Is an unknown bare word an undeclared reference (`Incomplete`) or not a sentence (`NoParse`)? | SPEC.md 5.3 allows bare single-word references, so a typo and a missing declaration look alike. Recommendation: `Incomplete`, with the nearest declared name suggested. | #33 |
| What does a one-line declaration parse as? | `Tenant "BatchTenant" uses request class "LongContext".` is a header and a sentence at once. | #28, #32 |
| How are plurals and verb agreement handled? "2 workers", "Each worker uses". | Recommendation: modules list the plural and the third-person form of each term. No general morphology. | #31 |
| What is the node ID scheme? | The ledger (M3) and stale-marking (M2) depend on it. | #35 |

## 4. M2 to M6 — task outlines

These are not issues yet. Each epic is broken into issues when the milestone before it exits, because M1 will change the details. The order inside each list is the planned order.

### M2 — Analytical derivation (epic #9)

1. Expression evaluator over Definition nodes with units. Reproduce the unit-only rows of `golden.json`.
2. Derivation chain: each derived value records formula, inputs, assumptions and source sentences. `vse derive`.
3. Dependency edges and demand propagation with multiplicity.
4. Budget checks that report `Finding` with the chain. The two intended conflicts are the tests.
5. Forms S7, S8 and S9.
6. Scenario evaluation: apply a stated change, recompute, compare.
7. Stale marking: a changed definition marks dependents.
8. Exit: every `golden.json` row reproduced from the example files, not from the formulas in the table.

### M3 — Authoring loop (epic #10)

1. Ledger file format and operations (SPEC.md 10, Q6). The lifecycle state machine with no path to `Approved` for the agent.
2. Tool interface: check, explain, propose an edit, list affected requirements (Q5).
3. Change explanation between two wordings from their models.
4. Distinguishing-case generator, starting with numeric boundaries and populations.
5. Agent instructions for the nine rules of SPEC.md 11.
6. Replay of the chapter 00 review as a scripted test.
7. Adversarial scripts: contradictory comments, stale comment, inexpressible intent, shared definition change.
8. User guide from tutorials T01 to T13, compiled in continuous integration.

### M4 — Behavioral verification slice (epic #11)

1. Productions for S10 to S14 and the behavioral block kinds.
2. Written transition semantics in SPEC.md 8. Reviewed before any backend code.
3. Step and Transition nodes in the model.
4. Hand-written Quint model of the `Generate` flow. This is the oracle.
5. Quint emitter from the model.
6. Translation validation: both models on a shared set of traces.
7. Checker run, result records with bounds and assumptions.
8. Counterexample rendering as numbered English steps tied to sentences.
9. Test generation from counterexamples.

### M5 — Empirical verification slice (epic #12)

PLAN.md already gives the order: trace monitor, statistical gate, profile support and S15, stub gateway, load generator adapter, capacity search, evidence store. The first two need no running system and can start as soon as M1's model has Measure and Requirement nodes.

### M6 — Read-only views (epic #13)

1. Graph extraction from the model: entities, edges with kind and multiplicity.
2. Topology view as static SVG, each element linked to its sentence.
3. Dependency-impact view.
4. Regression view from result records.

### What can overlap

- M2, M3 and M4 are independent after M1.
- The M5 trace monitor and statistical gate can start during M2.
- M3's ledger does not need M2.

## 5. Starting M1 before M0 exits

PLAN.md makes M1 depend on M0. M0 cannot exit without people: the reading test (#14) and the owner's decisions (#15).

The reading test examines the function-word rules of SPEC.md 6.1. Those rules decide what a sentence means when it is evaluated. They barely affect whether it parses. A changed rule would change the comparator table in #38 and the answers in `outcomes.json`. It would not change the pipeline, the units, the modules or the model.

So M1 tasks start now. Two things wait for M0:

- No M1 row of SPEC.md 6.3 is marked Frozen until the reading test has run (#42).
- If the owner decides Q7 against bare multi-word names, #33 becomes simpler. The recognizer is written so that bare names are one rule that can be removed.

## 6. How agents work the plan

- Take the lowest-numbered `Ready` issue of the current milestone. Move the issues it unblocks to `Ready` when it merges.
- One issue, one pull request. A task that turns out to be two is split into two issues first.
- A task that finds a gap in SPEC.md fixes SPEC.md in the same pull request, or opens an issue if the fix is a language decision.
- Update the State column in section 2.1 and the status table in PLAN.md when a stage lands.
