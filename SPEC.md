# Verifiable Systems English (VSE) — 0.4 working draft

Refined specification. Consolidates the v0.2 inference proposal and the draft 0.3 tutorial in [SPEC.html](SPEC.html) into one language definition that can be implemented and tested.

## 1. Status and reading guide

`SPEC.html` remains the design proposal: motivation, worked examples, figures, metric definitions and calculators. This file is the normative definition. Where the two disagree, this file wins, and section 14 lists every known disagreement.

Each rule here carries one of three statuses.

| Status | Meaning |
|---|---|
| **Frozen** | Implement as written. Changing it needs a recorded decision and a corpus update. |
| **Provisional** | The intent is fixed. Exact productions are frozen in the milestone named beside the rule (see [PLAN.md](PLAN.md)). |
| **Deferred** | Out of scope for the first releases. `SPEC.html` is informative only. |

The compiler builds a model (section 8). The sentence parser reads the seven forms of M1, S1 to S6 and S16, and the forms S7 to S9 and S17 of M2 (section 6.4). The layout rules in section 4 are implemented in `src/vse/layout.py` and run on `examples/` in continuous integration. `tests/test_conformance.py` checks them against the 35 VSE listings in `SPEC.html`. Thirty-four listings pass (262 items). The L2 listing fails on one token, "120-second", which section 14 corrects. That check covers layout only. The sentences of these forms in `examples/` have been parsed. Every other sentence there is reported as `Unsupported` (section 6.4).

"Must", "must not" and "may" in this file carry the meanings VSE itself gives them (sections 6.1 and 6.2).

## 2. Purpose and scope

VSE is a controlled subset of English for stating what a software system must do: its structure, behavior under concurrency, performance, scalability and efficiency. A person describes intent in conversation. An AI agent drafts VSE and revises it from review comments. A deterministic compiler decides whether each sentence is accepted and what it means. Tools then consume the accepted requirements to produce proofs, analyses, tests and measurements.

The language has two acceptance criteria, both testable.

1. **One meaning.** Every accepted sentence has exactly one parse and one typed interpretation.
2. **Readable without training.** Two reviewers given a requirement, its linked definitions and a short execution trace reach the same pass/fail verdict without help from the author.

In scope for 0.4: the language core, the inference-serving and performance vocabularies, analytical derivation, the authoring workflow, the evaluation and evidence model.

Not in scope for 0.4: a bidirectional visual editor, simulation, optimization, and unbounded proof. These remain goals (section 3, D8).

VSE does not describe how to build the system, which storage or locking strategy to use, or how a tool should run a benchmark. Tool instructions live in evaluation profiles (D2).

## 3. Decisions

`SPEC.html` deliberately left the v0.2 and draft 0.3 material unreconciled. These decisions reconcile them. D1, D2 and D8 change the shape of the project and should be confirmed by the owner (section 15).

| # | Decision | Replaces |
|---|---|---|
| D1 | **One surface language.** A document is a tree of named blocks containing controlled-English sentences. The v0.2 keyword blocks and the 0.3 free sentences are the same language: a 0.3 sentence is a block body sentence, and it may also stand at top level. | Two syntaxes with no stated relation. |
| D2 | **Two document types.** A *specification* states the system and its requirements. An *evaluation profile* states how requirements are checked: measurement windows, experiments, baselines, bindings. Both use the same grammar. Requirements never depend on a profile for their meaning. | v0.2 mixes experiments into the system specification. Draft 0.3 excludes them entirely. |
| D3 | **Grammar is closed, vocabulary is open.** Sentence forms and block kinds belong to the core. Modules add nouns, verbs, attributes, measures and units with typed signatures. A module cannot add a sentence form. | Stated in L1 and T10, contradicted by the per-domain block kinds in G1. |
| D4 | **Force comes from the modal and the block.** Section 6.2 gives the one table. A sentence without a modal is a declaration unless its block kind says otherwise. | "What a statement commits to" lists forms without a rule for telling them apart. |
| D5 | **Identity lives in a ledger, not in the text.** Each requirement sentence has a stable ID, status and history in a tracked sidecar file. Wording can change without losing comments, approvals or evidence. | "Keep the requirement's identity as its wording changes", with no mechanism. |
| D6 | **Evidence kind and outcome are separate.** Section 12 defines six kinds and six outcomes. Nothing passes by omission. | Outcome lists that differ between §7, §12 and L3. |
| D7 | **Version names.** This language is VSE 0.4. Development stages are milestones M0 to M7 in `PLAN.md`. | Specification v0.2, tutorial 0.3 and roadmap phases 0.1 to 0.7 shared one number space. |
| D8 | **Build order.** Authoring loop and language core first, then analytical derivation, then one formal slice and one empirical slice. Visual views start read-only. Simulation and optimization come last. | Three different "first prototypes" (§13 twice, G1) and a roadmap that omits the authoring loop. |
| D9 | **One way to write a quantity.** A number, a space, a unit. Hyphenated compounds such as "120-second deadline" are rejected. | Mixed usage in L2. |

## 4. Lexical and layout rules

Status: **Frozen**.

### 4.1 Characters and tokens

Source text is UTF-8. Lines end with a line feed, optionally preceded by a carriage return. Tabs are rejected everywhere, including in strings and notes. Matching is case-sensitive, with one exception: the first word of a sentence or header is capitalized, and a function word in that position matches its lowercase form. A vocabulary term in that position also matches with its first letter in lower case, beside any match as written: `Generate` is the name of a flow and the verb `generate`.

```ebnf
STRING   = '"' , { character - '"' - NEWLINE } , '"' ;
NUMBER   = digits , [ { "_" , digits }- | { "," , digit , digit , digit }- ] ,
           [ "." , digits ] , [ "%" ] ;
WORD     = letter , { letter | digit } , { ( "-" | "'" ) , ( letter | digit ) , { letter | digit } } ;
PERIOD   = "." ;
COLON    = ":" ;
PUNCT    = "," | "[" | "]" | "(" | ")" | "/" ;
```

- A `.` between digits belongs to the number. Any other `.` outside a string is a `PERIOD`.
- A `,` followed by exactly three digits and preceded by a digit, with no spaces, is a thousands separator. Any other `,` directly before a digit is an error, so list separators need a following space: `[2, 4, 8]`. The two separator styles cannot be mixed in one number.
- A `PERIOD` is followed by a space or the end of the line. `1.2.3` and `P99.5` are errors.
- `50,000` and `50_000` denote the same number. The formatter emits the comma form (section 4.4).
- Letters are `A` to `Z` and `a` to `z`. Digits are `0` to `9`. Words may contain internal hyphens and apostrophes (`KV-cache`, `fleet's`). A word cannot start with a digit, so `120-second` does not lex (D9).
- A number is followed by a space, punctuation or the end of the line. `500ms` is an error.
- The first word of a sentence or header starts with a capital letter. An item may instead start with a string or a number.
- No abbreviation ends in a period. Write "for example", not "e.g.".
- Any other character outside a string or a `Note` body is an error.

### 4.2 Items and nesting

```ebnf
document = { item } ;
item     = sentence | block ;
sentence = token , { token } , PERIOD ;
block    = header , item , { item } ;       (* body items are indented deeper than the header *)
header   = token , { token } , COLON ;      (* the COLON is the last token on its line *)
```

- An item begins at the first token after the previous item ends. Its indentation is the column of that token. An item that begins mid-line takes the level of the item before it.
- A sentence ends at the first `PERIOD`. It may span lines. The indentation of continuation lines is not significant.
- A blank line inside an unfinished sentence or header is an error. This reports a missing period at the right place. Blank lines between the items of a block are allowed.
- A header fits on one line. A `COLON` anywhere but the end of a line is an error.
- A block's body is the run of following items indented deeper than its header. Sibling items share one indentation. An item cannot be nested under a sentence. An empty block is an error.
- The formatter uses two spaces per level and four for continuation lines.


### 4.3 Commentary

```vse
Note:
  Any text. Never parsed, never promoted to a requirement.
```

The body of a `Note` block is raw text up to the next line at or left of the header's indentation.

<!-- figure: layout -->

### 4.4 Canonical form

`vse format` rewrites a file in canonical form. `vse format --check` changes nothing and fails when a file is not in that form. The formatter needs only the rules of this section, so it also formats a file that has other problems. It does not touch a file that breaks a layout rule.

- Each item starts its own line, two spaces deeper than the header it belongs to.
- A continuation line is indented four spaces more than the first line of its sentence. The formatter keeps the line breaks inside a sentence and adds none.
- One space separates two tokens. No space stands before `,`, `]`, `)`, `/`, a `PERIOD` or a `COLON`, and none after `[`, `(` or `/`. No line breaks there either.
- A number has commas between thousands and no leading zeros: `2,048`. Its decimals stay as written.
- A blank line stands before and after each block at the top level. Elsewhere the formatter keeps a blank line between two items and reduces several to one. None stands at the start of a block or of the file.
- Lines end with a line feed. The last line does too.
- Strings stay as written. The body of a `Note` moves as a whole to two spaces deeper than its header. Its text and its own indentation stay. A line that holds only spaces becomes empty, and a carriage return at the end of a line is dropped.

Formatting twice equals formatting once, and it does not change the content hash (section 8).

## 5. Documents, blocks and names

### 5.1 Layers

A project has four layers. Each has one owner and one kind of file.

| Layer | Contents | File | Changes need |
|---|---|---|---|
| Core | Sentence forms, block kinds, function words, units, logic, time. | The compiler | A language revision. |
| Vocabulary | Typed nouns, verbs, attributes, measures. | Module files (section 9) | A module version. |
| Specification | The system's entities and requirements. | `*.vse` | Reviewer approval. |
| Evaluation profile | Measurement protocol, experiments, baselines, bindings to real observations. | `*.eval.vse` | Reviewer approval of the method. Never changes what a requirement means. |

The specification of a profile `x.eval.vse` is `x.vse` in the same directory. The `Profile` sentence must name its system. When the file is missing or declares another system, the profile is `Incomplete`. A profile that uses a term of an unimported module needs the import in its specification.

### 5.2 Block kinds

Status: **Frozen** for the list and the layer. Force follows section 6.2. Body grammar follows section 6.3.

| Header form | Layer | Body states |
|---|---|---|
| `System "N".` | Spec | The root. One per specification. A sentence, not a block. |
| *TypeNoun* `"N":` | Spec | Declares an entity of a vocabulary type (`Model`, `Pool`, `Queue`, `Request class`, …). A type noun is one or more words from an imported module (section 9). Attributes, relations and rules of that entity. |
| `Import "M" version "V".` | Spec | Imports vocabulary module M at version V (section 9). A sentence, not a block. |
| `Reference "N".` | Spec | Names an approved evidence record that a `Regression` compares against. A sentence, not a block. The record itself is evidence, not specification. |
| `Workload "N":` / `Scenario "N":` | Spec | Operating conditions that requirements name. A scenario is a stated change to a workload or configuration. |
| `Flow "N" [for each` *TypeNoun* *Var*`]:` | Spec | Ordered steps of one execution. Binds *Var* for the block. |
| `On` *event*`:` | Spec | Steps triggered by an event. Must be nested in the flow that binds its variables. |
| `Repeat until` *condition*`:` | Spec | A loop of steps. Only inside a flow. |
| `Concurrency "N":` | Spec | Which overlaps are permitted or excluded. |
| `Policy "N":` | Spec | A controller: observations, guards, actions, limits. |
| `Dependency "N":` | Spec | Definitions of demand and multiplicity between components. |
| `Contract "N":` | Spec | Quantitative obligations under named conditions. |
| `Invariant "N":` | Spec | Obligations on every reachable state. |
| `Liveness "N":` | Spec | Progress obligations with their assumptions. |
| `Regression "N":` | Spec | Obligations relative to an approved reference. |
| `Termination "N":` | Spec | Terminal states and their precedence for a flow. |
| `Profile "N" for "S".` | Profile | The root. One per profile. Names the system whose specification it evaluates. A sentence, not a block. |
| `Measurement "N":` | Profile | Clocks, windows, cohorts, estimators. |
| `Experiment "N":` / `Evaluation "N":` | Profile | What to vary, hold fixed and record. |
| `Baseline "N":` | Profile | What the record for `Reference "N"` must contain and how it is captured. |
| `Binding "N":` | Profile | How an abstract event or entity is observed in a real system. |
| `Note:` | Either | Commentary. |

Removed header forms: `Behavior`, `Performance`, `Scalability`, `Benchmark:` and unnamed `Concurrency:`. Use `Flow`, `Contract`, `Experiment` and a named `Concurrency` block.

A declaration with one body sentence may be written on one line: `Tenant "BatchTenant" uses request class "LongContext".`

Top-level sentences outside any block are allowed. They behave as members of an unnamed block of the document.

A profile may refer to any name its specification declares. A specification never refers to a name declared in a profile.

#### Productions for roots and headers

Status: **Provisional**, frozen in M1. Words in capitals are terms from the term recognizer (section 5.3): `NAME` is a quoted name being declared, `REF` is a reference to a declared name, `TYPE` is a type noun, `VAR` is a variable.

```ebnf
root        = ( "System" | "Reference" ) , NAME , "."
            | "Profile" , NAME , "for" , REF , "." ;
import      = "Import" , STRING , "version" , STRING , "." ;
block-header = kind , NAME , ":"
            | TYPE , NAME , ":"
            | "Flow" , NAME , [ "for" , "each" , TYPE , VAR ] , ":"
            | "On" , event , ":"
            | "Repeat" , "until" , stop-condition , ":"
            | "Note" , ":" ;
kind        = "Workload" | "Scenario" | "Concurrency" | "Policy" | "Dependency" | "Contract"
            | "Invariant" | "Liveness" | "Regression" | "Termination"
            | "Measurement" | "Experiment" | "Evaluation" | "Baseline" | "Binding" ;
declaration = TYPE , NAME , predicate , "." ;
predicate   = VERB , object , { PREPOSITION , object } ;      (* S2 without its subject, section 6.4 *)
```

- An `Import` sentence names a vocabulary module and its pinned version (section 9). It stands at the top level of a specification, after the `System` root. `core` is always imported. A profile uses the imports of its specification.
- A `declaration` is a block with one body sentence. `predicate` is a relation (S2) without its subject: `Tenant "BatchTenant" uses request class "LongContext".` A type noun followed by a quoted name at the start of a sentence is always a declaration, never a reference.
- `block-header` refines the lexical `header` of section 4.2.
- `event` and `stop-condition` are defined in M4. In M1 the header is recognized and these words are not read, except for variables.
- Roots and imports are not sentences of section 6. They have no force.
- A file whose name ends in `.eval.vse` is a profile. Any other `.vse` file is a specification. Text that is not in a `.vse` file is a profile when it has a `Profile` sentence.
- Roots and imports stand at the top level. A second `System` or `Profile` sentence is a `Conflict`. A text without one is a fragment: its items are checked, and it declares no system.
- An import of a module that is unknown or cannot be used by itself is `Incomplete`. An import that contradicts an earlier one is a `Conflict`.
- A type noun in a header that no imported module defines is `Incomplete`. So is an `On` block outside a flow, or one that names a variable that no flow around it binds. Every other broken rule of this section is `NoParse`.
- Every header form is recognized from M1 on. A milestone gates sentence forms, not block kinds: a sentence of an M1 form is modeled in whatever block it stands.

### 5.3 Names, references and scope

Status: **Frozen**.

- A declaration introduces a name in quotes. Names are unique per type within a specification and its imports.
- A reference is the quoted name, or the bare name when it is a single word that matches no vocabulary term (`ProductionMix`). A multi-word name may be referenced bare with an optional leading "the" (`the Session Store`). A reference may follow the type noun of what it names: `request class "Interactive"`.
- Term recognition is longest-match over declared names and vocabulary terms. A declaration whose words equal an existing term or function-word sequence is rejected. If two terms of one class (section 6.4) and equal length match at one position, the reference is ambiguous and the sentence is rejected. Terms of different classes may share their words. The sentence form decides which class a position takes.
- A word that belongs to no term and no name is one of three things. A term of a 0.4 module that is not imported is `Incomplete`. A word that looks like a name, with a capital letter or a digit, is an undeclared reference and `Incomplete`. The capital that starts a sentence does not count. Any other word is not VSE: `NoParse`.
- A name that is declared twice for one type, or whose words equal a term, a unit or a number word, is a `Conflict`. So is an `equals` sentence whose left side is already a name, an attribute, a measure or an aggregate. An empty name is `NoParse`. A name that several types share needs its type noun before it. Every block kind is a type noun of `core`: `flow "Generate"`. Without one the reference is `Ambiguous`.
- A variable is one capital letter with optional digits (`R`, `R2`). `A` and `I` are English words and cannot be variables. A variable is bound by a header or a quantifier and visible only inside that block or sentence.
- A nested item inherits the subject, workload and conditions of its enclosing block unless it narrows them explicitly.
- A pronoun (`it`, `its`, `that`, `they`) refers to an entity named earlier in the same sentence, or to the subject of the enclosing block when the sentence names none before it. If more than one earlier entity has a compatible type, the sentence is rejected.
- Every reference resolves to exactly one declaration. An unresolved reference or an unbound variable is `Incomplete`, not a parse failure (section 13).

## 6. Sentences

### 6.1 Reading rules for function words

Status: **Frozen**. This is the table in `SPEC.html` L1 with its gaps closed.

| Words | Meaning |
|---|---|
| every, each, any (in subject or trigger position) | For all members of the stated domain. |
| a, an | In subject position: for all members, like "every". In object position: at least one. |
| no *X* may | Equivalent to "every *X* must not". |
| at least *n*, at most *n*, exactly *n*, more than *n* | Cardinality ≥, ≤, =, >. "At most one" permits zero. A bare number in a cardinality position means exactly that many, so a prohibition is written "more than one", not "two". |
| at most, must not exceed, within | ≤ |
| at least, must not fall below | ≥ |
| below, less than | < |
| exceeds, above, more than, greater than | > |
| equals, exactly | = |
| and | Conjunction. |
| or | Inclusive disjunction. Write "exactly one of" for an exclusive choice. |
| unless *C* | The obligation applies only while *C* is false. |
| when *E* | Each occurrence of event *E* creates the obligation. `When` always names an event. |
| as *Q* *changes* | Compares two configurations that differ in quantity *Q* as stated. No event is implied. |
| if *C* | The obligation applies in states where predicate *C* holds. |
| while *C* | The obligation applies throughout each interval where *C* holds. |
| before, after | Strict precedence in the same execution. |
| concurrently | The operations may overlap in time. No ordering is implied. |
| within *d* of / after *E* | Elapsed time from *E* is ≥ 0 and ≤ *d* on one monotonic clock. |
| until *E* | The condition holds up to *E*. This does not require *E* to occur. |
| eventually | Only in `Liveness`, and only with an "assuming" clause. |
| increase by *p* | Relative to the original value. Percentages and percentage points are different units. |
| once, twice | Multiplicity 1, 2. "May retry at most twice" means at most three attempts in total. |

Rejected words, with the replacement the compiler suggests: `should`, `shall`, `will`, `can` → `must` or `may`. `may not` → `must not`. `quickly`, `low`, `efficiently`, `balanced` and other unquantified qualities → a threshold.

A clause that mixes `and` with `or` without an explicit grouping is rejected. Write separate sentences or a list. The main clause and each `when`, `if`, `while`, `unless` or `assuming` clause are separate clauses. A comma-separated list that ends in `and` is a list, not a use of the operator.

### 6.2 Force

Status: **Frozen**. The force of a sentence is what it commits the system or the reader to.

| Sentence has | In block kind | Force |
|---|---|---|
| `must` | any | Obligation |
| `must not`, `no … may` | any | Prohibition |
| `may` | any | Permission. Gives no progress guarantee. |
| `equals` as main verb | any | Definition of a derived quantity |
| "assuming …" clause | any | Assumption attached to the enclosing obligation. Always shown with its result. |
| `Applies to …`, `Evaluate under …`, `Preserve …` | `Contract`, `Regression` | None. A scope sentence qualifies the other sentences of its block. |
| `Allow …`, `Require …` | `Regression` | Obligation relative to the reference |
| imperative verb first | `Flow`, `On`, `Repeat` | Step: a permitted transition and its ordering |
| imperative verb first | `Workload`, `Scenario` | Declaration of the operating condition |
| imperative verb first | any other specification block | Obligation on the entity the block declares |
| imperative verb first | profile kinds | Instruction to an evaluation tool. Not a requirement. |
| no modal | `Invariant`, `Termination`, `Concurrency` | Obligation on every reachable state |
| no modal | `Liveness` | Obligation that the event eventually occurs under the stated assumptions |
| no modal | anything else | Declaration: a fact about the designated configuration |

The rows are tried in order. The first row that applies decides. In `must not exceed` and `must not fall below` the `not` belongs to the comparison of section 6.1, so the row for `must` applies (section 14, row 30). No other phrase is an exception.

### 6.3 Sentence forms

A sentence is accepted only if it matches exactly one form. Each form maps to one node type in the semantic model (section 8). The status column names the milestone that freezes the productions and commits conformance examples.

| # | Form | Example | Frozen in |
|---|---|---|---|
| S1 | Attribute: *attribute* [`of` *entity*] `is` / `are` *value* | Layer count is 80. | M1 |
| S2 | Relation: *quantified subject* *verb* *quantified object* | Every session belongs to exactly one player. | M1 |
| S3 | Threshold: [*scope*`,`] *measure* `must` *limit* | Under Interactive, TTFT p99 must be at most 500 milliseconds. | M1 |
| S4 | Attainment: [*scope*`,`] `at least` *p* `of` *population* `must` *predicate* {`and`/`with` *predicate*} | At least 99 percent of offered requests must complete successfully with TTFT at most 500 milliseconds and TPOT at most 40 milliseconds. | M1 |
| S5 | State constraint: *quantified subject* `must` / `must not` / `may` *verb phrase* | No operation may access a released block. | M1 |
| S6 | Definition: *term* `equals` *expression* | The payload per request equals input token count multiplied by logical KV-cache bytes per token. | M1 |
| S7 | Relative change: `as` *quantity* *changes*`,` *measure* `must` *change* *comparator* *p* | As the worker count of both pools doubles, sustainable capacity must increase by at least 70 percent. | M2 |
| S8 | Growth bound: *measure* `must grow no faster than linearly with` *quantity* | Total CPU consumption must grow no faster than linearly with the number of active players. | M2 |
| S9 | Isolation: `increasing` *load* [`by` *p*] `must not increase` *measure* `by more than` *p* [`,` *scope*] | Increasing "BatchTenant" load by 100 percent must not increase "InteractiveTenant" TTFT p99 by more than 10 percent. | M2 |
| S10 | Triggered response: `when` *event*`,` *subject* `must` *verb phrase* `within` *duration* | When a session ends, its exclusive resources must be released within 30 seconds. | M4 |
| S11 | Ordering: *event* `must` *occur* `before` / `after` *event* | A session must be persisted before the service acknowledges its creation. | M4 |
| S12 | Race outcome: `if two` *actors* `concurrently` *attempt*`, at most one` *attempt* `may succeed` | If two instances concurrently attempt to create a session for the same player and experience, at most one attempt may succeed. | M4 |
| S13 | Progress: *quantified subject* `eventually` *verb phrase*`, assuming` *assumptions* | Every admitted request eventually completes or reaches a terminal failure state, assuming fair scheduling and enforced deadlines. | M4 |
| S14 | Step: *verb* *object* [*prepositional arguments*] | Schedule R on one worker of "Prefill". | M4 |
| S15 | Relative to reference: `allow` *measure* `to` *change* `by at most` *p* | Allow ITL p99 to increase by at most 5 percent. | M5 |
| S16 | Scope: `applies to` [*class* `in`] *workload* / `evaluate under` *workload* | Applies to "Interactive" in "ProductionMix". | M1 |
| S17 | Edge: [`in the` *conditions* `scenario,`] `each` *population* *verb* [*object*] *multiplicity* [*prepositional arguments*] | Each "Shard" call reads "IndexStore" once. | M2 |

Rules that apply across forms. Status: **Frozen**.

- **Joint predicates.** In S4, all predicates apply to the same member of the population. A member that fails several predicates counts as one miss. The denominator is the whole stated population, including members that were rejected or never finished.
- **Stated population.** S3 and S4 need a population, a workload and a measure whose definition names its event boundaries. A missing one makes the sentence `Incomplete`.
- **Deadlines.** An S10 sentence without `within` or an ordering anchor is `Incomplete`. The agent asks "by when?". Progress without a deadline is written as S13 in a `Liveness` block with its assumptions.
- **Empty populations.** A measure over an empty required population is `Undefined`. It never passes.
- **Equality.** "At most" and "must not exceed" permit equality. "Below" does not. A rewrite that changes the result at the boundary is a change of meaning and needs review.

<!-- figure: attainment -->

Expressions in S6 use `plus`, `minus`, `multiplied by`, `divided by`, `the sum of … over …`, `the mean of … over …`. Mixed operators need explicit grouping with parentheses.

### 6.4 Productions for the M1 forms

Status: **Provisional**, frozen in M1. The productions are written over terms, not words. The term recognizer (section 5.3) has already joined the words of each vocabulary term and declared name.

| Term | What it is | Example |
|---|---|---|
| `REF` | A declared name, quoted or bare. | `"KVFabric"`, `ProductionMix` |
| `TYPE` | A type noun, singular or plural. | `worker`, `GPUs`, `request class` |
| `ATTRIBUTE` | An attribute of an entity type. | `Layer count`, `sustained payload budget` |
| `SYMBOL` | A value that an attribute's vocabulary entry enumerates. | `Disabled`, `BF16` |
| `MEASURE` | A measure with defined event boundaries. | `TTFT`, `sustainable capacity` |
| `AGGREGATE` | A statistic of a measure. | `p99`, `interval-weighted p99` |
| `VERB` | A relation verb in a finite or passive form its entry lists. | `uses`, `belongs to`, `shared by` |
| `VERB-BASE` | The base form of a relation verb, after a modal or as an imperative. | `access`, `belong to`, `complete` |
| `PREPOSITION` | A preposition that the verb's entry allows, with the type of its object. | `on`, `through` |
| `QUALIFIER` | A state or class of an entity, from the vocabulary. | `admitted`, `successful`, `exclusive` |
| `TERM` | A derived quantity that an S6 sentence defines. | `payload per request` |
| `UNIT` | A unit of section 7. | `GiB`, `requests` |
| `EVENT`, `ADVERB`, `GERUND` | Events, adverbs and the -ing form of a verb. No M1 production uses them. | `cancellation`, `atomically`, `using` |

```ebnf
reference   = REF | [ "the" ] , TYPE , REF | "the" , REF ;      (* "the" , REF: a bare name of several words *)
amount      = quantity | NUMBER ;                               (* quantity: section 7 *)
cardinal    = NUMBER | "zero" | "one" | … | "twelve" ;
count       = [ "exactly" | "at least" | "at most" | "more than" ] , cardinal | "a" | "an" ;
nouns       = { QUALIFIER } , [ REF ] , TYPE ;                   (* successful Interactive requests *)
subject     = ( "every" | "each" | "any" | "a" | "an" ) , nouns , [ VAR ] | REF | pronoun | VAR ;
object      = count , nouns , [ "of" , "type" , REF ] | REF | ref-list | pronoun | VAR ;
pronoun     = "it" | "they" | "that" ;
ref-list    = REF , { "," , REF } , "and" , REF ;
owner       = "of" , reference ;
comparator  = "at most" | "at least" | "below" | "above" | "less than" | "more than"
            | "greater than" | "exactly" ;
bound       = amount | "its" , ATTRIBUTE | [ "the" ] , ATTRIBUTE , owner ;
measure     = [ "the" ] , ( AGGREGATE , "of" , ( MEASURE | TERM ) | ( MEASURE | TERM ) , [ AGGREGATE ] )
              , [ owner ] , [ "over" , nouns ] ;
scope       = "under" , REF , "," ;

S1  = ATTRIBUTE , [ owner ] , ( "is" | "are" ) , ( amount | SYMBOL | reference ) , "." ;
S2  = [ subject ] , VERB , object , { PREPOSITION , object } , "." ;
S3  = [ scope ] , measure , "must" , limit , "." ;
limit = "be" , comparator , bound | "not" , "exceed" , bound | "not" , "fall" , "below" , bound ;
S4  = [ scope ] , "at least" , quantity , "of" , nouns , "must" , criterion
      , { ( "and" | "with" ) , criterion } , "." ;
criterion = VERB-BASE , [ "successfully" ] | MEASURE , comparator , quantity ;
S5  = ( subject | "no" , nouns , [ VAR ] ) , ( "must" | "must" , "not" | "may" ) , VERB-BASE , [ object ]
      , { PREPOSITION , object } , "." ;
S6  = [ "the" ] , TERM , [ owner ] , "equals" , expression , "." ;
expression = operand , { operator , operand } ;
operator   = "plus" | "minus" | "multiplied by" | "divided by" ;
operand    = amount | [ "the" ] , ( TERM | ATTRIBUTE | MEASURE ) , [ owner ]
           | "(" , expression , ")"
           | "the" , ( "sum" | "mean" ) , "of" , operand , "over" , nouns ;
S7  = "as" , varied , change , "," , measure , "must" , change-by , comparator , quantity , "." ;
S8  = measure , "must" , "grow" , "no" , "faster" , "than" , "linearly" , "with" , varied , "." ;
S9  = "increasing" , REF , "load" , [ "by" , quantity ] , "must" , "not" , "increase" , [ REF ] , measure
      , "by" , "more" , "than" , quantity , [ "," , condition ] , "." ;
varied    = [ "the" ] , ( TERM | ATTRIBUTE | MEASURE ) , [ "of" , ( reference | ref-list | "both" , TYPE ) ]
          | [ "the" ] , "number" , "of" , nouns ;
change    = "doubles" | ( "increases" | "decreases" ) , "by" , quantity ;     (* or the plural of the verb *)
change-by = ( "increase" | "decrease" ) , "by" ;
condition = "under" , REF | "in" , REF , "relative" , "to" , REF ;
S16 = "applies" , "to" , [ reference , "in" ] , reference , "."
    | "evaluate" , "under" , reference , "." ;
S17 = [ "in" , "the" , QUALIFIER , { QUALIFIER } , "scenario" , "," ]
      , ( "every" | "each" | "any" ) , nouns , VERB , [ target ] , multiplicity
      , { PREPOSITION , object } , "." ;
target = object | "the" , nouns | ( "every" | "each" ) , TYPE , owner ;
multiplicity = [ "exactly" ] , ( "once" | "twice" | cardinal , "times" ) ;
```

Rules for these productions:

- **Elided subject.** S2 may omit its subject only inside a block that declares an entity, or in a one-line declaration. The subject is then that entity: `Contains 2 workers.` in `Pool "Prefill":`.
- **Verb forms.** A vocabulary entry lists each form of its verb that may be written: `uses`, `use`, `used by`. `VERB` is a finite or passive form. `VERB-BASE` is the base form. A passive form swaps the two arguments, so `Shared by "Prefill" and "Decode".` relates the pools to the block's entity. S2 takes only `VERB`, so a sentence that begins with the base form (`Hold at most 256 waiting requests.`) is an imperative. It is a step (S14), not an S2 with an elided subject.
- **A word in two classes.** `workers` is a type noun and a count unit. `transfers` is a verb and a plural type noun. The position in the production decides: after a number inside `amount` or `quantity` the word is a unit, inside `nouns` it is a type noun. A sentence that still has two parses is `Ambiguous`.
- **Participles.** The past participle of a verb is a `QUALIFIER`: `offered requests`, `a released block`.
- **`is` and `are`.** S1 accepts either. The compiler does not check agreement.
- **References.** Wherever a production has `REF`, a `reference` may stand: the name may follow its type noun. `the` is accepted before the type noun and before a bare name of several words.
- **S1 values.** The value fits the vocabulary entry of the attribute: one of its `symbols`, or a quantity in the dimension of its `value`. Anything else is a `TypeError`. Percent, a ratio such as `milliseconds/second` and a plain number are different here.
- **S1 owners.** Without `of`, the attribute belongs to the nearest enclosing block with a name. That block must have a type that the attribute's entry lists, or the sentence is a `TypeError`. Blocks further out are not tried. Outside any block the owner must be written, or the sentence is `Incomplete`. An attribute has one value for each owner: a second sentence is a `Conflict`, also when it states the same value, and also when one of the two stands in an `Invariant`. A profile cannot set an attribute of an entity of its specification.
- **S16 scopes.** The target is a workload or a scenario. A request class needs its workload: `Applies to "Interactive" in "ProductionMix"`. The workload must declare the class. A block has at most one scope. A nested block inherits the scope of the block around it unless it has its own. A scope outside any block holds for no block.
- **Long numbers.** A number with more than 1,000 digits is `Unsupported`.
- **Articles.** `a` and `an` in subject position mean every. In object position they mean at least one.
- **The quantity in S4 is a percentage** between 0 and 100. Any other quantity is a `TypeError`.
- **Workload of S3, S4 and S5.** It comes from the `under` clause, or else from the scope of the block, or else from the workload or class that the sentence stands in (section 5.3). Without any, S3 and S4 are `Incomplete`. S5 then holds for every workload, but inside a class that no workload declares it is `Incomplete` too. Of these three, only S3 and S4 may have an `under` clause. `Under` takes a workload, a scenario or a class. A class alone is enough there, because one workload declares it. An `under` clause may narrow the scope of its block. Outside that scope it is a `Conflict`.
- **Population of S3 and S4.** S4 states it. In S3 it follows `over`. Without `over` it is every member of the type that has the measure. `latency` has two such types, so it needs `over`. So does a statistic of a defined term. A class, workload or scenario that is the named population or the owner of the measure must lie inside the scope, also when the owner is not written, or the sentence is a `Conflict`.
- **Statistics.** A measure of a request or an operation has a value for each one. In S3 it needs an `AGGREGATE`, or the sentence is `Incomplete`. Any other measure has one value for a run. A statistic of it is a `TypeError`. So is `over` after it, and its use as a criterion of S4. `ITL` has several values for each request. What a limit on it means in S4 is not decided yet (issue #68).
- **Owners of measures.** Without `of`, a measure belongs to the entity that the block declares. A measure of a class belongs to the class that the sentence holds for. If nothing fits, the sentence is `Incomplete`, or a `TypeError` when the block declares another type. A measure of any entity, such as goodput, is then that of the whole system.
- **Event boundaries.** The vocabulary entry of a measure states them in its definition, which every entry must have. The compiler does not read that text.
- **Criteria of S4.** `and` and `with` mean the same: every criterion applies to the same member. The measure and the verb must fit the type noun of the population.
- **Limits.** A limit has the dimension of its measure, or the sentence is a `TypeError`. A general count can limit a specific one, and not the other way round.
- **`must not exceed` and `must be at most` are the same limit.** Both permit equality (section 6.1). Both are obligations: the `not` belongs to the comparison (section 14, row 30). The same holds for `must not fall below`.
- **A bound may be a named quantity.** `must not exceed its sustained payload budget` compares the measure with an attribute of an entity named before it: in the `under` clause, after `of` or after `over`. A defined term also names the entity that it belongs to. The entity must have that attribute. Two make the sentence `Ambiguous`, none makes it `Incomplete`. If the sentence names nothing before it, `its` means the entity that the block declares.
- **One operator kind per expression.** `expression` repeats a single operator and applies it from left to right. A second kind needs parentheses: `plus` and `minus` are two kinds. A sentence with more than 32 parentheses, sums and means is `Unsupported`.
- **Units of expressions.** The compiler infers the unit of every S6 sentence. `plus` and `minus` need operands of one dimension. A general count takes the specific one, as in section 7: `input length plus 5 tokens` is in prompt tokens. Percent and a plain number do not add. A sum or a mean has the unit of its operand. An attribute whose values are symbols is not a quantity. An attribute without `of` in an expression stands for any entity that has it, also inside a block of such an entity.
- **Terms and owners.** A term has one definition for each owner. A use without an owner means the only definition, or the one without an owner. When several remain, the sentence is `Ambiguous`. A definition that depends on itself is a `Conflict`.
- **Populations.** A qualifier after `over` must describe the type noun. A participle describes what its verb acts on: `admitted requests`.
- **A definition names its term.** The words between the optional `the` and `equals` (or `of`) become a `TERM`. Term recognition collects them before sentences are parsed.
- **Prepositions** are those the verb's vocabulary entry allows, each with the type of its object: `occupies … on one host`. Another one is a `TypeError`. One that stands twice is a `Conflict`.
- **Arguments of verbs.** Each argument of S2 and S5 must have a type that the verb's entry lists, or a narrower one. Anything else is a `TypeError`. The name after `of type` is declared with that type noun or a more general one: `GPUs of type "H100"`, where H100 is a `Hardware`.
- **Number of objects.** A verb whose entry says `objects = "one"` relates each subject to one object. A fact, a `must` or a `may` that states another number is a `TypeError`: `Each worker serves 2 models.` A prohibition of several agrees with the entry.
- **Pronouns in S2 and S5.** Only the types that the verb takes decide whether an earlier entity is compatible. Every name counts, also one in a list, after `of type` or before a type noun. One entity named twice counts once. Two compatible ones make the sentence `Ambiguous`. None makes it `Incomplete`. A pronoun means the enclosing block only when that block declares an entity. An elided subject is not named, so it does not count: `Transfers a queue to it.` means the queue.
- **Variables in S2 and S5.** A variable means what its own sentence binds, or else what the nearest flow binds.
- **Not decided yet** (issue #66): which verbs need an object, and whether the order of names or a passive form may change the hash.
- **Where S17 stands.** It is a form of the `Dependency` block only. Its status is Provisional, frozen in M2. A sentence there that matches neither S17 nor another form is `NoParse`. A relation (S2) in that block states no multiplicity. The verb of S17 has its active form.
- **Destination of S17.** An edge has one destination: the one entity that the sentence names after its verb, as the object or after a preposition. Without one the sentence is `Incomplete`. With several it is `Ambiguous`.
- **Parts of the destination.** `calls each partition of "Shard" once` means once for each partition. An attribute of the destination says how many there are: `Partition count is 8 partitions.` When the vocabulary has no such attribute, or several, the sentence is a `TypeError`.
- **`the` in S17.** `the payload` is the one payload that each member of the population has. It means the same as `one payload`. It does not mean a defined term.
- **Clause in front of S17.** `In the failure-free analytical scenario,` names no `Scenario` block. Each of its qualifiers is an assumption of every value that uses the edge.
- **Populations of S17.** An edge starts at requests, or at the operations of other edges. `Each "Shard" call` means the calls to Shard. The type noun has the base form of the verb and stands in the same module. Edges that cause themselves in a circle are a `Conflict`.
- **Status of S7, S8 and S9.** Provisional, frozen in M2. The rules on the workload, the population, the statistic and the owner of a measure in S3 hold for them too.
- **Workload of S7, S8 and S9.** It comes from the scope of the block, or else from the workload that the sentence stands in. S9 may name it itself: `under "Mix"`, or after `relative to`. Without any, the sentence is `Incomplete`.
- **Changes in S7 and S9.** Every change is a percentage of the value before it. Any other quantity is a `TypeError`. `increase by at least 70 percent` means that the new value is at least 1.7 times the old one. `decrease by at most 5 percent` means that it is at least 0.95 times the old one. `doubles` is an increase by 100 percent. A decrease by more than 100 percent is a `TypeError`. So is a cause that changes by 0 percent. The effect may have the limit 0 percent.
- **What changes in S7 and S8.** An attribute, a defined term, a measure with one value for a run, or a number of members: `the number of active players`. An attribute whose values are symbols is a `TypeError`. With several owners, the value of each one changes by the same share, and their order means nothing. In a document that defines the term `number`, the words `number of` mean that term and its owner.
- **`both`.** `both pools` means the two pools that the document declares. With fewer than two the sentence is `Incomplete`. With more it is `Ambiguous`.
- **Meaning of S8.** When the quantity grows by a factor, the measure grows by at most that factor. The sentence does not state a range for the quantity. It holds for every two values of it.
- **Load in S9.** `"BatchTenant" load` is the rate at which that tenant sends requests. A tenant, a client, a request class or a workload has a load. Anything else is a `TypeError`. Without `by`, the sentence holds for every increase.
- **Name before the measure in S9.** `"InteractiveTenant" TTFT p99` is TTFT p99 over the requests of that tenant. Before a measure with one value for a run, the name is its owner. A measure that also states an owner or a population is a `Conflict`.
- **Condition in S9.** `in scenario "S" relative to "W"` compares the scenario, which states the change, with the workload W without it. The first name must be a scenario, and the second a workload or another scenario. In a block for one class, the workload is the one of that class, and the sentence still holds for the class only. A block whose scope is the scenario itself cannot hold this condition, because W is outside that scope.
- **What changes and the class of a block.** In a block for one class, S7, S8 and S9 may name a change of another class or of the whole workload. The measure belongs to the class of the block. Everything must lie inside the workload.
- **`no X may`** is stored as `every X must not`.
- **Force in the model.** A sentence with a modal is a Requirement with its force of section 6.2. So is a sentence without one in an `Invariant`, `Termination` or `Concurrency` block. The nearest block with a name decides, so a `Pool` block inside an `Invariant` still states facts. An attribute value in an `Invariant` is an obligation, and the checks of section 7 and the definitions use it like any other value. A sentence without a modal in a `Liveness` block is `Unsupported` until M4.
- **Rejected words.** The first one in a sentence is reported, with its replacement, in every block.
- **`and` with `or`.** The check of section 6.1 also covers a sentence that M1 does not parse. A clause in front ends at a comma, and so does a phrase that begins with `as`, `under`, `following`, `after`, `before`, `until`, `within` or `between`. Where there are several commas, the sentence is rejected only if every choice of that comma leaves a mixture. A list that ends in `or` uses the operator. The `and` that belongs to `between` is no operator. In a sentence that M1 does not parse, some mixtures with several commas are not found yet. Such a sentence is counted as not parsed (issue #71).
- **Members inside a block.** Which workers `Each worker` means inside a `Pool` block is not decided yet (issue #64). The ID of the node names the block.

What M1 reports for other sentences. A sentence that matches none of S1 to S9, S16 and S17 is `Unsupported`, with the milestone that will decide it, when one of these holds:

- It stands in a `Flow`, `On`, `Repeat`, `Policy`, `Termination`, `Concurrency`, `Invariant` or `Liveness` block (M4), a `Scenario` block (M2), a `Regression` block or a profile block (M5).
- It begins with the fixed words of a later form: `preserve` (M2), `when`, `if two`, `following` (M4), `allow`, `require` (M5).
- It begins with the base form of a vocabulary verb and stands in a block that declares an entity (S14, M4).

The block decides before the first words, and the nearest block of these kinds decides before one further out. A document with `Unsupported` sentences has a model, which lists them as not parsed. `vse check` fails on them unless it has the option `--allow-unsupported`, which allows nothing else. Two cases differ. A declaration on one line that does not parse is `NoParse` in every block. A sentence without a modal that parses as an M1 form in a `Liveness` block (section 6.2) is a diagnostic of the model stage: the document has no model and the option does not allow it (issue #73).

Any other sentence that matches no form is `NoParse`. `conformance/forms.json` records the expected form or milestone of every sentence in `examples/`.

## 7. Quantities and units

Status: **Frozen**.

```ebnf
quantity = NUMBER , unit | NUMBER , "percent" | NUMBER , "percentage points" | PERCENTAGE ;
(* PERCENTAGE is a NUMBER token that ends in "%". It takes no unit. *)
unit     = unit-term , { ( "/" | "per" ) , unit-term } ;
```

- A quantity has a value, a unit, a dimension and a scope. Compatible units are converted before comparison. Incompatible dimensions are a type error.
- Bytes: 1 GB = 10⁹ bytes, 1 GiB = 2³⁰ bytes, 1 KiB = 2¹⁰ bytes. These are core definitions. A specification cannot redefine them.
- Time: milliseconds, seconds, minutes, hours. Rates use `/` or `per`.
- Counts are typed by what they count. Requests, output tokens, prompt tokens, GPUs, workers and replicas are distinct dimensions. Converting requests/second to tokens/second needs a named mean taken over the same population.
- A count may be declared as a kind of a more general count. Prompt tokens and output tokens are kinds of tokens. A quantity in the general count is accepted where a specific one is expected: `Input length is 2048 tokens.` A specific count never converts to another specific count, or back to the general one. In a product or quotient, a specific count cancels against its general count: prompt tokens multiplied by bytes per token gives bytes.
- `99%` and `99 percent` are the same. Percent of a value and percentage points are distinct.
- Number words zero to twelve are accepted in cardinality positions. Quantities with units use digits.
- Probabilities of the classes of one workload must sum to exactly 100 percent. When one class states a probability, every class of the workload does. A class belongs to the nearest workload around it. A class with a probability in no workload is `Incomplete`.
- A relative comparison with a zero reference is `Undefined` and needs an absolute comparison.
- Logical and physical quantities are distinct types. Logical KV-cache bytes are not memory use until an allocation rule converts them.

Derived values are computed, never restated. If a specification states a value the compiler can derive, the compiler checks the two agree.

## 8. Semantic model

Status: **Provisional**, frozen in M1 as a versioned JSON schema.

The compiler produces one typed model. Every other tool reads it.

| Node | Fields |
|---|---|
| Entity | type, name, enclosing block, scope, variable it binds |
| Attribute | owner, vocabulary term, value (a quantity or a permitted symbol) |
| Scope | block, request class, workload or scenario |
| Quantity | value, unit, dimension, logical or physical, provenance (declared, derived, measured) |
| Event | name, subject type, observation point |
| Measure | name, unit, event boundary, population, aggregation, weighting, window, missing-data rule |
| Definition | term, owner, expression, inferred unit. Operating regime and assumptions follow with the forms that state them. |
| Relation | subject, verb, object, prepositional arguments |
| Requirement | ID, force, quantification, scope (workload, class, scenario), predicate, admissible evidence kinds, assumptions. The predicate of S7 and S9 has the causes, their change, the measure and its permitted or forbidden change. That of S8 has the measure and the quantities that bound its growth. |
| Step / Transition | guard, effect, ordering constraints, owner, atomicity |
| Edge | subject (the population it starts at), verb, object, destination, kind (configured, derived, empirical, hypothesis), multiplicity, parts of the destination, conditions. Dimensions follow with the forms that state them. |

Every node records the source sentence, its span and the IDs of the nodes it depends on. The model has a canonical serialization and a content hash. `vse model` prints both. `src/vse/schema/model-0.1.json` describes the output.

- Built so far: Entity, Quantity, Attribute, Relation, Definition, Scope, Requirement and Edge. An edge that a sentence states has the kind configured. The other nodes come with the sentence forms that fill them. Until then the model lists each sentence it does not cover, with its text. The hash covers that text, with its numbers in canonical form.
- Only a file without diagnostics has a model. A `Finding` is the exception: the file has a model, and one of its requirements fails.
- A node ID is the path of enclosing blocks, then the form and its ordinal in the block: `workload "ProductionMix"/S1.2`. In the model of a profile, the IDs of its specification begin with `specification/`.
- The hash leaves out source spans, notes and layout. Two ways to write one value give one hash: `2 minutes` and `120 seconds`.
- The hash covers the content of every vocabulary module that is used. The hash of a profile covers the hash of its specification.

**Derived values.** The compiler computes the value of a Definition from its expression.

- The computation is exact. A value is rounded only when it is shown.
- An attribute has the value that the document states for its owner. When the document states none, the formula of the attribute gives the value (section 9).
- A stated attribute that has a formula is checked against it. A difference is a `Conflict`. Nothing is compared when the formula has no value, or when the stated value holds only under a condition. Other stated values are not checked yet.
- An attribute without an owner in the expression is that of the only entity that can have it. When there are several, or none, the value is missing. An expression in a specification does not see the entities of a profile.
- The workload of an expression comes from the nearest block around it that states a scope or is itself a workload or a request class. Without such a block it is the only workload there is. The owner of the defined term does not choose it. An attribute of a workload without an owner is that of this workload.
- An attribute of a request, or of a request class, has one value for each class of the workload when the expression names no owner. An expression with it is computed for each class. In a block whose scope is one class, only that class counts. A value that the workload states for all its requests holds for each class without another value.
- `the mean of X over P` weights the value of each class with its probability. P is `requests`, `offered requests` or `admitted requests`, perhaps with the name of a class or a workload, which then holds for X too. `requests` alone means offered requests. The mean over admitted requests of several classes assumes that admission does not change their shares. Every other population is a missing input. So is the number of members that a sum needs.
- A measure is not computed, unless its vocabulary entry has a formula with an assumption (section 9). `admitted request rate` is the arrival rate if every offered request is admitted. Without an owner it has a value only for a whole workload: not in the scope of one class, and not inside a block for a part of the system, such as a pool or a resource.
- A measure whose vocabulary entry has a `demand` (section 9) is computed from the edges. `read rate of "IndexStore"` is the rate at which requests of the workload cause reads there. An edge adds the rate of its population, times its multiplicity, times the number of parts. The edges to one destination add up.
- The rate of offered requests is the arrival rate. Admitted requests have the same rate, with the assumption of the measure `admitted request rate`. Requests of one class have the share that its probability gives. Requests of another workload add nothing.
- The `retry share` of a service is the largest share of the calls to it that are sent once more. The calls that reach it are then those of its edges times one plus that share. The value is a demand at that limit, and this is one of its assumptions. A share above 100 percent is a `TypeError`. Without a retry share, the stated multiplicity is the whole count.
- The rate from edges is missing when no edge leads to the entity, when a sentence with the same verb in a `Dependency` block has no multiplicity (a prohibition does not count), when the edge stands in a block with a scope or inside a workload or a class, or when the expression holds for one class only.
- A definition that writes a rate out itself, such as the demand of `KVFabric` in the example, is not checked against the edges.
- Each result lists the assumptions that it uses, also those of the definitions it depends on. It also lists its inputs: definitions, stated values with their sentences, and vocabulary formulas with their own inputs. A definition with a value for each class is listed with all of them, also when only some of the classes count. `vse derive` prints these chains, and `vse derive --json` gives them to tools.
- A value stated in a `Scenario` or `Regression` block, or in a block with a scope, holds only there. No definition uses it until scenarios are evaluated (issue #86).
- An expression has no value when an input is missing. The result names every missing input: a measure, an attribute that nothing states and no formula gives, an attribute stated only under a condition, an attribute without an owner, or the members of a population.
- A division by zero is undefined. So is a number that is too long to compute.

**Requirements and derived values.** The compiler compares the quantity of an S3 sentence with its limit when both have a derived or stated value.

- The result is `Pass` or `Fail`, with the evidence kind `Derived` (section 12). A `Fail` is a `Finding` (section 13). It carries the assumptions and the whole chain of both values, down to the sentences that state them.
- A requirement without a result is never reported as met. `vse derive` lists every requirement with its result, or with the reason why it has none.
- The value must hold for the workload and the class of the requirement. A definition is computed where it stands. If it, or a definition that it uses, stands under another workload, under another class or in a `Scenario` or `Regression` block, the requirement has no result. The same holds when an expression names a class or a workload outside the scope of the requirement: `input length of "A"` decides nothing about another class.
- A quantity or a limit with one value for each class is compared for each class. One class that breaks the limit makes the requirement fail. The `Finding` names it.
- A requirement for one class uses the value of that class. A definition with a mean, a measure or an attribute that only a workload has, such as `arrival rate`, is about the requests of all classes, so it decides nothing for one class. A mean over that class alone does.
- A requirement for a scenario, or in a `Scenario` or `Regression` block, has no result until scenarios are evaluated (issue #86).
- A change and its effect (S7 and S9) and a growth bound (S8) have no result until scenarios are evaluated (issue #86).
- Statistics, shares of a population (S4) and sentences without a limit on a quantity have no derived result.
- The compiler reports the findings of a specification with that file, and not again with its profile.

Changing a definition marks every dependent requirement and result as stale.

Behavioral meaning is a labeled transition system with a monotonic clock, as sketched in `SPEC.html` L1 "Events, histories and state". Safety is a predicate on all reachable states. Bounded response pairs each trigger with a matching event within the bound, matched by entity and generation. The formal definition is written in M4 alongside the first backend.

## 9. Vocabulary modules

Status: **Provisional**, frozen in M1.

A module declares terms. `Import "inference" version "0.4".` imports one by pinned version. `core` is always imported.

**Files.** A module is a TOML file named `<name>-<version>.toml`. The 0.4 modules ship with the compiler, in `src/vse/modules/`. A user module is in a directory called `modules` next to the specification that imports it. A user module cannot have the name of a shipped one. The file states its `name`, its `version` and, under `requires`, the modules whose terms its entries refer to.

**Entries.** Each entry is in the table of its kind. Its key is the base form of the term. Every entry has a `definition`.

| Kind | Other fields | Example |
|---|---|---|
| `type` | `plural`, `is` (a more general type), `count` (its name is also a count unit, section 7) | worker, output token |
| `attribute` | `of` (the types that have it), and either `value` (a unit or `number`) or `symbols` (the permitted values). With `value` perhaps a `formula`, with `symbols` perhaps `quantities` | layer count, prefix caching |
| `measure` | `of`, `value`, and perhaps `formula` or `demand` with `assumes` | TTFT, goodput |
| `aggregate` | `plural` | p99 |
| `verb` | `finite`, `passive`, `past`, `gerund`, `subject` and `object` (types), `objects` (`one` or `many`), `prepositions` (each with the type of its object) | serve, belong to |
| `event` | `plural`, `of` | cancellation |
| `qualifier` | `of` | successful, exclusive |
| `adverb` | | atomically |
| `unit` | `plural` | USD |

Required fields are `of`, `value` for a measure, and `finite` and `subject` for a verb. `objects` needs `object`. A preposition must be in the list of `core`. Every kind except `verb` and `unit` may list `aliases`. Attributes may share a symbol. In a signature, the type `entity` stands for every type. `core` also holds the function words of section 6.1 and the fixed words of the sentence forms. No other module may add such words.

```toml
name = "games"
version = "1.0"

[type]
player = { plural = "players", count = true, definition = "A {client} that takes part in one game." }

[verb]
join = { finite = "joins", subject = ["player"], object = ["entity"], definition = "The {player} takes part in the object." }
```

**Definitions.** `{player}` in a definition refers to another term by its base form. `{type:request}` adds the kind, which is needed when two kinds share the word. A reference must resolve in the module itself, in `core` or in a module it requires. The terms of a required module are not added to the specification, which imports what it writes.

**Formulas.** An attribute may have a `formula` that computes it from other attributes of the same owner: `formula = "2 * {layer count} * {KV-cache precision} / 1 token"`. It has numbers of at most 1000 digits, each perhaps with a unit, names in braces, `*`, `/`, `+`, `-` and parentheses. `*` and `/` come first, and equal operators apply from left to right. The result is converted to the `value` unit of the attribute. An attribute with `symbols` can stand in a formula when its `quantities` say what each symbol stands for: `quantities = { BF16 = "2 bytes" }`. A request has the attributes of its class, so the formula of an attribute of `request` may use them.

A measure may have a `formula` over attributes of the workload. It must then have `assumes`, a sentence that says when the formula holds. The value is analytical and never evidence of what was measured.

A measure may have a `demand` in place of a formula: the verb whose operations it counts, as in `demand = "read"`. Its value comes from the edges with that verb to its owner (section 8). It must have `assumes` too. Its `value` is a rate of these operations, such as `reads/minute`. This needs a type noun with the base form of the verb and `count = true`.

**Rejected modules.** These are errors at the `Import` sentence:

- A name and version for which there is no file.
- An entry with an unknown field, a missing field, an unresolved reference or an unknown unit.
- A collision: two imported terms of one class with the same words, or a term that is a function word, a number word, a variable or a core unit. The modules that one module requires may not define the same base form in one kind either. VSE 0.4 has no syntax to qualify a term by its module.
- A cycle: a definition or a formula that depends on itself, or modules that require each other.
- A formula that does not parse, divides by the number zero, uses an attribute of another owner, or has another unit than the `value` of its entry. More than 32 formulas that use each other in a row.
- A measure with a `formula` or a `demand` and no `assumes`, with both a `formula` and a `demand`, or with `assumes` alone. A `demand` whose `value` is not a rate of the operations of its verb.
- `quantities` that leave out a symbol, or that have several dimensions.

Modules for 0.4:

| Module | Source of its definitions |
|---|---|
| `core` | Section 6 of this file, and the nouns and verbs that every domain shares. The core units of section 7 are fixed in the compiler. |
| `performance` | Measurement vocabulary. Latency, throughput, goodput, utilization, percentile. `SPEC.html` §4 and T05. |
| `systems` | Type nouns for general system structure: Service, Replica, Instance, Database, Store, Queue, Scheduler, Resource, Hardware, Placement, Configuration, Tenant, Session. `SPEC.html` §2, G1, T01 to T08, X2. |
| `inference` | Model, Pool, Worker, Request class, token, prefill, decode, KV cache, TTFT, ITL, TPOT. `SPEC.html` §3 to §5. The metric table in §4 is the normative definition of each measure. |

The Roblox and distributed-storage vocabularies in T10 are examples of what a user module looks like. They are not shipped.

<!-- figure: stream -->

## 10. Requirement identity and lifecycle

Status: **Provisional**, frozen in M3.

Every sentence with obligation, prohibition, permission or definition force has an entry in a ledger file tracked beside the specification. The entry holds a stable ID, a display path (`InteractiveServing/1`), the current and previous wordings, status, comments, the approving reviewer and links to evidence. Edits made through the tools keep the ID. A manual edit is matched to its entry by the tools and confirmed by the author when the match is uncertain.

| Status | Entry condition |
|---|---|
| Draft | Intent captured. Open terms listed. |
| Clarified | Scope, entities, units and proposed reading named. |
| Ready for review | Parses to one form. Every reference, condition, limit and event resolves. |
| Approved | A responsible person accepted this revision and the revisions of its dependencies. |
| Verified within scope | Evidence of an admissible kind is linked, with its assumptions, environment and gaps. |
| Superseded | Replaced. The text and evidence are kept. |

Only an `Approved` requirement can gate a release. Changing a definition returns every dependent requirement to `Ready for review` and marks its evidence stale. Approval is always a human act.

<!-- figure: lifecycle -->

## 11. Authoring agent

Status: **Provisional**, frozen in M3. These are requirements on any agent that edits a VSE specification.

1. The agent proposes text. The compiler decides acceptance. The agent never marks a requirement approved.
2. Every proposal is compiled before a reviewer sees it. A proposal that is not `Ready for review` is shown as a draft with its open questions.
3. An inferred number, workload or population is labeled as a proposal until a reviewer confirms it.
4. Each comment is attached to a ledger entry and a span. A comment stays with its requirement when the wording changes.
5. For every edit the agent shows the previous wording, the new wording, a plain-English statement of what changed, and one concrete case whose verdict differs between the two.
6. When a phrase has two readings that give different verdicts on some case, the agent shows both readings and that case, and leaves the choice open.
7. When reviewers disagree, or a comment refers to superseded wording, the agent says so and does not pick a side.
8. An edit to a shared definition lists every requirement, diagram and test whose meaning changes.
9. If the language cannot express the intent, the agent keeps the original words in a `Note`, reports the missing construct and does not approximate silently.

## 12. Evaluation and evidence

Status: **Frozen** for kinds, outcomes and decision rules. Protocol details are **Provisional**, frozen in M5.

Every requirement has an evaluation path or a recorded gap.

| Evidence kind | Establishes |
|---|---|
| Proved | The property holds for the specified transition model under its assumptions, without a bound. |
| Model-checked | The property holds for all executions within stated bounds. |
| Derived | A consequence of declared definitions and assumptions. |
| Simulated | A prediction from a calibrated model with a stated error and domain. |
| Measured | A statistical result for a pinned workload, build and protocol. |
| Observed | A record from production under uncontrolled conditions. |

| Outcome | Meaning |
|---|---|
| Pass | The evidence meets the requirement within the stated scope. |
| Fail | The evidence refutes the requirement. A counterexample or failing cohort is attached. |
| Inconclusive | Valid evidence that decides neither way. |
| Invalid | The comparison cannot be made: missing reference, incompatible populations, environment drift, broken instrumentation. |
| Undefined | The measure has no value: empty population, zero denominator. |
| Unsupported | No available tool can evaluate this requirement. |

Rules:

- Only `Pass` counts as passing. A release gate treats every other outcome as blocking unless the requirement itself says otherwise.
- A requirement names which evidence kinds can close it. A `Derived` or `Simulated` result can prioritize a measurement but cannot replace one the requirement demands. A `Derived` `Fail` (for example, demand above a declared budget) is a finding against the specification and is reported at compile time.
- For a statistical requirement with allowed degradation τ and confidence interval [L, U], where positive means worse: `Pass` if U ≤ τ, `Fail` if L > τ, otherwise `Inconclusive`.
- Two events with equal timestamps on the clock that the profile's `Measurement` block names do not establish "before". The outcome is `Inconclusive`. If the evidence was not recorded with that clock, the outcome is `Invalid`.
- One valid violating execution refutes a universal claim. Executions without a violation establish the tested scope only.
- Sampling, run counts, estimators and stopping rules are fixed in the profile before results are seen. Rerunning until a comparison passes is prohibited.
- Every result records the requirement ID and revision, model hash, tool versions, profile revision, raw data location and digest, assumptions and known gaps.

The reference protocol for the inference example is `SPEC.html` L3. It is one profile, not part of the language.

<!-- figure: gate -->

## 13. Diagnostics and conformance

Status: **Frozen** for the classes. The corpus is in `conformance/`: `manifest.json` lists the 41 listings of `SPEC.html` and what the layout rules report for each, `reject.json` lists texts that must be rejected with their class, `forms.json` gives the expected sentence form of every item in `examples/`, `terms.json` gives the term classes of words from the 0.4 modules, and `golden.json` holds the reference calculations. The field `checked_by` of a reject case says which compiler stage decides it. A case with `derivation` has a model and a `Finding`. The cases of sentence forms wait for their milestone. `manifest.json` also lists the accepted documents, and `models/` holds the model of each.

| Class | Condition | Example |
|---|---|---|
| `NoParse` | Matches no sentence form, or breaks a layout rule. | Under Interactive, latency should be fast. |
| `Ambiguous` | Matches more than one form or term. Always a rejection. | A reference that matches two declared names. |
| `Incomplete` | One parse, but a name, workload, population, unit or deadline is unbound. | When a player joins, the service must create a session. |
| `TypeError` | Dimensions, cardinalities or argument types disagree. | TTFT p99 must be at most 5 requests per second. |
| `Conflict` | Declarations or definitions contradict each other. | Class probabilities that sum to 90 percent. |
| `Finding` | The specification compiles, and a derived result fails a requirement. | Demand of 40.625 GiB/second against a 40 GiB/second budget. |
| `Unsupported` | Valid, but outside what this compiler version evaluates. | A sentence form frozen in a later milestone. |

Each diagnostic carries a span, a class, a message in plain English and, where possible, a suggested rewrite or question. A `Finding` also carries its derivation chain.

The compiler does not stop at the first violation of a layout rule of section 4. It reads on and reports the others. It does not report what may be only a consequence of a reported one, such as the place of an item under a damaged header. The later stages wait until the file has no layout violation.

An implementation conforms to VSE 0.4 when:

1. Every file in the accept corpus yields exactly one model, and that model matches the committed snapshot.
2. Every file in the reject corpus yields the diagnostic class recorded for it.
3. Formatting is idempotent and preserves the model hash.
4. Every value in the golden-calculation table is reproduced exactly from the example specifications. The table starts from the values in section 14 that were recomputed for this draft.

## 14. Corrections to SPEC.html

Found while preparing this draft. `examples/inference-platform.vse` and `examples/inference-platform.eval.vse` are the L2 listing, split into specification and profile (D2), with corrections 1 to 7, 13 to 16, 19 to 23 and 29 applied, a `Note` header added, and a `Profile` root sentence added to the profile. Nothing else changed.

| # | Where | Problem | Resolution |
|---|---|---|---|
| 1 | §3.2, L2 | `On cancellation of R:` stands outside the flow that binds `R`. The variable is unbound. | Nest the handler inside `Flow "Generate"`. |
| 2 | §3.1, L2 | `GB means 1_000_000_000 bytes.` is declared inside a hardware block. Units are core. | Removed (section 7). |
| 3 | L2 | "120-second deadline" is a hyphenated quantity and restates a value declared elsewhere. | "its request deadline" (D9). |
| 4 | §3.3, L2 | Warmup and measurement durations appear in the workload and again in the measurement. | Stated once, in the profile's `Measurement` block (D2). |
| 5 | §3.2, L2 | `Concurrency:` has no name, so nothing can refer to it. | `Concurrency "Generate":`. |
| 6 | §4, L2 | `Contract "ResourceEfficiency"` names no workload. By the document's own rule in L1 it is incomplete. It also needs a price schedule, which no block supplies. | Scoped to `ProductionMix`. The price schedule is an open binding for the profile. `Contract "NetworkCapacity"` had the same gap and is scoped in the same way (issue #38). |
| 7 | §6, L2 | "When GPU count doubles" does not say which pools grow. §6 itself notes that total GPU count does not determine performance. | "As the worker count of both pools doubles". `When` is reserved for events (section 6.1). |
| 8 | §§3 to 9 vs L2 | The same blocks appear twice with different wording (`RequestCompletion`, `TenantIsolation`, `KVTransfer`, `Generate`). | The files in `examples/` are the single source. |
| 9 | §10 | The EBNF `requirement` production covers only the simple threshold form. Attainment, relative-change and isolation sentences have no production. | Replaced by sections 4 to 7. |
| 10 | T04 | "When a player joins an experience, the service must create a session." and the matching sentence for leaving have no deadline. | `Incomplete` under section 6.3. |
| 11 | G1 | `Behavior`, `Performance`, `Scalability` and `Benchmark:` headers duplicate `Flow`, `Contract` and `Experiment`. | Removed (section 5.2). |
| 12 | §13, G1 | Three different first prototypes. Roadmap phases reuse language version numbers. | D7, D8 and `PLAN.md`. |
| 13 | §8, L2 | "No GPU may belong to two exclusive allocations." Read exactly, this permits three. | "more than one exclusive allocation" (section 6.1). |
| 14 | L2 | `Regression "ServingReleaseB"` names a baseline that only the evaluation material declares. | `Reference "ServingReleaseA".` in the specification. The profile's `Baseline` says how it is captured (section 5.2). |
| 15 | L2 | `Scenario "BatchInterference"` contains a tool instruction ("Compare …") that repeats `TenantIsolation`. `Scenario "PrefillBurst"` says "After warmup", which is a protocol term. | Both removed from the specification. |
| 16 | L2 | "Compare balanced 2/2 to 4/4 and 4/4 to 8/8 worker pools." uses an unquantified quality and a slash notation for a pair. | Two sentences that name the worker count per pool. |
| 17 | §12 | The outcomes do not say what applies when a log gives two events the same timestamp and the requirement orders them. | Section 12 ordering rule: `Inconclusive` on the declared clock, `Invalid` otherwise. Added 2026-12-15 (issue #24). |
| 18 | L2 | "Input length is 2048 tokens." does not say which kind of token, while §4 treats prompt and output tokens as different quantities. | Section 7: general and specific counts. Added 2026-12-16 (issue #48). |
| 19 | L2 | "All worker hosts belong to …" and "All GPUs assigned to a worker belong to …" use "all", which the reading rules do not list. | "Every worker host belongs to …", "Every GPU assigned to a worker belongs to …". "All" is not a quantifier in subject position (issue #50). Its other uses, as in "Release all resources owned by R.", are in sentences of later milestones and are decided there. |
| 20 | L2 | "Each GPU has a 35 GB weight shard.", "Each GPU reserves 13 GB for non-weight runtime use." and "Each GPU provides a 32 GB KV-cache arena." put a quantity inside a noun phrase. No form reads that. | Three attributes: "Weight shard per GPU is 35 GB." and so on. |
| 21 | L2 | "KV heads are sharded evenly without replication." matches no form. | "KV head sharding is EvenWithoutReplication." |
| 22 | L2, §5 | "mean payload per request" does not say what the mean is taken over. | "the mean of the payload per request over admitted requests". |
| 23 | L2 | The listing imports no vocabulary, though L1 says modules are imported by version. | `Import "inference" version "0.4".` and two more (section 5.2). |
| 24 | L1 | "A session must …" and "access a released block" use "a" without a stated reading. A sentence may start with a vocabulary term, which the case rule did not cover. | Sections 6.1 and 4.1 (issue #50). |
| 25 | L2 | `Tenant "BatchTenant" uses request class "LongContext".` refers to a name after its type noun. The naming rules allowed only the quoted or bare name. | Section 5.3: a reference may follow its type noun. At the start of a sentence, a type noun and a quoted name are a declaration (section 5.2). |
| 26 | L1, L2 | The examples use one word in two classes: "transfers" is a verb and a plural noun, "order" is a verb and a noun. The naming rules rejected any two terms of equal length. | Section 5.3: only two terms of one class collide. Section 4.1: at the start of a sentence both the written form and the lowercase form are read (issue #54). |
| 27 | L1 | Nothing says how an unknown word is reported, or how a profile finds the names of its specification. | Section 5.3 gives the three cases. Section 5.1: `x.eval.vse` belongs to `x.vse` (issue #57). |
| 28 | T05, L2 | Class probabilities sum to 100 percent, but nothing says what a class without a probability means. | Section 7: all classes of a workload state one, or none does (issue #61). |
| 29 | L2 | `Suppress scale-up and reset the age count on missing or stale data.` mixes `and` with `or`, which section 6.1 rejects. It does not say whether the condition holds for both actions. | Two sentences, each with the condition (issue #39). |
| 30 | §6.1, §6.2 | Section 6.1 reads `must not exceed` and `must not fall below` as the comparisons ≤ and ≥. Section 6.2 gives every `must not` the force Prohibition. | The phrase is the comparison, and its `not` is no modal. A limit is an obligation, so `must not exceed` and `must be at most` have one model (issue #70). |
| 31 | X2 | The listing uses forms and headers that VSE 0.4 does not have, and no attribute for its numbers. "At most 5 percent of original shard calls require one retry" gives a limit, while the table computes with 5 percent. "Analytics" does not say that its reads are independent of the requests. | `examples/search-platform.vse` states the part that the read demand needs. Four edges replace the flow. `Retry share is 5 percent.` is defined as a limit, so the demand is one at that limit. The other reads are the `background read rate` of Analytics. The latency requirements, timeouts and the scenario are left out until their forms exist (issue #83). |

The arithmetic in `SPEC.html` was recomputed for this draft and no errors were found. Values checked: 320 KiB/token, 1.25 GiB/request, 25, 40.625 and 50 GiB/s demand, the 32 requests/s ceiling, 130.39 GiB of weights, 24,414 blocks and 390,624 token slots, 34 long-context sequences, the 989/1,000 attainment case, the scaling efficiencies in §6 and G2, the regression percentages in §7, the autoscaler trace in §9, and the read-demand table in X2.

Two conflicts in the example are intentional and stay: `ScalingEfficiency` needs 34 requests/s against a 32 requests/s network ceiling, and `TenantIsolation` drives fabric demand to 40.625 GiB/s against a 40 GiB/s budget. A conforming compiler reports both as `Finding`. This one does not yet. The model has both sentences, as forms S7 and S9. Their results wait for the evaluation of a stated change (issue #86).

<!-- figure: capacity -->

## 15. Open questions

Each has a recommendation. Work proceeds on the recommendation until the owner decides otherwise.

| # | Question | Recommendation |
|---|---|---|
| Q1 | Confirm D1, D2 and D8. | As stated. |
| Q2 | Implementation language for the compiler. | Python, as `SPEC.html` §13 suggests, at version 3.12 or later. Revisit if a browser-side editor becomes a near-term goal. |
| Q3 | First formal backend. | Quint, for bounded checking and trace output. Lean with Veil later, for unbounded proof. |
| Q4 | First empirical target. | A stub streaming gateway and worker on CPU, as in G1 and G2. A real engine on GPUs once the pipeline is trusted. |
| Q5 | How the agent is packaged. | A command-line compiler plus a tool server the agent calls. A review interface comes later. |
| Q6 | Ledger format and location. | One JSON file per specification, tracked in git beside it. |
| Q7 | Whether bare multi-word names (section 5.3) are worth their lexing cost, or names should always be quoted. | Keep bare names. Decide after the M0 reading test. |
| Q8 | Canonical number form: `50,000` or `50_000`. | Commas, for readers. |

## Appendix A. Where each part of SPEC.html went

| SPEC.html | Here |
|---|---|
| 00 Authoring guide, T11 | Sections 10 and 11 |
| 01 Principles, evidence classes | Sections 2 and 12 |
| 02 Abstractions, statement kinds | Sections 5, 6.2 and 8 |
| 03 Example specification, L2 | `examples/` |
| 04 Metrics | Section 9, `inference` module. §4 stays normative for measure definitions. |
| 05, 06 Dependencies, scalability | Forms S6 to S9. Derivation in M2. |
| 07 Baselines and regression | Section 12, form S15 |
| 08 Formal verification | Forms S10 to S14. M4. |
| 09 Autoscaling | `Policy` blocks. M4. |
| 10 Grammar, L1 | Sections 4 to 7 |
| 11 Visual VSE | Deferred. Read-only views in M6. |
| 12 Compiler architecture | Sections 8, 12 and 13 |
| 13 Roadmap | `PLAN.md` |
| 14 The bigger vision | Section 2 |
| L3 Verification protocol | Reference profile. M5. |
| G1, G2 Gateway prototype | M5 |
| T01 to T13 Tutorial | Sections 5 to 7. Rewritten as user documentation in M3. |
| X1, X2 Worked examples | Conformance corpus |
