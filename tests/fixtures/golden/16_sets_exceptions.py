Set = set
pass  # pyporter: import of exceptions removed (built in to Python 3)
s = Set([1, 2, 2, 3])
print(len(s), 2 in s)
try:
    raise ValueError("v")
except ValueError as e:
    print("got", e)
print(issubclass(KeyError, LookupError))
