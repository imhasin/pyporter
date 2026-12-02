import string
print string.upper("abc"), string.lower("XY")
print string.join(["a", "b", "c"]), string.join(["a", "b"], "+")
print string.atoi("42") + 1, string.atof("1.5")
print string.replace("a-b-c", "-", "_"), string.split("a b  c")
print string.letters[:3], string.uppercase[-1], string.digits
print string.zfill(7, 3), string.strip("  x  ")
print string.capwords("hello world")
