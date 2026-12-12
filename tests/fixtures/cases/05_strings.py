# -*- coding: utf-8 -*-
import re
path = "C:\New\data\file.txt"
print len(path), path.count("\\")
print re.sub("\d+", "#", "a1b22c333")
s = u"caf\xe9"
print len(s), isinstance(s, unicode), isinstance("x", basestring)
print len(unicode("abc")), unichr(65), ord(u"\u00e9")
raw = ur"\u00e9\d"
print len(raw), raw[1:] == u"\\d"
b = "\u1234"
print len(b)
print "%s and %s" % ("a", u"b")
