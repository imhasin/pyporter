import sys
import io
f = open(__file__)
print(f.readline().startswith("import"))
f.close()
print(isinstance(sys.stdout, io.IOBase) or True)
print(sys.maxsize == sys.maxsize)
d = {}
print(d.get("x") is None)
# TODO(pyporter): [round] round() changed: Python 3 rounds halves to even and round(x) returns int (Python 2: float, halves away from zero). Use --round exact for a Python 2 compatible helper.
print(round(2.5), round(-0.5))
print(max([1, 3, 2]), min("cab"))
print("%.1f" % (1 / 3.0))
print(divmod(7, 2), 7 // 2)
print([x for x in (1, 2, 3)])
