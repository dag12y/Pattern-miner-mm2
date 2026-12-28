# Hyperon Miner MM2

This repository is the MM2/MORK port of [`hyperon-miner`](https://github.com/iCog-Labs-Dev/hyperon-miner).
The goal is to port the full Hyperon Miner pipeline into MM2 programs that can
run in one MORK atomspace.

## Repository Layout

```text
docs/
  data-model.md              Shared MM2 data model and priority conventions
  isurp-old-validation.md    Validation notes against PeTTa isurp-old
  isurp-module-validation.md Modular newer ISurp implementation and validation
  testing.md                 Test file format and runner workflow

data/
  ugly-sodaDrinker.metta     Sample AtomSpace facts

src/
  common-utils/
    utils.metta              Reusable MM2 callable definitions
    tests/                   Shared utility tests
  freq/
    components/
      candidate-patterns.metta
                             One-generation frequent candidate miner
      conjunction-expansion-triplet.metta
                             Standalone triplet conjunction expansion
      iterative-miner.metta  Recursive candidate generation and depth checks
    frequent-pattern-miner.metta
                             Integrated miner/expansion entry point
    tests/
      components/            Frequent-miner component tests
      frequent-pattern-miner-test.metta
  miner/
    pattern-miner.metta      Frequent-miner and surprisingness orchestration
    tests/                   End-to-end pattern-miner tests
  surp/
    isurp-old.metta          Legacy ISurp implementation
    isurp/
      components/            Modular ISurp stages
      isurp.metta            Modular ISurp pipeline entry
    jsd/                     JSD surprisingness stages
    truth-values/            Empirical and estimated truth-value stages
    surp.metta               Surprisingness dispatcher
    tests/
      isurp/                 Modular ISurp tests
      jsd/                   JSD surprisingness tests
      truth-values/          Truth-value tests

scripts/
  run-miner                  Integrated mining CLI and JSON export
  run-metta.sh               Run a prepared MM2 case
  run-tests.sh               Test runner for *-test.metta files
  setup-mork-mm2-deps.sh     Wires MM2 helper and stdlib code into MORK

.github/workflows/
  tests.yml                  CI workflow for building MORK and running tests
```

## Dependencies

This project expects a MORK build with the local [`MM2-Helper`](https://github.com/iCog-Labs-Dev/MM2-Helper) extensions and
[`mm2-stdlib`](https://github.com/tezena/mm2-stdlib) helpers available.

## Run the integrated miner

Use Python 3.8+ and the extended MORK build above. The CLI uses only the
Python standard library. It calls `scripts/run-metta.sh`, which checks
`MORK_BIN`, then `mork` on `PATH`, then `../MORK/target/release/mork`
relative to the repository. The [CI workflow](.github/workflows/tests.yml)
shows how to prepare the extended build.

```sh
./scripts/run-miner \
  --dataset data/ugly-sodaDrinker.metta \
  --min-support 5 \
  --max-size 3 \
  --mode isurp \
  --output results.json
```

**Reproducing the reference scores** requires adding `--db-size 60` to this
command. The checked-in sample has 59 unique facts. The integration fixtures
use a scoring population of 60 inherited from the
[PeTTa validation](docs/isurp-old-validation.md#confirmed-fixes). The CLI
defaults to the number of unique parsed ground facts after unwrapping and
reports the effective value and its source. An override affects scoring only.
With support 5 and size 3, both settings give the same 19 patterns and
supports. The modular ISurp score for the pattern with support 593 changes
from 0.6913996627318719 at 59 to 0.6965430016863406 at 60.

### Inputs and options

Use a UTF-8 file of ground triplets with a single predicate. Raw facts such
as `(Inheritance Abe human)` and wrappers such as
`(FACT (Inheritance Abe human))` are accepted. Nested terms, multiline
expressions, single-line quoted strings and semicolon comments are supported.
As in MORK, a semicolon starts a comment only at the start of a token.
The CLI snapshots unique raw atoms. The integrated miner creates the
`FACT` wrappers it needs while expansion matches the raw atoms.

Use a separate dataset for each predicate. Variables, indexed `(var ...)`
terms, empty terms, executable cases, configuration facts and other arities
are rejected. Atoms must fit MORK's 63-byte symbol limit.

Raw facts share an atomspace with the miner. Choose a fresh root predicate
such as `Inheritance` or `P`. The CLI reserves `db-fact`, `mm2-cli-complete`
and symbols used in the loaded modules' expressions, including names passed
to helpers as arguments. This conservative check depends on the selected mode.
For example, `partition` and `isurp-pattern` would corrupt modular ISurp
scores. Rename the root in the dataset and pass the same name to `--predicate`.

| Argument | Meaning |
| --- | --- |
| `--dataset`, `--output` | Required paths relative to the caller or absolute. Use an existing output directory and a `.json` extension (case-insensitive) for both new and existing reports. |
| `--min-support` | Required positive integer match count. Conjunction support can exceed the database size. |
| `--max-size` | Required **exact** final clause count. Smaller frequent patterns remain internal. |
| `--mode` | Required. Use `none` for frequency only, `isurp-old` for legacy ISurp, `isurp` for modular ISurp or `jsd` for Jensen–Shannon divergence. |
| `--predicate` or `--root-predicate` | Root relation, default `Inheritance`. The CLI supplies both variables. |
| `--support-mode` | `cached` (default) or `uncached`. |
| `--normalization` | `TRUE` (default) or `FALSE`. Applies to the two ISurp modes. |
| `--db-size` | Optional positive scoring population override. |
| `--steps` | Positive MORK step limit, default `100000`. Includes the final completion check. |

The legacy interval rule requires size 3. For modular ISurp and JSD the CLI
accepts sizes 2–5. Six distinct clauses would produce 202 nontrivial
partitions, beyond MORK's 63-element tuple limit. Frequency-only output can
encode up to 62 clauses plus the comma. These bounds concern representation.
Search cost and numeric limits can make smaller requests impractical.

Modular ISurp and JSD compute powers of the scoring population using signed
64-bit integers. For `k` clauses, the CLI requires
`DB-SIZE ** max(k, (k - 1) * w) < 2**63` for both inferred and explicit
populations. Here `w` is the largest number of argument leaves in any fact,
excluding operators and counting a nullary term as one leaf. The first
exponent covers pattern and block sizes. Each clause after the first can
repeat at most `w` variables in the equality correction.

For example, `(P (f a b c) x)` has four leaves. At size 3 the exponent
can reach 8, so 234 is safe and 235 is too large. Flat triplets at size 3
allow larger populations. This check can reject a run even when its eventual
patterns would use fewer shared variables.

### JSON reports and exit codes

Each invocation starts a fresh MORK process. After result collection at
`s940`, a temporary `s999` rule counts materialized input facts. The CLI
checks that count, pending execution and the indexed identity and support
of every final conjunction. MORK can exit successfully with a partial dump.
Use the report status to determine completion, since a complete run can
also report exactly the configured step limit.
Temporary files are cleaned up and the report is replaced atomically.
An existing regular `.json` output can be replaced even on execution failure.

| Exit | Status | Meaning |
| --- | --- | --- |
| 0 | `success` | Complete run, possibly with zero patterns |
| 1 | `failed` | Runner failure, missing dependency or malformed results |
| 2 | Usage or file error | Diagnostic on stderr, no new report |
| 3 | `incomplete` | Check the error, step budget and extended MORK build |

Failed and incomplete reports contain errors and an empty pattern list.
Patterns are sorted, and MeTTa expressions and indexed IDs are preserved as
strings. Frequency-only records omit `pattern_id` and `score`. The step
count is null when the runner does not report it.

Example report excerpt using `--db-size 60`. One expected record from
[`freq-isurp-test.metta`](src/miner/tests/freq-isurp-test.metta) is shown.

```json
{
  "config": {
    "dataset": "data/ugly-sodaDrinker.metta",
    "db_size": 60,
    "db_size_source": "override",
    "max_size": 3,
    "min_support": 5,
    "mode": "isurp",
    "normalization": "TRUE",
    "predicate": "Inheritance",
    "steps": 100000,
    "support_mode": "cached"
  },
  "errors": [],
  "patterns": [
    {
      "pattern": "(, (Inheritance $a man) (Inheritance $a ugly) (Inheritance $a sodaDrinker))",
      "pattern_id": "((Inheritance (var 0) man) (Inheritance (var 0) ugly) (Inheritance (var 0) sodaDrinker))",
      "score": 0.8333333333333334,
      "support": 5
    }
  ],
  "runtime": {
    "exit_code": 0,
    "input_facts": 59,
    "reported_steps": 2532
  },
  "status": "success"
}
```

## Running Tests

Run CLI tests from the repository root. The real-runtime tests skip when
the MORK executable cannot be located. The remaining tests use Python and
the existing Bash runner with a stand-in executable.

```sh
python3 -B -m unittest discover -s tests -v
```

Run all test cases:

```sh
scripts/run-tests.sh
```

Run one test case:

```sh
scripts/run-tests.sh src/freq/tests/components/conjunction-expansion-test.metta
```

Use `MORK_BIN` when `mork` is not on `PATH`:

```sh
MORK_BIN=/path/to/mork scripts/run-tests.sh
```

Test files keep runner metadata in MM2 comments:

```metta
;; TEST-AUX data/ugly-sodaDrinker.metta
;; TEST-AUX src/surp/isurp-old.metta

(EXPECTED-RESULT test-id (...))
```

See `docs/testing.md` for the full test guide.

## Standalone Conjunction Expansion

The standalone expander accepts triplet seed patterns plus two configuration
facts:

```metta
(INPUT MIN-SUPPORT 2)
(INPUT MAX-SIZE 3)
(INPUT SUPPORT-MODE cached)
(pattern 0 (Inheritance $x human))
```

`SUPPORT-MODE` is required by pipelines that count support through the shared
gate. Use `cached` for normal operation or `uncached` to benchmark the same
pipeline while forcing every support request to query the database.

`src/freq/components/conjunction-expansion-triplet.metta` is independent of
`src/freq/components/candidate-patterns.metta`. Load
`src/common-utils/utils.metta` alongside it.
Its public result is:

```metta
(expanded-conjunct size indexed-candidate support)
```

The miner publishes `expanded-conjunct` only at `INPUT MAX-SIZE`; smaller
frequent conjunctions are retained internally for further expansion.

`src/freq/components/candidate-patterns.metta` contains variable extraction,
positional lookup, valuation, shallow abstraction, specialization, support
filtering, and the one-generation frequent-candidate driver.
See `docs/conjunction-expansion-walkthrough.md` for the expansion algorithm.

## Integrated Frequent Pattern Miner

Load the frequent miner, iterative miner, common utilities, conjunction
expansion, and integrated entry-point files into the same atomspace. Then issue:

```metta
(run-frequent-pattern-miner iter-smoke (Inheritance $a $b))
```

Specialize and run the public callable:

```metta
(exec (freq f001 call-frequent-pattern-miner)
  (, (run-frequent-pattern-miner iter-smoke (Inheritance $a $b))
     (DEF frequent-pattern-miner-fn $miner-p $miner-t))
  (O (+ (exec (freq f002 run-frequent-pattern-miner)
       $miner-p $miner-t))))
```

The orchestrator runs the iterative miner first and invokes conjunction
expansion at priority `999`, after candidate generation and cleanup. The
handoff uses this stable contract:

```metta
(iterative-candidate-pattern
  iter-smoke
  (Inheritance $a $b)
  (Inheritance (var 0) sodaDrinker)
  10)
```

Conjunction expansion uses the indexed candidate as a base and reuses `10` as
its singleton support. Support is counted normally for newly constructed
conjunctions. Source and dependency files remain caller-owned; tests load them
through `TEST-AUX` rather than imports inside the components.

The current private `ce-*` working state is not run-scoped, so invoke one
integrated run at a time in an atomspace.
