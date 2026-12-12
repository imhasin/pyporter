# -*- coding: utf-8 -*-
import re
path = "C:\\New\\data\file.txt"
print(len(path), path.count("\\"))
print(re.sub("\\d+", "#", "a1b22c333"))
s = "caf\xe9"
print(len(s), isinstance(s, str), isinstance("x", str))
print(len(str("abc")), chr(65), ord("\u00e9"))
raw = "é\\d"
print(len(raw), raw[1:] == "\\d")
b = "\\u1234"
print(len(b))
print("%s and %s" % ("a", "b"))
