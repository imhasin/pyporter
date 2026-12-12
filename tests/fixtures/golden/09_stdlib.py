import io
import pickle
import queue
import urllib.parse
import urllib.request, urllib.parse, urllib.error
import configparser
import hashlib
from itertools import zip_longest
from collections import UserDict

buf = io.StringIO()
buf.write("hello")
print(buf.getvalue())
data = pickle.dumps({'k': [1, 2]})
# TODO(pyporter): [pickle] pickles written by Python 2 that contain str/bytes need pickle.load(..., encoding='latin1') (or 'bytes') in Python 3. Never unpickle untrusted data.
print(pickle.loads(data))
q = queue.Queue()
q.put(1)
print(q.get())
print(urllib.parse.urljoin("http://a/b/c", "d"))
print(urllib.parse.urlparse("http://host:8080/p?q=1").port)
print(urllib.parse.quote("a b&c"), urllib.parse.urlencode([("x", "1 2")]))
cp = configparser.RawConfigParser()
cp.add_section("s")
cp.set("s", "k", "v")
print(cp.get("s", "k"))
print(hashlib.md5(b"abc").hexdigest())
print(list(zip_longest([1, 2], [3])))
u = UserDict({'a': 1})
print(u['a'], len(u))
