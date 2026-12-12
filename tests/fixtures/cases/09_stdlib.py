import StringIO
import cPickle
import Queue
import urlparse
import urllib
import ConfigParser
import md5
from itertools import izip_longest
from UserDict import UserDict

buf = StringIO.StringIO()
buf.write("hello")
print buf.getvalue()
data = cPickle.dumps({'k': [1, 2]})
print cPickle.loads(data)
q = Queue.Queue()
q.put(1)
print q.get()
print urlparse.urljoin("http://a/b/c", "d")
print urlparse.urlparse("http://host:8080/p?q=1").port
print urllib.quote("a b&c"), urllib.urlencode([("x", "1 2")])
cp = ConfigParser.RawConfigParser()
cp.add_section("s")
cp.set("s", "k", "v")
print cp.get("s", "k")
print md5.new("abc").hexdigest()
print list(izip_longest([1, 2], [3]))
u = UserDict({'a': 1})
print u['a'], len(u)
