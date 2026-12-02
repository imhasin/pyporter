ns = {}
exec "z = 6 * 7" in ns
print ns['z']
def f(a, b=2):
    return a + b
print apply(f, (1,), {'b': 5})
s = intern("interned")
print s
print callable(f), callable(5)
import os
print os.getcwdu() == os.getcwd()
print isinstance(3, (int, long))
try:
    pass
finally:
    print "done"
