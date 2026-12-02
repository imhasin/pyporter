import sys
ns = {}
exec("z = 6 * 7", ns)
print(ns['z'])
def f(a, b=2):
    return a + b
print(f(*(1,), **{'b': 5}))
s = sys.intern("interned")
print(s)
print(callable(f), callable(5))
import os
print(os.getcwd() == os.getcwd())
print(isinstance(3, int))
try:
    pass
finally:
    print("done")
