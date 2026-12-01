"""Atlas command line interface."""
import argparse
import json
from .store import connect, import_legacy, import_inbox
from .radar import import_cohort, classify_entries, counts
from .evaluate import evaluate, rerender
from .verify import verify, recheck
from .embeddings import embed
from .analysis import analyze, fill_verdict_classes
from .export import export_map, export_json
from .pipeline import ask, research, report
from .requests import STATUSES, ingest_chat, list_requests, set_status, research_leads, draft_reply

def main():
    p=argparse.ArgumentParser(prog='atlas')
    sub=p.add_subparsers(dest='command',required=True)
    sub.add_parser('import-legacy')
    inbox=sub.add_parser('import-inbox');inbox.add_argument('--approve',action='store_true')
    ver=sub.add_parser('verify');mode=ver.add_mutually_exclusive_group();mode.add_argument('--all',action='store_true');mode.add_argument('--pending',action='store_true');ver.add_argument('--limit',type=int)
    sub.add_parser('export-map');sub.add_parser('export-json')
    sub.add_parser('embed')
    rec=sub.add_parser('recheck');rec.add_argument('--older-than',type=int,default=30)
    cls=sub.add_parser('classify-grid')
    ana=sub.add_parser('analyze');ana.add_argument('request');ana.add_argument('--backend',choices=['claude','codex','ollama','gemini'],default='claude');ana.add_argument('--segment')
    rep=sub.add_parser('report');rep.add_argument('segment')
    askp=sub.add_parser('ask');askp.add_argument('question');askp.add_argument('--deep',action='store_true');askp.add_argument('--backend',choices=['claude','codex','agy','ollama','gemini'],default='claude')
    res=sub.add_parser('research');res.add_argument('prompt');res.add_argument('--backend',choices=['claude','codex','agy'],default='claude');res.add_argument('--max-entities',type=int,default=3)
    chat=sub.add_parser('ingest-chat');chat.add_argument('path');chat.add_argument('--media');chat.add_argument('--ocr',action='store_true')
    req=sub.add_parser('requests');req.add_argument('--status',choices=STATUSES)
    status=sub.add_parser('request-status');status.add_argument('id',type=int);status.add_argument('status',choices=STATUSES)
    leads=sub.add_parser('research-leads');leads.add_argument('id',type=int);leads.add_argument('--backend',choices=['claude','codex','agy'],default='claude');leads.add_argument('--max-entities',type=int)
    reply=sub.add_parser('draft-reply');reply.add_argument('id',type=int);reply.add_argument('--backend',choices=['claude','ollama','gemini'],default='claude')
    radar_import=sub.add_parser('radar-import');radar_import.add_argument('path')
    radar_classify=sub.add_parser('radar-classify');radar_classify.add_argument('--cohort');radar_classify.add_argument('--backend',choices=['ollama','claude','gemini'],default='ollama')
    radar=sub.add_parser('radar');radar.add_argument('--cohort')
    rerend=sub.add_parser('evaluate-render');rerend.add_argument('id',type=int)
    evaluation=sub.add_parser('evaluate');evaluation.add_argument('idea');evaluation.add_argument('--backend',choices=['claude','codex','ollama','gemini'],default='claude');evaluation.add_argument('--lang',choices=['en','es'],default='en')
    args=p.parse_args()
    with connect() as db:
        if args.command=='radar-import': print(import_cohort(db,args.path))
        elif args.command=='radar-classify': print(classify_entries(db,args.cohort,args.backend))
        elif args.command=='radar': print(json.dumps(counts(db,args.cohort),ensure_ascii=False,indent=2))
        elif args.command=='evaluate-render': print(rerender(db,args.id))
        elif args.command=='evaluate': print(json.dumps(evaluate(db,args.idea,args.backend,lang=args.lang),ensure_ascii=False,indent=2))
        elif args.command=='ingest-chat': print(json.dumps(ingest_chat(db,args.path,args.media,args.ocr),ensure_ascii=False))
        elif args.command=='requests':
            print('ID\tFecha\tEstado\tTítulo\tLeads')
            for r in list_requests(db,args.status):
                print(f"{r['id']}\t{r['opened_ts'][:10]}\t{r['status']}\t{r['title']}\t{r['n_leads']}")
        elif args.command=='request-status': set_status(db,args.id,args.status)
        elif args.command=='research-leads': print(json.dumps(research_leads(db,args.id,args.backend,args.max_entities),ensure_ascii=False))
        elif args.command=='draft-reply': print(draft_reply(db,args.id,args.backend))
        elif args.command=='import-legacy': print(import_legacy(db))
        elif args.command=='import-inbox': print(import_inbox(db,approve=args.approve))
        elif args.command=='verify': print(verify(db,pending=not args.all,limit=args.limit))
        elif args.command=='export-map': print(export_map(db))
        elif args.command=='export-json': print(export_json(db))
        elif args.command=='embed': print(embed(db))
        elif args.command=='recheck': print(recheck(db,args.older_than))
        elif args.command=='classify-grid': print(fill_verdict_classes(db))
        elif args.command=='analyze': print(json.dumps(analyze(db,args.request,args.backend,args.segment),ensure_ascii=False,indent=2))
        elif args.command=='report': print(report(db,args.segment))
        elif args.command=='ask': print(json.dumps(ask(db,args.question,args.deep,args.backend)['answer'],ensure_ascii=False))
        elif args.command=='research': print(json.dumps(research(db,args.prompt,args.backend,args.max_entities),ensure_ascii=False,indent=2))
if __name__=='__main__': main()
