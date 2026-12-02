class Meta(type):
    def __new__(mcs, name, bases, ns):
        ns['tag'] = name.lower()
        return type.__new__(mcs, name, bases, ns)

class Tagged(object, metaclass=Meta):
    pass

print(Tagged.tag)

class Box(object):
    def __init__(self, v):
        self.v = v
    def __bool__(self):
        return self.v != 0
    # TODO(pyporter): [division] __div__ renamed to __truediv__; Python 2 used __div__ for `/` on ints-like objects, check whether a __floordiv__ is also needed.
    def __truediv__(self, other):
        # TODO(pyporter): [division] `self.v / other`: Python 2 `/` floor-divided ints; operand types could not be proven. Use `//` if both are ints, keep `/` for true division (or run with --division safe).
        return Box(self.v / other)
    def __str__(self):
        return "Box(%d)" % self.v
    # TODO(pyporter): [bytes-str] old __str__ (Python 2 byte string) renamed to __bytes__; it must return bytes.
    def __bytes__(self):
        return str(self).encode("utf-8")

print(bool(Box(0)), bool(Box(3)))
# TODO(pyporter): [division] `Box(7) / 2`: Python 2 `/` floor-divided ints; operand types could not be proven. Use `//` if both are ints, keep `/` for true division (or run with --division safe).
print((Box(7) / 2).v)
print(str(Box(5)) == "Box(5)", len(bytes(Box(5))))

def area(w_h):
    (w, h) = w_h
    return w * h
print(area((3, 4)))
add = lambda a_b: a_b[0] + a_b[1]
print(add((1, 2)))

class Old:
    def method(self):
        return "old-style"
print(Old().method(), Old().method.__func__.__name__)
