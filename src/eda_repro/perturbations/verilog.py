"""Equivalence-preserving rewrites of Verilog-2005 RTL (class-A perturbations).

Works on tokens, so comments and layout are preserved. Two rewrites:

- `rename_signals`: alpha-renames wires/regs/integers declared inside a module. Ports,
  parameters, arrays (memories), function/task locals, genvars, module/function/task names,
  instance names and anything
  referenced from a compiler directive are left alone; modules containing `include are
  skipped. The rewrite is checked by applying the inverse mapping, which must give back the
  original text exactly; the formal check is in `equivalence.py`.
- `reorder_modules`: permutes the module definitions of a file.

SystemVerilog is not supported: callers must only pass Verilog-2005 sources.
"""

from __future__ import annotations

import random
import re
from dataclasses import dataclass

_TOKEN = re.compile(
    r"""
    (?P<comment>//[^\n]*|/\*.*?\*/)
  | (?P<string>"(?:\\.|[^"\\])*")
  | (?P<directive>`[A-Za-z_]\w*)
  | (?P<escaped>\\\S+)
  | (?P<ident>[A-Za-z_][A-Za-z0-9_$]*)
  | (?P<space>\s+)
  | (?P<other>.)
    """,
    re.VERBOSE | re.DOTALL,
)

_DECL = {"wire", "reg", "integer", "tri", "wand", "wor", "supply0", "supply1"}
_PORT = {"input", "output", "inout"}
_PARAM = {"parameter", "localparam", "defparam"}
_SKIP_NAME_AFTER = {"function", "task"}
_KEYWORDS = (
    _DECL
    | _PORT
    | _PARAM
    | {
        "module",
        "macromodule",
        "endmodule",
        "begin",
        "end",
        "if",
        "else",
        "case",
        "casez",
        "casex",
        "endcase",
        "default",
        "always",
        "assign",
        "initial",
        "posedge",
        "negedge",
        "or",
        "and",
        "not",
        "for",
        "while",
        "repeat",
        "forever",
        "function",
        "endfunction",
        "task",
        "endtask",
        "generate",
        "endgenerate",
        "signed",
        "unsigned",
        "real",
        "time",
        "realtime",
        "event",
        "automatic",
        "specify",
        "endspecify",
        "integer",
        "genvar",
    }
)
_SUBPROGRAM_END = {"function": "endfunction", "task": "endtask"}


class VerilogRewriteError(ValueError):
    pass


@dataclass(frozen=True)
class Token:
    kind: str
    text: str


def tokenize(text: str) -> list[Token]:
    tokens = [Token(m.lastgroup, m.group()) for m in _TOKEN.finditer(text)]
    if "".join(t.text for t in tokens) != text:
        raise VerilogRewriteError("tokenizer did not cover the whole source")
    return tokens


def untokenize(tokens: list[Token]) -> str:
    return "".join(t.text for t in tokens)


def _code(tokens: list[Token], start: int, end: int) -> list[int]:
    """Indices of significant tokens (no space/comment) in [start, end)."""
    return [i for i in range(start, end) if tokens[i].kind not in ("space", "comment")]


def module_spans(tokens: list[Token]) -> list[tuple[int, int]]:
    """(start, end) token index of each module definition, `end` exclusive (after endmodule)."""
    spans, start = [], None
    for i, t in enumerate(tokens):
        if t.kind == "ident" and t.text in ("module", "macromodule"):
            if start is not None:
                raise VerilogRewriteError("nested module definition")
            start = i
        elif t.kind == "ident" and t.text == "endmodule":
            if start is None:
                raise VerilogRewriteError("endmodule without module")
            spans.append((start, i + 1))
            start = None
    if start is not None:
        raise VerilogRewriteError("unterminated module")
    return spans


def _declared_and_protected(tokens: list[Token], start: int, end: int) -> tuple[set, set]:
    """Signal names declared in a module, and names that must never be renamed."""
    code = _code(tokens, start, end)
    declared, protected = set(), set()
    if len(code) > 1:
        protected.add(tokens[code[1]].text)  # module name
    i = 0
    sub_end = None  # inside a function/task: its locals are not module wires, never renamed
    while i < len(code):
        text = tokens[code[i]].text
        kind = tokens[code[i]].kind
        if kind == "ident" and sub_end is None and text in _SUBPROGRAM_END:
            sub_end = _SUBPROGRAM_END[text]
        elif kind == "ident" and text == sub_end:
            sub_end = None
        if kind == "ident" and (text in _DECL or text in _PORT or text in _PARAM):
            target = declared if text in _DECL and sub_end is None else protected
            # Collect names until ';' (or ')' closing an ANSI port list) at depth 0.
            depth, j = 0, i + 1
            expect_name = True
            while j < len(code):
                t = tokens[code[j]]
                if t.text in ("(", "[", "{"):
                    depth += 1
                elif t.text in (")", "]", "}"):
                    if depth == 0:
                        break
                    depth -= 1
                elif depth == 0 and t.text == ";":
                    break
                elif depth == 0 and t.text == ",":
                    expect_name = True
                elif depth == 0 and t.text == "=":
                    expect_name = False
                elif t.kind == "ident" and depth == 0 and expect_name and t.text not in _KEYWORDS:
                    nxt = tokens[code[j + 1]].text if j + 1 < len(code) else ""
                    if nxt in (",", ";", "=", ")"):
                        target.add(t.text)
                        expect_name = False
                    elif nxt == "[":
                        # array (memory in Yosys): not renamed, so the rename stays provable
                        protected.add(t.text)
                        expect_name = False
                j += 1
            i = j
            continue
        if kind == "ident" and text in _SKIP_NAME_AFTER and i + 1 < len(code):
            # function/task name (possibly after a range or type)
            k = i + 1
            while k < len(code) and tokens[code[k]].kind != "ident":
                k += 1
            if k < len(code):
                protected.add(tokens[code[k]].text)
        i += 1
    return declared - protected, protected


def _references_from_directives(tokens: list[Token]) -> set[str]:
    """Identifiers that appear on lines of compiler directives (e.g. `define bodies)."""
    names, i = set(), 0
    while i < len(tokens):
        if tokens[i].kind == "directive":
            j = i + 1
            while j < len(tokens) and "\n" not in tokens[j].text:
                if tokens[j].kind == "ident":
                    names.add(tokens[j].text)
                j += 1
            i = j
        else:
            i += 1
    return names


def _fresh_name(rng: random.Random, taken: set[str]) -> str:
    while True:
        name = f"s_{rng.getrandbits(40):010x}"
        if name not in taken:
            taken.add(name)
            return name


def rename_signals(text: str, rng: random.Random) -> tuple[str, dict[str, dict[str, str]]]:
    """Rename internal signals of every module; returns the new text and module -> mapping."""
    tokens = tokenize(text)
    taken = {t.text for t in tokens if t.kind == "ident"}
    from_directives = _references_from_directives(tokens)
    mappings: dict[str, dict[str, str]] = {}
    out = list(tokens)
    for start, end in module_spans(tokens):
        name = tokens[_code(tokens, start, end)[1]].text
        if any(
            tokens[k].kind == "directive" and tokens[k].text == "`include"
            for k in range(start, end)
        ):
            mappings[name] = {}
            continue
        declared, _ = _declared_and_protected(tokens, start, end)
        declared -= from_directives
        mapping = {old: _fresh_name(rng, taken) for old in sorted(declared)}
        mappings[name] = mapping
        prev = ""
        for k in range(start, end):
            t = tokens[k]
            # skip named port connections (.port) and system tasks ($name)
            if t.kind == "ident" and t.text in mapping and prev not in (".", "$"):
                out[k] = Token("ident", mapping[t.text])
            if t.kind not in ("space", "comment"):
                prev = t.text
    result = untokenize(out)
    _check_inverse(result, text, mappings)
    return result, mappings


def _check_inverse(variant: str, original: str, mappings: dict[str, dict[str, str]]) -> None:
    """Applying the inverse renaming must give back the original text exactly."""
    inverse = {new: old for mapping in mappings.values() for old, new in mapping.items()}
    restored = untokenize(
        [
            Token(t.kind, inverse.get(t.text, t.text)) if t.kind == "ident" else t
            for t in tokenize(variant)
        ]
    )
    if restored != original:
        raise VerilogRewriteError("renaming is not a bijection on this source")


def reorder_modules(text: str, rng: random.Random) -> tuple[str, list[str]]:
    """Permute module definitions; text between modules (comments, blank lines) moves with
    the module that follows it. Directives outside the leading preamble are refused."""
    tokens = tokenize(text)
    spans = module_spans(tokens)
    if len(spans) < 2:
        return text, [tokens[_code(tokens, s, e)[1]].text for s, e in spans]
    for k in range(spans[0][1], len(tokens)):
        if tokens[k].kind == "directive" and not any(s <= k < e for s, e in spans):
            raise VerilogRewriteError("compiler directive between modules")
    preamble = untokenize(tokens[: spans[0][0]])
    blocks, prev_end = [], spans[0][0]
    for s, e in spans:
        blocks.append((tokens[_code(tokens, s, e)[1]].text, untokenize(tokens[prev_end:e])))
        prev_end = e
    trailer = untokenize(tokens[prev_end:])
    order = list(range(len(blocks)))
    while len(blocks) > 1 and order == list(range(len(blocks))):
        rng.shuffle(order)
    first_gap = blocks[0][1][: len(blocks[0][1]) - len(blocks[0][1].lstrip())]
    body = [blocks[i][1].lstrip() for i in order]
    return preamble + first_gap + "\n\n".join(body) + trailer, [blocks[i][0] for i in order]
