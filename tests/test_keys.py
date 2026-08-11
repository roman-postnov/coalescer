from __future__ import annotations

from collections import OrderedDict, defaultdict, namedtuple
from collections.abc import Callable, Hashable
from dataclasses import dataclass
from typing import Any

import pytest

from coalescer import build_key, default_key_builder

Point = namedtuple("Point", "x y")


def sample(a: int, b: int = 2) -> None:
    return None


def test_the_key_keeps_the_call_without_stringifying_it() -> None:
    assert default_key_builder(sample, 1, b=3) == (sample, (1,), (("b", 3),))


def test_functions_that_share_a_name_do_not_share_a_key() -> None:
    def make() -> Callable[[], None]:
        def load() -> None:
            return None

        return load

    assert default_key_builder(make()) != default_key_builder(make())


def test_equal_containers_share_a_key() -> None:
    assert default_key_builder(sample, [1, 2], ids={"a"}) == default_key_builder(sample, [1, 2], ids={"a"})


def test_different_containers_do_not_share_a_key() -> None:
    assert default_key_builder(sample, [1, 2]) != default_key_builder(sample, [2, 1])


def test_a_list_is_not_the_tuple_of_the_same_items() -> None:
    assert default_key_builder(sample, [1, 2], x=[]) != default_key_builder(sample, (1, 2), x=[])


def test_a_mapping_is_keyed_by_its_pairs_not_its_order() -> None:
    assert default_key_builder(sample, {"a": 1, "b": 2}) == default_key_builder(sample, {"b": 2, "a": 1})


def test_container_subclasses_are_keyed_like_what_they_subclass() -> None:
    counts: defaultdict[str, int] = defaultdict(int)
    counts["a"] = 1

    assert default_key_builder(sample, counts) == default_key_builder(sample, counts.copy())
    assert default_key_builder(sample, Point(1, [2])) == default_key_builder(sample, Point(1, [2]))


def test_a_mapping_does_not_share_a_key_with_the_dict_it_subclasses() -> None:
    counts: defaultdict[str, int] = defaultdict(int)
    counts["a"] = 1

    assert default_key_builder(sample, counts) != default_key_builder(sample, {"a": 1})


def test_a_mapping_that_compares_by_order_is_keyed_by_order() -> None:
    first = OrderedDict([("a", 1), ("b", [2])])
    second = OrderedDict([("b", [2]), ("a", 1)])

    assert first != second
    assert default_key_builder(sample, first) != default_key_builder(sample, second)


def test_containers_are_keyed_all_the_way_down() -> None:
    assert default_key_builder(sample, [{"a": [1]}]) == default_key_builder(sample, [{"a": [1]}])
    assert default_key_builder(sample, [{"a": [1]}]) != default_key_builder(sample, [{"a": [2]}])


def test_an_unkeyable_argument_says_what_to_do_about_it() -> None:
    @dataclass
    class Service:
        value: str

    with pytest.raises(TypeError, match="key_builder"):
        default_key_builder(sample, Service("first"))


def test_an_argument_that_contains_itself_is_refused() -> None:
    looping: list[Any] = []
    looping.append(looping)

    with pytest.raises(TypeError, match="key_builder"):
        default_key_builder(sample, looping)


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


def test_noself_rescues_an_unkeyable_instance() -> None:
    @dataclass
    class Service:
        value: str

    first = build_key(sample, (Service("a"), 1), {}, noself=True)

    assert first == build_key(sample, (Service("b"), 1), {}, noself=True)


def test_noself_leaves_custom_builders_alone() -> None:

    def builder(_func: Callable[..., Any], /, *args: Any, **_kwargs: Any) -> Hashable:
        return str(len(args))

    assert build_key(sample, (1, 2), {}, key_builder=builder, noself=True) == "2"
