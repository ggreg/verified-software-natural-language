# Reading test: answers

For the facilitator. Do not show this to reviewers before they finish.

Each answer is what SPEC.md says, with the rule that decides it. If reviewers agree with each other and not with this file, this file's rule is the one in question.

| # | Answer | Deciding rule | The reading it rules out |
|---|---|---|---|
| 1 | Violated | SPEC.md 6.3, joint predicates. The misses are 6 + 3 + 4 − 2 = 11, so 989 of 1,000 qualify, and 99 percent needs 990. | Judging each condition separately. Alone, each passes: 99.4 percent complete, 99.1 percent meet the first-token limit, 99.0 percent meet the average. |
| 2 | Satisfied | 6.1: "at most" permits equality. The mean of 20, 60 and 40 is exactly 40. | Reading "at most 40" as a limit on every gap, which the 60 millisecond gap would break. |
| 3 | Cannot be decided | 6.1: "before" is strict precedence in the same execution. Equal timestamps at the clock's resolution do not establish an order. | Accepting equal timestamps as "before", or treating them as a proven violation. |
| 4 | Violated | 6.1: "below" excludes equality. Eighteen of 20 instances, 90 percent, are below 80 percent. | Reading "below 80 percent" as "80 percent or less", which would give 100 percent. |
| 5 | Satisfied | 6.1: "twice" after the initial attempt allows three attempts in total. The trace has three. | Reading "at most twice" as two attempts in total. |
| 6 | Satisfied | 6.1: "within 30 seconds" is inclusive. | Treating exactly 30 seconds as late. |
| 7 | Cannot be decided | 6.3, empty populations: a measure over an empty required population is `Undefined` and never passes. | Calling the requirement satisfied because nothing failed. |
| 8 | Satisfied | 6.1: "at most one" permits zero. 6.2: "may" gives no guarantee that an attempt succeeds. | Reading the sentence as a promise that one attempt succeeds. |
| 9 | Satisfied | 6.1: "until" requires the condition to hold up to the endpoint. The session was valid up to its expiry. | Requiring the session to stay valid after it expires. |
| 10 | Satisfied | 6.1: "increase by" is relative to the original value. 440 is exactly 10 percent above 400, and "more than 10 percent" excludes equality. | Treating a 10 percent increase as a violation. |

## Notes for interpreting results

- Item 1 uses the wording of `SPEC.html` chapter 00, draft 3: a lead sentence and three condition sentences. It is not the single-sentence attainment form S4 of SPEC.md 6.3. The test is whether readers apply the three conditions jointly. The trace is the worked case in `SPEC.html` §4.
- Items 1 and 2 are the two boundary cases that PLAN.md M0 requires.
- Items 3 and 7 test two of the outcomes in SPEC.md section 12 that are neither Pass nor Fail. An answer of "Violated" on either is closer to SPEC.md than "Satisfied": neither result may gate a release as passing.
- Item 3: SPEC.md section 12 does not say whether evidence too coarse to order two events is `Inconclusive` or `Invalid`. That gap is tracked in its own issue. Either name counts as agreement here.
- Item 2: "average" is the word chapter 00 uses. SPEC.md 6.3 writes "the mean of". If reviewers ask which average, record it.
- Items 2, 5, 6, 8, 9 and 10 are not sentences from `examples/`. They come from `SPEC.html` chapter 00, T02, T04 and §8, chosen because each isolates one function word.
- A question about a word that the sheet should have defined is a gap in the kit. A question about a word the requirement itself uses to carry meaning ("within", "until", "at most") is a finding about the language. Record the two separately.
