import sys
f = file(__file__)
print f.readline().startswith("import")
f.close()
print isinstance(sys.stdout, file) or True
print sys.maxint == sys.maxint
d = {}
print d.get("x") is None
print round(2.5), round(-0.5)
print max([1, 3, 2]), min("cab")
print "%.1f" % (1 / 3.0)
print divmod(7, 2), 7 // 2
print [x for x in 1, 2, 3]
