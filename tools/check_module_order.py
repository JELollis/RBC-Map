"""Check that the main module only uses names at import time after binding them.

The app is one large module. Anything evaluated while it loads (base classes,
decorators, default values, annotations, module-level statements) must refer
to names already imported or defined above it, or the app fails at startup with
a NameError. The other regression checks load selected functions on their own,
so they cannot catch this.
"""

from __future__ import annotations

import ast
import builtins
import sys

from entry_point import main_path


class _Loads(ast.NodeVisitor):
    """Collect names read when an expression runs (deferred bodies excluded)."""

    def __init__(self):
        self.names: list[tuple[str, int]] = []
        self.local: set[str] = set()

    def visit_Name(self, node):
        if isinstance(node.ctx, ast.Load) and node.id not in self.local:
            self.names.append((node.id, node.lineno))

    def visit_Lambda(self, node):
        for default in node.args.defaults + [d for d in node.args.kw_defaults if d]:
            self.visit(default)  # defaults run now; the body runs later

    def visit_GeneratorExp(self, node):
        # Creating a generator evaluates only its outermost iterable; the rest
        # runs when (and if) something iterates it.
        self.visit(node.generators[0].iter)

    def _comprehension(self, node):
        outer = set(self.local)
        for gen in node.generators:
            self.visit(gen.iter)
            self.local |= {n.id for n in ast.walk(gen.target) if isinstance(n, ast.Name)}
            for cond in gen.ifs:
                self.visit(cond)
        for part in ("elt", "key", "value"):
            if getattr(node, part, None) is not None:
                self.visit(getattr(node, part))
        self.local = outer

    visit_ListComp = visit_SetComp = visit_DictComp = _comprehension


def _loads(*nodes) -> list[tuple[str, int]]:
    collector = _Loads()
    for node in nodes:
        if node is not None:
            collector.visit(node)
    return collector.names


def _def_time_parts(func) -> list:
    """Parts of a def evaluated when the def runs: decorators, defaults, annotations."""
    args = func.args
    parts = list(func.decorator_list) + list(args.defaults) + [d for d in args.kw_defaults if d]
    every_arg = args.posonlyargs + args.args + args.kwonlyargs + [a for a in (args.vararg, args.kwarg) if a]
    parts += [a.annotation for a in every_arg if a.annotation is not None]
    if func.returns is not None:
        parts.append(func.returns)
    return parts


def _bound_by(node) -> set[str]:
    """Names a single simple statement or definition binds."""
    names: set[str] = set()
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        for alias in node.names:
            names.add((alias.asname or alias.name).split(".")[0])
    elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        names.add(node.name)
    else:
        for child in ast.walk(node):
            if isinstance(child, ast.Name) and isinstance(child.ctx, ast.Store):
                names.add(child.id)
    return names


def _simple_loads(node) -> list[tuple[str, int]]:
    """Names a non-compound top-level statement reads while it runs."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return _loads(*_def_time_parts(node))
    if isinstance(node, ast.ClassDef):
        found = _loads(*node.bases, *(k.value for k in node.keywords), *node.decorator_list)
        class_names: set[str] = set()
        for stmt in node.body:  # the class body runs now, in order
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                found += [(n, line) for n, line in _loads(*_def_time_parts(stmt)) if n not in class_names]
            else:
                found += [(n, line) for n, line in _simple_loads(stmt) if n not in class_names]
            class_names |= _bound_by(stmt)
        return found
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        return []
    return _loads(node)


def _check_block(stmts, bound: set[str], problems: list[str]) -> set[str]:
    """Check statements in order; return the names bound after them."""
    bound = set(bound)

    def need(loads):
        for name, line in loads:
            if name not in bound:
                problems.append(f"line {line}: '{name}' is used before it is imported or defined")

    for node in stmts:
        if isinstance(node, ast.If):
            need(_loads(node.test))
            after_body = _check_block(node.body, bound, problems)
            after_else = _check_block(node.orelse, bound, problems)
            bound |= after_body | after_else
        elif isinstance(node, ast.Try) or type(node).__name__ == "TryStar":
            after_body = _check_block(node.body, bound, problems)
            # A handler may run after any part of the body; only earlier names are safe.
            for handler in node.handlers:
                need(_loads(handler.type))
                handler_bound = bound | ({handler.name} if handler.name else set())
                bound |= _check_block(handler.body, handler_bound, problems)
            bound |= _check_block(node.orelse, after_body, problems)
            bound |= after_body
            bound |= _check_block(node.finalbody, bound, problems)
        elif isinstance(node, (ast.For, ast.AsyncFor)):
            need(_loads(node.iter))
            loop_bound = bound | _bound_by(node.target)
            bound |= _check_block(node.body, loop_bound, problems) | _bound_by(node.target)
            bound |= _check_block(node.orelse, bound, problems)
        elif isinstance(node, ast.While):
            need(_loads(node.test))
            bound |= _check_block(node.body, bound, problems)
            bound |= _check_block(node.orelse, bound, problems)
        elif isinstance(node, (ast.With, ast.AsyncWith)):
            for item in node.items:
                need(_loads(item.context_expr))
                if item.optional_vars is not None:
                    bound |= _bound_by(item.optional_vars)
            bound |= _check_block(node.body, bound, problems)
        else:
            need(_simple_loads(node))
            bound |= _bound_by(node)
    return bound


def unbound_at_import(tree: ast.Module) -> list[str]:
    problems: list[str] = []
    builtin_names = set(dir(builtins)) | {"__name__", "__file__", "__doc__", "__spec__", "__builtins__"}
    _check_block(tree.body, builtin_names, problems)
    return problems


def check_detector() -> None:
    reported = {
        "base class before its import": "class Page(QWebEnginePage):\n    pass\nfrom Qt import QWebEnginePage\n",
        "annotation before its import": "def f(x: re.Pattern):\n    pass\nimport re\n",
        "call before an import in the same block": "try:\n    setup()\n    from lib import setup\nexcept ImportError:\n    pass\n",
        "if-block use before its import": "if True:\n    run()\n    from lib import run\n",
        "generator's outer iterable": "VALUES = (x for x in later())\ndef later():\n    return []\n",
    }
    for label, source in reported.items():
        assert unbound_at_import(ast.parse(source)), f"must report: {label}"
    clean = (
        "import re\n"
        "def f(x: re.Pattern = None):\n    return later()\n"
        "def later():\n    return []\n"
        "VALUES = [n * 2 for n in range(3)]\n"
        "LAZY = (build(n) for n in range(3))\n"
        "CALLBACK = lambda: later()\n"
        "try:\n    import json\nexcept ImportError:\n    json = None\n"
        "def build(n):\n    return n\n"
        "if __name__ == '__main__':\n    f()\n"
    )
    assert not unbound_at_import(ast.parse(clean)), unbound_at_import(ast.parse(clean))


def main() -> None:
    check_detector()
    tree = ast.parse(main_path().read_text(encoding="utf-8"))
    postponed = any(
        isinstance(n, ast.ImportFrom) and n.module == "__future__" and any(a.name == "annotations" for a in n.names)
        for n in tree.body
    )
    assert not postponed, "update this check if the main module adopts postponed annotations"
    problems = unbound_at_import(tree)
    if problems:
        print("main module uses names before binding them at import time:", *problems, sep="\n  ")
        sys.exit(1)
    print("module load-order check passed")


if __name__ == "__main__":
    main()
