"""Syntax-aware symbol extraction with Tree-sitter (functions, classes, methods, imports)."""

import logging
from dataclasses import dataclass
from functools import lru_cache

log = logging.getLogger(__name__)

DEFINITIONS: dict[str, dict[str, str]] = {
    "python": {"function_definition": "function", "class_definition": "class"},
    "javascript": {"function_declaration": "function", "class_declaration": "class", "method_definition": "method"},
    "typescript": {"function_declaration": "function", "class_declaration": "class", "method_definition": "method",
                   "interface_declaration": "interface"},
    "tsx": {"function_declaration": "function", "class_declaration": "class", "method_definition": "method",
            "interface_declaration": "interface"},
    "java": {"class_declaration": "class", "method_declaration": "method", "interface_declaration": "interface"},
    "csharp": {"class_declaration": "class", "method_declaration": "method", "interface_declaration": "interface"},
    "go": {"function_declaration": "function", "method_declaration": "method", "type_spec": "type"},
}
IMPORTS = {"python": ("import_statement", "import_from_statement"), "javascript": ("import_statement",),
           "typescript": ("import_statement",), "tsx": ("import_statement",), "java": ("import_declaration",),
           "csharp": ("using_directive",), "go": ("import_spec",)}


@dataclass
class Symbol:
    name: str
    kind: str
    line: int
    end_line: int
    parent: str | None = None


_UNAVAILABLE: set[str] = set()


@lru_cache(maxsize=16)
def _parser(language: str):
    from tree_sitter_language_pack import get_parser

    return get_parser(language)


def extract(source: str, language: str | None) -> tuple[list[Symbol], list[str]]:
    if language not in DEFINITIONS:
        return [], []
    try:
        parser = _parser(language)
    except Exception as exc:  # grammar missing (images bake them in: repository_intelligence/grammars.py)
        if language not in _UNAVAILABLE:
            _UNAVAILABLE.add(language)
            log.warning("tree-sitter grammar for %s is unavailable; symbols are not extracted (%s)",
                        language, type(exc).__name__)
        return [], []
    try:
        tree = parser.parse(source.encode("utf-8", errors="ignore"))
    except Exception as exc:
        log.debug("tree-sitter parse failed for %s: %s", language, exc)
        return [], []
    defs, imports = DEFINITIONS[language], IMPORTS.get(language, ())
    symbols: list[Symbol] = []
    import_lines: list[str] = []

    def walk(node, parent: str | None) -> None:
        kind = defs.get(node.type)
        name_parent = parent
        if kind:
            name_node = node.child_by_field_name("name")
            if name_node is not None:
                name = name_node.text.decode("utf-8", errors="ignore")
                if kind == "function" and parent:
                    kind = "method"
                symbols.append(Symbol(name, kind, node.start_point[0] + 1, node.end_point[0] + 1, parent))
                if kind in ("class", "interface", "type"):
                    name_parent = name
        elif node.type in imports:
            import_lines.append(node.text.decode("utf-8", errors="ignore")[:200])
        for child in node.children:
            walk(child, name_parent)

    walk(tree.root_node, None)
    return symbols, import_lines
