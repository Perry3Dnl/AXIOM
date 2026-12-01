import random, subprocess, sys, glob
host=sys.argv[1]; random.seed(11)
seeds=[open(f,'rb').read() for f in glob.glob('/home/claude/axiomc/t/*.axiom')+glob.glob('/home/claude/axiom_zip/AXIOM/axiom_adapter/examples/*.axiom') if 'large' not in f]
accepted=rejected=crash=0
for i in range(int(sys.argv[2])):
    p=bytearray(random.choice(seeds))
    for _ in range(random.randint(1,4)):
        op=random.random(); k=random.randrange(len(p))
        if op<0.5: p[k]^=1<<random.randrange(8)
        elif op<0.7: p[k]=random.choice([0,1,2,3,4,5,6,0x7f,0x80,0xff])
        elif op<0.85: del p[k]
        else: p.insert(k,random.randrange(256))
    open('/tmp/m.axiom','wb').write(p)
    r=subprocess.run([host,'/tmp/m.axiom'],capture_output=True,env={'ASAN_OPTIONS':'detect_leaks=0'})
    if r.returncode not in (0,1) or b'ERROR' in r.stderr or b'runtime error' in r.stderr:
        crash+=1; open(f'/tmp/crash{crash}.axiom','wb').write(p); print('CRASH', r.returncode, r.stderr[:300])
    elif r.returncode==0: accepted+=1
    else: rejected+=1
print(f"mutations: {accepted} accepted and executed cleanly, {rejected} rejected, {crash} sanitizer/crash findings")
