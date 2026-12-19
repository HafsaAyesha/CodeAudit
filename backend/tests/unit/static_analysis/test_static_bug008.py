"""CA-BUG-008: the ast definite-assignment check for function locals.

Pylint (E0601, E0606) reports names used before assignment along straight-line code and
simple `if` branches. The ast check adds `+=` on an unbound name, `match` cases, loops and
try/except/finally paths. Each positive below is a path where the name can be unbound; each
negative is a look-alike where every path assigns it.
"""

import ast
import textwrap

import pytest

from app.business.rules.catalogue import RULES_BY_ID
from app.business.services.analysis.analysers import _ast_checks, _definite

RULE = "CA-BUG-008"


def reported(code: str) -> list[tuple[int, str]]:
    tree = ast.parse(textwrap.dedent(code))
    return [(h.node.lineno, h.message) for h in _ast_checks.check(tree) if h.rule_id == RULE]


def lines(code: str) -> list[int]:
    return [line for line, _ in reported(code)]


POSITIVES = {
    "augmented assignment of an unbound name": (
        """
        def total(items):
            for item in items:
                count += item
            return count
        """,
        [4],
    ),
    "augmented assignment with no loop": (
        """
        def bump():
            hits += 1
            return hits
        """,
        [3],
    ),
    "name assigned in only some match cases": (
        """
        def label(code):
            match code:
                case 1:
                    text = "one"
                case 2:
                    text = "two"
            return text
        """,
        [8],
    ),
    "match with a guard on the catch-all": (
        """
        def label(code, strict):
            match code:
                case 1:
                    text = "one"
                case _ if strict:
                    text = "other"
            return text
        """,
        [8],
    ),
    "assigned only inside a while body": (
        """
        def last(n):
            while n > 0:
                seen = n
                n -= 1
            return seen
        """,
        [6],
    ),
    "assigned only inside a for body": (
        """
        def first_even(values):
            for v in values:
                if v % 2 == 0:
                    found = v
                    break
            return found
        """,
        [7],
    ),
    "read earlier in the loop body than it is assigned": (
        """
        def pairs(values):
            for v in values:
                print(previous, v)
                previous = v
        """,
        [4],
    ),
    "assigned in try, read in finally": (
        """
        def read(path):
            try:
                handle = open(path)
                return handle.read()
            finally:
                handle.close()
        """,
        [7],
    ),
    "assigned in try, read after a handler that does not exit": (
        """
        def parse(text):
            try:
                number = int(text)
            except ValueError:
                print("not a number")
            return number
        """,
        [7],
    ),
    "assigned in try, read in the handler": (
        """
        def load(path):
            try:
                data = fetch(path)
                check(data)
            except ValueError:
                log(data)
                raise
        """,
        [7],
    ),
    "deleted, then read": (
        """
        def drop(x):
            value = x
            del value
            return value
        """,
        [5],
    ),
    "assigned in only one branch of an if inside a with": (
        """
        def first_line(path, wanted):
            with open(path) as fh:
                if wanted:
                    line = fh.readline()
            return line
        """,
        [6],
    ),
    "async function": (
        """
        async def fetch_all(client, urls):
            for url in urls:
                body = await client.get(url)
            return body
        """,
        [5],
    ),
    "method in a class": (
        """
        class Counter:
            def total(self, items):
                for item in items:
                    count += item
                return count
        """,
        [5],
    ),
}


@pytest.mark.parametrize("name", sorted(POSITIVES))
def test_positive_is_reported_once_on_the_read(name):
    code, expected = POSITIVES[name]
    assert lines(code) == expected


NEGATIVES = {
    "initialised before the loop": """
        def total(items):
            count = 0
            for item in items:
                count += item
            return count
        """,
    "match with a catch-all case": """
        def label(code):
            match code:
                case 1:
                    text = "one"
                case _:
                    text = "other"
            return text
        """,
    "match with a capture pattern that always matches": """
        def label(code):
            match code:
                case 1:
                    text = "one"
                case other:
                    text = str(other)
            return text
        """,
    "match on members of one enum": """
        def label(colour):
            match colour:
                case Colour.RED:
                    text = "red"
                case Colour.BLUE:
                    text = "blue"
            return text
        """,
    "every match case returns or assigns": """
        def label(code):
            match code:
                case 1:
                    text = "one"
                case _:
                    return None
            return text
        """,
    "if and else both assign": """
        def pick(flag):
            if flag:
                value = 1
            else:
                value = 2
            return value
        """,
    "handler re-raises": """
        def parse(text):
            try:
                number = int(text)
            except ValueError:
                raise
            return number
        """,
    "handler returns": """
        def parse(text):
            try:
                number = int(text)
            except ValueError:
                return None
            return number
        """,
    "handler assigns a default": """
        def parse(text):
            try:
                number = int(text)
            except ValueError:
                number = 0
            finally:
                print("done")
            return number
        """,
    "handler calls sys.exit": """
        import sys

        def parse(text):
            try:
                number = int(text)
            except ValueError:
                sys.exit(1)
            return number
        """,
    "handler calls a helper of the file that always raises": """
        def fail_with(message):
            if message:
                raise ValueError(message)
            raise ValueError("failed")

        def parse(text):
            try:
                number = int(text)
            except ValueError:
                fail_with("bad")
            return number
        """,
    "handler calls a NoReturn helper": """
        from typing import NoReturn

        def stop() -> NoReturn:
            log("stopping")
            terminate()

        def parse(text):
            try:
                number = int(text)
            except ValueError:
                stop()
            return number
        """,
    "handler calls pytest.fail": """
        import pytest

        def test_parse():
            try:
                number = int("4")
            except ValueError:
                pytest.fail("not a number")
            assert number == 4
        """,
    "read in the else of the try": """
        def parse(text):
            try:
                number = int(text)
            except ValueError:
                print("bad")
            else:
                print(number)
        """,
    "assigned before the try, read in finally": """
        def read(path):
            handle = open(path)
            try:
                return handle.read()
            finally:
                handle.close()
        """,
    "while True left only by break": """
        def poll(source):
            while True:
                item = source.get()
                if item:
                    break
            return item
        """,
    "for over range of a positive constant": """
        def retry(call):
            for _ in range(3):
                result = call()
            return result
        """,
    "for over a non-empty literal": """
        def last():
            for name in ("a", "b"):
                chosen = name
            return chosen
        """,
    "for loop target read after the loop": """
        def last(values):
            for v in values:
                pass
            return v
        """,
    "for-else that assigns": """
        def find(values):
            for v in values:
                if v:
                    found = v
                    break
            else:
                found = None
            return found
        """,
    "same condition tested twice": """
        def render(fmt, data):
            if fmt == "json":
                payload = data
            else:
                body = str(data)
            if fmt == "json":
                return payload
            return body
        """,
    "global name": """
        def bump():
            global hits
            hits += 1
        """,
    "nonlocal name": """
        def outer():
            n = 0
            def bump():
                nonlocal n
                n += 1
            return bump
        """,
    "closure reads a name assigned later": """
        def make():
            def read():
                return value
            value = 1
            return read
        """,
    "module-level name": """
        LIMIT = 3

        def check(n):
            return n < LIMIT
        """,
    "parameter": """
        def double(n):
            n += n
            return n
        """,
    "walrus in a condition": """
        def find(text):
            if (pos := text.find("a")) > 0:
                return pos
            return pos
        """,
    "walrus inside a comprehension": """
        def big(values):
            return [y for v in values if (y := v * 2) > 3 and y < 10]
        """,
    "comprehension targets": """
        def flat(rows):
            return [cell for row in rows for cell in row]
        """,
    "with target": """
        def read(path):
            with open(path) as fh:
                text = fh.read()
            return text
        """,
    "import inside try with a fallback": """
        def loader():
            try:
                import json
            except ImportError:
                json = None
            return json
        """,
    "exception name read inside its handler": """
        def safe(call):
            try:
                return call()
            except ValueError as err:
                return str(err)
        """,
}


@pytest.mark.parametrize("name", sorted(NEGATIVES))
def test_negative_look_alike_is_not_reported(name):
    assert reported(NEGATIVES[name]) == []


def test_message_names_the_variable_and_the_kind_of_use():
    ((line, message),) = reported(POSITIVES["augmented assignment with no loop"][0])
    assert message == (
        "'hits' is updated with an augmented assignment before it is assigned on every "
        "path to this line."
    )
    ((line, message),) = reported(POSITIVES["assigned only inside a while body"][0])
    assert message == "'seen' is read before it is assigned on every path to this line."


def test_one_finding_per_name_per_function():
    code = """
        def f(items):
            for item in items:
                count += item
            print(count)
            return count
        """
    assert lines(code) == [4]


def test_each_function_is_checked_on_its_own():
    code = """
        def a(flag):
            if flag:
                x = 1
            return x

        def b(flag):
            if flag:
                x = 1
            return x
        """
    assert lines(code) == [5, 10]


def test_no_return_functions_lists_only_helpers_that_never_return():
    tree = ast.parse(
        textwrap.dedent(
            """
            from typing import NoReturn

            def boom():
                raise ValueError()

            def boom_either(flag):
                if flag:
                    raise ValueError()
                else:
                    raise TypeError()

            def boom_through():
                boom()

            def annotated() -> NoReturn:
                run()

            def sometimes(flag):
                if flag:
                    raise ValueError()

            def returns():
                return 1

            def gen():
                yield 1
                raise StopIteration
            """
        )
    )
    assert _definite.no_return_functions(tree) == {
        "boom",
        "boom_either",
        "boom_through",
        "annotated",
    }


def test_module_level_and_class_body_code_is_left_to_pylint():
    code = """
        if flag:
            value = 1
        print(value)

        class C:
            if flag:
                attr = 1
            print(attr)
        """
    assert reported(code) == []


def test_catalogue_describes_the_ast_check():
    rule = RULES_BY_ID[RULE]
    assert rule.analyser == "STATIC"
    assert rule.severity == "HIGH"
