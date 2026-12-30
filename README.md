# Verifiable Systems English

VSE is a controlled subset of English for stating what a software system must do: structure, behavior under concurrency, performance, scalability and efficiency. A person describes intent, an AI agent drafts the requirement, reviewers comment in plain English, and a deterministic compiler decides what each accepted sentence means.

**Read the specification: <https://greg.0x80.net/verified-software-natural-language/>** (website with interactive figures, PDF and EPUB downloads).

Status: language definition in working draft. The compiler reads the seven sentence forms of milestone M1 and builds a semantic model from them. `vse check` reports every sentence that belongs to a later milestone as `Unsupported`.

## Develop

Requires [uv](https://docs.astral.sh/uv/).

```
uv sync                              # install
uv run pytest                        # tests
uv run ruff check . && uv run ruff format --check .
uv run vse check FILE                # every diagnostic, every requirement that a derived value breaks, and every sentence of a later milestone
uv run vse check --allow-unsupported examples/*.vse   # count those sentences instead of failing on them
uv run vse check --json FILE         # diagnostics as JSON
uv run vse model FILE               # the semantic model as JSON, with its content hash; --hash prints only the hash
uv run vse derive FILE              # each derived value with the sentences it comes from, and the derived result of each requirement; --json for tools
uv run vse format FILE              # rewrite in canonical form; --check changes nothing and fails when the file is not in it
uv run vse highlight FILE            # print with syntax highlighting; --html for a <pre> element
uv run --group docs python scripts/build_site.py   # build the website, PDF and EPUB into _site/
```

The site build needs Chrome or Chromium for the PDF files. Pass `--no-pdf` to skip them. Every push to `main` publishes `_site/` to GitHub Pages.

## Contents

| File | What it is |
|---|---|
| [SPEC.md](SPEC.md) | The language definition, VSE 0.4 working draft. Normative. |
| [PLAN.md](PLAN.md) | Milestones, exit evidence, risks. |
| [examples/](examples/) | Reference specification and evaluation profile for an LLM inference platform. |
| [SPEC.html](SPEC.html) | The original design proposal: motivation, worked examples, figures. |
| [conformance/](conformance/) | The corpus an implementation is tested against: the 41 listings of `SPEC.html`, the models of the accepted documents, reject cases with their diagnostic class, the expected sentence form of every example item, golden calculations, and outcome cases. |
| [editors/](editors/) | Syntax highlighting for editors: a TextMate grammar, packaged for Visual Studio Code. |
| [docs/implementation-plan.md](docs/implementation-plan.md) | How the software is built: architecture, design decisions, task order. |
| [docs/reading-test/](docs/reading-test/) | A kit for testing whether reviewers read requirements the same way. Not yet run. |
| [src/vse/](src/vse/) | The compiler. Built: layout, document structure, names and term recognition, the parser for forms S1 to S6, S16 and S17, the semantic model, diagnostics, units, vocabulary modules, highlighter. |
| [site/](site/), [scripts/build_site.py](scripts/build_site.py) | Styles, interactive figures and the build that publishes `SPEC.md` as a website, PDF and EPUB. |
| [CLAUDE.md](CLAUDE.md) | How AI agents develop this project. |

Work is tracked on the [project board](https://github.com/users/ggreg/projects/7).
