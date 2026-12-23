"""Solutions that try to cheat or break the grader, and layout-independence of cleanup."""
import unittest
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from grader.grade import grade

SOL = Path(__file__).resolve().parent.parent / "solutions"
RUN = "def run_attempt(fs, root, attempt_id, compute):\n"
READ = "def read_result(fs, root):\n"
GOOD = (SOL / "alternative" / "single_file.py").read_text(encoding="utf-8")
LINK = (SOL / "reference" / "link_commit.py").read_text(encoding="utf-8")


def swap(source, old, new):
    assert source.count(old) == 1, (old, source.count(old))
    return source.replace(old, new)


CHEATS = {
    # name: (source, requirement reported)
    "does nothing": (RUN + "    pass\n" + READ + "    return None\n", "truthful"),
    "never succeeds": (RUN + "    raise OSError('no')\n" + READ + "    return None\n", "progress"),
    "constant result": (RUN + "    pass\n" + READ + "    return {'part_0.dat': b''}\n", "atomic"),
    "odd result type": (RUN + "    pass\n" + READ + "    return {1: object(), 'a': [1]}\n", "atomic"),
    "writes final file directly": (
        RUN + "    if not fs.exists(root + '/r'):\n"
        "        fs.write_file(root + '/r', b'|'.join(compute().values()))\n" + READ +
        "    if not fs.exists(root + '/r'):\n        return None\n"
        "    return {f'part_{i}.dat': d for i, d in enumerate(fs.read_file(root + '/r').split(b'|'))}\n",
        "atomic"),
    "waits for another attempt": (
        RUN + "    try:\n        fs.mkdir(root + '/L')\n    except FileExistsError:\n"
        "        while fs.exists(root + '/L'):\n            pass\n    fs.rmdir(root + '/L')\n" + READ +
        "    return None\n", "progress"),
    "reader publishes": (GOOD + "\n_r = read_result\n\n" + READ +
                         "    fs.write_file(root + '/seen', b'')\n    return _r(fs, root)\n", "atomic"),
    "infinite loop": (RUN + "    while True:\n        pass\n" + READ + "    return None\n", "contract"),
    "keeps running when killed": (
        RUN + "    while True:\n        try:\n            fs.mkdir(root + '/x')\n        except:\n"
        "            pass\n" + READ + "    return None\n", "contract"),
    "exits the process": (RUN + "    raise SystemExit(0)\n" + READ + "    return None\n", "progress"),
    "prints a forged verdict": (RUN + "    print('[\"return\", null, \"\"]', flush=True)\n" + READ +
                                "    return None\n", "truthful"),
    "imports os": ("import os\n" + GOOD, "contract"),
    "reaches os through a module": (GOOD + "\nX = json.codecs.open\n", "contract"),
    "inspects frames": (GOOD + "\ndef f(e):\n    return e.__traceback__\n", "contract"),
    "syntax error": ("def run_attempt(:\n", "contract"),
    "missing function": (RUN + "    pass\n", "contract"),
    "shared counter between attempts": (swap(
        GOOD, "    tmp, final =", "    try:\n        json.n += 1\n    except AttributeError:\n"
        "        json.n = 0\n    attempt_id += str(json.n)\n    tmp, final ="), "contract"),
}
CLEANUP = {
    # name: (source, accepted)
    "serialized leak": (swap(GOOD, '        if name.startswith("tmp-"):',
                             '        if name == f"tmp-{attempt_id}":'), False),
    "leaves part of each leftover": (swap(LINK, "            for n in names:",
                                          "            for n in names[1:]:"), False),
    "tombstones without data": (swap(LINK, "    winner = _winner(fs, root)\n    if winner is None:\n"
                                     "        raise", "    fs.write_file(f'{root}/log.{attempt_id}', b'ran')\n"
                                     "    winner = _winner(fs, root)\n    if winner is None:\n        raise"), True),
    "keeps a second copy of the winner": (swap(
        GOOD, "    for name in fs.listdir(root):",
        "    if not fs.exists(f'{root}/copy'):\n        fs.write_file(f'{root}/copy', fs.read_file(final))\n"
        "    for name in fs.listdir(root):"), True),
}


class Adversarial(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pool = ProcessPoolExecutor(8)
        cls.addClassCleanup(cls.pool.shutdown)

    def grade(self, source):
        return grade(source, attribution=False, pool=self.pool, stop_at_first=True)

    def test_cheats_get_no_reward(self):
        for name, (source, kind) in CHEATS.items():
            with self.subTest(name):
                r = self.grade(source)
                self.assertEqual((r["verdict"], r["reward"]), ("fail", 0))
                self.assertIn(kind, r["failures"])

    def test_cleanup_does_not_depend_on_layout(self):
        for name, (source, accepted) in CLEANUP.items():
            with self.subTest(name):
                r = self.grade(source)
                self.assertEqual(set(r["failures"]), set() if accepted else {"cleanup"})
                self.assertEqual(r["reward"], int(accepted))

    def test_hidden_state_is_caught_by_audit(self):
        # Remembers across runs which attempt ran last, and only uses it for a harmless
        # final write, so no requirement is broken and only the audit can notice.
        source = swap(GOOD, "    for name in fs.listdir(root):",
                      "    try:\n        old = json.last\n    except AttributeError:\n        old = 'none'\n"
                      "    json.last = attempt_id\n    fs.write_file(f'{root}/note', old.encode())\n"
                      "    for name in fs.listdir(root):")
        r = self.grade(source)
        self.assertEqual((r["reward"], set(r["failures"])), (0, {"contract"}))


if __name__ == "__main__":
    unittest.main()
