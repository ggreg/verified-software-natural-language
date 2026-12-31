# Implementation plan

[PLAN.md](../PLAN.md) says what each milestone delivers and what evidence ends it. This file says how the software is built: the architecture, the design decisions, the order of work and the task issues.

Status: written 2026-12-15. The layout stage, the diagnostics core, `vse check`, the units module, the vocabulary modules, the document structure stage, term recognition, the parser for forms S1 to S9, S16 and S17, and the model exist. Every other row in section 2 is planned, not built.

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

Each stage is a pure function. Each takes the previous stage's output and returns its own output plus diagnostics. A stage that reports an error for one item does not stop the other items. The layout stage reports every violation and returns the items it could read (#46). The later stages do not run on a document with a layout violation. In a trial, one damaged header made them report up to nine sentences that were correct.

| # | Stage | Input → output | SPEC.md | Module | State |
|---|---|---|---|---|---|
| 1 | Layout | text → items with tokens | 4 | `vse.layout` | Built |
| 2 | Document structure | items → block tree with kinds and layer | 5.1, 5.2 | `vse.document` | Built, #32 |
| 3 | Declarations | block tree → symbol table | 5.3 | `vse.names` | Built, #33 |
| 4 | Term recognition | tokens → terms, by longest match | 5.3, 9 | `vse.terms` | Built, #33 |
| 5 | Sentence parsing | terms → all parses per sentence | 6.3 | `vse.grammar` | Engine, S1 and S16 built, #34. S6 built, #36. S2 and S5 built, #37. S3 and S4 built, #38. S17 built, #83. S7, S8 and S9 built, #85. |
| 6 | Force | parse and block kind → force | 6.2 | `vse.force` | Built for the rows of M1, #39 |
| 7 | Model building | parses → typed nodes, references resolved | 8 | `vse.model` | Built for S1 and S16, #35. S6 in `vse.definitions`, #36. S2 and S5 in `vse.relations`, #37. S3 and S4 in `vse.thresholds`, #38. S7, S8 and S9 there too, #85. |
| 8 | Checks | model → type, completeness and conflict diagnostics | 7, 13 | `vse.checks` | Class probabilities built, #35. Others with each form. |
| 9 | Serialization | model → canonical JSON and hash | 8 | `vse.serialize` | Built, #35 |

Supporting modules: `vse.diagnostics` and `vse.compile`, the entry point (built, #29), `vse.units` (built, #30), `vse.modules` with the vocabulary files (built, #31), `vse.format` (built, #41; it needs only the layout stage), `vse.cli`. `vse.highlight` (built, #45) colors source text from tokens and word lists alone. It is outside the pipeline and reads no model. It keeps its own word lists, because `site/viz.js` and the editor grammar repeat them. A test checks that they agree with the `core` module.

### 2.2 Consumers of the model

Each consumer is a separate package that imports `vse.model` and nothing from the parser.

| Package | Milestone | Reads | Produces |
|---|---|---|---|
| `vse.derive` (started, #79, #81, #83), `vse.edges` (built, #83), `vse.chains` (built, #82), `vse.formula` (built, #80), `vse.budgets` (built, #84) | M2 | Definitions, edges, requirements | Derived quantities with derivation chains, `Finding` diagnostics |
| `vse.ledger`, `vse.agent` | M3 | Requirements, source text | Ledger file, tool interface, change explanations |
| `vse.backends.quint` | M4 | Steps, transitions, invariants | A Quint model, rendered counterexamples, result records |
| `vse.monitor`, `vse.stats`, `vse.evidence` | M5 | Measures, requirements, profile | Verdicts from event logs, statistical decisions, result records |
| `vse.views` | M6 | Entities, edges | Static diagrams linked to source sentences |

### 2.3 Design decisions

Each decision is a recommendation. The task that implements it may overturn it with a reason recorded in its pull request.

| # | Decision | Reason | Alternative not taken |
|---|---|---|---|
| I1 | The parser is a set of generator-based combinators that yield every parse. Two parses count as different only when their trees differ. | The forms are flat templates, not a recursive language. All parses come for free. No dependency. | An Earley library with explicit ambiguity. It adds a dependency and its ambiguity trees need unpacking. Revisit if expressions in S6 make the combinators slow or unclear. |
| I2 | Term recognition runs before parsing and is deterministic. | SPEC.md 5.3 defines longest match and rejects ties. The parser then sees terms, not words, and stays small. | Parsing over words and letting the grammar pick segmentations. It hides the rule the spec states. |
| I3 | Values are `fractions.Fraction`. Units are a factor and a dimension vector. | Exact reproduction of the golden table. | `Decimal`. It cannot represent 1/3 and several golden values divide. |
| I4 | Typed counts are separate base dimensions. | SPEC.md 7: requests and tokens do not convert without a named mean. | One "count" dimension with tags. It would let requests/second equal tokens/second. |
| I5 | The content hash is SHA-256 over canonical JSON: sorted keys, no insignificant whitespace, quantities as numerator, denominator and canonical unit. | Stable across platforms and formatting. | Hashing source text. Formatting would change it. |
| I6 | Model nodes are frozen dataclasses. A node ID is the path of enclosing blocks, each as kind and name, then the form and an ordinal among sentences of that form in the block. | Immutable values are safe to share between tools. Kind is part of the path because one name may be used by several kinds (`Flow`, `Concurrency` and `Termination` "Generate"). Stability is local: an edit renumbers only later sentences of the same form in the same block. Node IDs are not requirement identities; see I10. | Sequential integers. Inserting a sentence would renumber everything after it. |
| I7 | Vocabulary modules are TOML files. The four 0.4 modules ship inside the package, in `src/vse/modules/`. A definition refers to other terms by identifier, so cycles can be detected. A user module is in a directory called `modules` next to the specification. | Data, not code. Read by the standard library. Reviewable in a diff. | Writing modules in VSE itself. It needs the parser to parse its own vocabulary first. Reconsider after M1. |
| I8 | Runtime dependencies stay at zero through M1. Test dependencies may be added (`hypothesis` for property tests). | A compiler that defines a language should be easy to install and audit. | — |
| I9 | The browser playground keeps mirroring the layout stage only. | A second parser in JavaScript would need its own conformance run. | Running the Python compiler in the browser. Decide after M1 if the site needs it (SPEC.md Q2). |
| I10 | Requirement IDs in the ledger are assigned once and never derived from text or from node IDs. The ledger records which node a requirement currently maps to and checks the mapping on every compile. | SPEC.md 10: a reworded requirement keeps its identity. A node ID can move when a block is edited (I6), so the ledger must not trust it blindly. | Hash of wording. Every edit would create a new requirement. |

### 2.4 Tests

- **Unit tests** per stage, one case per spec rule, named after the rule.
- **Conformance tests** driven by `conformance/`: `forms.json` (#28) says which form each example sentence matches, `reject.json` says which class each bad text gets, `golden.json` holds the calculations, `outcomes.json` holds the verdicts.
- **Accounting test**: for each example, modeled sentences plus `Unsupported` sentences plus diagnostics equals the item count.
- **Property tests** for the formatter and the hash, over random layouts, and over documents built from the example sentences.
- **Snapshot tests** for accepted listings. A snapshot changes only in a pull request that says why.
- **Reject cases come with the rule.** A task that implements a rule adds the reject cases for it to `conformance/reject.json` in the same pull request. A case may carry a `context`: declarations placed before its text, so that it is rejected for the intended reason and not for an unresolved name.

Every pull request keeps `ruff`, `pytest` and `vse check` on the examples green.

## 3. M1 — Language core

### 3.1 Order of work

M1 started with a specification task, not code. SPEC.md 6.3 gave each form as a template with one example, and nobody had checked that the example sentences fit. Task #28 wrote the productions (SPEC.md 5.2 and 6.4) and classified all 226 items of the two example files by hand in `conformance/forms.json`. Result: 107 items are roots, imports, headers, declarations, notes or sentences of an M1 form. 119 sentences belong to later milestones: 13 to M2, 57 to M4 and 49 to M5. Seven sentences fit no form and were rewritten (corrections 19 to 22 in SPEC.md section 14). The classification is a prediction until the parser exists.

After that the work is a walking skeleton, then widening. S1 and S16 go through every stage to `vse model` before any other form is added.

```mermaid
graph LR
  T1["#28 productions"] --> T4["#31 modules"]
  T1 --> T5["#32 document structure"]
  T2["#29 diagnostics, vse check"] --> T5
  T4 --> T6["#33 names, terms"]
  T5 --> T6
  T6 --> T7["#34 parser, S1, S16"]
  T3 --> T7
  T3 --> T10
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
  T9 --> T14
  T13 --> T15["#42 exit"]
  T14 --> T15
```

### 3.2 Tasks

| Issue | Task | Depends on | Can run in parallel with |
|---|---|---|---|
| #28 | Productions for headers, imports and S1 to S6, S16. `conformance/forms.json` for the examples and the M1 listings. | — | #29, #30 |
| #29 | Diagnostics core and `vse check`. | — | #28, #30 |
| #30 | Quantities, units and dimensions. | — | #28, #29 |
| #31 | Module format, loader, four modules. | #28 | #32 |
| #32 | Document structure: headers, kinds, nesting. | #28, #29 | #31 |
| #33 | Names, scope, term recognizer. | #31, #32 | — |
| #34 | Parser engine with S1 and S16, end to end. | #33, #30 | — |
| #35 | Semantic model, serialization, hash, `vse model`. Block inheritance. Class probabilities sum to 100 percent. | #34 | — |
| #36 | S6: definitions and expressions. | #35, #30 | #37, #38 |
| #37 | S2 and S5: relations and state constraints. | #35, #30 | #36, #38 |
| #38 | S3 and S4: thresholds and attainment. | #35, #30 | #36, #37 |
| #39 | Force assignment for the rows reachable in M1, and rejected words. | #37, #38 | — |
| #40 | Later-milestone sentences reported as `Unsupported`. Imperatives that fit nothing stay `NoParse`. | #36, #39 | #41 |
| #41 | Canonical formatter and `vse format`. | #36, #39 | #40 |
| #42 | Exit: accept corpus, uniqueness test, report. Freezing also waits for #14 and #15. | all | — |

**`Unsupported` against `NoParse`.** A sentence that matches no M1 form is `Unsupported` when it stands in a profile, when it sits in a block kind whose forms are frozen later (`Flow`, `On`, `Repeat`, `Policy`, `Termination`, `Concurrency`, `Invariant`, `Liveness`, `Scenario`, `Regression`), when it begins with the fixed words of a later form ("As", "Increasing", "Preserve", "When", "If two", "Following", "Allow", "Require"), or when it begins with the base form of a vocabulary verb in a block that declares an entity. SPEC.md section 6.4 is the rule. Any other sentence that matches no M1 form is `NoParse`. So "Increase throughput." at the top level is `NoParse`, and "Schedule R on one worker." inside a `Flow` is `Unsupported`.

The longest chain is #28, #32, #33, #34, #35, a form task, #39, #40, #42: nine pull requests. PLAN.md estimates M1 at three to four weeks. That estimate is unverified.

### 3.3 Known unknowns in M1

Each is resolved by the task named, and the answer is written into SPEC.md.

| Question | Why it matters | Resolved in |
|---|---|---|
| Do all example sentences fit a form? | If many do not, the forms change before any parser exists. A review sampled six sentences and three fit none as written: "Contains 2 workers." (S2 without a subject), "Shared by "Prefill" and "Decode"." (a participle), "Client retries are Disabled." (S1 says `is`). A fourth compares a measure to a named budget, not to a quantity. | Resolved in #28: the three became an elided subject, a listed passive verb form and `are` in S1. A bound may be a named quantity. Seven other sentences were rewritten. |
| Where do verb phrases come from? S2 and S5 need verbs such as "belongs to" and "access". | If verbs are module terms, modules grow large. If any word may be a verb, parsing is ambiguous. Recommendation: verbs are module terms. | Resolved in #31: verbs are module terms. The four modules hold 77. |
| Is an unknown bare word an undeclared reference (`Incomplete`) or not a sentence (`NoParse`)? | SPEC.md 5.3 allows bare single-word references, so a typo and a missing declaration look alike. Recommendation: `Incomplete`, with the nearest declared name suggested. | Resolved in #33 (SPEC.md 5.3): `Incomplete` for a word that looks like a name, `NoParse` for any other. |
| What does a one-line declaration parse as? | `Tenant "BatchTenant" uses request class "LongContext".` is a header and a sentence at once. | Resolved in #28 (SPEC.md 5.2): a block with one body sentence, an S2 without its subject. Implemented in #32. |
| How are plurals and verb agreement handled? "2 workers", "Each worker uses". | Recommendation: modules list the plural and the third-person form of each term. No general morphology. | Resolved in #31: each entry lists its forms. |
| What is the node ID scheme? | The ledger (M3) and stale-marking (M2) depend on it. Decision I6 is the starting point. | Resolved in #35: I6 as written. |
| How does a specification import a module? | SPEC.md 9 says modules are imported by pinned version. Section 5.2 has no header for it. | Resolved in #28 (syntax) and #31 (loader). |
| How is a term matched at the start of a sentence? | SPEC.md 4.1 folds case only for function words. "Probability is" and "Contains" begin with module terms. | Resolved in #28 (SPEC.md 4.1): it matches with its first letter in lower case. Implemented in #33. |
| What dimension is a bare "tokens"? | SPEC.md 7 names prompt tokens and output tokens. The examples write "2048 tokens". | Resolved in #30: tokens is a general count, and prompt and output tokens are kinds of it (SPEC.md 7). |
| Do the M1 listings use only shipped vocabulary? | Listings 24, 27 and 28 use terms such as "Session Service" and quantifiers such as "zero or more" that SPEC.md 6.1 does not list. | Resolved in #28: re-tagged to M3, when the tutorials become the user guide. |

## 4. M2 to M6 — task outlines

These are not issues yet. Each epic is broken into issues when the milestone before it exits, because M1 will change the details. The order inside each list is the planned order.

### M2 — Analytical derivation (epic #9)

Broken into issues #79 to #88 on 2026-12-25. The outline below did not have formulas for vocabulary attributes (#80) or values by request class (#81). The definitions of the example need both.

1. Expression evaluator over Definition nodes with units. Reproduce the unit-only rows of `golden.json`.
2. Derivation chain: each derived value records formula, inputs, assumptions and source sentences. `vse derive`.
3. Dependency edges and demand propagation with multiplicity. Built in #83 as form S17. A measure of the vocabulary names the verb whose operations it counts.
4. Budget checks that report `Finding` with the chain. Built in #84 for form S3. The two intended conflicts are the tests of #85 and #86, because their sentences need later forms.
5. Forms S7, S8 and S9. Built in #85. S7 and S9 share one kind of predicate, a change and its effect, so that #86 evaluates both in one way. S9 differs in its force.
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

The reading test examines the function-word rules of SPEC.md 6.1. Those rules decide what a sentence means when it is evaluated. They affect parsing less. A changed rule could change the comparator table in #38, the quantifiers in #37, the rejected words in #39 and the answers in `outcomes.json`. Each of those is a table in one module. A changed rule would not change the pipeline, the units, the module format or the model.

So M1 tasks start now. Two things wait for M0:

- No M1 row of SPEC.md 6.3 is marked Frozen until the reading test has run and the owner has decided Q1 to Q8. #78, which freezes the M1 rules, is blocked on #14 and #15.
- If the owner decides Q7 against bare multi-word names, #33 becomes simpler. The recognizer is written so that bare names are one rule that can be removed.

## 6. How agents work the plan

- Take the highest-priority `Ready` issue of the current milestone, as CLAUDE.md says. Priority within M1 is the order of the table in section 3.2. Move the issues it unblocks to `Ready` when it merges.
- One issue, one pull request. A task that turns out to be two is split into two issues first.
- A task that finds a gap in SPEC.md fixes SPEC.md in the same pull request, or opens an issue if the fix is a language decision.
- Update the State column in section 2.1 and the status table in PLAN.md when a stage lands.
