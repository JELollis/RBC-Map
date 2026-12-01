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
    """Collect names read when an expression or statement runs (not deferred bodies)."""

    def __init__(self):
        self.names: list[tuple[str, int]] = []
        self.local: set[str] = set()

    def visit_Name(self, node):
        if isinstance(node.ctx, ast.Load) and node.id not in self.local:
            self.names.append((node.id, node.lineno))

    def visit_Lambda(self, node):
        for default in node.args.defaults + [d for d in node.args.kw_defaults if d]:
            self.visit(default)  # defaults run now; the body runs later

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

    visit_ListComp = visit_SetComp = visit_GeneratorExp = visit_DictComp = _comprehension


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
    """Names a top-level statement binds (including inside if/try/for/with blocks)."""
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
            elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                names.add(child.name)
            elif isinstance(child, (ast.Import, ast.ImportFrom)):
                for alias in child.names:
                    names.add((alias.asname or alias.name).split(".")[0])
            elif isinstance(child, ast.ExceptHandler) and child.name:
                names.add(child.name)
    return names


def _import_time_loads(node) -> list[tuple[str, int]]:
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return _loads(*_def_time_parts(node))
    if isinstance(node, ast.ClassDef):
        parts = list(node.bases) + [k.value for k in node.keywords] + list(node.decorator_list)
        found = _loads(*parts)
        class_names: set[str] = set()
        for stmt in node.body:  # the class body runs now
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                found += [(n, line) for n, line in _loads(*_def_time_parts(stmt)) if n not in class_names]
                class_names.add(stmt.name)
            else:
                found += [(n, line) for n, line in _import_time_loads(stmt) if n not in class_names]
                class_names |= _bound_by(stmt)
        return found
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        return []
    if isinstance(node, ast.If) and isinstance(node.test, ast.Compare):
        # `if __name__ == "__main__":` and similar run after everything above.
        return _loads(node)
    return _loads(node)


def unbound_at_import(tree: ast.Module) -> list[str]:
    bound = set(dir(builtins)) | {"__name__", "__file__", "__doc__", "__spec__", "__builtins__"}
    problems = []
    for node in tree.body:
        bound_here = _bound_by(node)
        for name, line in _import_time_loads(node):
            # A block may bind and use a name (try/except import fallbacks).
            if name not in bound and name not in bound_here:
                problems.append(f"line {line}: '{name}' is used before it is imported or defined")
        bound |= bound_here
    return problems


def check_detector() -> None:
    bad = ast.parse("class Page(QWebEnginePage):\n    pass\nfrom Qt import QWebEnginePage\n")
    assert unbound_at_import(bad), "a base class used before its import must be reported"
    bad_annotation = ast.parse("def f(x: re.Pattern):\n    pass\nimport re\n")
    assert unbound_at_import(bad_annotation), "annotations run at def time without postponed evaluation"
    good = ast.parse(
        "import re\n"
        "def f(x: re.Pattern = None):\n    return later()\n"
        "def later():\n    pass\n"
        "VALUES = [n * 2 for n in range(3)]\n"
        "CALLBACK = lambda: later()\n"
    )
    assert not unbound_at_import(good), unbound_at_import(good)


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
