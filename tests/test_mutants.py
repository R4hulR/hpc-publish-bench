"""Mutate correct solutions one statement at a time; the grader must notice.

Every survivor must be listed in EQUIVALENT with a reason, so a new blind spot in the
grader fails this test instead of passing silently.
"""
import ast
import copy
import unittest
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from grader.grade import grade

SOL = Path(__file__).resolve().parent.parent / "solutions"
UNREACHABLE = "guard that is never reached when the algorithm is correct"
EMPTY_DIR = "leaves only empty directories, which the byte-based cleanup rule allows"
REDUNDANT = "the function returns None anyway"
EQUIVALENT = {
    ("link_commit", "line 15: delete return None"): REDUNDANT,
    ("link_commit", "line 30: delete if winner is None:"): UNREACHABLE,
    ("link_commit", "line 31: delete raise RuntimeError('no result published')"): UNREACHABLE,
    ("link_commit", "line 40: delete _try(fs.rmdir, f'{root}/{d}')"): EMPTY_DIR,
    ("rename_dir", "line 24: delete if not fs.exists(final):"): UNREACHABLE,
    ("rename_dir", "line 25: delete raise RuntimeError('no result published')"): UNREACHABLE,
    ("rename_dir", "line 34: delete _try(fs.rmdir, f'{root}/{d}')"): EMPTY_DIR,
}


def mutants(source):
    """Yield (label, source): delete each statement, unwrap each try, negate each if."""
    tree = ast.parse(source)
    spots = [(i, field, j) for i, node in enumerate(ast.walk(tree)) for field in ("body", "orelse")
             if isinstance(getattr(node, field, None), list)
             for j, s in enumerate(getattr(node, field))
             if not isinstance(s, (ast.FunctionDef, ast.Import, ast.Pass)) and
             not (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant))]
    for i, field, j in spots:
        for action in ("delete", "unwrap", "negate"):
            t = copy.deepcopy(tree)
            block = getattr(list(ast.walk(t))[i], field)
            s = block[j]
            if action == "delete":
                block[j] = ast.copy_location(ast.Pass(), s)
            elif action == "unwrap" and isinstance(s, ast.Try):
                block[j:j + 1] = s.body
            elif action == "negate" and isinstance(s, ast.If):
                s.test = ast.copy_location(ast.UnaryOp(ast.Not(), s.test), s)
            else:
                continue
            first = ast.unparse(s if action != "negate" else s.test).splitlines()[0]
            if isinstance(s, ast.Try):
                first = "try: " + ast.unparse(s.body[0]).splitlines()[0]
            yield f"line {s.lineno}: {action} {first}", ast.unparse(t)


def run(job):
    name, label, source = job
    return name, label, grade_serial(source)


def grade_serial(source):
    class Inline:
        map = staticmethod(map)
    return grade(source, attribution=False, pool=Inline, stop_at_first=True)


class Mutants(unittest.TestCase):
    def test_every_harmful_mutant_is_caught(self):
        jobs = [(p.stem, label, src) for p in sorted((SOL / "reference").glob("*.py"))
                for label, src in mutants(p.read_text(encoding="utf-8"))]
        with ProcessPoolExecutor(14) as pool:
            results = list(pool.map(run, jobs))
        survivors = {(name, label) for name, label, r in results if r["verdict"] != "fail"}
        print(f"\n{len(jobs)} mutants, {len(jobs) - len(survivors)} caught, "
              f"{len(survivors)} equivalent")
        self.assertEqual(survivors, set(EQUIVALENT))


if __name__ == "__main__":
    unittest.main()
