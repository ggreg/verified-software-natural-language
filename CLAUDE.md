# Working in this repository

This project is developed continuously by AI agents. The owner reviews outcomes, not every step. Follow this loop for every change.

## The loop

1. **Issue.** Every piece of work has a GitHub issue with a "Done when" statement and a milestone. Create one if none exists. Take the highest-priority `Ready` issue of the current milestone in [PLAN.md](PLAN.md).
2. **Board.** Track it on <https://github.com/users/ggreg/projects/7>. Use `scripts/board.sh <url> <backlog|ready|in-progress|in-review|done>`. Add pull requests to the board too.
3. **Branch.** Branch from an up-to-date `main`. Never commit to `main` directly.
4. **Change.** Keep one pull request to one issue where practical. Update documentation in the same pull request as the change it describes (see below).
5. **Pull request.** Open it with `Closes #N`. Wait for continuous integration when the repository has checks.
6. **Review.** Have a fresh sub-agent review the pull request. Give it the diff and the issue, not your conclusions. Fix every confirmed finding, or record in the pull request why it was not fixed.
7. **Merge.** Squash-merge without waiting for the owner once CI is green and the review findings are resolved. Delete the branch. Set the issue to `done` on the board.

## Limits

- Never merge with failing CI. Never force-push `main` or rewrite its history.
- Decisions that belong to the owner get an issue labeled `owner-decision` and assigned to them. Proceed on the documented recommendation meanwhile. These include the open questions in SPEC.md section 15 and anything that needs human reviewers.
- Changing a rule marked **Frozen** in SPEC.md needs its own issue, a note in SPEC.md section 3 or 14, and a corpus update in the same pull request.
- Report results as they are. An unverified claim is labeled unverified. A failing check is reported with its output.

## Documentation to keep current

| When you change | Update |
|---|---|
| Language rules or semantics | `SPEC.md` and `conformance/` (`manifest.json`, `reject.json`, `forms.json`, `terms.json`, `golden.json`, `outcomes.json`). When a model changes on purpose, run `scripts/snapshot_models.py` and read the difference |
| Vocabulary terms or the module format | `src/vse/modules/*.toml`, and SPEC.md section 9 for the format. A test fails when an example uses an unknown word |
| Layout rules | `src/vse/layout.py` and `site/viz.js` together |
| Highlighting rules or word lists | `src/vse/highlight.py` and `site/viz.js` together, then run `scripts/build_grammar.py` |
| Scope, order or exit evidence of a milestone | `PLAN.md` |
| Architecture, a design decision, or the tasks of a milestone | `docs/implementation-plan.md` |
| Commands, layout or setup | `README.md` |
| How agents work here | this file |

`SPEC.html` is the original design proposal. It is not edited. Corrections to it are recorded in SPEC.md section 14.

## Published spec

`SPEC.md` is the only source. `scripts/build_site.py` generates the website, the PDF files and the EPUB files from it, and the `Publish spec` workflow deploys them to <https://greg.0x80.net/verified-software-natural-language/> on every push to `main`. Never edit generated output.

- An interactive figure is placed in `SPEC.md` with `<!-- figure: name -->`, described in `FIGURES` in the build script and implemented in `site/viz.js`. PDF and EPUB show a static note with a link instead.
- The system figure on `example.html` is built from `examples/inference-platform.vse`. `SYSTEM_NODES` and `SYSTEM_STEPS` in the build script name the blocks and flow steps it shows. The build fails when the example no longer matches them, so change them together.
- `site/viz.js` repeats the layout rules of `src/vse/layout.py` for the playground. `tests/test_viz_parity.py` fails when they differ on its cases. It needs `node`; without it the test is skipped locally and fails in CI. Change both together.
- After changing a figure or the styles, build the site and look at it at laptop and phone widths before merging.

## Writing style

Plain declarative sentences. One idea per sentence. State what is true and what was checked. This applies to documentation, issues and pull requests alike.
