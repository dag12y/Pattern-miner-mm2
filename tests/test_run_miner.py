"""CLI contract tests. Only RuntimeTests need the extended MORK binary."""

import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "scripts/run-miner"
API = runpy.run_path(str(CLI))
SAMPLE = ROOT / "data/ugly-sodaDrinker.metta"
FIXTURES = ROOT / "src/miner/tests"
COMPLETE = "(mm2-cli-complete 59)\n"
NESTED = "".join(f"(P ({op} a b c) {obj})\n" for op in "fgh" for obj in "xy")
GRID = "".join(f"(P s{s} o{o})\n" for s in (1, 2) for o in (1, 2))
MORK = (os.getenv("MORK_BIN") or shutil.which("mork")
        or ROOT.parent / "MORK/target/release/mork")


class InputTests(unittest.TestCase):
    def test_repository_datasets(self):
        for name, count in (("ugly-sodaDrinker", 59), ("freq-db", 10),
                            ("isurp-mock-coupled", 60), ("isurp-true-nested", 25)):
            facts = API["dataset"](ROOT / f"data/{name}.metta", "Inheritance")
            self.assertEqual(len(facts), count)
            self.assertTrue(all(f.startswith("(Inheritance ") for f in facts))

    def test_structural_errors(self):
        for text in ['(a "unfinished)', "(a", ")", "bare", "(a))"]:
            with self.subTest(text=text), self.assertRaises(ValueError):
                list(API["expressions"]([text]))

    def test_symbol_boundaries_match_mork(self):
        # Only a semicolon at a token boundary starts a comment.
        text = ['(P a;b\n', ' "quoted; value") ; trailing comment\n']
        self.assertEqual(list(API["expressions"](text)), [("P", "a;b", '"quoted; value"')])
        self.assertEqual(list(API["expressions"](['(P A"B")'])), [("P", 'A"B"')])

    def test_invalid_dataset_forms(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.metta"
            for text in ["", "; no data", "(P $x y)", "(P a b c)", "(Q a b)",
                         "(FACT (P a))", "(P a (var 1))", "(P a ())",
                         "(P a b) (exec (freq f000 x) (,) (,))", "(INPUT DB db)"]:
                path.write_text(text)
                with self.subTest(text=text), self.assertRaises(ValueError):
                    API["dataset"](path, "P")


class Command(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.output = self.work / "report.json"
        self.env = os.environ.copy()

    def invoke(self, mode="none", dataset=SAMPLE, **overrides):
        options = dict(dataset=dataset, mode=mode, min_support=5, max_size=3, output=self.output)
        options.update(overrides)
        args = [CLI]
        for key, value in options.items():
            args.extend(["--" + key.replace("_", "-"), str(value)])
        return subprocess.run(args, env=self.env, cwd=self.work, capture_output=True, text=True)

    def report(self):
        return json.loads(self.output.read_text())


class RunnerTests(Command):
    def setUp(self):
        super().setUp()
        # Exercise the real Bash wrapper, including its TEST-AUX and TEST-STEPS handling.
        binary = self.work / "fake mork"
        binary.write_text("""#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
assert sys.argv[1] == 'run'
case, dump = map(Path, sys.argv[2:4])
Path('invocation').write_text(json.dumps([str(case), case.read_text(), sys.argv[4:]]))
print('executing 7 steps took 1 ms')
if 'DUMP' in os.environ:
    dump.write_text(os.environ['DUMP'])
if os.environ.get('FAIL'):
    sys.exit('mock engine error')
""")
        binary.chmod(0o700)
        self.env.update(MORK_BIN=str(binary), DUMP=COMPLETE)

    def invocation(self):
        case, text, flags = json.loads((self.work / "invocation").read_text())
        self.assertFalse(Path(case).parent.exists())
        return text, flags

    def test_all_mode_dependencies_match_fixtures(self):
        for mode in API["MODES"]:
            with self.subTest(mode=mode):
                proc = self.invoke(mode, db_size=60)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                text, flags = self.invocation()
                fixture = (FIXTURES / f"freq-{mode}-test.metta").read_text()
                expected = []
                for line in fixture.splitlines():
                    if line.startswith(";; TEST-AUX src/"):
                        module = ROOT / line.split()[2]
                        self.assertTrue(module.is_file())
                        expected.extend(["--aux-path", str(module)])
                    if line.startswith("(INPUT "):
                        self.assertIn(line, text)
                self.assertEqual(flags, expected + ["--steps", "100000", "--instrumentation", "0"])
                self.assertIn("(exec (surp s999 cli-complete)", text)
                self.assertNotIn("EXPECTED-RESULT", text)
                self.assertEqual(self.report()["patterns"], [])
                self.assertEqual(self.report()["config"]["db_size_source"], "override")

    def test_snapshot_and_options(self):
        path = self.work / "my data.metta"
        self.env["DUMP"] = "(mm2-cli-complete 2)"
        path.write_text(';; TEST-AUX unwanted\n(FACT (P (Person A) "a (b); c"))\n'
                        '(P (Person\n A) "a (b); c") ; duplicate\n(P C D)')
        proc = self.invoke("isurp", path, predicate="P", steps=123, max_size=2,
                           support_mode="uncached", normalization="false")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        text, flags = self.invocation()
        self.assertNotIn("unwanted", text)
        self.assertFalse(any(line.startswith("(FACT ") for line in text.splitlines()))
        self.assertIn("(count-fast (mm2-cli-complete $count) $count)", text)
        self.assertEqual(text.count('(P (Person A) "a (b); c")'), 1)
        for fact in ["(INPUT DB-SIZE 2)", "(INPUT NORMALIZATION FALSE)",
                     "(INPUT SUPPORT-MODE uncached)", "(run-pattern-miner (P $x $y))"]:
            self.assertIn(fact, text)
        self.assertEqual(flags[-3], "123")
        self.assertEqual(self.report()["runtime"]["input_facts"], 2)

    def test_invalid_arguments_do_not_start_runner(self):
        original = self.work / "input.json"
        original.write_text("(Inheritance A B)")
        for options in [dict(dataset="missing"), dict(min_support=-1), dict(min_support="0.5"),
                        dict(max_size=0), dict(max_size=63), dict(mode="isurp", max_size=6),
                        dict(steps=0), dict(steps=2**31), dict(mode="bad"),
                        dict(mode="isurp-old", max_size=2), dict(mode="jsd", max_size=1),
                        dict(mode="isurp", db_size=2**30), dict(db_size=0),
                        dict(predicate="exec"), dict(predicate="P) (INPUT DB x"),
                        dict(support_mode="bad"), dict(normalization="1"),
                        dict(dataset=original, output=original),
                        dict(output="missing/out.json")]:
            with self.subTest(options=options):
                proc = self.invoke(**options)
                self.assertEqual(proc.returncode, 2, proc.stderr)
                self.assertNotIn("Traceback", proc.stderr)
        self.assertFalse((self.work / "invocation").exists())
        self.assertEqual(original.read_text(), "(Inheritance A B)")

    def test_scoring_power_limits(self):
        path = self.work / "nested.metta"
        path.write_text(NESTED)
        for mode in ("isurp", "jsd"):
            for n in (235, 255, 256, 257):
                with self.subTest(mode=mode, n=n):
                    proc = self.invoke(mode, path, predicate="P", min_support=1, db_size=n)
                    self.assertEqual(proc.returncode, 2, proc.stderr)
                    self.assertIn("DB-SIZE", proc.stderr)
        # The same bound applies to the inferred size and recursively nested terms.
        path.write_text("".join(f"(FACT (P (f (g a b) c) x{i}))\n" for i in range(235)))
        self.assertEqual(self.invoke("jsd", path, predicate="P").returncode, 2)
        self.assertFalse((self.work / "invocation").exists())
        self.assertFalse(self.output.exists())
        # Flat triplets at size 3 only require exponent 4.
        self.assertEqual(self.invoke("isurp", db_size=256).returncode, 0)

    def test_internal_predicates_rejected_before_execution(self):
        path = self.work / "grid.metta"
        for mode, predicate in [("isurp", "partition"), ("isurp", "isurp-pattern"),
                                ("none", "run-frequent-pattern-miner"), ("jsd", "do-jsd-request"),
                                ("none", "mm2-cli-complete")]:
            with self.subTest(mode=mode, predicate=predicate):
                path.write_text(GRID.replace("P", predicate))
                proc = self.invoke(mode, path, predicate=predicate, min_support=2, max_size=2)
                self.assertEqual(proc.returncode, 2, proc.stderr)
                self.assertIn("reserved", proc.stderr)
        self.assertFalse((self.work / "invocation").exists())
        self.assertFalse(self.output.exists())

    def test_output_suffix_before_creation_and_replacement(self):
        path = self.work / "report.txt"
        self.assertEqual(self.invoke(output=path).returncode, 2)
        self.assertFalse(path.exists())
        path.write_text("original")
        self.assertEqual(self.invoke(output=path).returncode, 2)
        self.assertEqual(path.read_text(), "original")
        self.assertFalse((self.work / "invocation").exists())
        self.assertEqual(self.invoke().returncode, 0)
        self.output.write_text("old")
        self.assertEqual(self.invoke().returncode, 0)
        self.assertEqual(self.report()["status"], "success")

    def test_nested_scored_results_order_and_precision(self):
        def record(name):
            ident = f'((P (Person (var 0)) {name}) (P (var 0) "a (b)"))'
            pattern = f'(, (P (Person $a) {name})\n (P $a "a (b)"))'
            return (f"(expanded-conjunct 2 {ident} 12)\n"
                    f"(frequent-with-surprisingness {ident} {pattern} 12 0.1234567890123456)\n")

        source = self.work / "raw.metta"
        source.write_text("(P A B)")
        for order in ("ZA", "AZ"):
            self.env["DUMP"] = "".join(map(record, order)) + "(mm2-cli-complete 1)"
            proc = self.invoke("jsd", source, max_size=2, predicate="P")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            first = self.report()["patterns"][0]
            self.assertEqual(first["pattern"], '(, (P (Person $a) A) (P $a "a (b)"))')
            self.assertEqual(first["pattern_id"], '((P (Person (var 0)) A) (P (var 0) "a (b)"))')
            self.assertEqual(first["score"], 0.1234567890123456)
            self.assertEqual(first["support"], 12)
            if order == "ZA":
                saved = self.output.read_bytes()
            else:
                self.assertEqual(saved, self.output.read_bytes())

    def test_frequency_only_and_internal_facts(self):
        self.env["DUMP"] = ("Failed\npermitted\n(DEF rule () (frequent-pattern x 123))\n"
                            "(expanded-conjunct 1 ((Inheritance (var 0) man)) 10)\n"
                            "(frequent-pattern (, (Inheritance $a man)) 10)\n" + COMPLETE)
        proc = self.invoke(max_size=1)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.report()["patterns"],
                         [{"pattern": "(, (Inheritance $a man))", "support": 10}])
        self.assertEqual(self.report()["runtime"]["reported_steps"], 7)

    def test_scored_fixture_records_round_trip(self):
        for mode in ("isurp", "isurp-old", "jsd"):
            dump = [COMPLETE]
            with (FIXTURES / f"freq-{mode}-test.metta").open() as fixture:
                for fact in API["expressions"](fixture):
                    if fact[0] == "EXPECTED-RESULT":
                        _, identifier, _, support, _ = fact[2]
                        dump.append(API["metta"](("expanded-conjunct", "3", identifier, support)))
                        dump.append(API["metta"](fact[2]))
            self.env["DUMP"] = "\n".join(dump)
            proc = self.invoke(mode, db_size=60)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(len(self.report()["patterns"]), 19)
            if mode == "isurp":
                example = (ROOT / "README.md").read_text().split("```json\n", 1)[1].split("```")[0]
                self.assertIn(json.loads(example)["patterns"][0], self.report()["patterns"])

    def test_incomplete_runs_never_export_partial_results(self):
        for dump in ["", "(mm2-cli-complete 58)", "(exec (surp s940 x) (,) (,))\n" + COMPLETE,
                     "(expanded-conjunct 3 (a b c) 5)\n" + COMPLETE]:
            self.env["DUMP"] = dump
            proc = self.invoke(steps=7)
            self.assertEqual(proc.returncode, 3, proc.stderr)
            self.assertEqual(self.report()["status"], "incomplete")
            self.assertEqual(self.report()["patterns"], [])
        del self.env["DUMP"]
        self.assertEqual(self.invoke().returncode, 3)

    def test_equal_support_cannot_hide_mismatched_patterns(self):
        identifier = "((Inheritance (var 0) man) (Inheritance (var 0) ugly))"
        wrong = "(, (Inheritance $a man) (Inheritance $b ugly))"
        for mode, result in [
            ("none", f"(frequent-pattern {wrong} 10)"),
            ("isurp", f"(frequent-with-surprisingness {identifier} {wrong} 10 0.5)"),
        ]:
            with self.subTest(mode=mode):
                self.env["DUMP"] = f"(expanded-conjunct 2 {identifier} 10)\n{result}\n" + COMPLETE
                proc = self.invoke(mode, max_size=2)
                self.assertNotEqual(proc.returncode, 0)
                self.assertFalse(self.report()["patterns"])

    def test_malformed_dump_and_runner_failures(self):
        self.env["DUMP"] = COMPLETE + "(frequent-pattern invalid 4)"
        self.assertEqual(self.invoke().returncode, 1)
        self.env["FAIL"] = "1"
        self.assertEqual(self.invoke().returncode, 1)
        self.invocation()
        self.assertIn("mock engine error", self.report()["errors"][0])
        self.env["MORK_BIN"] = str(self.work / "missing")
        self.assertEqual(self.invoke().returncode, 1)
        self.assertEqual(self.report()["status"], "failed")
        self.assertIn("MORK_BIN", self.report()["errors"][0])

    def test_missing_module_is_named_before_execution(self):
        partial = self.work / "scripts"
        partial.mkdir()
        shutil.copy2(CLI, partial)
        shutil.copy2(CLI.with_name("run-metta.sh"), partial)
        proc = subprocess.run([partial / CLI.name, "--dataset", SAMPLE, "--mode", "none",
                               "--min-support", "5", "--max-size", "3", "--output", self.output],
                              cwd=self.work, env=self.env, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("src/common-utils/utils.metta", self.report()["errors"][0])
        self.assertFalse((self.work / "invocation").exists())


@unittest.skipUnless(Path(MORK).is_file() and os.access(MORK, os.X_OK), "extended MORK unavailable")
class RuntimeTests(Command):
    def setUp(self):
        super().setUp()
        # invoke() runs in a different directory from the test process.
        self.env["MORK_BIN"] = str(Path(MORK).resolve())

    def test_nested_terms_and_symbol_boundaries(self):
        source = self.work / "nested.metta"
        source.write_text("(P (Person A) a;b)\n(P (Person B) a;b)\n")
        proc = self.invoke(dataset=source, predicate="P", max_size=1, min_support=2)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn({"pattern": "(, (P (Person $a) a;b))", "support": 2},
                      self.report()["patterns"])

    def test_nested_scoring_at_last_safe_population(self):
        path = self.work / "nested.metta"
        path.write_text(NESTED)
        target = "(, (P (f $a $b $c) $d) (P (g $a $b $c) $d) (P (h $a $b $c) $d))"
        for mode, score in (("isurp", 0.9999999993329374), ("jsd", 0.7520396298725793)):
            with self.subTest(mode=mode):
                proc = self.invoke(mode, path, predicate="P", min_support=1, db_size=234)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                records = {r["pattern"]: r for r in self.report()["patterns"]}
                self.assertEqual(records[target]["support"], 2)
                self.assertAlmostEqual(records[target]["score"], score, places=12)

    def test_safe_predicate_renaming_preserves_scores(self):
        path = self.work / "grid.metta"

        def mine(predicate):
            path.write_text(GRID.replace("P", predicate))
            proc = self.invoke("isurp", path, predicate=predicate, min_support=2, max_size=2)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            rows = self.report()["patterns"]
            for row in rows:
                for key in ("pattern", "pattern_id"):
                    row[key] = row[key].replace(f"({predicate} ", "(P ")
            return rows

        baseline = mine("P")
        self.assertEqual(len(baseline), 8)
        self.assertEqual((baseline[0]["support"], baseline[0]["score"]), (8, 0.5))
        self.assertEqual(mine("SAFE"), baseline)

    def test_modes_against_public_fixture_expectations(self):
        for mode in API["MODES"]:
            with self.subTest(mode=mode):
                proc = self.invoke(mode, db_size=60)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                records = {r["pattern"]: r for r in self.report()["patterns"]}
                with (FIXTURES / f"freq-{mode}-test.metta").open() as fixture:
                    for fact in API["expressions"](fixture):
                        if fact[0] != "EXPECTED-RESULT":
                            continue
                        result = fact[2]
                        if mode == "none":
                            _, pattern, support = result
                        else:
                            _, identifier, pattern, support, score = result
                        row = records[API["metta"](pattern)]
                        self.assertEqual(row["support"], int(support))
                        if mode != "none":
                            self.assertEqual(row["pattern_id"], API["metta"](identifier))
                            self.assertAlmostEqual(row["score"], float(score), places=12)

    def test_step_limit(self):
        proc = self.invoke(steps=1)
        self.assertEqual(proc.returncode, 3, proc.stderr)
        self.assertEqual(self.report()["status"], "incomplete")

    def test_empty_result(self):
        proc = self.invoke(min_support=100)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.report()["patterns"], [])

    def test_wrapped_dataset_matches_raw(self):
        wrapped = ROOT / "data/freq-db.metta"
        raw = self.work / "raw.metta"
        raw.write_text("\n".join(sorted(API["dataset"](wrapped, "Inheritance"))))
        proc = self.invoke(dataset=wrapped, max_size=1)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        patterns = self.report()["patterns"]
        self.assertTrue(patterns)
        proc = self.invoke(dataset=raw, max_size=1)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.report()["patterns"], patterns)
