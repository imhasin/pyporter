d = {'b': 2, 'a': 1, 'c': 3}
print d.has_key('a'), d.has_key('z')
keys = d.keys()
keys.sort()
print keys
print sorted(d.iteritems())
print sorted(d.itervalues()), sorted(d.iterkeys())
print len(d.items()), d.keys()[0] in d
for k in d.keys():
    if k == 'b':
        del d[k]
print sorted(d.keys())
for k, v in d.items():
    d.pop(k)
print d
e = dict(zip(['x', 'y'], [1, 2]))
print sorted(e.viewkeys())
