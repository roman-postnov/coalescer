from __future__ import annotations

from collections.abc import Callable, Hashable
from typing import Any

from coalescer import build_key, default_key_builder


def sample(a: int, b: int = 2) -> None:
    return None


class Named:
    def __init__(self, module: str, qualname: str) -> None:
        self.__module__ = module
        self.__qualname__ = qualname

    def __call__(self) -> None:
        return None


def test_the_key_keeps_the_call_without_stringifying_it() -> None:
    assert default_key_builder(sample, 1, b=3) == ("tests.test_keys", "sample", (1,), (("b", 3),))


def test_an_unhashable_argument_falls_back_to_a_string() -> None:
    assert default_key_builder(sample, [1, 2]) == "tests.test_keys:sample.([1, 2],).[]"


def test_equal_arguments_share_a_key_even_without_a_repr() -> None:
    class Token:
        def __init__(self, value: str) -> None:
            self.value = value

        def __hash__(self) -> int:
            return hash(self.value)

        def __eq__(self, other: object) -> bool:
            return isinstance(other, Token) and self.value == other.value

    first, second = Token("t"), Token("t")

    assert default_key_builder(sample, first) == default_key_builder(sample, second)


def test_module_and_qualname_cannot_run_together_in_the_fallback() -> None:
    assert default_key_builder(Named("a.b", "c"), x=[]) != default_key_builder(Named("a", "b.c"), x=[])


def test_a_repr_with_parentheses_cannot_swallow_the_arguments() -> None:
    assert default_key_builder(Named("m", "f(1,)"), x=[]) != default_key_builder(Named("m", "f"), 1, x=[])


def test_equal_calls_produce_equal_keys() -> None:
    assert default_key_builder(sample, 1, b=3) == default_key_builder(sample, 1, b=3)


def test_keyword_order_does_not_matter() -> None:
    assert default_key_builder(sample, a=1, b=2) == default_key_builder(sample, b=2, a=1)


def test_different_functions_never_share_a_key() -> None:
    def other(a: int) -> None:
        return None

    assert default_key_builder(sample, 1) != default_key_builder(other, 1)


def test_fixed_key_wins_over_everything() -> None:
    assert build_key(sample, (1,), {"b": 3}, key="fixed") == "fixed"


def test_custom_builder_receives_the_function_then_the_call() -> None:
    seen: list[tuple[Any, tuple[Any, ...], dict[str, Any]]] = []

    def builder(func: Callable[..., Any], /, *args: Any, **kwargs: Any) -> Hashable:
        seen.append((func, args, kwargs))
        return "custom"

    assert build_key(sample, (1,), {"b": 3}, key_builder=builder) == "custom"
    assert seen == [(sample, (1,), {"b": 3})]


def test_noself_drops_the_first_argument() -> None:
    first, second = object(), object()

    assert build_key(sample, (first, 1), {}, noself=True) == build_key(sample, (second, 1), {}, noself=True)


def test_self_is_part_of_the_key_by_default() -> None:
    first, second = object(), object()

    assert build_key(sample, (first, 1), {}) != build_key(sample, (second, 1), {})


def test_noself_leaves_custom_builders_alone() -> None:

    def builder(_func: Callable[..., Any], /, *args: Any, **_kwargs: Any) -> Hashable:
        return str(len(args))

    assert build_key(sample, (1, 2), {}, key_builder=builder, noself=True) == "2"
