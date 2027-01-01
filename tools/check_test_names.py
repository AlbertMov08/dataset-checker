"""Find test definitions that Python would silently replace during import."""
import ast
from pathlib import Path
import sys


def duplicates(path):
    tree = ast.parse(path.read_bytes(), filename=str(path))
    for index, node in enumerate(tree.body):
        if (isinstance(node, ast.If) and isinstance(node.test, ast.Compare)
                and len(node.test.ops) == 1 and isinstance(node.test.ops[0], ast.Eq)
                and len(node.test.comparators) == 1
                and {ast.dump(node.test.left), ast.dump(node.test.comparators[0])}
                == {ast.dump(ast.Name(id="__name__", ctx=ast.Load())), ast.dump(ast.Constant(value="__main__"))}):
            for later in tree.body[index + 1:]:
                if isinstance(later, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                    yield f"{path}:{later.lineno}: definition follows the direct test entry point"
    for scope in ast.walk(tree):
        if not isinstance(scope, (ast.Module, ast.ClassDef)):
            continue
        seen = {}
        for node in scope_statements(scope.body):
            if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                if node.name in seen:
                    yield f"{path}:{node.lineno}: {node.name} replaces line {seen[node.name]}"
                seen[node.name] = node.lineno
            elif isinstance(node, (ast.Delete, ast.Import, ast.ImportFrom)):
                if isinstance(node, ast.Delete):
                    names = [name for target in node.targets for name in assigned_names(target)]
                else:
                    names = [alias.asname or (alias.name.split(".")[0] if isinstance(node, ast.Import) else alias.name)
                             for alias in node.names]
                for name in names:
                    if name in seen:
                        yield f"{path}:{node.lineno}: {name} replaces line {seen[name]}"
            elif isinstance(node, (ast.For, ast.AsyncFor, ast.With, ast.AsyncWith)):
                targets = [node.target] if isinstance(node, (ast.For, ast.AsyncFor)) else [item.optional_vars for item in node.items if item.optional_vars]
                for target in targets:
                    for name in assigned_names(target):
                        if name in seen:
                            yield f"{path}:{node.lineno}: {name} replaces line {seen[name]}"
            elif isinstance(node, ast.match_case):
                for pattern in ast.walk(node.pattern):
                    name = getattr(pattern, "name", None) or getattr(pattern, "rest", None)
                    if name in seen:
                        yield f"{path}:{node.pattern.lineno}: {name} replaces line {seen[name]}"
            elif isinstance(node, ast.NamedExpr):
                for name in assigned_names(node.target):
                    if name in seen:
                        yield f"{path}:{node.lineno}: {name} replaces line {seen[name]}"
            elif isinstance(node, ast.ExceptHandler) and node.name:
                if node.name in seen:
                    yield f"{path}:{node.lineno}: {node.name} replaces line {seen[node.name]}"
            elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                if isinstance(node, ast.AnnAssign) and node.value is None:
                    continue
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for target in targets:
                    for name in assigned_names(target):
                        if name in seen:
                            yield f"{path}:{node.lineno}: {name} replaces line {seen[name]}"


def scope_statements(nodes):
    for node in nodes:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            headers = [*node.decorator_list]
            if isinstance(node, ast.ClassDef):
                headers.extend(node.bases)
                headers.extend(keyword.value for keyword in node.keywords)
            else:
                headers.extend(node.args.defaults)
                headers.extend(value for value in node.args.kw_defaults if value is not None)
                arguments = [*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs]
                arguments.extend(arg for arg in (node.args.vararg, node.args.kwarg) if arg)
                headers.extend(arg.annotation for arg in arguments if arg.annotation is not None)
                if node.returns is not None:
                    headers.append(node.returns)
            for header in headers:
                if isinstance(header, ast.NamedExpr):
                    yield header
                yield from expression_bindings(header)
            yield node
            continue
        yield node
        for expression in expression_bindings(node):
            yield expression
        for _, value in ast.iter_fields(node):
            if isinstance(value, list):
                for child in value:
                    if isinstance(child, ast.stmt):
                        yield from scope_statements([child])
                    elif isinstance(child, ast.ExceptHandler):
                        yield child
                        yield from scope_statements(child.body)
                    elif isinstance(child, ast.match_case):
                        yield child
                        yield from scope_statements(child.body)


def expression_bindings(node):
    for child in ast.iter_child_nodes(node):
        if isinstance(child, ast.stmt) or isinstance(child, (ast.Lambda, ast.comprehension)):
            continue
        if isinstance(child, ast.NamedExpr):
            yield child
        yield from expression_bindings(child)


def assigned_names(target):
    if isinstance(target, ast.Name):
        yield target.id
    elif isinstance(target, (ast.Tuple, ast.List)):
        for item in target.elts:
            yield from assigned_names(item)
    elif isinstance(target, ast.Starred):
        yield from assigned_names(target.value)


def test_paths(root):
    # Do not inspect installed packages in a local virtual environment.
    return sorted([*root.glob("test*.py"), *(root / "tests").rglob("test*.py")])


def main():
    root = Path(__file__).resolve().parents[1]
    paths = test_paths(root)
    problems = [] if paths else [f"{root}: no test source files found"]
    for path in paths:
        try:
            problems.extend(duplicates(path))
        except (SyntaxError, UnicodeError, OSError) as error:
            problems.append(f"{path}: could not inspect tests: {ascii(str(error))[1:-1]}")
    for problem in problems:
        print(problem, file=sys.stderr)
    return int(bool(problems))


if __name__ == "__main__":
    raise SystemExit(main())
