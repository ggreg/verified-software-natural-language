"""Build the published specification from SPEC.md.

Outputs, under the chosen directory (default `_site/`):

    index.html                      the specification, responsive, with interactive figures
    example.html                    the reference example, highlighted
    plan.html                       PLAN.md
    proposal.html                   the original design proposal (SPEC.html), unchanged
    SPEC.md, PLAN.md                the Markdown sources
    downloads/vse-spec-laptop.pdf   16:10 landscape pages, tables kept as tables
    downloads/vse-spec-mobile.pdf   phone-sized pages, tables stacked as records
    downloads/vse-spec-laptop.epub  tables kept as tables
    downloads/vse-spec-mobile.epub  tables stacked as records

Run with `uv run --group docs python scripts/build_site.py`. PDF output needs Chrome or
Chromium; pass `--no-pdf` to skip it.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import shutil
import subprocess
import sys
import uuid
import zipfile
from dataclasses import dataclass
from pathlib import Path

from markdown_it import MarkdownIt

from vse import highlight, layout

ROOT = Path(__file__).resolve().parent.parent
SITE_URL = "https://greg.0x80.net/verified-software-natural-language/"
REPO_URL = "https://github.com/ggreg/verified-software-natural-language"
TITLE = "Verifiable Systems English"

# Interactive figures. SPEC.md places each with an HTML comment: <!-- figure: name -->
FIGURES = {
    "layout": (
        "Try the layout rules",
        "Edit the text. The checker applies section 4 as you type and shows the item tree "
        "or the first error.",
    ),
    "attainment": (
        "Joint attainment over 1,000 requests",
        "Each square is one offered request. A request that misses any condition counts as "
        "one miss, however many conditions it misses.",
    ),
    "stream": (
        "Measures of one token stream",
        "TTFT, ITL and TPOT are computed from the times at which the client receives tokens. "
        "Move the first token or stretch one gap.",
    ),
    "lifecycle": (
        "Requirement lifecycle",
        "Step one requirement through its statuses. Only a person can approve. "
        "A changed definition sends approved work back to review.",
    ),
    "gate": (
        "The three-way decision rule",
        "A confidence interval for degradation is compared with the allowed degradation τ.",
    ),
    "capacity": (
        "A derived finding: fabric demand against budget",
        "KV-transfer demand follows from the request rates and prompt lengths of the "
        "reference example. No measurement is involved.",
    ),
}

PAGE_SIZES = {
    "laptop": ("297mm 186mm", "14mm 16mm"),
    "mobile": ("100mm 178mm", "9mm 7mm"),
}


@dataclass
class Rendered:
    body: str
    toc: list[tuple[int, str, str]]  # level, id, text


def slugify(text: str, used: set[str]) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "section"
    candidate, n = slug, 2
    while candidate in used:
        candidate, n = f"{slug}-{n}", n + 1
    used.add(candidate)
    return candidate


def rewrite_link(href: str, absolute: bool) -> str:
    """Point repository-relative links at the published pages or at GitHub."""
    if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", href):
        return href
    if href.startswith("#"):
        raise SystemExit(f"Links to headings are not supported yet: {href}")
    pages = {"SPEC.html": "proposal.html", "PLAN.md": "plan.html", "SPEC.md": "index.html"}
    if href.startswith("/"):
        raise SystemExit(f"Unsupported absolute link in Markdown: {href}")
    path, _, fragment = href.removeprefix("./").partition("#")
    suffix = f"#{fragment}" if fragment else ""
    if path in pages:
        if fragment:
            raise SystemExit(f"Links to headings are not supported yet: {href}")
        return SITE_URL + pages[path] if absolute else pages[path]
    kind = "tree" if path.endswith("/") else "blob"
    return f"{REPO_URL}/{kind}/main/{path}{suffix}"


def render_markdown(text: str, *, stacked: bool, absolute_links: bool, figures: str) -> Rendered:
    """Render Markdown to an XHTML fragment.

    stacked: write each table row as a labeled record instead of a table row.
    figures: "interactive" for the website, "static" for PDF and EPUB.
    """
    md = MarkdownIt("commonmark", {"html": True, "xhtmlOut": True}).enable("table")
    tokens = md.parse(text)
    inline = lambda token: md.renderer.renderInline(token.children, md.options, {})  # noqa: E731
    plain = lambda token: "".join(  # noqa: E731
        c.content for c in token.children if c.type in ("text", "code_inline")
    )

    for token in tokens:
        for child in token.children or []:
            if child.type == "link_open":
                child.attrSet("href", rewrite_link(child.attrGet("href") or "", absolute_links))

    used: set[str] = set()
    toc: list[tuple[int, str, str]] = []
    out: list[str] = []
    i = 0
    while i < len(tokens):
        token = tokens[i]
        if token.type == "heading_open":
            level = int(token.tag[1])
            ident = slugify(plain(tokens[i + 1]), used)
            if level in (2, 3):
                toc.append((level, ident, plain(tokens[i + 1])))
            out.append(f'<{token.tag} id="{ident}">{inline(tokens[i + 1])}</{token.tag}>\n')
            i += 3
        elif token.type == "table_open":
            end = next(j for j in range(i, len(tokens)) if tokens[j].type == "table_close")
            rows: list[list[str]] = []
            labels: list[str] = []
            for j in range(i, end):
                if tokens[j].type == "tr_open":
                    rows.append([])
                elif tokens[j].type == "th_open":
                    labels.append(plain(tokens[j + 1]))
                    rows[-1].append(inline(tokens[j + 1]))
                elif tokens[j].type == "td_open":
                    rows[-1].append(inline(tokens[j + 1]))
            out.append(render_table(rows[0], labels, rows[1:], stacked))
            i = end + 1
        elif token.type == "fence" and token.info.strip() == "vse":
            out.append(f'<pre class="vse"><code>{highlight.to_html(token.content)}</code></pre>\n')
            i += 1
        elif token.type == "html_block" and (
            m := re.match(r"<!-- figure: (\w+) -->", token.content)
        ):
            out.append(render_figure(m.group(1), figures))
            i += 1
        else:
            j = i
            if token.nesting == 1:  # render a whole block element at once
                depth = 0
                while True:
                    depth += tokens[j].nesting
                    if depth == 0:
                        break
                    j += 1
            out.append(md.renderer.render(tokens[i : j + 1], md.options, {}))
            i = j + 1

    body = "".join(out)
    # Tables, figures and headings are only handled at the top level of the document.
    nested_table = body.count("<table>") != body.count('<div class="table-wrap"><table>')
    if "<!-- figure:" in body or nested_table or re.search(r"<h[1-6]>|<img ", body):
        raise SystemExit(
            "SPEC.md nests a table, heading or figure marker inside a list or quote, "
            "or uses an image. The build does not support that."
        )
    body = re.sub(
        r"<strong>(Frozen|Provisional|Deferred)</strong>",
        lambda m: f'<strong class="status status-{m.group(1).lower()}">{m.group(1)}</strong>',
        body,
    )
    return Rendered(body, toc)


def render_table(head: list[str], labels: list[str], rows: list[list[str]], stacked: bool) -> str:
    if stacked:
        records = []
        for row in rows:
            cells = "".join(
                f'<p><span class="label">{html.escape(label)}</span> {cell}</p>'
                for label, cell in zip(labels, row, strict=False)
                if cell.strip()
            )
            records.append(f'<div class="record">{cells}</div>')
        return f'<div class="records">{"".join(records)}</div>\n'
    thead = "".join(f"<th>{cell}</th>" for cell in head)
    tbody = "".join(
        "<tr>"
        + "".join(
            f'<td data-label="{html.escape(label, quote=True)}">{cell}</td>'
            for label, cell in zip(labels, row, strict=False)
        )
        + "</tr>"
        for row in rows
    )
    return (
        f'<div class="table-wrap"><table><thead><tr>{thead}</tr></thead>'
        f"<tbody>{tbody}</tbody></table></div>\n"
    )


def render_figure(name: str, mode: str) -> str:
    if name not in FIGURES:
        raise SystemExit(f"SPEC.md names an unknown figure: {name}")
    title, caption = (html.escape(part) for part in FIGURES[name])
    if mode == "static":
        url = f"{SITE_URL}#fig-{name}"
        return (
            f'<div class="fallback"><strong>Interactive figure: {title}</strong>'
            f'{caption} Open it at <a href="{url}">{url}</a>.</div>\n'
        )
    return (
        f'<figure class="viz" data-figure="{name}" id="fig-{name}">'
        f"<figcaption><strong>{title}</strong><span>{caption}</span></figcaption>"
        f'<div class="viz-body"><p class="fallback">This figure is interactive and needs '
        f"JavaScript. The text around it states the same rule.</p></div></figure>\n"
    )


def toc_html(toc: list[tuple[int, str, str]]) -> str:
    parts = ["<ol>"]
    open_sub = False
    for level, ident, text in toc:
        link = f'<a href="#{ident}">{html.escape(text)}</a>'
        if level == 3 and len(parts) == 1:
            raise SystemExit(f"Heading '{text}' is a subsection with no section before it.")
        if level == 2:
            if open_sub:
                parts.append("</ol></li>")
                open_sub = False
            elif len(parts) > 1:
                parts.append("</li>")
            parts.append(f"<li>{link}")
        else:
            if not open_sub:
                parts.append("<ol>")
                open_sub = True
            parts.append(f"<li>{link}</li>")
    parts.append("</ol></li></ol>" if open_sub else "</li></ol>" if len(parts) > 1 else "</ol>")
    return "".join(parts)


# The parts of the system figure on the example page, and the block each one shows.
SYSTEM_NODES = {
    "client": 'Workload "ProductionMix"',
    "pq": 'Queue "PrefillQueue"',
    "prefill": 'Pool "Prefill"',
    "fabric": 'Resource "KVFabric"',
    "dq": 'Queue "DecodeQueue"',
    "decode": 'Pool "Decode"',
}
# Each step of Flow "Generate", in order: how it starts, where the request is, and the
# other part it touches. The build fails when the flow in the example no longer matches.
SYSTEM_STEPS = [
    ('Admit R to "PrefillQueue"', "pq", None),
    ('Schedule R on one worker of "Prefill"', "prefill", None),
    ("Reserve sufficient KV-cache capacity", "prefill", None),
    ("Allocate prompt KV-cache blocks", "prefill", None),
    ("Process the input tokens", "prefill", None),
    ("Reserve a destination slot", "prefill", "dq"),
    ('Transfer the prompt KV-cache of R to "Decode" through "KVFabric"', "fabric", "decode"),
    ("Acknowledge completion", "fabric", "decode"),
    ("Transfer authoritative scheduling ownership", "fabric", "decode"),
    ("Release the source copy", "fabric", "prefill"),
    ('Enqueue R in "DecodeQueue"', "dq", None),
    ('Schedule R on one worker of "Decode"', "decode", None),
    ("Reserve capacity before each new", "decode", None),
    ("Generate one output token", "decode", None),
    ("Extend the KV-cache", "decode", None),
    ("Stream the output token", "decode", "client"),
    ("Complete R", "decode", "client"),
    ("Release all resources", "decode", None),
]


def system_figure_data(text: str) -> dict:
    """What the system figure shows, read from the example specification."""
    lines = text.split("\n")
    top = layout.parse(text)

    def last_line(item: layout.Item) -> int:
        end = item.tokens[-1].line if item.tokens else item.line
        return max([end, *(last_line(child) for child in item.children)])

    def source(item: layout.Item) -> str:
        return " ".join(line.strip() for line in lines[item.line - 1 : last_line(item)])

    blocks = {item.words(): item for item in top if item.kind == "block"}
    nodes = {}
    for key, header in SYSTEM_NODES.items():
        if header not in blocks:
            raise SystemExit(f"The example no longer declares {header}; update SYSTEM_NODES.")
        item = blocks[header]
        end = last_line(item)
        kind, _, name = header.partition(" ")
        nodes[key] = {
            "label": ["Client", kind] if key == "client" else [name.strip('"'), kind],
            "start": item.line,
            "end": end,
            "text": "\n".join(lines[item.line - 1 : end]),
        }
    for key in ("prefill", "decode"):
        body = nodes[key]["text"]
        workers = re.search(r"Contains (\d+) workers\.", body)
        gpus = re.search(r"Each worker uses (\d+) GPUs", body)
        if not workers or not gpus:
            raise SystemExit(f"Cannot read the workers and GPUs of {SYSTEM_NODES[key]}.")
        nodes[key]["workers"] = int(workers.group(1))
        nodes[key]["gpus"] = int(gpus.group(1))

    # A short fact under the name of a part. Left out when the sentence is not found.
    notes = {
        "client": (r"Arrival rate is ([^.]+)\.", "{}"),
        "pq": (r"Hold at most (\d+) waiting requests\.", "at most {} waiting"),
        "dq": (r"Hold at most (\d+) waiting requests\.", "at most {} waiting"),
        "fabric": (r"Sustained payload budget is ([^.]+)\.", "{}"),
    }
    for key, (pattern, template) in notes.items():
        match = re.search(pattern, nodes[key]["text"])
        if match:
            nodes[key]["note"] = template.format(match.group(1))

    flow = next((i for h, i in blocks.items() if h.startswith('Flow "Generate"')), None)
    if flow is None:
        raise SystemExit('The example no longer declares Flow "Generate".')
    found = []  # (item, in the Repeat loop)
    for child in flow.children:
        if child.kind == "sentence":
            found.append((child, False))
        elif child.kind == "block" and child.tokens[0].text == "Repeat":
            if any(inner.kind != "sentence" for inner in child.children):
                raise SystemExit(
                    "The Repeat block of the flow has a nested block; update the figure."
                )
            found.extend((inner, True) for inner in child.children)
        elif child.kind == "block" and child.words() != "On cancellation of R":
            raise SystemExit(
                f'Flow "Generate" has a block the figure does not know: {child.words()!r}.'
            )
    if len(found) != len(SYSTEM_STEPS):
        raise SystemExit(
            f'Flow "Generate" has {len(found)} steps on its main path and SYSTEM_STEPS has '
            f"{len(SYSTEM_STEPS)}; update SYSTEM_STEPS."
        )
    steps = []
    for (item, loop), (prefix, at, touch) in zip(found, SYSTEM_STEPS, strict=True):
        sentence = source(item)
        if not sentence.startswith(prefix):
            raise SystemExit(f"Flow step {sentence!r} does not start with {prefix!r}.")
        steps.append(
            {
                "text": sentence,
                "start": item.line,
                "end": last_line(item),
                "at": at,
                "touch": touch,
                "loop": loop,
            }
        )
    return {
        "anchor": "specification-L",
        "nodes": nodes,
        "steps": steps,
        "flow": {"start": flow.line, "end": last_line(flow)},
    }


def numbered_listing(text: str, ident: str) -> str:
    """Highlighted text with one addressable span for each line."""
    rows = highlight.to_html(text).split("\n")
    return "\n".join(
        f'<span class="ln" id="{ident}-L{n}">{row}</span>' for n, row in enumerate(rows, start=1)
    )


def example_page() -> Rendered:
    """The reference specification and its evaluation profile, highlighted."""
    files = [
        ("examples/inference-platform.vse", "Specification", "specification"),
        ("examples/inference-platform.eval.vse", "Evaluation profile", "evaluation-profile"),
    ]
    parts = [
        "<h1>Reference example</h1>\n",
        "<p>The inference platform of the design proposal, written in VSE 0.4. "
        "The first file says what the system must do. The second says how to measure it. "
        "All values are hypothetical.</p>\n",
        "<p>The colors are lexical: a word is colored by what it is, not by the role it plays "
        "in its sentence.</p>\n",
        '<ul class="hl-legend">'
        '<li><code class="vse-keyword">Contract</code> block kind or type noun</li>'
        '<li><code class="vse-string">"Interactive"</code> name</li>'
        '<li><code class="vse-modal">must</code> modal</li>'
        '<li><code class="vse-function">at least</code> function word</li>'
        '<li><code class="vse-number">500 milliseconds</code> number and unit</li>'
        '<li><code class="vse-variable">R</code> variable</li>'
        '<li><code class="vse-comment">Note:</code> commentary</li>'
        '<li><code class="vse-invalid">should</code> rejected word</li>'
        "</ul>\n",
    ]
    spec_text = (ROOT / files[0][0]).read_text(encoding="utf-8")
    data = json.dumps(system_figure_data(spec_text)).replace("</", "<\\/")
    parts.append(
        '<h2 id="system">The system at a glance</h2>\n'
        '<figure class="viz" data-figure="system" id="fig-system">'
        "<figcaption><strong>The serving path that the specification declares</strong>"
        "<span>Select a part to read its block. Play a request to follow the steps of "
        'Flow "Generate". The figure is built from the listing below.</span></figcaption>'
        f'<script type="application/json">{data}</script>'
        '<div class="viz-body"><p class="fallback">This figure is interactive and needs '
        "JavaScript. The specification below states everything it shows.</p></div></figure>\n"
    )
    toc = [(2, "system", "The system at a glance")]
    for path, title, ident in files:
        text = (ROOT / path).read_text(encoding="utf-8")
        toc.append((2, ident, title))
        parts.append(
            f'<h2 id="{ident}">{title}</h2>\n'
            f'<p><a href="{REPO_URL}/blob/main/{path}"><code>{path}</code></a></p>\n'
            f'<pre class="vse listing"><code>{numbered_listing(text, ident)}</code></pre>\n'
        )
    return Rendered("".join(parts), toc)


def site_page(title: str, rendered: Rendered, *, downloads: bool, stamp: str) -> str:
    download_list = ""
    if downloads:
        items = [
            ("downloads/vse-spec-laptop.pdf", "PDF · laptop"),
            ("downloads/vse-spec-mobile.pdf", "PDF · mobile"),
            ("downloads/vse-spec-laptop.epub", "EPUB · laptop"),
            ("downloads/vse-spec-mobile.epub", "EPUB · mobile"),
            ("SPEC.md", "Markdown"),
        ]
        links = "".join(f'<li><a class="button" href="{h}">{t}</a></li>' for h, t in items)
        download_list = (
            f'<ul class="downloads" aria-label="Download this specification">{links}</ul>'
        )
    body = rendered.body
    if download_list:
        body = body.replace("</h1>\n", "</h1>\n" + download_list, 1)
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<meta name="description" content="Verifiable Systems English: a controlled subset of English for stating what a software system must do." />
<title>{html.escape(title)}</title>
<link rel="stylesheet" href="assets/style.css" />
</head>
<body>
<header class="topbar">
  <a class="brand" href="index.html">VSE<small>Verifiable Systems English</small></a>
  <a class="link" href="index.html">Spec</a>
  <a class="link" href="example.html">Example</a>
  <a class="link" href="plan.html">Plan</a>
  <a class="link wide" href="proposal.html">Design proposal</a>
  <a class="link wide" href="{REPO_URL}">GitHub</a>
  <button type="button" data-theme-toggle aria-label="Switch between light and dark theme">◐</button>
</header>
<div class="layout">
  <nav class="toc" aria-label="Contents">
    <details open><summary>Contents</summary>{toc_html(rendered.toc)}</details>
  </nav>
  <main>
{body}
<footer>Built from <a href="{REPO_URL}">{REPO_URL.removeprefix("https://")}</a> at {html.escape(stamp)}. Generated from Markdown; do not edit this page.</footer>
  </main>
</div>
<script src="assets/viz.js"></script>
<script>
  // Collapse the contents list on small screens.
  if (matchMedia("(max-width: 860px)").matches) document.querySelector(".toc details").open = false;
</script>
</body>
</html>
"""


def print_page(rendered: Rendered, variant: str, css: str, stamp: str) -> str:
    size, margin = PAGE_SIZES[variant]
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>{TITLE}</title>
<style>
{css}
@page {{ size: {size}; margin: {margin}; }}
</style>
</head>
<body class="print {variant}">
<main>
{rendered.body}
<footer>{SITE_URL} · {html.escape(stamp)}</footer>
</main>
</body>
</html>
"""


def find_chrome() -> str | None:
    candidates = [
        os.environ.get("CHROME"),
        "google-chrome",
        "google-chrome-stable",
        "chromium",
        "chromium-browser",
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    ]
    for candidate in candidates:
        if candidate and (shutil.which(candidate) or Path(candidate).exists()):
            return shutil.which(candidate) or candidate
    return None


def write_pdf(chrome: str, source: Path, target: Path) -> None:
    subprocess.run(
        [
            chrome,
            "--headless=new",
            "--disable-gpu",
            "--no-sandbox",
            "--no-pdf-header-footer",
            f"--print-to-pdf={target}",
            source.resolve().as_uri(),
        ],
        check=False,
        capture_output=True,
        timeout=180,
    )
    if not target.exists() or target.stat().st_size < 10_000:
        raise SystemExit(f"Chrome did not produce a usable PDF at {target}")


def write_epub(rendered: Rendered, variant: str, css: str, stamp: str, target: Path) -> None:
    """Write a minimal EPUB 3 file: one XHTML document per top-level section."""
    chunks = re.split(r"(?=<h2 )", rendered.body)
    chapters: list[tuple[str, str, str]] = []  # file name, title, xhtml body
    for index, chunk in enumerate(chunks):
        match = re.search(r"<h[12][^>]*>(.*?)</h[12]>", chunk, re.S)
        heading = re.sub(r"<[^>]+>", "", match.group(1)) if match else "Front matter"
        chapters.append((f"chapter-{index:02d}.xhtml", html.unescape(heading), chunk))

    def page(title: str, body: str) -> str:
        return (
            '<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n'
            '<html xmlns="http://www.w3.org/1999/xhtml" '
            'xmlns:epub="http://www.idpf.org/2007/ops" lang="en" xml:lang="en">\n'
            f"<head><title>{html.escape(title)}</title>"
            '<link rel="stylesheet" type="text/css" href="style.css" /></head>\n'
            f'<body class="epub {variant}">\n{body}\n</body>\n</html>\n'
        )

    book_id = uuid.uuid5(uuid.NAMESPACE_URL, f"{SITE_URL}{variant}")
    nav_items = "".join(
        f'<li><a href="{name}">{html.escape(title)}</a></li>' for name, title, _ in chapters
    )
    nav = page(TITLE, f'<nav epub:type="toc" id="toc"><h1>Contents</h1><ol>{nav_items}</ol></nav>')
    manifest = "".join(
        f'<item id="c{i}" href="{name}" media-type="application/xhtml+xml" />'
        for i, (name, _, _) in enumerate(chapters)
    )
    spine = "".join(f'<itemref idref="c{i}" />' for i in range(len(chapters)))
    modified = f"{stamp[:10]}T00:00:00Z"
    opf = f"""<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="book-id" xml:lang="en">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
<dc:identifier id="book-id">urn:uuid:{book_id}</dc:identifier>
<dc:title>{TITLE} ({variant} edition)</dc:title>
<dc:language>en</dc:language>
<dc:source>{SITE_URL}</dc:source>
<meta property="dcterms:modified">{modified}</meta>
</metadata>
<manifest>
<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav" />
<item id="css" href="style.css" media-type="text/css" />
{manifest}
</manifest>
<spine>{spine}</spine>
</package>
"""
    container = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
        '<rootfiles><rootfile full-path="OEBPS/content.opf" '
        'media-type="application/oebps-package+xml" /></rootfiles></container>\n'
    )
    fixed = (1980, 1, 1, 0, 0, 0)  # constant timestamps keep the file reproducible

    def add(archive: zipfile.ZipFile, name: str, data: str, method: int) -> None:
        info = zipfile.ZipInfo(name, date_time=fixed)
        info.compress_type = method
        archive.writestr(info, data)

    with zipfile.ZipFile(target, "w") as archive:
        add(archive, "mimetype", "application/epub+zip", zipfile.ZIP_STORED)  # must be first
        add(archive, "META-INF/container.xml", container, zipfile.ZIP_DEFLATED)
        add(archive, "OEBPS/content.opf", opf, zipfile.ZIP_DEFLATED)
        add(archive, "OEBPS/nav.xhtml", nav, zipfile.ZIP_DEFLATED)
        add(archive, "OEBPS/style.css", css, zipfile.ZIP_DEFLATED)
        for name, title, body in chapters:
            add(archive, f"OEBPS/{name}", page(title, body), zipfile.ZIP_DEFLATED)


def source_stamp() -> str:
    try:
        result = subprocess.run(
            ["git", "log", "-1", "--format=%cs %h"],
            cwd=ROOT, check=True, capture_output=True, text=True,
        )  # fmt: skip
        return result.stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "0000-00-00 unknown"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--out", type=Path, default=ROOT / "_site")
    parser.add_argument("--no-pdf", action="store_true", help="skip PDF output (no Chrome needed)")
    args = parser.parse_args(argv)

    out: Path = args.out.resolve()
    if out.exists() and any(out.iterdir()) and not (out / ".nojekyll").exists():
        raise SystemExit(
            f"{out} is not empty and was not made by this script. Refusing to delete it."
        )
    shutil.rmtree(out, ignore_errors=True)
    (out / "assets").mkdir(parents=True)
    (out / ".nojekyll").write_text("")  # also marks the directory as made by this script
    (out / "downloads").mkdir()
    work = out / ".work"
    work.mkdir()

    spec = (ROOT / "SPEC.md").read_text(encoding="utf-8")
    plan = (ROOT / "PLAN.md").read_text(encoding="utf-8")
    css = (ROOT / "site" / "style.css").read_text(encoding="utf-8")
    book_css = (ROOT / "site" / "book.css").read_text(encoding="utf-8")
    stamp = source_stamp()

    missing = set(FIGURES) - set(re.findall(r"<!-- figure: (\w+) -->", spec))
    if missing:
        raise SystemExit(f"SPEC.md has no marker for figure(s): {', '.join(sorted(missing))}")

    web = render_markdown(spec, stacked=False, absolute_links=False, figures="interactive")
    (out / "index.html").write_text(
        site_page(f"{TITLE} — specification", web, downloads=True, stamp=stamp), encoding="utf-8"
    )
    web_plan = render_markdown(plan, stacked=False, absolute_links=False, figures="interactive")
    (out / "plan.html").write_text(
        site_page(f"{TITLE} — project plan", web_plan, downloads=False, stamp=stamp),
        encoding="utf-8",
    )
    (out / "example.html").write_text(
        site_page(f"{TITLE} — reference example", example_page(), downloads=False, stamp=stamp),
        encoding="utf-8",
    )
    shutil.copy(ROOT / "SPEC.html", out / "proposal.html")
    shutil.copy(ROOT / "SPEC.md", out / "SPEC.md")
    shutil.copy(ROOT / "PLAN.md", out / "PLAN.md")
    shutil.copy(ROOT / "site" / "style.css", out / "assets" / "style.css")
    shutil.copy(ROOT / "site" / "viz.js", out / "assets" / "viz.js")

    chrome = None if args.no_pdf else find_chrome()
    if not args.no_pdf and chrome is None:
        raise SystemExit("PDF output needs Chrome or Chromium. Set CHROME or pass --no-pdf.")
    for variant in PAGE_SIZES:
        rendered = render_markdown(
            spec, stacked=variant == "mobile", absolute_links=True, figures="static"
        )
        write_epub(
            rendered, variant, book_css, stamp, out / "downloads" / f"vse-spec-{variant}.epub"
        )
        if chrome:
            page = work / f"print-{variant}.html"
            page.write_text(print_page(rendered, variant, css, stamp), encoding="utf-8")
            write_pdf(chrome, page, out / "downloads" / f"vse-spec-{variant}.pdf")
    shutil.rmtree(work)

    for path in sorted(p for p in out.rglob("*") if p.is_file()):
        print(f"{path.stat().st_size:>9,}  {path.relative_to(out)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
