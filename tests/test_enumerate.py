from redtag.model.rules import Bounds
from redtag.search.enumerate import basket_key, count_baskets, enumerate_baskets


def test_single_sku_bounds():
    out = list(enumerate_baskets(["body-lotion"], Bounds(max_units_per_sku=6, max_total_units=20)))
    assert out == [{"body-lotion": q} for q in range(1, 7)]


def test_two_skus_respects_total_cap_and_is_deterministic():
    b = Bounds(max_units_per_sku=3, max_total_units=4)
    a = list(enumerate_baskets(["b", "a"], b))
    assert a == list(enumerate_baskets(["a", "b"], b))
    assert all(sum(x.values()) <= 4 and all(q <= 3 for q in x.values()) for x in a)
    assert count_baskets(["a", "b"], b) == 4 * 4 - 1 - 3  # minus empty, minus totals 5 and 6 (3+2,2+3,3+3)
    assert [sum(x.values()) for x in a] == sorted(sum(x.values()) for x in a)
    assert a[0] == {"b": 1} and a[1] == {"a": 1}


def test_basket_key():
    assert basket_key({"b": 2, "a": 1, "c": 0}) == "ax1,bx2"
