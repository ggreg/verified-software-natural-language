# Verifiable Systems English

VSE is a controlled subset of English for stating what a software system must do: structure, behavior under concurrency, performance, scalability and efficiency. A person describes intent, an AI agent drafts the requirement, reviewers comment in plain English, and a deterministic compiler decides what each accepted sentence means.

Status: language definition in working draft. The layout rules (SPEC.md section 4) are implemented. No sentence parser exists yet.

## Develop

Requires [uv](https://docs.astral.sh/uv/).

```
uv sync                              # install
uv run pytest                        # tests
uv run ruff check . && uv run ruff format --check .
uv run vse layout examples/*.vse     # check layout rules
```

## Contents

| File | What it is |
|---|---|
| [SPEC.md](SPEC.md) | The language definition, VSE 0.4 working draft. Normative. |
| [PLAN.md](PLAN.md) | Milestones, exit evidence, risks. |
| [examples/](examples/) | Reference specification and evaluation profile for an LLM inference platform. |
| [SPEC.html](SPEC.html) | The original design proposal: motivation, worked examples, figures. |
| [src/vse/](src/vse/) | The compiler. Currently the layout checker. |
| [CLAUDE.md](CLAUDE.md) | How AI agents develop this project. |

Work is tracked on the [project board](https://github.com/users/ggreg/projects/7).
