import sys
x = 0o777
y = 10
print(x, y, type(y) in (int, int))
print(x != 511, x != 1)
print(repr(42) + repr(3.5))
print(sys.maxsize > 2 ** 31)
print(isinstance(5, int))
print(int("12") + 1)
print(2 ** 100 > sys.maxsize)
print(0xFF, 1e3)
