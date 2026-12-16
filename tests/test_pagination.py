from datasentinel.config.models import PaginationConfig
from datasentinel.connectors.pagination import PageRequest, make_paginator

URL = "http://api.test/products"


def test_none_single_request():
    p = make_paginator(PaginationConfig(type="none"))
    first = p.first(URL)
    assert first == PageRequest(URL)
    assert p.next(first, [], [{}] * 100) is None


def test_page_number():
    p = make_paginator(PaginationConfig(type="page", page_size=2, start_page=1))
    first = p.first(URL)
    assert first.params == {"page": 1, "page_size": 2}
    second = p.next(first, {}, [{}, {}])
    assert second.params == {"page": 2, "page_size": 2}
    assert p.next(second, {}, [{}]) is None  # short page ends it
    assert p.next(second, {}, []) is None


def test_page_number_custom_params():
    p = make_paginator(PaginationConfig(type="page", page_param="p", page_size_param="n",
                                        page_size=10, start_page=0))
    assert p.first(URL).params == {"p": 0, "n": 10}


def test_offset_advances_by_items_received():
    p = make_paginator(PaginationConfig(type="offset", page_size=3))
    first = p.first(URL)
    assert first.params == {"offset": 0, "limit": 3}
    second = p.next(first, {}, [{}, {}, {}])
    assert second.params == {"offset": 3, "limit": 3}
    assert p.next(second, {}, [{}, {}]) is None


def test_next_link_absolute_relative_and_end():
    p = make_paginator(PaginationConfig(type="next_link", page_size_param="limit", page_size=4))
    first = p.first(URL)
    assert first.params == {"limit": 4}

    absolute = p.next(first, {"links": {"next": "http://api.test/products?offset=4"}}, [])
    assert absolute == PageRequest("http://api.test/products?offset=4")

    relative = p.next(first, {"links": {"next": "/products?offset=8"}}, [])
    assert relative.url == "http://api.test/products?offset=8"

    assert p.next(first, {"links": {"next": None}}, []) is None
    assert p.next(first, {}, []) is None


def test_next_link_custom_path():
    p = make_paginator(PaginationConfig(type="next_link", next_link_path="paging.next_url"))
    nxt = p.next(p.first(URL), {"paging": {"next_url": "/products?c=abc"}}, [])
    assert nxt.url == "http://api.test/products?c=abc"
