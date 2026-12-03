import measured


def test_first() -> None:
    summary = measured.summarize([2, 3, 5])

    assert summary["total"] == 10
