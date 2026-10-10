# Citrine
# src/intelligence/schemas.py
# Purpose: Single source of truth for code intelligence data contracts, syntax verification
#          results (`SyntaxCheckResult`), and AST semantic symbol graphs (`ASTSymbolGraph`).

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

__all__ = [
    "ASTSymbolGraph",
    "SymbolEdge",
    "SymbolNode",
    "SymbolRelation",
    "SyntaxCheckResult",
    "SyntaxErrorDetail",
]


class SyntaxErrorDetail(BaseModel):
    """Detailed location and diagnostic information for a single syntax error."""

    model_config = ConfigDict(frozen=True)

    line: int = Field(..., description="1-based line number where the error occurred.")
    column: int = Field(..., description="0-based column offset of the error.")
    message: str = Field(..., description="Human-readable description of the syntax error.")
    snippet: str = Field(default="", description="Source code snippet surrounding the error location.")


class SyntaxCheckResult(BaseModel):
    """Strict data contract representing the result of a syntax verification check."""

    model_config = ConfigDict(frozen=True)

    valid: bool = Field(..., description="True if the source parsed cleanly without syntax errors.")
    file_path: str = Field(..., description="Workspace-relative path to the inspected source file.")
    language: str = Field(..., description="Identified language key (e.g. 'python', 'javascript', 'rust').")
    errors: list[SyntaxErrorDetail] = Field(
        default_factory=list, description="List of syntax errors detected during parsing."
    )
    warning: str | None = Field(
        default=None, description="Optional diagnostic warning, such as missing language packs or fallbacks."
    )

    @property
    def error_count(self) -> int:
        return len(self.errors)

    def to_dict(self) -> dict[str, Any]:
        """Serialize model to a standard dictionary representation."""
        return self.model_dump()


class SymbolNode(BaseModel):
    """A named code symbol definition extracted from an AST parse."""

    model_config = ConfigDict(frozen=True)

    name: str = Field(..., description="Name of the defined symbol.")
    kind: str = Field(..., description="Category of symbol: 'function', 'class', 'method', 'struct', etc.")
    line: int = Field(..., description="1-based starting line number in the source file.")
    end_line: int = Field(..., description="1-based ending line number in the source file.")
    params: str = Field(default="", description="Parameter signature string (e.g. '(self, name: str)').")
    container: str = Field(
        default="", description="Enclosing class, struct, or namespace name when nested."
    )
    docstring: str = Field(default="", description="Extracted docstring or documentation comment.")


SymbolRelation = Literal["contains", "inherits", "calls", "instantiates", "imports"]


class SymbolEdge(BaseModel):
    """A directional relationship between two symbols or nodes in the symbol graph."""

    model_config = ConfigDict(frozen=True)

    source: str = Field(..., description="Identifier or name of the source symbol.")
    target: str = Field(..., description="Identifier or name of the target symbol or module.")
    relation: SymbolRelation = Field(
        ..., description="Type of semantic relation between source and target."
    )
    line: int = Field(default=0, description="Source line number where the relationship occurs.")


class ASTSymbolGraph(BaseModel):
    """Strict data contract representing an entire source file's AST symbol graph."""

    model_config = ConfigDict(frozen=True)

    file_path: str = Field(..., description="Workspace-relative path of the parsed file.")
    language: str = Field(..., description="Language identifier for the parsed file.")
    symbols: list[SymbolNode] = Field(
        default_factory=list, description="All declared symbols within the file."
    )
    imports: list[str] = Field(
        default_factory=list, description="List of import specifiers or module names imported by the file."
    )
    edges: list[SymbolEdge] = Field(
        default_factory=list, description="Graph edges representing containment, inheritance, calls, and instantiations."
    )
    metadata: dict[str, Any] = Field(
        default_factory=dict, description="Arbitrary engine-specific metadata (docstrings, line counts, etc.)."
    )

    def get_symbol(self, name: str) -> SymbolNode | None:
        """Find a symbol by exact name."""
        for sym in self.symbols:
            if sym.name == name:
                return sym
        return None

    def get_symbols_by_kind(self, kind: str) -> list[SymbolNode]:
        """Filter symbols by their kind (e.g., 'class', 'function', 'method')."""
        return [sym for sym in self.symbols if sym.kind == kind]

    def get_classes(self) -> list[SymbolNode]:
        """Convenience accessor for class-like definitions."""
        return [
            sym
            for sym in self.symbols
            if sym.kind in {"class", "struct", "interface", "trait", "enum", "type"}
        ]

    def get_functions(self) -> list[SymbolNode]:
        """Convenience accessor for function and method definitions."""
        return [sym for sym in self.symbols if sym.kind in {"function", "method"}]

    def to_dict(self) -> dict[str, Any]:
        """Serialize graph to a standard dictionary representation."""
        return self.model_dump()
