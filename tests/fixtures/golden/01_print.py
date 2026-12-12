import sys
print("hello", "world")
print("a", end=' ')
print("b")
print()
print("%s-%d" % ("x", 3))
print("to stderr", file=sys.stderr)
print(("tuple", 1))
x = 5
print("x is", x, "and half is", x / 2.0)
