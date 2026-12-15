def add(a, b):
    return a + b


def sub(a, b):
    """New, untested."""
    return a - b


def clamp(x, lo=0, hi=10):
    if x < lo:
        return lo
    if x > hi:
        return hi
    return x


def greet(name):
    return "Hello, " + name + "!"


class Account:
    def __init__(self, balance=0):
        self.balance = balance

    def deposit(self, amount):
        if amount <= 0:
            raise ValueError("bad")
        self.balance += amount
        return self.balance
