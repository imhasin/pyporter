import binascii
import base64
import codecs
import zlib
data = b"hi!"
print(binascii.hexlify(data).decode('ascii'))
print(binascii.unhexlify("6869") == b"hi")
print(base64.encodebytes(data).decode('ascii').strip())
# TODO(pyporter): [bytes-str] `codecs.encode("uryyb", 'rot...` is bytes in Python 3: print() shows b'...'; decode it (e.g. .decode('latin-1')) or write to sys.stdout.buffer.
print(codecs.encode("uryyb", 'rot13'))
print(len(zlib.compress(b"abc")) > 0)
