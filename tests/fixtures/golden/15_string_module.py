import string
print("abc".upper(), "XY".lower())
print(' '.join(["a", "b", "c"]), "+".join(["a", "b"]))
print(int("42") + 1, float("1.5"))
print("a-b-c".replace("-", "_"), "a b  c".split())
print(string.ascii_letters[:3], string.ascii_uppercase[-1], string.digits)
print(str(7).zfill(3), "  x  ".strip())
print(string.capwords("hello world"))
