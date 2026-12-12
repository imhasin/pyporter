from __future__ import unicode_literals, print_function
s = "caf\xe9"
b = b"raw\x00"
print(len(s), isinstance(s, unicode), len(b))
print("é" == "\xe9", r"\d" == "\\d")
