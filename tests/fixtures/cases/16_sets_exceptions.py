from sets import Set
import exceptions
s = Set([1, 2, 2, 3])
print len(s), 2 in s
try:
    raise exceptions.ValueError("v")
except exceptions.ValueError, e:
    print "got", e
print issubclass(exceptions.KeyError, exceptions.LookupError)
