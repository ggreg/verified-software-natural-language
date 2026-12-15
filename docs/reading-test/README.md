# Reading test

This test checks the second acceptance criterion of VSE (SPEC.md section 2): two reviewers given a requirement, its definitions and a short trace reach the same verdict without help from the author.

A disagreement between reviewers is a defect in the language. It is never a mistake by the reviewer.

## Files

| File | For | Contents |
|---|---|---|
| [sheet.md](sheet.md) | Reviewers | Ten requirements, each with definitions, a trace and a question. |
| [answers.md](answers.md) | Facilitator only | The verdict SPEC.md gives, and the rule that decides it. |
| [results-template.md](results-template.md) | Facilitator | A table to record the answers. It does not show the expected answers. |

## How to run it

1. Find at least three reviewers who have not read SPEC.md. Engineers who write or review requirements are the intended readers.
2. Give each reviewer `sheet.md` and nothing else. Do not explain the language. Do not answer questions about meaning; write the question down instead.
3. Each reviewer works alone, for about 20 minutes, and answers every item with one of: **Satisfied**, **Violated**, **Cannot be decided**. They also underline the words that decided their answer.
4. Record the answers in a copy of `results-template.md`.
5. Only then open `answers.md`.

## How to read the results

- **All reviewers agree with each other and with the answer.** The rule works for this sentence.
- **Reviewers agree with each other but not with the answer.** SPEC.md reads the sentence differently from its readers. Change the rule or the wording the rule requires.
- **Reviewers disagree with each other.** The sentence has two readings. Find the words each reviewer underlined, and change SPEC.md section 6.1 so only one reading survives, or reject the phrasing.
- **A reviewer asked what a word meant.** If the sheet should have defined it, that is a gap in the kit: fix the sheet. If the word is one the language uses to carry meaning, such as "within" or "until", that is a finding about the language.

Open one issue per item that did not reach full agreement, citing the rule in SPEC.md. Rules marked Frozen can still change at this stage, by a recorded decision (PLAN.md, M0).

## Status

The kit is ready. The test has not been run. Running it needs people and is tracked in issue #14.
