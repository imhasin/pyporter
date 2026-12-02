data = "hi!"
print data.encode("hex")
print "6869".decode("hex") == "hi"
print data.encode("base64").strip()
print "uryyb".encode("rot13")
print len("abc".encode("zlib")) > 0
