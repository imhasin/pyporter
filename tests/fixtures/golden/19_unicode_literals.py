s = "caf\xe9"
b = b"raw\x00"
print(len(s), isinstance(s, str), len(b))
print("é" == "\xe9", r"\d" == "\\d")
