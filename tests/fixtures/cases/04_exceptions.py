class MyError(Exception):
    pass

try:
    raise ValueError, "bad value"
except ValueError, e:
    print "caught", e
try:
    raise MyError("custom")
except (MyError, TypeError), err:
    print "caught", type(err).__name__, err.args
try:
    {}['missing']
except KeyError as k:
    print "key", k
try:
    try:
        1 / 0
    except ZeroDivisionError:
        raise RuntimeError, "wrapped"
except StandardError, e:
    print "std", e
