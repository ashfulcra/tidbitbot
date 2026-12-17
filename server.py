"""One read-only local image service. Inbox writes and agent execution are absent."""
import argparse
import hmac
import ipaddress
import json
import math
import os
import re
import stat
import tempfile
import threading
import time
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from attention import select_state
from render import COLOR_KEYS, render_animation, animation_seconds, unknown_status

PREVIEW_MODES={'idle','attention','urgent','snoozed','unknown'}


def read_json(path):
    try:
        path=Path(path)
        fd=os.open(path,os.O_RDONLY|os.O_NONBLOCK|os.O_NOFOLLOW)
        with os.fdopen(fd,'rb') as stream:
            info=os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size>1024*1024:return None
            data=stream.read(1024*1024+1)
            if len(data)>1024*1024:return None
        decoded=json.loads(data)
        stack=[(decoded,0)];nodes=0
        while stack:
            value,depth=stack.pop();nodes+=1
            if depth>32 or nodes>50000:return None
            if isinstance(value,dict):stack.extend((v,depth+1) for v in value.values())
            elif isinstance(value,list):stack.extend((v,depth+1) for v in value)
        return decoded
    except (OSError,ValueError,RecursionError,UnicodeError):
        return None


def validate_paths(config):
    source=Path(config['snapshot_path']);preview=Path(config['preview_path'])
    if source.resolve()==preview.resolve() or (source.exists() and preview.exists() and os.path.samefile(source,preview)):
        raise ValueError('Preview cannot replace authoritative source')
    if config.get('source') and config.get('native_sources'):
        raise ValueError('Choose one authoritative source arrangement')


class BoundedHTTPServer(ThreadingHTTPServer):
    def __init__(self,address,handler,max_workers=16):
        self.slots=threading.BoundedSemaphore(max_workers)
        super().__init__(address,handler)
    def process_request(self,request,address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request);return
        try:super().process_request(request,address)
        except BaseException:
            self.slots.release();raise
    def process_request_thread(self,request,address):
        try:super().process_request_thread(request,address)
        finally:self.slots.release()


def write_preview(path,mode,now=None,seconds=120):
    if mode not in PREVIEW_MODES or not 1<=seconds<=300:
        raise ValueError('Invalid preview')
    path=Path(path)
    if path.is_symlink(): raise ValueError('Unsafe preview path')
    fd,name=tempfile.mkstemp(prefix='.'+path.name+'.',dir=path.parent)
    temp=Path(name)
    try:
        with os.fdopen(fd,'w') as out:
            json.dump({'mode':mode,'expires_at':(time.time() if now is None else now)+seconds},out)
            out.flush();os.fsync(out.fileno())
        temp.replace(path)
    finally:temp.unlink(missing_ok=True)


def make_server(config,clock=time.monotonic):
    validate_paths(config)
    brightness=config.get('brightness',30);dwell=config.get('dwell_seconds',15)
    if type(brightness) is not int or not 0<=brightness<=100 or type(dwell) is not int or not 1<=dwell<=300:raise ValueError('Invalid display settings')
    minimum_wait=config.get('minimum_wait_seconds',0)
    if type(minimum_wait) is not int or minimum_wait<0:raise ValueError('Invalid minimum waiting age')
    colors=config.get('colors',{})
    if not isinstance(colors,dict) or any(k not in COLOR_KEYS or not isinstance(v,str) or not re.fullmatch(r'#[0-9a-fA-F]{6}',v) for k,v in colors.items()):raise ValueError('Invalid display colors')
    rotation={'slot':0,'last_delivery':None,'dwell':dwell,'content':None};delivery_lock=threading.Lock()
    token=config['image_token']
    if not isinstance(token,str) or len(token)<32:raise ValueError('Image token too short')
    cache=OrderedDict();lock=threading.Lock();observed={'last_device_fetch':None,'last_device_ip':None,'device_fetches':0}
    def state(slot=None):
        if slot is None:
            with lock:slot=rotation['slot']
        snapshot=read_json(config['snapshot_path'])
        if config.get('native_sources'):
            feed=snapshot.get('_native') if isinstance(snapshot,dict) else None
            if not isinstance(feed,dict) or feed.get('binding')!=config['native_sources']:snapshot=None
        if config.get('source'):
            expected={k:config['source'][k] for k in ('owner_id','project_id','origin','annotation_id')}
            feed=snapshot.get('_feed') if isinstance(snapshot,dict) else None
            if not isinstance(feed,dict) or feed.get('binding')!=expected:snapshot=None
        current=select_state(snapshot,time.time(),rotation_slot=slot,minimum_wait_seconds=minimum_wait)
        if current['mode'] in ('attention','urgent'):current['visual_round']=(slot//current['agent_count'])%6
        preview=read_json(config['preview_path'])
        if isinstance(preview,dict) and isinstance(preview.get('mode'),str) and preview.get('mode') in PREVIEW_MODES:
            end=preview.get('expires_at')
            if isinstance(end,(float,int)) and 0<end-time.time()<=300:
                return {'mode':preview['mode'],'count':0 if preview['mode'] in ('idle','unknown') else 1,'project':'TEST','preview':True},True
        return current,False
    class Handler(BaseHTTPRequestHandler):
        protocol_version='HTTP/1.1'
        def handle(self):
            try:super().handle()
            except (BrokenPipeError,ConnectionResetError,TimeoutError):pass
        def setup(self):
            super().setup();self.connection.settimeout(10)
        def log_message(self,*args):pass # The image URL contains a credential.
        def send(self,status,body,kind='application/json',headers=None):
            self.send_response(status);self.send_header('Content-Type',kind);self.send_header('Content-Length',str(len(body)));self.send_header('Cache-Control','no-store')
            for k,v in (headers or {}).items():self.send_header(k,v)
            self.end_headers();self.wfile.write(body)
        def do_GET(self):
            if self.path=='/health' and ipaddress.ip_address(self.client_address[0]).is_loopback:
                current,preview=state()
                with lock: health={**{k:v for k,v in current.items() if k!='request_text'},'preview':preview,**observed}
                self.send(200,json.dumps(health).encode());return
            wanted='/display/'+token+'.webp'
            if not hmac.compare_digest(self.path.encode(),wanted.encode()):
                self.send(404,b'{}');return
            # Delivery, rather than elapsed slots, advances exactly one agent.
            # Immediate retries reuse the same turn without extending its dwell.
            with delivery_lock:
                with lock:
                    slot=rotation['slot'];last=rotation['last_delivery'];last_dwell=rotation['dwell']
                advance=last is not None and clock()-last>=last_dwell
                selected_slot=slot+1 if advance else slot
                current,preview=state(selected_slot)
                key=(current['mode'],current['count'],current['project'],current.get('agent_label'),current.get('source_label'),current.get('request_text'),current.get('agent_index'),current.get('agent_count'),current.get('partial',False),unknown_status(current),current.get('visual_round'),current.get('reminder_level'),current.get('alert_severity'),preview)
                content=(current['project'],current.get('agent_label'),current.get('source_label'),current.get('request_text'),current.get('alert_severity'),current.get('reminder_level'))
                display_dwell=max(dwell,math.ceil(animation_seconds(current)))
                with lock:
                    if key not in cache:
                        cache[key]=render_animation(current,colors=colors)
                        while len(cache)>16:cache.popitem(last=False)
                    blob=cache[key]
                self.send(200,blob,'image/webp',{'Tronbyt-Dwell-Secs':str(display_dwell),'Tronbyt-Brightness':str(brightness)})
                with lock:
                    if not preview:
                        if current['mode'] in ('attention','urgent'):
                            rotation['slot']=selected_slot
                            if last is None or advance or rotation['content']!=content:
                                rotation.update(last_delivery=clock(),dwell=display_dwell,content=content)
                        else:rotation.update(slot=0,last_delivery=None,dwell=dwell,content=None)
                    if not ipaddress.ip_address(self.client_address[0]).is_loopback:
                        observed.update(last_device_fetch=time.time(),last_device_ip=self.client_address[0],device_fetches=observed['device_fetches']+1)
    server=BoundedHTTPServer((config.get('bind','0.0.0.0'),config.get('port',8768)),Handler,config.get('max_workers',16))
    server.daemon_threads=True
    return server


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--config',required=True,type=Path)
    parser.add_argument('--preview',choices=sorted(PREVIEW_MODES))
    parser.add_argument('--seconds',type=int,default=120)
    parser.add_argument('--clear-preview',action='store_true')
    args=parser.parse_args()
    if args.config.is_symlink() or args.config.stat().st_uid!=os.getuid() or args.config.stat().st_mode&0o077:
        raise ValueError('Configuration must be an owned private regular file')
    config=read_json(args.config)
    validate_paths(config)
    if args.preview:
        write_preview(config['preview_path'],args.preview,seconds=args.seconds);print('Temporary display preview set; source unchanged.');return
    if args.clear_preview:
        Path(config['preview_path']).unlink(missing_ok=True);print('Preview cleared; authoritative source restored.');return
    server=make_server(config)
    stop=threading.Event();worker=None
    if config.get('native_sources'):
        from native_source import NativeFeed
        from native_readers import CodexReader,ClaudeReader
        from classifier import Classifier
        source=config['native_sources']
        home=Path(source['home']).expanduser()
        choices={'codex':CodexReader(home),'claude':ClaudeReader(home)}
        readers={p:choices[p] for p in source['providers']}
        classifier=Classifier(source['classifier'])
        feed=NativeFeed(readers,classifier.classify,config['snapshot_path'],source['cache_path'],binding=source,events_path=source.get('events_path'),workflow_classifier=classifier.classify_workflow,group_classifier=classifier.group_requests,request_reconciler=classifier.reconcile_requests,max_scheduled_evidence_age_seconds=source.get('max_scheduled_evidence_age_seconds',86400))
        worker=threading.Thread(target=feed.run,args=(stop,),daemon=True,name='native-attention-read')
        worker.start()
    elif config.get('source'):
        from source import Feed
        from fulcra_source import FulcraSource
        feed=Feed(FulcraSource(config['source']),config['snapshot_path'],read_json)
        worker=threading.Thread(target=feed.run,args=(stop,),daemon=True,name='inbox-read')
        worker.start()
    print('Tidbyt read-only image service ready',flush=True)
    try:server.serve_forever(poll_interval=.5)
    finally:
        stop.set();server.server_close()
        if worker:worker.join(timeout=1)

if __name__=='__main__':main()
