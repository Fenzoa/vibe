import ast
from pathlib import Path

# guardian.py imports tkinter at module level; load only the pure helpers.
SRC = Path(__file__).resolve().parents[1] / "vibe" / "services" / "guardian.py"
tree = ast.parse(SRC.read_text())
wanted = {"_TYPE_EQUIV", "_norm", "oath_diff", "oath_complete"}
nodes = [n for n in tree.body
         if (isinstance(n, ast.FunctionDef) and n.name in wanted)
         or (isinstance(n, ast.Assign) and any(getattr(t, "id", None) in wanted for t in n.targets))]
ns = {"List": list, "Tuple": tuple}
exec(compile(ast.Module(nodes, []), str(SRC), "exec"), ns)


def test_plain_dash_and_quotes_complete_the_oath():
    target = "Timshel — thou mayest. “It’s yours.”"
    typed = 'Timshel - thou mayest. "It\'s yours."'
    assert ns["oath_complete"](typed, target)
    assert all(ok for _c, ok in ns["oath_diff"](typed, target))


def test_wrong_text_does_not_complete():
    assert not ns["oath_complete"]("Timshel", "Timshel — thou mayest.")
