import itertools
squares = map(lambda x: x * x, range(5))
print squares, len(squares)
evens = filter(lambda x: x % 2 == 0, xrange(10))
print evens[1:3]
pairs = zip("ab", [1, 2])
print pairs[0]
print list(itertools.izip("xy", "12")), list(itertools.imap(str, [1, 2]))
print list(itertools.ifilter(None, [0, 1, 2]))
print reduce(lambda a, b: a * b, [1, 2, 3, 4])
it = iter([10, 20])
print it.next(), next(it)
class Counter(object):
    def __init__(self):
        self.n = 0
    def __iter__(self):
        return self
    def next(self):
        self.n += 1
        if self.n > 3:
            raise StopIteration
        return self.n
print list(Counter())
r = range(3)
r.append(3)
print r
print sum(x for x in xrange(4))
