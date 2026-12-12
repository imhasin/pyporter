import functools


def _py2_cmp(a, b):
    """Python 2 cmp() (added by pyporter)."""
    return (a > b) - (a < b)


def by_len(a, b):
    return _py2_cmp(len(a), len(b))

words = ["ccc", "a", "bb"]
print(sorted(words, key=functools.cmp_to_key(by_len)))
print(sorted(words, key=functools.cmp_to_key(by_len)))
words.sort(key=functools.cmp_to_key(by_len), reverse=True)
print(words)
words.sort(key=functools.cmp_to_key(lambda a, b: ((a > b) - (a < b))))
print(words)
print(((1 > 2) - (1 < 2)), (("b" > "a") - ("b" < "a")), ((3 > 3) - (3 < 3)))
print(sorted([3, 1, 2], key=lambda _x, _cmp=functools.cmp_to_key(lambda a, b: b - a), _key=lambda v: v * 10: _cmp(_key(_x))))

class Version(object):
    def __init__(self, n):
        self.n = n
    # TODO(pyporter): [cmp] Python 3 ignores __cmp__; pyporter added rich comparison methods that delegate to it.
    def __cmp__(self, other):
        return ((self.n > other.n) - (self.n < other.n))

    def __eq__(self, other):
        return self.__cmp__(other) == 0

    def __ne__(self, other):
        return self.__cmp__(other) != 0

    def __lt__(self, other):
        return self.__cmp__(other) < 0

    def __le__(self, other):
        return self.__cmp__(other) <= 0

    def __gt__(self, other):
        return self.__cmp__(other) > 0

    def __ge__(self, other):
        return self.__cmp__(other) >= 0
    def __hash__(self):
        return hash(self.n)
    def __repr__(self):
        return "V%d" % self.n

vs = [Version(3), Version(1), Version(2)]
print(sorted(vs), Version(1) == Version(1), Version(1) < Version(2), max(vs))
