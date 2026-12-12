"""Survival rules: loader 1BEB48, parser 1B4208. Files2404+path for Singles (with or without seconds),
2413+path for Tag, and 2422/2423 for finals. No NOAH/All Japan swap here.
Each file has five 30-option sets; path zero is the retained fallback.
"""
import json
from pathlib import Path
from koctool.model.edit_text_catalogue import executable_offset
FILES=tuple(range(2404,2424))
LABELS=('Rule style','Win condition','Knockouts','Time limit','Falls','Round length','Rounds','TKO point system','TKO points','Blue corner TKO count','Red corner TKO count','Judging','COM level','Match speed','Ring','Fan type','Venue','Elevated ramp','Down count','Rope breaks','Lumberjack','Ring-out count','Disqualification','Criticals','Referee','Ring announcer','Commentator','Guest commentator','Entrances','COM match cut')
ADDRESSES=json.loads(Path(__file__).with_name('survival_rule_options.json').read_text())

def table(data):
    lines=data.splitlines(keepends=True)
    if len(lines)!=150:raise ValueError('A Survival ruleset has an unrecognized layout.')
    for line in lines:
        a,sep,b=line.rstrip(b'\r\n').partition(b'\t')
        if not sep or len(a)>=64 or b not in ('○'.encode('cp932'),'×'.encode('cp932')):raise ValueError('A Survival rule or its setting flag is not recognized.')
    return tuple((line.partition(b'\t')[0].decode('cp932'),line.partition(b'\t')[2].rstrip(b'\r\n').decode('cp932')) for line in lines)

def choices(exe,raw):
    def string(address):
        p=executable_offset(exe,address,1);return exe[p:exe.index(b'\0',p)].decode('cp932')
    return tuple(tuple(dict.fromkeys([*(string(a) for a in addresses),*(row[0] for data in raw.values() for j,row in enumerate(table(data)) if j%30==i)])) for i,addresses in enumerate(ADDRESSES))

def change(data,index,value=None,flag=None):
    rows=table(data)
    if index not in range(150):raise ValueError('Choose a rule.')
    value=rows[index][0] if value is None else value;flag=rows[index][1] if flag is None else flag
    encoded=value.encode('cp932')
    if not encoded or len(encoded)>=64 or any(c in encoded for c in (0,9,10,13)) or flag not in ('○','×'):raise ValueError('Invalid Survival rule value.')
    lines=data.splitlines(keepends=True);ending=lines[index][len(lines[index].rstrip(b'\r\n')):]
    lines[index]=encoded+b'\t'+flag.encode('cp932')+ending
    return b''.join(lines)

def merge(before,current,after):
    a,b,c=table(before),table(current),table(after);result=current
    for i,(old,new,live) in enumerate(zip(a,c,b)):
        for column in range(2):
            if old[column]==new[column]:continue
            if live[column] not in (old[column],new[column]):raise ValueError('This Survival rule changed in another editor. Reset and reopen the rules.')
            result=change(result,i,**{'value' if column==0 else 'flag':new[column]})
    return result
