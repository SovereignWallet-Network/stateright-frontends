import subprocess, http.client, collections, sys, time
def serve(l):
    p = subprocess.Popen(["build/pair/pair","tcp","serve",str(l)],stdout=subprocess.PIPE,text=True); return p,int(p.stdout.readline())
for linger in (0,1):
    p,port = serve(linger)
    for size in (60000, 10_000_000):
        host = "other.test:1" if size < 65536 else f"127.0.0.1:{port}"   # refused with 400, or 413 for size
        out = collections.Counter()
        for _ in range(30):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
            try:
                c.request("POST","/a",body=b"x"*size,headers={"Host":host,"Connection":"close"}); out[f"got {c.getresponse().status}"]+=1
            except Exception as e: out[type(e).__name__]+=1
            c.close()
        cu = collections.Counter()
        open("build/body","wb").write(b"x"*size)
        for _ in range(30):
            r = subprocess.run(["curl","-s","--noproxy","*","--http1.1","-o","/dev/null","-w","%{http_code} exit=%{exitcode}","--max-time","10","-H",f"Host: {host}","-H","Connection: close","-H","Expect:","-H","Content-Type: text/plain","--data-binary","@build/body",f"http://127.0.0.1:{port}/a"],capture_output=True,text=True)
            cu[r.stdout]+=1
        print(f"linger={linger} body={size}: http.client {dict(out)}  curl {dict(cu)}")
    p.terminate()
    log = collections.Counter(p.stdout.read().split("\n")); print("   server:", dict(log))
