/* Interactive figures for the VSE specification website. No dependencies. */
"use strict";

/* ---------- Layout rules of SPEC.md section 4 (mirrors src/vse/layout.py) ---------- */

const TOKEN =
  /(?<STRING>"[^"\n]*")|(?<NUMBER>[0-9]+(?:(?:_[0-9]+)+|(?:,[0-9]{3}(?![0-9]))+)?(?:\.[0-9]+)?%?)|(?<WORD>[A-Za-z][A-Za-z0-9]*(?:['\-][A-Za-z0-9]+)*)|(?<PERIOD>\.)|(?<COLON>:)|(?<PUNCT>[,\[\]()/])|(?<WS>[ ]+)|(?<BAD>.)/gsu;

class LayoutError extends Error {
  constructor(line, column, message) {
    super(`${line}:${column}: ${message}`);
    this.line = line;
    this.column = column;
    this.detail = message;
  }
}

function tokenizeLine(line, number) {
  const tokens = [];
  let previousEnd = -1;
  let previousKind = "";
  let previousText = "";
  if (line.includes("\t")) {
    throw new LayoutError(number, [...line.slice(0, line.indexOf("\t"))].length + 1, "tab character; use spaces");
  }
  for (const match of line.matchAll(TOKEN)) {
    const kind = Object.keys(match.groups).find((k) => match.groups[k] !== undefined);
    const text = match[0];
    const column = [...line.slice(0, match.index)].length + 1; // count code points, as Python does
    if (kind === "WS") continue;
    if (kind === "BAD") {
      if (text === '"') throw new LayoutError(number, column, "unterminated string");
      const code = text.codePointAt(0).toString(16).toUpperCase().padStart(4, "0");
      throw new LayoutError(number, column, `unexpected character '${text}' (U+${code})`);
    }
    if (previousEnd === match.index) {
      if (previousKind === "NUMBER" && ["WORD", "NUMBER", "STRING"].includes(kind)) {
        throw new LayoutError(number, column, "a number must be followed by a space before its unit");
      }
      if (previousKind === "PERIOD") throw new LayoutError(number, column, "a period must be followed by a space");
      if (previousText === "," && kind === "NUMBER") {
        throw new LayoutError(number, column, "a comma must be followed by a space, or by three digits");
      }
    }
    tokens.push({ kind, text, line: number, column });
    previousEnd = match.index + text.length;
    previousKind = kind;
    previousText = text;
  }
  return tokens;
}

function flatItems(text) {
  const lines = text.replaceAll("\r\n", "\n").split("\n");
  if (lines[lines.length - 1] === "") lines.pop();
  const items = [];
  let current = null;
  let index = 0;
  while (index < lines.length) {
    const line = lines[index];
    const number = index + 1;
    index += 1;
    if (!line.replaceAll(" ", "")) {
      if (current) {
        throw new LayoutError(number, 1, `blank line inside the item that starts on line ${current.line}`);
      }
      continue;
    }
    const tokens = tokenizeLine(line, number);
    for (let position = 0; position < tokens.length; position += 1) {
      const token = tokens[position];
      if (!current) {
        const indent = position === 0 ? token.column - 1 : items[items.length - 1].indent;
        if (token.kind === "WORD" && /^[a-z]/.test(token.text)) {
          throw new LayoutError(token.line, token.column, "the first word of an item is capitalized");
        }
        current = { kind: "sentence", line: token.line, indent, tokens: [], children: [], text: "" };
      }
      if (token.kind === "PERIOD") {
        if (!current.tokens.length) throw new LayoutError(token.line, token.column, "empty sentence");
        items.push(current);
        current = null;
      } else if (token.kind === "COLON") {
        if (position !== tokens.length - 1) {
          throw new LayoutError(token.line, token.column, "a colon may only end a block header line");
        }
        if (!current.tokens.length) throw new LayoutError(token.line, token.column, "empty block header");
        if (current.line !== token.line) {
          throw new LayoutError(token.line, token.column, "a block header must fit on one line");
        }
        current.kind = "block";
        items.push(current);
        const header = current;
        current = null;
        if (header.tokens.length === 1 && header.tokens[0].text === "Note") {
          header.kind = "note";
          const body = [];
          while (index < lines.length) {
            const raw = lines[index];
            if (raw.includes("\t")) {
              throw new LayoutError(index + 1, [...raw.slice(0, raw.indexOf("\t"))].length + 1, "tab character; use spaces");
            }
            if (raw.replaceAll(" ", "") && raw.length - raw.replace(/^ +/, "").length <= header.indent) break;
            body.push(raw);
            index += 1;
          }
          while (body.length && !body[body.length - 1].replaceAll(" ", "")) body.pop();
          if (!body.length) throw new LayoutError(header.line, header.indent + 1, "empty block");
          header.text = body.join("\n");
        }
      } else {
        current.tokens.push(token);
      }
    }
  }
  if (current) {
    throw new LayoutError(lines.length, 1, `the item that starts on line ${current.line} has no terminator`);
  }
  return items;
}

function parseLayout(text) {
  const root = { kind: "block", line: 0, indent: -1, children: [] };
  const stack = [root];
  for (const item of flatItems(text)) {
    while (item.indent <= stack[stack.length - 1].indent) stack.pop();
    const parent = stack[stack.length - 1];
    if (parent.kind !== "block") {
      throw new LayoutError(item.line, item.indent + 1, `an item cannot be nested under a ${parent.kind}`);
    }
    if (parent.children.length && parent.children[0].indent !== item.indent) {
      throw new LayoutError(
        item.line,
        item.indent + 1,
        `indentation of ${item.indent} does not match its siblings at ${parent.children[0].indent}`,
      );
    }
    parent.children.push(item);
    stack.push(item);
  }
  const check = (item) => {
    for (const child of item.children) {
      if (child.kind === "block" && !child.children.length) {
        throw new LayoutError(child.line, child.indent + 1, "empty block");
      }
      check(child);
    }
  };
  check(root);
  return root.children;
}

function countItems(items) {
  return items.reduce((n, item) => n + 1 + countItems(item.children), 0);
}

/* ---------- Syntax highlighting (mirrors src/vse/highlight.py) ---------- */

const HL_MODALS = ["must not", "must", "may"];
const HL_REJECTED = ["may not", "should", "shall", "will", "can"];
// prettier-ignore
const HL_FUNCTION_WORDS = [
  "exactly one of", "no faster than", "at least", "at most", "more than", "less than",
  "greater than", "fall below", "for each", "increase by", "every", "each", "any", "no", "exactly",
  "exceed", "exceeds", "below", "above", "equals", "and", "or", "unless", "when", "if",
  "while", "as", "before", "after", "concurrently", "within", "until", "eventually",
  "assuming", "once", "twice", "under",
];
// prettier-ignore
const HL_CORE_UNITS = [
  "percentage points", "percentage point", "percent",
  "byte", "bytes", "KB", "MB", "GB", "TB", "PB", "KiB", "MiB", "GiB", "TiB", "PiB",
  "millisecond", "milliseconds", "second", "seconds", "minute", "minutes", "hour", "hours",
];
const hlPhrases = (words) => words.map((w) => w.split(" ")).sort((a, b) => b.length - a.length);
const HL_GROUPS = [
  ["invalid", hlPhrases(HL_REJECTED)],
  ["modal", hlPhrases(HL_MODALS)],
  ["function", hlPhrases(HL_FUNCTION_WORDS)],
];
const HL_UNITS = hlPhrases(HL_CORE_UNITS);
// prettier-ignore
const HL_DECLARED_KINDS = new Set([
  "System", "Reference", "Profile", "Workload", "Scenario", "Flow", "Concurrency", "Policy",
  "Dependency", "Contract", "Invariant", "Liveness", "Regression", "Termination",
  "Measurement", "Experiment", "Evaluation", "Baseline", "Binding",
  "Service", "Replica", "Instance", "Database", "Store", "Queue", "Scheduler", "Resource",
  "Hardware", "Placement", "Configuration", "Tenant", "Session", "Model", "Pool", "Worker",
  "Request class",
]);
const HL_VARIABLE = /^[B-HJ-Z][0-9]*$/;

function highlightLine(line, startsItem) {
  const tokens = [...line.matchAll(TOKEN)].map((match) => ({
    kind: Object.keys(match.groups).find((k) => match.groups[k] !== undefined),
    text: match[0],
  }));
  const solid = tokens.map((t, i) => i).filter((i) => tokens[i].kind !== "WS");
  const kinds = solid.map((i) => tokens[i].kind);
  const texts = solid.map((i) => tokens[i].text);
  const classes = solid.map(() => null);
  const word = (n) => {
    if (n >= solid.length || kinds[n] !== "WORD") return null;
    const initial = n === 0 ? startsItem : kinds[n - 1] === "PERIOD";
    return initial ? texts[n].toLowerCase() : texts[n];
  };
  const match = (n, phrases) => {
    for (const phrase of phrases) {
      if (phrase.every((part, k) => word(n + k) === part)) return phrase.length;
    }
    return 0;
  };
  const fill = (from, to, name) => {
    for (let i = from; i < to; i += 1) classes[i] = name;
  };

  kinds.forEach((kind, n) => {
    if (kind === "STRING") classes[n] = "string";
    else if (kind === "BAD") classes[n] = "invalid";
    else if (kind === "NUMBER") classes[n] = "number";
  });

  // Keywords. A line may hold several items, so look at each run of tokens that starts one.
  let opensNote = false;
  const starts = solid.map((_, n) => n).filter((n) => (n === 0 ? startsItem : kinds[n - 1] === "PERIOD"));
  starts.forEach((start, at) => {
    const last = at === starts.length - 1;
    const end = last ? solid.length : starts[at + 1];
    if (kinds[start] !== "WORD") return;
    let firstString = -1;
    for (let n = start; n < end && firstString === -1; n += 1) if (kinds[n] === "STRING") firstString = n;
    const named = firstString !== -1 && kinds.slice(start, firstString).every((k) => k === "WORD");
    if (last && kinds[kinds.length - 1] === "COLON") {
      if (end - start === 2 && texts[start] === "Note") {
        fill(start, end, "comment");
        opensNote = true;
      } else if (named && texts[start] !== "On" && texts[start] !== "Repeat") {
        fill(start, firstString, "keyword");
      } else {
        classes[start] = "keyword";
      }
    } else if (named && HL_DECLARED_KINDS.has(texts.slice(start, firstString).join(" "))) {
      fill(start, firstString, "keyword");
    }
  });

  const chained = (at) =>
    at + 1 < solid.length && kinds[at + 1] === "WORD" && (texts[at] === "/" || texts[at] === "per");
  kinds.forEach((kind, n) => {
    if (kind !== "NUMBER") return;
    let end = n + 1 + match(n + 1, HL_UNITS);
    if (end === n + 1 && kinds[n + 1] === "WORD" && chained(n + 2)) end = n + 2;
    if (end > n + 1) {
      while (chained(end)) end += 2;
      fill(n + 1, end, "unit");
    }
  });

  for (let n = 0; n < solid.length; n += 1) {
    if (classes[n] !== null || kinds[n] !== "WORD") continue;
    let found = false;
    for (const [name, phrases] of HL_GROUPS) {
      const length = match(n, phrases);
      if (length && classes.slice(n, n + length).every((c) => c === null)) {
        fill(n, n + length, name);
        n += length - 1;
        found = true;
        break;
      }
    }
    if (!found && HL_VARIABLE.test(texts[n])) classes[n] = "variable";
  }

  const byToken = new Map(solid.map((index, n) => [index, classes[n]]));
  const endsItem = kinds.length ? ["PERIOD", "COLON"].includes(kinds[kinds.length - 1]) : startsItem;
  return { pieces: tokens.map((t, i) => [t.text, byToken.get(i) ?? null]), endsItem, opensNote };
}

/* Split text into [text, class] pieces. Joined, the pieces equal the input. */
function highlightSegments(text) {
  const out = [];
  let noteIndent = null;
  let startsItem = true;
  let itemIndent = 0;
  const lines = text.split("\n");
  lines.forEach((raw, number) => {
    const line = raw.endsWith("\r") ? raw.slice(0, -1) : raw;
    const ending = raw.slice(line.length) + (number < lines.length - 1 ? "\n" : "");
    const indent = line.length - line.replace(/^ +/, "").length;
    const blank = line.replace(/ /g, "") === "";
    if (noteIndent !== null && (blank || indent > noteIndent)) {
      out.push([line, blank ? null : "comment"]);
    } else {
      if (startsItem && !blank) itemIndent = indent;
      const result = highlightLine(line, startsItem);
      out.push(...result.pieces);
      startsItem = result.endsItem;
      // An item that starts in the middle of a line has the indentation of the one before.
      noteIndent = result.opensNote ? itemIndent : null;
    }
    if (ending) out.push([ending, null]);
  });
  const merged = [];
  for (const [piece, name] of out) {
    if (!piece) continue;
    const last = merged[merged.length - 1];
    if (last && last[1] === name) last[0] += piece;
    else merged.push([piece, name]);
  }
  return merged;
}

if (typeof module !== "undefined") {
  module.exports = { parseLayout, countItems, LayoutError, highlightSegments };
}

/* ---------- Figures ---------- */

if (typeof document !== "undefined") {
  const reducedMotion = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

  const h = (tag, attrs = {}, ...children) => {
    const svg = ["svg", "line", "rect", "circle", "text", "g", "path"].includes(tag);
    const el = svg ? document.createElementNS("http://www.w3.org/2000/svg", tag) : document.createElement(tag);
    for (const [key, value] of Object.entries(attrs)) {
      if (value === null || value === undefined || value === false) continue;
      if (key === "class") el.setAttribute("class", value);
      else if (key.startsWith("on")) el.addEventListener(key.slice(2), value);
      else el.setAttribute(key, value === true ? "" : value);
    }
    for (const child of children.flat(Infinity)) {
      if (child === null || child === undefined) continue;
      el.append(child instanceof Node ? child : document.createTextNode(String(child)));
    }
    return el;
  };

  const fmt = (value, digits = 0) =>
    value.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });

  /* A labeled range input. Returns {el, get, set}. */
  const slider = (label, { min, max, step = 1, value, unit = "", digits = 0 }, onChange) => {
    const out = h("output", {}, "");
    const input = h("input", { type: "range", min, max, step, value, "aria-label": label });
    const show = () => {
      out.textContent = `${fmt(Number(input.value), digits)}${unit}`;
    };
    input.addEventListener("input", () => {
      show();
      onChange();
    });
    show();
    return {
      el: h("label", {}, `${label}: `, out, input),
      get: () => Number(input.value),
      set: (v) => {
        input.value = v;
        show();
      },
      input,
    };
  };

  const verdict = () => {
    const title = h("b");
    const text = h("span");
    const el = h("div", { class: "verdict", role: "status", "aria-live": "polite" }, title, text);
    const icons = { pass: "✓ ", fail: "✕ ", open: "● " };
    return {
      el,
      set: (outcome, label, detail) => {
        el.dataset.outcome = outcome;
        title.textContent = icons[outcome] + label;
        text.textContent = detail;
      },
    };
  };

  const stat = (label) => {
    const value = h("b", {}, "–");
    return { el: h("div", { class: "stat" }, value, h("span", {}, label)), set: (v) => (value.textContent = v) };
  };

  const presets = (list, apply) => {
    const buttons = list.map((preset) =>
      h("button", { type: "button", "aria-pressed": "false", onclick: () => apply(preset) }, preset.name),
    );
    return {
      el: h("div", { class: "viz-row", role: "group", "aria-label": "Presets" }, buttons),
      mark: (name) => buttons.forEach((b) => b.setAttribute("aria-pressed", String(b.textContent === name))),
    };
  };

  /* Tooltip shared by marks inside one plot. Shows on hover and on keyboard focus. */
  const tooltip = (plot) => {
    const tip = h("div", { class: "tip", hidden: true });
    plot.append(tip);
    return (mark, describe) => {
      mark.setAttribute("tabindex", "0");
      mark.setAttribute("role", "img");
      mark.setAttribute("aria-label", describe().join(" "));
      const show = () => {
        const [value, label] = describe();
        tip.replaceChildren(h("b", {}, value), ` ${label}`);
        const box = mark.getBoundingClientRect();
        const host = plot.getBoundingClientRect();
        tip.style.left = `${box.left - host.left + box.width / 2}px`;
        tip.style.top = `${box.top - host.top}px`;
        tip.hidden = false;
      };
      const hide = () => (tip.hidden = true);
      mark.addEventListener("pointerenter", show);
      mark.addEventListener("pointerleave", hide);
      mark.addEventListener("focus", show);
      mark.addEventListener("blur", hide);
    };
  };

  /* Call draw(width) now and whenever the plot's width changes, so text keeps its size. */
  const responsive = (plot, draw) => {
    let last = 0;
    const run = () => {
      const width = Math.max(300, Math.round(plot.clientWidth || 640));
      if (width === last) return;
      last = width;
      draw(width);
    };
    if ("ResizeObserver" in window) new ResizeObserver(run).observe(plot);
    run();
    return () => draw(last || 640);
  };

  const figures = {};

  /* 1. Layout playground ------------------------------------------------ */
  figures.layout = (body) => {
    const samples = [
      {
        name: "Valid",
        text: 'Contract "InteractiveServing":\n  Applies to "Interactive" in "ProductionMix".\n\n  At least 99 percent of offered requests\n    must complete successfully\n    with TTFT at most 500 milliseconds.\n\nNote:\n  Free text: never parsed.\n',
      },
      { name: "Missing period", text: 'Pool "Prefill":\n  Contains 2 workers\n\n  Tensor parallelism is 4.\n' },
      { name: "Hyphenated quantity", text: "Follow each offer through its 120-second deadline.\n" },
      { name: "Colon mid-line", text: 'Pool "Prefill": Contains 2 workers.\n' },
      { name: "Uneven indent", text: 'Pool "Prefill":\n    Contains 2 workers.\n  Tensor parallelism is 4.\n' },
    ];
    const input = h("textarea", { class: "code", spellcheck: "false", "aria-label": "VSE source text", rows: 9 });
    // The colored text sits behind a transparent textarea with the same metrics.
    const layer = h("pre", { class: "code-layer vse", "aria-hidden": "true" });
    const editor = h("div", { class: "code-edit" }, layer, input);
    const paint = () => {
      try {
        const pieces = highlightSegments(input.value).map(([text, name]) =>
          name ? h("span", { class: `vse-${name}` }, text) : text,
        );
        layer.replaceChildren(...pieces, input.value.endsWith("\n") ? " " : "");
        layer.scrollTop = input.scrollTop;
        layer.scrollLeft = input.scrollLeft;
        editor.classList.add("painted"); // the textarea's own text is hidden only while this holds
      } catch (error) {
        editor.classList.remove("painted");
        console.error(error);
      }
    };
    input.addEventListener("scroll", () => {
      layer.scrollTop = input.scrollTop;
      layer.scrollLeft = input.scrollLeft;
    });
    const result = verdict();
    const tree = h("div", { "aria-label": "Parsed structure" });
    const picks = presets(samples, (sample) => {
      input.value = sample.text;
      picks.mark(sample.name);
      run();
    });
    const renderItems = (items) =>
      h(
        "ul",
        { class: "tree" },
        items.map((item) =>
          h(
            "li",
            {},
            h("span", { class: "kind" }, item.kind),
            item.kind === "note"
              ? h("span", { class: "note-body" }, item.text.trim().replace(/\s+/g, " "))
              : item.tokens.map((t) => [h("span", { class: `tok-${t.kind}` }, t.text), " "]),
            item.children.length ? renderItems(item.children) : null,
          ),
        ),
      );
    const run = () => {
      paint();
      try {
        const items = parseLayout(input.value);
        const n = countItems(items);
        result.set("pass", "Layout accepted", `${n} item${n === 1 ? "" : "s"}. Sentences are not interpreted here.`);
        tree.replaceChildren(renderItems(items));
      } catch (error) {
        if (!(error instanceof LayoutError)) throw error;
        result.set("fail", "NoParse", `Line ${error.line}, column ${error.column}: ${error.detail}.`);
        tree.replaceChildren();
      }
    };
    input.addEventListener("input", () => {
      picks.mark("");
      run();
    });
    body.replaceChildren(picks.el, editor, result.el, tree);
    input.value = samples[0].text;
    picks.mark("Valid");
    run();
  };

  /* 2. Joint attainment --------------------------------------------------- */
  figures.attainment = (body) => {
    const N = 1000;
    const cells = h("div", { class: "cells", role: "img" });
    for (let i = 0; i < N; i += 1) cells.append(h("i"));
    const counts = [h("b"), h("b"), h("b"), h("b")];
    const legend = h(
      "ul",
      { class: "legend" },
      h("li", {}, h("i", { style: "background:var(--series-1)" }), "Did not finish ", counts[0]),
      h("li", {}, h("i", { style: "background:var(--series-2)" }), "Missed one latency limit ", counts[1]),
      h("li", {}, h("i", { style: "background:var(--series-3)" }), "Missed both limits ", counts[2]),
      h("li", {}, h("i", { style: "background:var(--neutral-mark)" }), "Met every condition ", counts[3]),
    );
    const result = verdict();
    const stats = [stat("TTFT condition alone"), stat("TPOT condition alone"), stat("Joint attainment")];
    let update = () => {};
    const dnf = slider("Rejected or timed out", { min: 0, max: 30, value: 6 }, () => update());
    const ttft = slider("Missed TTFT", { min: 0, max: 30, value: 3 }, () => update());
    const tpot = slider("Missed TPOT", { min: 0, max: 30, value: 4 }, () => update());
    const both = slider("…of which missed both", { min: 0, max: 30, value: 2 }, () => update());
    const picks = presets(
      [
        { name: "Worked example", v: [6, 3, 4, 2] },
        { name: "Each passes, joint fails", v: [0, 8, 8, 0] },
        { name: "Exactly 99%", v: [4, 4, 4, 2] },
      ],
      (preset) => {
        [dnf, ttft, tpot, both].forEach((s, i) => s.set(preset.v[i]));
        update(preset.name);
      },
    );
    update = (presetName = "") => {
      const overlap = Math.min(both.get(), ttft.get(), tpot.get());
      if (overlap !== both.get()) both.set(overlap);
      const one = ttft.get() + tpot.get() - 2 * overlap;
      const groups = [dnf.get(), one, overlap];
      const misses = groups[0] + groups[1] + groups[2];
      const ok = N - misses;
      let index = 0;
      groups.forEach((size, k) => {
        for (let j = 0; j < size; j += 1) cells.children[index++].dataset.k = String(k + 1);
      });
      for (; index < N; index += 1) delete cells.children[index].dataset.k;
      [...groups, ok].forEach((value, i) => (counts[i].textContent = fmt(value)));
      const pct = (n) => `${fmt((100 * n) / N, 1)}%`;
      stats[0].set(pct(N - dnf.get() - ttft.get()));
      stats[1].set(pct(N - dnf.get() - tpot.get()));
      stats[2].set(pct(ok));
      cells.setAttribute(
        "aria-label",
        `1,000 offered requests. ${misses} miss at least one condition. ${ok} meet every condition.`,
      );
      if (ok >= 990) {
        result.set("pass", "Pass", `${fmt(ok)} of 1,000 qualify. The target needs at least 990.`);
      } else {
        result.set(
          "fail",
          "Fail",
          `${fmt(ok)} of 1,000 qualify. The target needs at least 990. A request that misses two conditions counts once.`,
        );
      }
      picks.mark(presetName);
    };
    body.replaceChildren(
      picks.el,
      h("div", { class: "viz-controls" }, dnf.el, ttft.el, tpot.el, both.el),
      cells,
      legend,
      h("div", { class: "stats" }, stats.map((s) => s.el)),
      result.el,
    );
    update("Worked example");
  };

  /* 3. One token stream ------------------------------------------------------ */
  figures.stream = (body) => {
    let W = 640;
    const H = 150;
    const left = 16;
    const right = 16;
    const axisY = 96;
    const svg = h("svg", { role: "img" });
    const plot = h("div", { class: "viz-plot" }, svg);
    const tip = tooltip(plot);
    const stats = [stat("TTFT"), stat("Token gaps (ITL)"), stat("TPOT, mean gap"), stat("End to end")];
    const request = verdict();
    const gaps = h("p", { class: "fallback" });
    let progress = 1; // fraction of the stream that has played
    let frame = 0;
    let draw = () => {};
    const first = slider("First token arrives at", { min: 100, max: 700, step: 10, value: 300, unit: " ms" }, () => draw());
    const middle = slider("Second gap", { min: 10, max: 200, step: 5, value: 50, unit: " ms" }, () => draw());
    const times = () => {
      const t1 = first.get();
      return [t1, t1 + 20, t1 + 20 + middle.get(), t1 + 40 + middle.get()];
    };
    draw = () => {
      const t = times();
      const end = Math.max(450, t[3] + 30);
      const x = (ms) => left + ((W - left - right) * ms) / end;
      const now = progress * end;
      const kids = [];
      svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
      kids.push(h("line", { x1: x(0), x2: x(end), y1: axisY, y2: axisY, stroke: "var(--axis)", "stroke-width": 1 }));
      for (let ms = 0; ms <= end; ms += W < 420 && end > 600 ? 200 : 100) {
        kids.push(h("line", { x1: x(ms), x2: x(ms), y1: axisY, y2: axisY + 5, stroke: "var(--axis)" }));
        kids.push(h("text", { x: x(ms), y: axisY + 20, "text-anchor": "middle" }, `${ms}`));
      }
      kids.push(h("text", { x: x(end), y: axisY + 38, "text-anchor": "end" }, "milliseconds since submission"));
      // TTFT span
      const reach = Math.min(now, t[0]);
      kids.push(h("rect", { x: x(0), y: axisY - 9, width: Math.max(0, x(reach) - x(0)), height: 6, rx: 3, fill: "var(--neutral-mark)" }));
      kids.push(h("text", { x: x(0), y: 34, class: "strong" }, "Submit"));
      kids.push(h("line", { x1: x(0), x2: x(0), y1: 40, y2: axisY, stroke: "var(--ink-2)", "stroke-width": 2 }));
      if (now >= t[0]) {
        kids.push(h("text", { x: (x(0) + x(t[0])) / 2, y: axisY - 16, "text-anchor": "middle", class: "strong" }, `TTFT ${t[0]} ms`));
      }
      t.forEach((ms, i) => {
        if (now < ms) return;
        const dot = h("circle", { cx: x(ms), cy: axisY - 6, r: 7, fill: "var(--series-1)", stroke: "var(--surface)", "stroke-width": 2 });
        kids.push(dot);
        tip(dot, () => [`${ms} ms`, i === 0 ? "first token" : `token ${i + 1}, gap ${ms - t[i - 1]} ms`]);
      });
      if (now >= t[3]) {
        kids.push(h("text", { x: x(t[3]), y: 46, "text-anchor": "end", class: "strong" }, `Gaps ${t[1] - t[0]}, ${t[2] - t[1]}, ${t[3] - t[2]} ms`));
      }
      if (progress < 1) {
        kids.push(h("line", { x1: x(now), x2: x(now), y1: 20, y2: axisY + 6, stroke: "var(--series-2)", "stroke-width": 2 }));
      }
      svg.replaceChildren(...kids);
      const g = [t[1] - t[0], t[2] - t[1], t[3] - t[2]];
      const tpot = (t[3] - t[0]) / 3;
      const worst = Math.max(...g);
      svg.setAttribute("aria-label", `Client submits at 0 ms and receives four tokens at ${t.join(", ")} ms.`);
      stats[0].set(`${t[0]} ms`);
      stats[1].set(g.join(", "));
      stats[2].set(`${fmt(tpot, 1)} ms`);
      stats[3].set(`${t[3]} ms`);
      const okRequest = t[0] <= 500 && tpot <= 40;
      request.set(
        okRequest ? "pass" : "fail",
        okRequest ? "Request qualifies" : "Request misses",
        `TTFT ${t[0]} ms against 500. TPOT ${fmt(tpot, 1)} ms against 40. Both must hold for the same request.`,
      );
      gaps.textContent =
        `Longest gap ${worst} ms. The separate contract limits the 99th percentile of gaps, pooled over all ` +
        `requests, to 100 ms. One stream cannot decide it. This gap would count ` +
        `${worst > 100 ? "above" : "at or below"} that limit.`;
    };
    const play = h("button", { type: "button" }, "▶ Play stream");
    play.addEventListener("click", () => {
      cancelAnimationFrame(frame);
      if (reducedMotion()) {
        progress = 1;
        draw();
        return;
      }
      const started = performance.now();
      const duration = 3200;
      const tick = (time) => {
        progress = Math.min(1, (time - started) / duration);
        draw();
        if (progress < 1) frame = requestAnimationFrame(tick);
      };
      frame = requestAnimationFrame(tick);
    });
    const reset = h("button", { type: "button" }, "Reference trace");
    reset.addEventListener("click", () => {
      first.set(300);
      middle.set(50);
      progress = 1;
      draw();
    });
    body.replaceChildren(
      h("div", { class: "viz-row" }, play, reset),
      h("div", { class: "viz-controls" }, first.el, middle.el),
      plot,
      h("div", { class: "stats" }, stats.map((s) => s.el)),
      request.el,
      gaps,
    );
    responsive(plot, (width) => {
      W = width;
      draw();
    });
  };

  /* 4. Requirement lifecycle ---------------------------------------------- */
  figures.lifecycle = (body) => {
    const names = ["Draft", "Clarified", "Ready for review", "Approved", "Verified within scope", "Superseded"];
    const steps = [
      { from: 0, to: 1, label: "Name scope, units and reading", who: "Agent" },
      { from: 1, to: 2, label: "Resolve every reference", who: "Agent and compiler" },
      { from: 2, to: 3, label: "Approve", who: "Human reviewer only" },
      { from: 3, to: 4, label: "Link admissible evidence", who: "Tools" },
    ];
    let state = 0;
    const list = h("ol", { class: "states" }, names.map((n) => h("li", {}, n)));
    const actions = h("div", { class: "viz-row", role: "group", "aria-label": "Available transitions" });
    const log = h("ol", { class: "log", "aria-live": "polite" });
    const note = (text) => {
      log.append(h("li", {}, text));
      log.scrollTop = log.scrollHeight;
    };
    const go = (to, text) => {
      state = to;
      note(text);
      render();
      actions.querySelector("button")?.focus(); // the pressed button was replaced; keep keyboard focus
    };
    const render = () => {
      [...list.children].forEach((li, i) => {
        if (i === state) li.setAttribute("aria-current", "step");
        else li.removeAttribute("aria-current");
        li.classList.toggle("passed", i < state && state !== 5);
      });
      const buttons = [];
      const step = steps.find((s) => s.from === state);
      if (step) {
        buttons.push(
          h("button", { type: "button", onclick: () => go(step.to, `${step.who}: ${step.label.toLowerCase()} → ${names[step.to]}.`) }, `${step.label} (${step.who})`),
        );
      }
      if (state === 3 || state === 4) {
        buttons.push(
          h("button", { type: "button", onclick: () => go(2, "A shared definition changed → back to Ready for review. Evidence marked stale.") }, "Change a shared definition"),
        );
      }
      if (state >= 2 && state <= 4) {
        buttons.push(h("button", { type: "button", onclick: () => go(5, "Replaced by a new revision → Superseded. Text and evidence kept.") }, "Supersede"));
      }
      if (state !== 0) {
        buttons.push(
          h("button", {
            type: "button",
            onclick: () => {
              log.replaceChildren();
              go(0, "New requirement captured as Draft.");
            },
          }, "Start over"),
        );
      }
      actions.replaceChildren(...buttons);
    };
    body.replaceChildren(list, actions, log);
    note("New requirement captured as Draft.");
    render();
  };

  /* 5. Three-way statistical decision ------------------------------------- */
  figures.gate = (body) => {
    let W = 640;
    const H = 120;
    const pad = 24;
    const lo = -10;
    const hi = 25;
    const x = (v) => pad + ((W - 2 * pad) * (v - lo)) / (hi - lo);
    const svg = h("svg", { role: "img" });
    const plot = h("div", { class: "viz-plot" }, svg);
    const bar = h("rect", { y: 44, height: 14, rx: 4, fill: "var(--series-1)", style: "transition: x .4s, width .4s" });
    const capL = h("text", { y: 36, "text-anchor": "middle", class: "strong" });
    const capU = h("text", { y: 36, "text-anchor": "middle", class: "strong" });
    const limit = h("g", { style: "transition: transform .4s" },
      h("line", { x1: 0, x2: 0, y1: 22, y2: 78, stroke: "var(--ink)", "stroke-width": 2, "stroke-dasharray": "5 4" }),
      h("text", { x: 0, y: 16, "text-anchor": "middle", class: "strong" }, "allowed τ"),
    );
    const axisGroup = h("g");
    const drawAxis = () => {
      svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
      const axis = [h("line", { x1: x(lo), x2: x(hi), y1: 78, y2: 78, stroke: "var(--axis)" })];
      for (let v = lo; v <= hi; v += W < 480 ? 10 : 5) {
        axis.push(h("line", { x1: x(v), x2: x(v), y1: 78, y2: 83, stroke: "var(--axis)" }));
        axis.push(h("text", { x: x(v), y: 98, "text-anchor": "middle" }, `${v > 0 ? "+" : ""}${v}%`));
      }
      axis.push(h("text", { x: x(hi), y: 114, "text-anchor": "end" }, "degradation, positive is worse →"));
      axisGroup.replaceChildren(...axis);
    };
    svg.append(axisGroup, bar, capL, capU, limit);
    const result = verdict();
    let update = () => {};
    const opts = { min: lo, max: hi, step: 0.1, unit: "%", digits: 1 };
    const L = slider("Interval lower bound L", { ...opts, value: 3 }, () => update("L"));
    const U = slider("Interval upper bound U", { ...opts, value: 7 }, () => update("U"));
    const T = slider("Allowed degradation τ", { min: 0, max: 20, step: 0.5, value: 5, unit: "%", digits: 1 }, () => update());
    const picks = presets(
      [
        { name: "Upper edge equals the limit", v: [2, 5, 5] },
        { name: "Interval crosses the limit", v: [3, 7, 5] },
        { name: "Whole interval above", v: [5.1, 8, 5] },
        { name: "Improvement", v: [-7, -3.1, 3] },
      ],
      (preset) => {
        L.set(preset.v[0]);
        U.set(preset.v[1]);
        T.set(preset.v[2]);
        update("", preset.name);
      },
    );
    update = (moved = "", presetName = "") => {
      if (L.get() > U.get()) (moved === "L" ? U : L).set(moved === "L" ? L.get() : U.get());
      const l = L.get();
      const u = U.get();
      const t = T.get();
      bar.setAttribute("x", x(l));
      bar.setAttribute("width", Math.max(2, x(u) - x(l)));
      capL.setAttribute("x", x(l));
      capL.textContent = "L";
      capU.setAttribute("x", x(u));
      capU.textContent = u - l < 1.2 ? "" : "U";
      limit.style.transform = `translateX(${x(t)}px)`;
      svg.setAttribute("aria-label", `Confidence interval from ${l} to ${u} percent against an allowed degradation of ${t} percent.`);
      const s = (v) => `${v > 0 ? "+" : ""}${fmt(v, 1)}%`;
      if (u <= t) result.set("pass", "Pass", `U = ${s(u)} is at most τ = ${s(t)}. Equality is permitted.`);
      else if (l > t) result.set("fail", "Fail", `L = ${s(l)} is above τ = ${s(t)}. The whole interval is worse than allowed.`);
      else result.set("open", "Inconclusive", `τ = ${s(t)} lies inside [${s(l)}, ${s(u)}]. A release gate treats this as blocking.`);
      picks.mark(presetName);
    };
    body.replaceChildren(picks.el, h("div", { class: "viz-controls" }, L.el, U.el, T.el), plot, result.el);
    let preset = "Interval crosses the limit";
    const base = update;
    update = (moved = "", presetName = "") => {
      preset = presetName;
      base(moved, presetName);
    };
    responsive(plot, (width) => {
      W = width;
      drawAxis();
      base("", preset);
    });
  };

  /* 6. Derived finding: fabric demand against budget ------------------------ */
  figures.capacity = (body) => {
    const BYTES_PER_TOKEN = 2 * 80 * 8 * 128 * 2; // keys and values, layers, KV heads, head dimension, bytes
    const GIB = 2 ** 30;
    const classes = [
      { name: "Interactive", tokens: 2048, color: "var(--series-1)" },
      { name: "LongContext", tokens: 10240, color: "var(--series-2)" },
    ];
    const segs = classes.map((c) => h("div", { class: "bar-seg", style: `background:${c.color}` }));
    const fill = h("div", { class: "bar-fill" }, segs);
    const markLabel = h("span");
    const mark = h("div", { class: "bar-mark" }, markLabel);
    const track = h("div", { class: "bar-track" }, fill, mark);
    const axisEnd = h("span");
    const plot = h("div", { class: "viz-plot", style: "padding-top:1.5rem" }, track, h("div", { class: "bar-axis" }, h("span", {}, "0"), axisEnd));
    const tip = tooltip(plot);
    const values = [0, 0];
    segs.forEach((seg, i) => tip(seg, () => [`${fmt(values[i], 3)} GiB/s`, classes[i].name]));
    const legendValues = classes.map(() => h("b"));
    const legend = h("ul", { class: "legend" }, classes.map((c, i) => h("li", {}, h("i", { style: `background:${c.color}` }), `${c.name} `, legendValues[i])));
    const stats = [stat("Demand"), stat("Demand / budget"), stat("Mean payload per request"), stat("Network-only ceiling at this mix")];
    const result = verdict();
    let update = () => {};
    const a = slider("Interactive rate", { min: 0, max: 60, value: 15, unit: " req/s" }, () => update());
    const b = slider("LongContext rate", { min: 0, max: 30, value: 5, unit: " req/s" }, () => update());
    const budget = slider("Fabric payload budget", { min: 10, max: 100, step: 5, value: 40, unit: " GiB/s" }, () => update());
    const picks = presets(
      [
        { name: "Reference", v: [15, 5, 40] },
        { name: "TenantIsolation scenario", v: [15, 10, 40] },
        { name: "Both pools doubled, load doubled", v: [30, 10, 40] },
      ],
      (preset) => {
        a.set(preset.v[0]);
        b.set(preset.v[1]);
        budget.set(preset.v[2]);
        update(preset.name);
      },
    );
    update = (presetName = "") => {
      const rates = [a.get(), b.get()];
      rates.forEach((rate, i) => (values[i] = (rate * classes[i].tokens * BYTES_PER_TOKEN) / GIB));
      const demand = values[0] + values[1];
      const total = rates[0] + rates[1];
      const cap = budget.get();
      const scale = Math.max(cap, demand) * 1.15 || 1;
      fill.style.width = `${(100 * demand) / scale}%`;
      segs.forEach((seg, i) => {
        seg.style.flexGrow = String(values[i]);
        seg.style.display = values[i] ? "" : "none";
        seg.setAttribute("aria-label", `${classes[i].name}: ${fmt(values[i], 3)} GiB per second`);
        legendValues[i].textContent = `${fmt(values[i], 3)} GiB/s`;
      });
      mark.style.left = `${(100 * cap) / scale}%`;
      markLabel.textContent = `budget ${cap}`;
      axisEnd.textContent = `${fmt(scale, 0)} GiB/s`;
      const mean = total ? demand / total : 0;
      stats[0].set(`${fmt(demand, 3)} GiB/s`);
      stats[1].set(`${fmt((100 * demand) / cap, 1)}%`);
      stats[2].set(total ? `${fmt(mean, 3)} GiB` : "Undefined");
      stats[3].set(total ? `${fmt(cap / mean, 1)} req/s` : "Undefined");
      if (!total) result.set("open", "Undefined", "No admitted requests, so the mean payload has no value. An empty population never passes.");
      else if (demand > cap) result.set("fail", "Finding", `Derived demand of ${fmt(demand, 3)} GiB/s exceeds the ${cap} GiB/s budget. Reported at compile time, before any measurement.`);
      else result.set("pass", "Within budget", `${fmt(cap - demand, 3)} GiB/s of arithmetic headroom. This is a derived bound, not evidence that the latency contracts hold.`);
      picks.mark(presetName);
    };
    body.replaceChildren(picks.el, h("div", { class: "viz-controls" }, a.el, b.el, budget.el), plot, legend, h("div", { class: "stats" }, stats.map((s) => s.el)), result.el);
    update("Reference");
  };

  /* ---------- Page behavior ---------- */
  const start = () => {
    for (const figure of document.querySelectorAll("figure.viz[data-figure]")) {
      const build = figures[figure.dataset.figure];
      const body = figure.querySelector(".viz-body");
      if (build && body) build(body);
    }
    const toggle = document.querySelector("[data-theme-toggle]");
    if (toggle) {
      toggle.addEventListener("click", () => {
        const root = document.documentElement;
        const dark = root.dataset.theme ? root.dataset.theme === "dark" : matchMedia("(prefers-color-scheme: dark)").matches;
        root.dataset.theme = dark ? "light" : "dark";
      });
    }
    const links = new Map([...document.querySelectorAll(".toc a")].map((a) => [a.getAttribute("href").slice(1), a]));
    if (links.size && "IntersectionObserver" in window) {
      const observer = new IntersectionObserver(
        (entries) => {
          for (const entry of entries) {
            if (!entry.isIntersecting) continue;
            links.forEach((a) => a.classList.remove("current"));
            links.get(entry.target.id)?.classList.add("current");
          }
        },
        { rootMargin: "-70px 0px -75% 0px" },
      );
      links.forEach((_, id) => {
        const heading = document.getElementById(id);
        if (heading) observer.observe(heading);
      });
    }
  };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
}
