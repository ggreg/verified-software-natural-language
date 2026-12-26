# M1 exit report

Written 2026-12-25 for issue #42. M1 is the language core ([PLAN.md](../PLAN.md)).

**Result.** The four exit conditions of M1 pass. The M1 rules of SPEC.md stay Provisional, because the reading test (#14) and the owner decisions (#15) are open.

## Exit conditions

| Condition in PLAN.md | Evidence | State |
|---|---|---|
| Every accepted file yields exactly one model. Uniqueness is tested by enumerating all parses. | `tests/test_exit.py`: `test_an_accepted_document_has_the_model_of_its_snapshot`, `test_every_sentence_of_the_accept_corpus_has_one_parse` | Passes |
| Every rejected file yields its recorded class. | `tests/test_exit.py`: `test_a_listing_is_decided_as_recorded`. `tests/test_conformance.py`: `test_reject_case`, `test_listing` | Passes |
| Formatting is idempotent and keeps the model hash, over generated documents. | `tests/test_format.py`: `test_formatting_random_layouts`, `test_formatting_keeps_the_hash_of_generated_documents`, `test_formatting_keeps_the_hash_of_the_examples` | Passes |
| The example specification compiles. Each sentence is modeled or `Unsupported`, and none is dropped. | `tests/test_exit.py`: `test_every_sentence_of_the_examples_is_modeled_or_unsupported`. `tests/test_grammar.py`: `test_the_examples_parse_as_the_corpus_says` | Passes |

## The corpus

- **Accepted: three documents.** Listing 16 of `SPEC.html` and the two files in `examples/`. Together they contain every sentence form of M1. Their models are in `conformance/models/`.
- **Decided listings: five.** Listing 16 is accepted. Listings 00, 02, 03 and 04 are rejected for defects that SPEC.md section 14 records.
- **Predictions.** The outcome of these five was written down before the parser existed. Four were right. Listing 04 was predicted as `NoParse` and is `Incomplete`.
- **Unsupported.** 80 sentences of the example specification and 40 of the profile belong to later milestones.

## Changes to SPEC.md on the way

- Section 6.4 is new. It gives the productions of the M1 forms and says when a sentence is `Unsupported`.
- Section 4.4 is new. It gives the canonical form.
- Section 13 says that every layout violation is reported, and that the later stages wait for a clean layout.
- Section 14 has corrections 17 to 30. Most are sentences of the examples that no form could read, or two rules that disagreed.

## Not verified, and known gaps

- **No reader has tested the language.** The rules for function words are untested with people. A changed rule changes the code as well.
- **The accept corpus is small.** Two of its three documents were written by this project. No outside author has written a VSE document yet (#7).
- **A model snapshot shows that the model has not changed.** It does not show that the model is what an author means. The snapshots were not reviewed line by line.
- **`Finding` is not produced.** PLAN.md lists all seven diagnostic classes for M1. Six are produced. `Finding` needs a derived result, which M2 adds.
- **A broken M1 sentence can pass as `Unsupported`** in a block of a later milestone or in a profile (#74). Listing 04 is a case.
- **`Liveness`** has two kinds of `Unsupported` report (#73).
- **The parse does not reject every mixture of `and` with `or`** (#71).
- **Relations, sums and samples** have open questions that M2 decides: #63, #64, #66 and #68.
- **Generated documents** in the formatter tests are built from the example sentences. They are not generated from the productions.

## What waits for people

1. The reading test with at least three reviewers (#14).
2. The owner decisions on Q1 to Q8 (#15).

After both, the M1 rows of SPEC.md sections 5.2, 6.3, 6.4, 8 and 9 can be marked Frozen. M2 can start before that, for the reason in section 5 of the [implementation plan](implementation-plan.md).
