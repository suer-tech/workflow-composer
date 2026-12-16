"""Local comparison-only mutation profile for a single Python module and unittest."""
import ast
import json
from pathlib import Path
import subprocess
import sys
import tempfile


OPERATORS = {ast.Lt: "<", ast.LtE: "<=", ast.Gt: ">", ast.GtE: ">=", ast.Eq: "==", ast.NotEq: "!="}


def sources(root):
    modules = list(root.glob("*.py"))
    tests = root / "tests"
    if len(modules) != 1 or not tests.is_dir() or not modules[0].stem.isidentifier():
        raise ValueError("Нужны один модуль Python в корне и каталог tests с unittest.")
    if tests.resolve() != tests or any((root / p).is_dir() for p in ("src", "lib")):
        raise ValueError("Этот профиль рассчитан на один модуль Python.")
    files = list(tests.glob("*.py"))
    if not any(f.name.startswith("test") for f in files) or any(p.is_dir() and p.name != "__pycache__"
                                                                for p in tests.iterdir()):
        raise ValueError("Нужны тесты test*.py непосредственно в tests.")
    if any(not f.is_file() or f.resolve() != f or f.stat().st_size > 1024 * 1024 for f in modules + files):
        raise ValueError("Недоступный, слишком большой или связанный файл.")
    return modules[0], files


def variants(source):
    lines = source.splitlines(keepends=True)
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Compare) or len(node.ops) != 1 or type(node.ops[0]) not in OPERATORS:
            continue
        left, right = node.left, node.comparators[0]
        if left.end_lineno != right.lineno:
            raise ValueError("Многострочное сравнение требует другого измерителя.")
        line = lines[right.lineno-1]
        start = sum(map(len, lines[:right.lineno-1])) + left.end_col_offset
        gap = line[left.end_col_offset:right.col_offset]
        original = OPERATORS[type(node.ops[0])]
        if gap.count(original.encode()) != 1:
            raise ValueError("Не удалось однозначно определить оператор сравнения.")
        column = left.end_col_offset + gap.index(original.encode()) + 1
        start += gap.index(original.encode())
        for op in OPERATORS.values():
            if op != original:
                yield f"{right.lineno}:{column} {original} → {op}", source[:start]+op.encode()+source[start+len(original):]


def suite(module):
    import unittest
    sys.path.insert(0, str(Path.cwd()))
    tests = unittest.defaultTestLoader.discover("tests")
    result = unittest.TestResult()
    tests.run(result)
    loaded = getattr(sys.modules.get(module), "__file__", None)
    if not loaded or Path(loaded).resolve() != Path.cwd() / (module + ".py"):
        raise ValueError("Тесты не импортировали проверяемый модуль.")
    if not result.testsRun or result.errors or result.skipped or result.expectedFailures or result.unexpectedSuccesses:
        raise ValueError("Есть ошибки или пропуски в тестах. Измерение недостоверно.")
    print(json.dumps([result.testsRun, len(result.failures)]))


def measure(root):
    module, files = sources(root)
    source = module.read_bytes()
    tests = [(f.name, f.read_bytes()) for f in files]

    def run(code):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder/module.name).write_bytes(code)
            (folder/"tests").mkdir()
            for name, data in tests:
                (folder/"tests"/name).write_bytes(data)
            result = subprocess.run([sys.executable, "-I", "-B", str(Path(__file__).resolve()), "--suite", module.stem],
                                    cwd=folder, capture_output=True, timeout=15)
            if result.returncode or not result.stdout.strip():
                raise ValueError("Не удалось выполнить unittest на временной копии. Проверьте импорты и ошибки тестов.")
            return json.loads(result.stdout.splitlines()[-1])

    count, failures = run(source)
    if failures:
        raise ValueError("Исходные тесты должны проходить до запуска мутаций.")
    killed, survived = [], []
    for label, code in variants(source):
        if len(killed) + len(survived) >= 30:
            raise ValueError("Больше 30 вариантов. Выберите измеритель для большого проекта.")
        executed, failures = run(code)
        if executed != count:
            raise ValueError("Изменилось число выполненных тестов.")
        (killed if failures else survived).append(label)
    if not killed and not survived:
        raise ValueError("В модуле нет подходящих одиночных сравнений.")
    return dict(profile="python-comparisons", module=module.name, tests=count, killed_cases=killed,
                surviving_cases=survived, metrics=dict(mutants_killed=len(killed), mutants_survived=len(survived)))


if __name__ == "__main__":
    try:
        if sys.argv[1:2] == ["--suite"]:
            suite(sys.argv[2])
        else:
            print(json.dumps(measure(Path.cwd()), ensure_ascii=True))
    except (ValueError, SyntaxError, OSError, subprocess.TimeoutExpired) as exc:
        sys.exit(str(exc))
