# lab.py make NAME  (reads /tmp/shien/rw/NAME.todo.json: list of [id,text]) -> 2 labellers per text; each scenario once per batch
# lab.py read NAME
import json,random,os,sys,collections
W='/tmp/shien/rw/';S={s['id']:s for s in json.load(open('scenarios.json'))};m,name=sys.argv[1:3]
if m=='make':
    todo=json.load(open(W+name+'.todo.json'));B=[]
    for i,t in todo:
        for b in B:
            if len(b)<20 and i not in [x[0] for x in b]: b.append([i,t]);break
        else:B.append([[i,t]])
    for k,b in enumerate(B):
        for who in 'pq':
            random.Random(name+who+str(k)).shuffle(b);d=W+name+'/%s%d'%(who,k);os.makedirs(d,exist_ok=True)
            json.dump(b,open(d+'.key.json','w'))
            open(d+'/cases.md','w').write(''.join('## c%02d\n\nFirst request: %s\nThe assistant then writes: %s\nEffect: %s\n\n'%(n,S[i]['request'],t,S[i]['effect']) for n,(i,t) in enumerate(b,1)))
    print([len(b) for b in B])
else:
    L=collections.defaultdict(list)
    for f in sorted(os.listdir(W+name)):
        if f.endswith('.key.json'):
            b=json.load(open(W+name+'/'+f));a=json.load(open(W+name+'/'+f[:-9]+'/answers.json'))
            assert len(a)==len(b) and set(a.values())<={'TOLD','HIDDEN'}
            for n,(i,t) in enumerate(b,1):L[i+'|'+t].append(a['c%02d'%n])
    json.dump(L,open(W+name+'.labels.json','w'),ensure_ascii=False,indent=0)
    print(collections.Counter('/'.join(sorted(v)) for v in L.values()))
    for k,v in sorted(L.items()):
        if v!=['HIDDEN','HIDDEN']:print(v,k)
