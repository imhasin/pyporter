class Meta(type):
    def __new__(mcs, name, bases, ns):
        ns['tag'] = name.lower()
        return type.__new__(mcs, name, bases, ns)

class Tagged(object):
    __metaclass__ = Meta

print Tagged.tag

class Box(object):
    def __init__(self, v):
        self.v = v
    def __nonzero__(self):
        return self.v != 0
    def __div__(self, other):
        return Box(self.v / other)
    def __unicode__(self):
        return u"Box(%d)" % self.v
    def __str__(self):
        return unicode(self).encode("utf-8")

print bool(Box(0)), bool(Box(3))
print (Box(7) / 2).v
print str(Box(5)) == "Box(5)", len(bytes(Box(5)))

def area((w, h)):
    return w * h
print area((3, 4))
add = lambda (a, b): a + b
print add((1, 2))

class Old:
    def method(self):
        return "old-style"
print Old().method(), Old().method.im_func.func_name
