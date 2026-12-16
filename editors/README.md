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
| `keyword.operator.word` | The function words of SPEC.md 6.1 and the fixed words of forms and headers: `at least`, `every`, `when`, `unless`, `for each`. |
| `variable.parameter` | A variable: `R`, `R2`. |
| `comment.block.note` | A `Note` block. |
| `invalid.illegal.rejected-word` | A word SPEC.md rejects: `should`, `shall`, `will`, `can`, `may not`. |
| `invalid.illegal.character` | A character the language does not allow, such as `≤` or `$`. |

## Limits

- The grammar is lexical. It colors a word by what it is, not by its role in the sentence.
- A TextMate grammar works line by line. It cannot tell a continuation line from the start of a sentence. It therefore differs from `vse highlight` in three ways. A continuation line that begins with a kind and a name is colored as a declaration. A capitalized function word is colored anywhere, not only where a sentence starts (`is No.`). A `Note:` that follows a sentence on the same line is not seen.
- A one-line declaration is recognized by a fixed list: the roots and block kinds of SPEC.md 5.2 and the type nouns of the four 0.4 modules. A type noun from another module is colored in a block header, not in a one-line declaration.
- A verb or other word before a name is not colored. `Enable "PrefillAutoscaler".` has no keyword.
- The regular expressions are checked by a test with Python's engine. A reviewer ran the first version of the grammar under vscode-textmate with Oniguruma. The extension has not been loaded in an editor.
- GitHub does not highlight `*.vse` files. That needs the language to be added to GitHub Linguist.
