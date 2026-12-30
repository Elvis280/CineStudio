"""Deterministic, bounded syntax extraction. No target code is imported or executed."""
from __future__ import annotations

import ast
import importlib.metadata
import json
from pathlib import PurePosixPath
from typing import Any

from backend.intelligence.source_excerpts import redact_secrets

SCHEMA_VERSION = "semantic-2"
LANGUAGES = {".py": "python", ".js": "javascript", ".jsx": "javascript", ".mjs": "javascript",
             ".cjs": "javascript", ".ts": "typescript", ".tsx": "tsx"}


def language_for(path: str) -> str | None:
    if PurePosixPath(path).name == "package.json":
        return "package"
    return LANGUAGES.get(PurePosixPath(path).suffix.lower())


def parser_version(language: str) -> str:
    if language in {"python", "package"}:
        import sys
        return f"{language}-{sys.version_info.major}.{sys.version_info.minor}"
    try:
        grammar = "tree-sitter-javascript" if language == "javascript" else "tree-sitter-typescript"
        return f"{importlib.metadata.version('tree-sitter')}/{importlib.metadata.version(grammar)}/cjs-1"
    except importlib.metadata.PackageNotFoundError:
        return "unavailable"


def clean(value: str, limit: int = 160) -> str:
    return redact_secrets(value)[0][:limit]


def symbol(name: str, kind: str, line: int, end: int, parent: str = "", **extra: Any) -> dict:
    qualified = f"{parent}.{name}" if parent else name
    return {"name": clean(name), "qualified": clean(qualified, 300), "kind": kind,
            "line": line, "end": end, "parent": parent, **extra}


def reference(source: str, target: str, kind: str, line: int, **extra: Any) -> dict:
    return {"source": source, "target": clean(target, 300), "kind": kind, "line": line, **extra}


class PythonParser(ast.NodeVisitor):
    def __init__(self) -> None:
        self.scope: list[str] = []
        self.kinds: list[str] = []
        self.symbols: list[dict] = []
        self.references: list[dict] = []
        self.entries: list[dict] = []
        self.frameworks: dict[str, str] = {}
        self.objects: dict[str, str] = {}
        self.bindings: list[dict] = []

    @property
    def scope_name(self) -> str:
        return ".".join(self.scope)

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            key = alias.asname or alias.name.split(".")[0]
            self.references.append(reference(self.scope_name, alias.name, "imports", node.lineno, alias=key))
            if alias.name in {"fastapi", "flask", "django", "click", "typer", "argparse"}:
                self.frameworks[key] = alias.name

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        for alias in node.names:
            mod = "." * node.level + (node.module or "")
            target = f"{mod}.{alias.name}" if node.module else f"{mod}{alias.name}"
            key = alias.asname or alias.name
            self.references.append(reference(self.scope_name, target, "imports", node.lineno, alias=key))
            if node.module and node.module.split(".")[0] in {"fastapi", "flask", "django", "click", "typer", "argparse"}:
                self.frameworks[key] = node.module.split(".")[0]

    def visit_Name(self, node: ast.Name) -> None:
        if isinstance(node.ctx, (ast.Store, ast.Del)):
            self.bindings.append({"scope": self.scope_name, "name": node.id})

    def visit_Assign(self, node: ast.Assign) -> None:
        if not self.scope and isinstance(node.value, ast.Call):
            callee = ast.unparse(node.value.func)
            framework = self.frameworks.get(callee.split(".")[0])
            if framework:
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        self.objects[target.id] = framework
        self.generic_visit(node)

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self._definition(node, "class")

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        kind = "constructor" if node.name == "__init__" and self.kinds[-1:] == ["class"] else "method" if self.kinds[-1:] == ["class"] else "function"
        self._definition(node, kind)

    visit_AsyncFunctionDef = visit_FunctionDef

    def _definition(self, node: Any, kind: str) -> None:
        parent = self.scope_name
        sig = "(" + ast.unparse(node.args) + ")" if hasattr(node, "args") else ""
        if getattr(node, "returns", None):
            sig += " -> " + ast.unparse(node.returns)
        decorators = [clean(ast.unparse(d)) for d in node.decorator_list]
        s = symbol(node.name, kind, node.lineno, node.end_lineno or node.lineno, parent,
                   signature=clean(sig), asynchronous=isinstance(node, ast.AsyncFunctionDef),
                   decorators=decorators, docstring=clean((ast.get_docstring(node) or "").split("\n")[0]))
        self.symbols.append(s)
        for d in node.decorator_list:
            func = d.func if isinstance(d, ast.Call) else d
            name = ast.unparse(func)
            self.references.append(reference(s["qualified"], name, "decorated_by", d.lineno))
            if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
                framework = self.objects.get(func.value.id) or self.frameworks.get(func.value.id)
                verb = func.attr
                if framework in {"flask", "fastapi"} and verb in {"route", "get", "post", "put", "patch", "delete", "options", "head", "websocket", "api_route"}:
                    path = (d.args[0].value if isinstance(d, ast.Call) and d.args and isinstance(d.args[0], ast.Constant) and isinstance(d.args[0].value, str) else None)
                    self.entries.append({"symbol": s["qualified"], "kind": f"{framework}_route", "line": d.lineno,
                                         "label": clean(f"{verb.upper()} {path or '<dynamic>'}"), "resolution": "observed" if path is not None else "unresolved"})
                if framework in {"click", "typer"} and verb in {"command", "group", "callback"}:
                    self.entries.append({"symbol": s["qualified"], "kind": "python_cli", "line": d.lineno, "label": clean(name), "resolution": "observed"})
        for base in getattr(node, "bases", []):
            self.references.append(reference(s["qualified"], ast.unparse(base), "inherits", base.lineno))
        self.scope.append(node.name)
        self.kinds.append(kind)
        args = getattr(node, "args", None)
        if args:
            for arg in [*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg]:
                if arg:
                    self.bindings.append({"scope": self.scope_name, "name": arg.arg})
        for child in node.body:
            self.visit(child)
        self.kinds.pop()
        self.scope.pop()

    def visit_If(self, node: ast.If) -> None:
        if not self.scope and ast.unparse(node.test) in {"__name__ == '__main__'", "'__main__' == __name__"}:
            self.entries.append({"symbol": "", "kind": "python_main", "line": node.lineno, "label": "__main__", "resolution": "observed"})
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        target = ast.unparse(node.func)
        self.references.append(reference(self.scope_name, target, "calls", node.lineno))
        if target.split(".")[-1] in {"path", "re_path"} and self.frameworks.get(target.split(".")[0]) == "django":
            if len(node.args) >= 2:
                self.entries.append({"symbol": self.scope_name, "kind": "django_url", "line": node.lineno,
                                     "label": clean(ast.unparse(node.args[0])), "handler": clean(ast.unparse(node.args[1])), "resolution": "inferred"})
        self.generic_visit(node)


def parse_python(text: str) -> dict:
    p = PythonParser()
    p.visit(ast.parse(text))
    return {"symbols": p.symbols, "references": p.references, "entries": p.entries, "bindings": p.bindings, "status": "ok"}


def parse_package(text: str) -> dict:
    obj = json.loads(text)
    if not isinstance(obj, dict):
        raise ValueError("package.json must be an object")
    entries = []
    for key in ("main", "module", "bin", "scripts"):
        value = obj.get(key)
        values = value.items() if isinstance(value, dict) else [(key, value)]
        for name, path in values:
            if isinstance(path, str):
                # Scripts may contain inline tokens; keep only the script name, never the command.
                entries.append({"symbol": "", "kind": f"package_{key}", "label": clean(str(name)),
                                "line": 1, "resolution": "declared", **({"target": clean(path)} if key != "scripts" else {})})
    return {"symbols": [], "references": [], "entries": entries, "status": "ok"}


def parse_tree_sitter(text: str, language: str, path: str) -> dict:
    from tree_sitter import Language, Parser
    if language == "javascript":
        import tree_sitter_javascript as grammar
        lang = Language(grammar.language())
    else:
        import tree_sitter_typescript as grammar
        lang = Language(grammar.language_tsx() if language == "tsx" else grammar.language_typescript())
    parser = Parser(lang)
    raw = text.encode("utf-8")
    root = parser.parse(raw).root_node
    if root.has_error:
        return {"symbols": [], "references": [], "entries": [], "status": "syntax_error"}
    symbols, refs, entries = [], [], []
    framework = set()
    objects = set()

    def txt(n: Any) -> str:
        return raw[n.start_byte:n.end_byte].decode("utf-8") if n else ""

    # A locally bound name "require" isn't necessarily Node's module loader.
    # Skip CommonJS inference if the name is shadowed anywhere in this file.
    def require_shadowed(n):
        if n.type in {"variable_declarator", "function_declaration", "class_declaration"} and txt(n.child_by_field_name("name")) == "require":
            return True
        if n.type in {"formal_parameters", "required_parameter", "optional_parameter"} and any(txt(c) == "require" for c in n.named_children):
            return True
        return any(require_shadowed(c) for c in n.named_children)
    commonjs = not require_shadowed(root)

    def walk(n: Any, scope: str = "") -> None:
        typ = n.type
        line, end = n.start_point.row + 1, n.end_point.row + 1
        names = {"class_declaration": "class", "function_declaration": "function",
                 "generator_function_declaration": "function", "method_definition": "method",
                 "interface_declaration": "interface", "type_alias_declaration": "type",
                 "enum_declaration": "type"}
        name = n.child_by_field_name("name")
        kind = names.get(typ)
        value = n.child_by_field_name("value")
        if typ == "variable_declarator" and value and value.type in {"arrow_function", "function_expression"}:
            kind = "function"
        if kind and name:
            nm = txt(name)
            if nm == "constructor":
                kind = "constructor"
            args = (value if typ == "variable_declarator" else n).child_by_field_name("parameters")
            s = symbol(nm, kind, line, end, scope, signature=clean(txt(args)), asynchronous=txt(n).lstrip().startswith("async "))
            symbols.append(s)
            scope = s["qualified"]
            if kind == "function" and nm[:1].isupper() and ("react" in framework or path.endswith((".jsx", ".tsx"))):
                entries.append({"symbol": scope, "kind": "react_component", "line": line, "label": clean(nm), "resolution": "inferred"})
        if typ == "import_statement":
            module = txt(n.child_by_field_name("source")).strip("'\"")
            if module:
                if module in {"react", "express"}:
                    framework.add(module)
                for child in n.children:
                    if child.type == "import_clause":
                        for c in child.named_children:
                            if c.type == "identifier":
                                refs.append(reference(scope, module, "imports", line, alias=txt(c), default=True))
                            elif c.type == "namespace_import":
                                ids = [i for i in c.named_children if i.type == "identifier"]
                                if ids:
                                    refs.append(reference(scope, module, "imports", line, alias=txt(ids[-1])))
                            elif c.type == "named_imports":
                                for spec in c.named_children:
                                    imported = txt(spec.child_by_field_name("name"))
                                    alias = txt(spec.child_by_field_name("alias")) or imported
                                    if imported:
                                        refs.append(reference(scope, module + "#" + imported, "imports", line, alias=alias))
                if not any(r["line"] == line and r["kind"] == "imports" for r in refs):
                    refs.append(reference(scope, module, "imports", line))
        if typ == "export_statement":
            declaration = n.child_by_field_name("declaration")
            if declaration:
                target = txt(declaration.child_by_field_name("name"))
                if target:
                    refs.append(reference(scope, target, "exports", line))
        if typ == "variable_declarator" and value and value.type == "call_expression" and "express" in framework:
            if txt(value.child_by_field_name("function")) in {"express", "express.Router", "Router"}:
                objects.add(txt(name))
        if typ == "call_expression":
            target = txt(n.child_by_field_name("function"))
            args = n.child_by_field_name("arguments")
            children = args.named_children if args else []
            if commonjs and target == "require" and len(children) == 1 and children[0].type == "string":
                module = txt(children[0]).strip("'\"")
                if module:
                    parent = n.parent
                    alias = txt(parent.child_by_field_name("name")) if parent and parent.type == "variable_declarator" else ""
                    refs.append(reference(scope, module, "imports", line, alias=alias))
                    if module in {"react", "express"}:
                        framework.add(module)
            elif target:
                refs.append(reference(scope, target, "calls", line))
                if "." in target and target.rsplit(".", 1)[0] in objects and target.rsplit(".", 1)[1] in {"get", "post", "put", "delete", "patch", "all", "use"}:
                    args = n.child_by_field_name("arguments")
                    children = args.named_children if args else []
                    route = txt(children[0]) if children else ""
                    handler = txt(children[-1]) if len(children) > 1 and children[-1].type == "identifier" else ""
                    entries.append({"symbol": scope, "kind": "express_route", "line": line, "label": clean(target + " " + route),
                                    "handler": handler, "resolution": "observed" if handler and children[0].type == "string" else "unresolved"})
        if typ in {"extends_clause", "extends_type_clause", "implements_clause", "class_heritage"}:
            relation = "implements" if typ == "implements_clause" else "inherits"
            for child in n.named_children:
                if child.type in {"identifier", "type_identifier", "member_expression", "nested_type_identifier"}:
                    refs.append(reference(scope, txt(child), relation, line))
        for child in n.named_children:
            walk(child, scope)

    walk(root)
    parts = PurePosixPath(path).parts
    stem = PurePosixPath(path).stem
    if ("app" in parts and stem in {"page", "layout", "route"}) or ("pages" in parts and stem != "_app"):
        entries.append({"symbol": "", "kind": "nextjs_convention", "line": 1, "label": clean(path), "resolution": "inferred"})
    return {"symbols": symbols, "references": refs, "entries": entries, "status": "ok"}


def parse_source(text: str, language: str, path: str) -> dict:
    try:
        if language == "python":
            return parse_python(text)
        if language == "package":
            return parse_package(text)
        return parse_tree_sitter(text, language, path)
    except (SyntaxError, ValueError, RecursionError):
        status = "syntax_error"
    except (ImportError, TypeError, AttributeError):
        status = "parser_unavailable"
    return {"symbols": [], "references": [], "entries": [], "status": status}
