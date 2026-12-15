from calc.ops import Account, add, clamp


def test_add():
    assert add(2, 3) == 5


def test_clamp():
    assert clamp(-5) == 0
    assert clamp(5) == 5


def test_deposit():
    assert Account().deposit(5) == 5
