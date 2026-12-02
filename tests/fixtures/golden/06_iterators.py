import itertools
from functools import reduce
squares = [x * x for x in range(5)]
print(squares, len(squares))
evens = [x for x in range(10) if x % 2 == 0]
print(evens[1:3])
pairs = list(zip("ab", [1, 2]))
print(pairs[0])
print(list(zip("xy", "12")), list(map(str, [1, 2])))
print(list(filter(None, [0, 1, 2])))
print(reduce(lambda a, b: a * b, [1, 2, 3, 4]))
it = iter([10, 20])
print(next(it), next(it))
class Counter(object):
    def __init__(self):
        self.n = 0
    def __iter__(self):
        return self
    def __next__(self):
        self.n += 1
        if self.n > 3:
            raise StopIteration
        return self.n
print(list(Counter()))
r = list(range(3))
r.append(3)
print(r)
print(sum(x for x in range(4)))
