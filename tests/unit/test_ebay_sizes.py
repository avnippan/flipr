from app.services.ebay_sizes import DEFAULT_ALLOWED, map_size


def test_letter_sizes_pass_through_in_any_case():
    assert map_size("m") == "M"
    assert map_size(" XL ") == "XL"


def test_spelled_out_sizes_become_letter_codes():
    assert map_size("Large") == "L"
    assert map_size("X-Large") == "XL"
    assert map_size("extra small") == "XS"
    assert map_size("Size Medium") == "M"


def test_double_and_triple_x_sizes_use_the_2xl_3xl_style():
    assert map_size("XXL") == "2XL"
    assert map_size("2X") == "2XL"
    assert map_size("XXX-Large") == "3XL"


def test_result_uses_ebays_own_spelling_from_the_allowed_list():
    # If a category lists "XXL" instead of "2XL", we must send exactly that.
    assert map_size("2XL", allowed=["S", "M", "L", "XL", "XXL"]) == "XXL"
    assert map_size("XXL", allowed=["S", "2XL"]) == "2XL"
    assert map_size("l", allowed=["Small", "Medium", "Large"]) == "Large"


def test_numeric_sizes_match_only_if_the_category_lists_them():
    assert map_size("34x32", allowed=["32x32", "34x32"]) == "34x32"
    assert map_size("10.5", allowed=["10", "10.5"]) == "10.5"
    assert map_size("34x32") is None  # not in the default letter list


def test_unclear_sizes_return_none_so_the_user_is_asked():
    for raw in ("See measurements in photos", "M/L", "S to M", "", None):
        assert map_size(raw) is None


def test_size_not_allowed_in_category_returns_none():
    assert map_size("XL", allowed=["S", "M", "L"]) is None
    assert map_size("XL", allowed=[]) is None


def test_every_default_value_maps_to_itself():
    for value in DEFAULT_ALLOWED:
        assert map_size(value) == value


def test_one_size_items_match_only_where_the_category_allows_it():
    # hats, scarves and belts use "One Size"; tops and pants do not
    assert map_size("OSFA", allowed=["One Size"]) == "One Size"
    assert map_size("one size fits all", allowed=["S", "M", "One Size"]) == "One Size"
    assert map_size("O/S", allowed=["One Size"]) == "One Size"
    assert map_size("One Size") is None  # not in the default letter list
