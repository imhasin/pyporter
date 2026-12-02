def mean(values):
    return sum(values) / len(values)

def scale(a, b):
    return a / b

items = [1, 2, 3, 4]
print 7 / 2, -7 / 2, 7 % 3
print len(items) / 3
print 7.0 / 2, 7 / 2.0
n = 10
n /= 4
print n
f = 10.0
f /= 4
print f
print mean([1, 2, 4])
print scale(9, 2), scale(9.0, 2)
total = 0
for i in range(5):
    total += i
print total / 3
print (n + 1) / 2 * 3
