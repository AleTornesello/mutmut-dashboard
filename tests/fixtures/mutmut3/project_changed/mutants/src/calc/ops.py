from mutmut.mutation.trampoline import wrap_in_trampoline as _mutmut_mutated, MutantDict


from mutmut.mutation.trampoline import get_class_attribute as _mutmut_get_class_attribute
mutants_x_add__mutmut: MutantDict = {}  # type: ignore # mutmut generated
@_mutmut_mutated(mutants_x_add__mutmut)
def add(a, b):
    return a + b
def x_add__mutmut_orig(a, b):
    return a + b
def x_add__mutmut_1(a, b):
    return a - b

mutants_x_add__mutmut['_mutmut_orig'] = x_add__mutmut_orig # type: ignore # mutmut generated
mutants_x_add__mutmut['x_add__mutmut_1'] = x_add__mutmut_1 # type: ignore # mutmut generated
mutants_x_sub__mutmut: MutantDict = {}  # type: ignore # mutmut generated


@_mutmut_mutated(mutants_x_sub__mutmut)
def sub(a, b):
    """New, untested."""
    return a - b


def x_sub__mutmut_orig(a, b):
    """New, untested."""
    return a - b


def x_sub__mutmut_1(a, b):
    """New, untested."""
    return a + b

mutants_x_sub__mutmut['_mutmut_orig'] = x_sub__mutmut_orig # type: ignore # mutmut generated
mutants_x_sub__mutmut['x_sub__mutmut_1'] = x_sub__mutmut_1 # type: ignore # mutmut generated
mutants_x_clamp__mutmut: MutantDict = {}  # type: ignore # mutmut generated


@_mutmut_mutated(mutants_x_clamp__mutmut)
def clamp(x, lo=0, hi=10):
    if x < lo:
        return lo
    if x > hi:
        return hi
    return x


def x_clamp__mutmut_orig(x, lo=0, hi=10):
    if x < lo:
        return lo
    if x > hi:
        return hi
    return x


def x_clamp__mutmut_1(x, lo=1, hi=10):
    if x < lo:
        return lo
    if x > hi:
        return hi
    return x


def x_clamp__mutmut_2(x, lo=0, hi=11):
    if x < lo:
        return lo
    if x > hi:
        return hi
    return x


def x_clamp__mutmut_3(x, lo=0, hi=10):
    if x <= lo:
        return lo
    if x > hi:
        return hi
    return x


def x_clamp__mutmut_4(x, lo=0, hi=10):
    if x < lo:
        return lo
    if x >= hi:
        return hi
    return x

mutants_x_clamp__mutmut['_mutmut_orig'] = x_clamp__mutmut_orig # type: ignore # mutmut generated
mutants_x_clamp__mutmut['x_clamp__mutmut_1'] = x_clamp__mutmut_1 # type: ignore # mutmut generated
mutants_x_clamp__mutmut['x_clamp__mutmut_2'] = x_clamp__mutmut_2 # type: ignore # mutmut generated
mutants_x_clamp__mutmut['x_clamp__mutmut_3'] = x_clamp__mutmut_3 # type: ignore # mutmut generated
mutants_x_clamp__mutmut['x_clamp__mutmut_4'] = x_clamp__mutmut_4 # type: ignore # mutmut generated
mutants_x_greet__mutmut: MutantDict = {}  # type: ignore # mutmut generated


@_mutmut_mutated(mutants_x_greet__mutmut)
def greet(name):
    return "Hello, " + name + "!"


def x_greet__mutmut_orig(name):
    return "Hello, " + name + "!"


def x_greet__mutmut_1(name):
    return "Hello, " + name - "!"


def x_greet__mutmut_2(name):
    return "Hello, " - name + "!"


def x_greet__mutmut_3(name):
    return "XXHello, XX" + name + "!"


def x_greet__mutmut_4(name):
    return "hello, " + name + "!"


def x_greet__mutmut_5(name):
    return "HELLO, " + name + "!"


def x_greet__mutmut_6(name):
    return "Hello, " + name + "XX!XX"

mutants_x_greet__mutmut['_mutmut_orig'] = x_greet__mutmut_orig # type: ignore # mutmut generated
mutants_x_greet__mutmut['x_greet__mutmut_1'] = x_greet__mutmut_1 # type: ignore # mutmut generated
mutants_x_greet__mutmut['x_greet__mutmut_2'] = x_greet__mutmut_2 # type: ignore # mutmut generated
mutants_x_greet__mutmut['x_greet__mutmut_3'] = x_greet__mutmut_3 # type: ignore # mutmut generated
mutants_x_greet__mutmut['x_greet__mutmut_4'] = x_greet__mutmut_4 # type: ignore # mutmut generated
mutants_x_greet__mutmut['x_greet__mutmut_5'] = x_greet__mutmut_5 # type: ignore # mutmut generated
mutants_x_greet__mutmut['x_greet__mutmut_6'] = x_greet__mutmut_6 # type: ignore # mutmut generated
mutants_xǁAccountǁ__init____mutmut: MutantDict = {}  # type: ignore # mutmut generated
mutants_xǁAccountǁdeposit__mutmut: MutantDict = {}  # type: ignore # mutmut generated


class Account:
    @_mutmut_mutated(mutants_xǁAccountǁ__init____mutmut)
    def __init__(self, balance=0):
        self.balance = balance
    def xǁAccountǁ__init____mutmut_orig(self, balance=0):
        self.balance = balance
    def xǁAccountǁ__init____mutmut_1(self, balance=1):
        self.balance = balance
    def xǁAccountǁ__init____mutmut_2(self, balance=0):
        self.balance = None

    @_mutmut_mutated(mutants_xǁAccountǁdeposit__mutmut)
    def deposit(self, amount):
        if amount <= 0:
            raise ValueError("bad")
        self.balance += amount
        return self.balance

    def xǁAccountǁdeposit__mutmut_orig(self, amount):
        if amount <= 0:
            raise ValueError("bad")
        self.balance += amount
        return self.balance

    def xǁAccountǁdeposit__mutmut_1(self, amount):
        if amount < 0:
            raise ValueError("bad")
        self.balance += amount
        return self.balance

    def xǁAccountǁdeposit__mutmut_2(self, amount):
        if amount <= 1:
            raise ValueError("bad")
        self.balance += amount
        return self.balance

    def xǁAccountǁdeposit__mutmut_3(self, amount):
        if amount <= 0:
            raise ValueError(None)
        self.balance += amount
        return self.balance

    def xǁAccountǁdeposit__mutmut_4(self, amount):
        if amount <= 0:
            raise ValueError("XXbadXX")
        self.balance += amount
        return self.balance

    def xǁAccountǁdeposit__mutmut_5(self, amount):
        if amount <= 0:
            raise ValueError("BAD")
        self.balance += amount
        return self.balance

    def xǁAccountǁdeposit__mutmut_6(self, amount):
        if amount <= 0:
            raise ValueError("bad")
        self.balance = amount
        return self.balance

    def xǁAccountǁdeposit__mutmut_7(self, amount):
        if amount <= 0:
            raise ValueError("bad")
        self.balance -= amount
        return self.balance

mutants_xǁAccountǁ__init____mutmut['_mutmut_orig'] = _mutmut_get_class_attribute(Account, 'xǁAccountǁ__init____mutmut_orig') # type: ignore # mutmut generated
mutants_xǁAccountǁ__init____mutmut['xǁAccountǁ__init____mutmut_1'] = _mutmut_get_class_attribute(Account, 'xǁAccountǁ__init____mutmut_1') # type: ignore # mutmut generated
mutants_xǁAccountǁ__init____mutmut['xǁAccountǁ__init____mutmut_2'] = _mutmut_get_class_attribute(Account, 'xǁAccountǁ__init____mutmut_2') # type: ignore # mutmut generated

mutants_xǁAccountǁdeposit__mutmut['_mutmut_orig'] = _mutmut_get_class_attribute(Account, 'xǁAccountǁdeposit__mutmut_orig') # type: ignore # mutmut generated
mutants_xǁAccountǁdeposit__mutmut['xǁAccountǁdeposit__mutmut_1'] = _mutmut_get_class_attribute(Account, 'xǁAccountǁdeposit__mutmut_1') # type: ignore # mutmut generated
mutants_xǁAccountǁdeposit__mutmut['xǁAccountǁdeposit__mutmut_2'] = _mutmut_get_class_attribute(Account, 'xǁAccountǁdeposit__mutmut_2') # type: ignore # mutmut generated
mutants_xǁAccountǁdeposit__mutmut['xǁAccountǁdeposit__mutmut_3'] = _mutmut_get_class_attribute(Account, 'xǁAccountǁdeposit__mutmut_3') # type: ignore # mutmut generated
mutants_xǁAccountǁdeposit__mutmut['xǁAccountǁdeposit__mutmut_4'] = _mutmut_get_class_attribute(Account, 'xǁAccountǁdeposit__mutmut_4') # type: ignore # mutmut generated
mutants_xǁAccountǁdeposit__mutmut['xǁAccountǁdeposit__mutmut_5'] = _mutmut_get_class_attribute(Account, 'xǁAccountǁdeposit__mutmut_5') # type: ignore # mutmut generated
mutants_xǁAccountǁdeposit__mutmut['xǁAccountǁdeposit__mutmut_6'] = _mutmut_get_class_attribute(Account, 'xǁAccountǁdeposit__mutmut_6') # type: ignore # mutmut generated
mutants_xǁAccountǁdeposit__mutmut['xǁAccountǁdeposit__mutmut_7'] = _mutmut_get_class_attribute(Account, 'xǁAccountǁdeposit__mutmut_7') # type: ignore # mutmut generated
