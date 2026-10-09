import re,sys,collections
def errs(p):
    c=collections.Counter()
    for l in open(p,encoding='utf-8',errors='replace'):
        m=re.match(r'^(\S+?):\d+: error: (.*)$',l.strip())
        if m: c[(m.group(1).replace(chr(92),'/'),m.group(2))]+=1
    return c
o=errs(sys.argv[1]); n=errs(sys.argv[2])
common=sum((o&n).values())
print('old total',sum(o.values()),'new total',sum(n.values()),'carried over (file+msg, with multiplicity)',common,'net new',sum(n.values())-common)
print('new in tools/',sum(v for k,v in n.items() if k[0].startswith('tools/')))
