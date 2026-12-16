# Editor support

Syntax highlighting for `*.vse` files.

The grammar is `vscode/syntaxes/vse.tmLanguage.json`, in TextMate format. It is generated from the word lists in `src/vse/highlight.py` by `scripts/build_grammar.py`. Do not edit it by hand. A test fails when it is out of date.

## Visual Studio Code

Copy or link the folder into the extensions directory, then reload the window.

```
ln -s "$PWD/editors/vscode" ~/.vscode/extensions/vse-language
```

## Other editors

Any editor that reads TextMate grammars can use the same file: Sublime Text, the JetBrains TextMate bundle plugin, Zed and others.

## What it colors

| Scope | Text |
|---|---|
| `storage.type.block` | The block kind or type noun of a header or declaration: `Contract`, `Request class`. |
| `string.quoted.double` | A quoted name. |
| `constant.numeric`, `keyword.other.unit` | A number and its unit: `500 milliseconds`, `20 requests/second`. |
| `keyword.control.modal` | `must`, `must not`, `may`. |
| `keyword.operator.word` | The function words of SPEC.md 6.1: `at least`, `every`, `when`, `unless`. |
| `variable.parameter` | A variable: `R`, `R2`. |
| `comment.block.note` | A `Note` block. |
| `invalid.illegal.rejected-word` | A word SPEC.md rejects: `should`, `shall`, `will`, `can`, `may not`. |

## Limits

- The grammar is lexical. It colors a word by what it is, not by its role in the sentence.
- A TextMate grammar works line by line. It cannot tell a continuation line from the start of a sentence, so it differs from `vse highlight` on some continuation lines.
- The regular expressions are checked by a test with Python's engine. The extension has not been loaded in an editor.
- GitHub does not highlight `*.vse` files. That needs the language to be added to GitHub Linguist.
