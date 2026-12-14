import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _is_exception_class(node: ast.ClassDef) -> bool:
    for base in node.bases:
        name = base.id if isinstance(base, ast.Name) else getattr(base, "attr", "")
        if name.endswith(("Exception", "Error")):
            return True
    return False


def _placeholder_bodies(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and _is_exception_class(node):
            continue
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        body = [
            statement
            for statement in node.body
            if not (
                isinstance(statement, ast.Expr)
                and isinstance(statement.value, ast.Constant)
                and isinstance(statement.value.value, str)
            )
        ]
        if not body:
            found.append(f"{path.relative_to(ROOT)}:{node.lineno} {node.name} has no body")
            continue
        if len(body) != 1:
            continue
        statement = body[0]
        if isinstance(statement, ast.Pass):
            found.append(f"{path.relative_to(ROOT)}:{node.lineno} {node.name} is pass-only")
        elif (
            isinstance(statement, ast.Expr)
            and isinstance(statement.value, ast.Constant)
            and statement.value.value is Ellipsis
        ):
            found.append(f"{path.relative_to(ROOT)}:{node.lineno} {node.name} is ellipsis-only")
        elif isinstance(statement, ast.Raise) and statement.exc is not None:
            exc = statement.exc.func if isinstance(statement.exc, ast.Call) else statement.exc
            if isinstance(exc, ast.Name) and exc.id == "NotImplementedError":
                found.append(f"{path.relative_to(ROOT)}:{node.lineno} {node.name} raises NotImplementedError")
    return found


def test_implementation_has_no_ast_placeholder_bodies():
    directories = ("engine", "pipeline", "collectors", "db", "migrations", "scripts", "service")
    files = sorted(
        {
            path
            for directory in directories
            for path in (ROOT / directory).rglob("*.py")
            if "__pycache__" not in path.parts
        }
    )
    assert len(files) >= 50, f"expected the implementation tree, found {len(files)} Python files"
    placeholders = [message for path in files for message in _placeholder_bodies(path)]
    assert not placeholders, "\n".join(placeholders)


def test_browser_verification_has_no_vacuous_escape_hatches():
    for rel in ("scripts/acceptance.py", "scripts/verify_tooltips.py", "tests/test_chat_g6.py"):
        text = (ROOT / rel).read_text()
        assert "or True" not in text, rel


def test_acceptance_evidence_covers_rich_tooltips_and_map_canvas():
    text = (ROOT / "scripts/acceptance.py").read_text()
    assert '@check("rich_tooltips_browser"' in text
    assert "canvas.maplibregl-canvas" in text
    for prefix in ("12.1", "12.3", "12.4", "12.5", "12.6"):
        assert any(line.startswith(f'    ("{prefix}", r".", [') and "rich_tooltips_browser" in line for line in text.splitlines()), prefix
