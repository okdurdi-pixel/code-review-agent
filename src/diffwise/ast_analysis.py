"""Python AST analysis: per-function complexity, nesting, and shape.

Complexity here is cyclomatic complexity computed the textbook way:
1 + decision points (branches, loops, boolean operators, conditional
expressions, comprehensions with filters, exception handlers). It is
not a quality verdict by itself; it is a *review-attention* signal.
A 40-line function with complexity 3 is usually fine. A 40-line
function with complexity 18 is where bugs hide and where a human
reviewer should slow down, so the ranking layer weights it so.
"""
from __future__ import annotations

import ast
from dataclasses import dataclass

_DECISION_NODES = (
    ast.If, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler,
    ast.IfExp, ast.comprehension,
)


@dataclass(frozen=True)
class FunctionInfo:
    name: str
    qualname: str
    lineno: int
    end_lineno: int
    complexity: int
    max_nesting: int
    arg_count: int
    length: int  # lines, inclusive
    returns: int
    is_async: bool

    @property
    def span(self) -> range:
        return range(self.lineno, self.end_lineno + 1)


def _complexity(node: ast.AST) -> int:
    score = 1
    for child in ast.walk(node):
        if isinstance(child, _DECISION_NODES):
            score += 1
            if isinstance(child, ast.comprehension):
                score += len(child.ifs)
        elif isinstance(child, ast.BoolOp):
            score += len(child.values) - 1
        elif isinstance(child, ast.Match):
            score += len(child.cases)
    return score


def _max_nesting(node: ast.AST, depth: int = 0) -> int:
    best = depth
    for child in ast.iter_child_nodes(node):
        child_depth = depth + 1 if isinstance(
            child, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.Try,
                    ast.With, ast.AsyncWith)) else depth
        # Nested function bodies reset the nesting story for the outer
        # function; they get their own FunctionInfo.
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        best = max(best, _max_nesting(child, child_depth))
    return best


def analyse_functions(tree: ast.Module) -> list[FunctionInfo]:
    infos: list[FunctionInfo] = []

    def visit(node: ast.AST, prefix: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                visit(child, f"{prefix}{child.name}.")
            elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                args = child.args
                arg_count = (len(args.posonlyargs) + len(args.args)
                             + len(args.kwonlyargs)
                             + (1 if args.vararg else 0)
                             + (1 if args.kwarg else 0))
                end = child.end_lineno or child.lineno
                infos.append(FunctionInfo(
                    name=child.name,
                    qualname=f"{prefix}{child.name}",
                    lineno=child.lineno,
                    end_lineno=end,
                    complexity=_complexity(child),
                    max_nesting=_max_nesting(child),
                    arg_count=arg_count,
                    length=end - child.lineno + 1,
                    returns=sum(1 for n in ast.walk(child)
                                if isinstance(n, ast.Return)),
                    is_async=isinstance(child, ast.AsyncFunctionDef),
                ))
                visit(child, f"{prefix}{child.name}.")
            else:
                visit(child, prefix)

    visit(tree, "")
    return infos


def parse_source(source: str) -> ast.Module:
    return ast.parse(source)
