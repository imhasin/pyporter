def by_len(a, b):
    return cmp(len(a), len(b))

words = ["ccc", "a", "bb"]
print sorted(words, cmp=by_len)
print sorted(words, by_len)
words.sort(by_len, reverse=True)
print words
words.sort(cmp=lambda a, b: cmp(a, b))
print words
print cmp(1, 2), cmp("b", "a"), cmp(3, 3)
print sorted([3, 1, 2], cmp=lambda a, b: b - a, key=lambda v: v * 10)

class Version(object):
    def __init__(self, n):
        self.n = n
    def __cmp__(self, other):
        return cmp(self.n, other.n)
    def __hash__(self):
        return hash(self.n)
    def __repr__(self):
        return "V%d" % self.n

vs = [Version(3), Version(1), Version(2)]
print sorted(vs), Version(1) == Version(1), Version(1) < Version(2), max(vs)
