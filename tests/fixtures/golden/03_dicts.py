d = {'b': 2, 'a': 1, 'c': 3}
print('a' in d, 'z' in d)
keys = list(d.keys())
keys.sort()
print(keys)
print(sorted(d.items()))
print(sorted(d.values()), sorted(d.keys()))
print(len(list(d.items())), list(d.keys())[0] in d)
for k in list(d.keys()):
    if k == 'b':
        del d[k]
print(sorted(d.keys()))
for k, v in list(d.items()):
    d.pop(k)
print(d)
e = dict(zip(['x', 'y'], [1, 2]))
print(sorted(e.keys()))
