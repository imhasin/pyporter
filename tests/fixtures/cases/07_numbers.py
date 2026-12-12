import sys
x = 0777
y = 10L
print x, y, type(y) in (int, long)
print x <> 511, x <> 1
print `42` + `3.5`
print sys.maxint > 2 ** 31
print isinstance(5, (int, long))
print long("12") + 1
print 2 ** 100 > sys.maxint
print 0xFFL, 1e3
