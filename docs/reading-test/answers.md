# Reading test: answers

For the facilitator. Do not show this to reviewers before they finish.

Each answer is what SPEC.md says, with the rule that decides it. If reviewers agree with each other and not with this file, this file's rule is the one in question.

| # | Answer | Deciding rule | The reading it rules out |
|---|---|---|---|
| 1 | Violated | SPEC.md 6.3, joint predicates: the denominator is every submitted request, and 99 percent of 1,000 is 990. Only 989 qualify. | Counting only accepted requests (989 of 994), or judging each condition separately. |
| 2 | Satisfied | 6.1: "at most" permits equality. The mean of 20, 60 and 40 is exactly 40. | Reading "at most 40" as a limit on every gap, which the 60 millisecond gap would break. |
| 3 | Violated | 6.1: "below" excludes equality. Eighteen of 20 instances, 90 percent, are below 80 percent. | Reading "below 80 percent" as "80 percent or less", which would give 100 percent. |
| 4 | Satisfied | 6.1: "twice" after the initial attempt allows three attempts in total. The trace has three. | Reading "at most twice" as two attempts in total. |
| 5 | Satisfied | 6.1: "within 30 seconds" is inclusive. The cache block is not exclusive, so the requirement does not cover it. | Treating 30 seconds exactly as late, or requiring shared resources to be released. |
| 6 | Satisfied | 6.1: "at most one" permits zero. 6.2: "may" gives no guarantee that an attempt succeeds. | Reading the sentence as a promise that one attempt succeeds. |
| 7 | Satisfied | 6.1: "until" does not require the endpoint to occur. The session was valid throughout the observation. | Requiring the session to expire or be terminated during the observation. |
| 8 | Satisfied | 6.1: "increase by" is relative to the original value. 440 is exactly 10 percent above 400, and "more than 10 percent" excludes equality. | Treating a 10 percent increase as a violation, or measuring the increase in another way. |
| 9 | Cannot be decided | 6.1: "before" is strict precedence. Equal timestamps do not establish an order. SPEC.md section 12 calls this outcome `Invalid`: the evidence cannot make the comparison. | Accepting equal timestamps as "before", or treating them as a proven violation. |
| 10 | Cannot be decided | 6.3, empty populations: a measure over an empty required population is `Undefined` and never passes. | Calling the requirement satisfied because nothing failed. |

Items 1, 2, 4 and 8 use the cases worked in `SPEC.html` chapter 00 or come from its table of clarifications. Items 9 and 10 test the two non-verdict outcomes. An answer of "Violated" on item 9 or 10 is closer to SPEC.md than "Satisfied": neither result may gate a release as passing.
