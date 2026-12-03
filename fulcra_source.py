"""Fulcra owner reads only. Tokens stay in memory; no inbox mutation exists here."""
import json
import os
import tempfile
import re
import subprocess
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path
from attention import timestamp

PLATFORM='https://api.fulcradynamics.com'


def get_json(url,headers):
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self,*args):return None
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    with opener.open(urllib.request.Request(url,headers=headers,method='GET'),timeout=15) as response:
        blob=response.read(4*1024*1024+1)
        if len(blob)>4*1024*1024:raise ValueError('Source exceeds limit')
        return json.loads(blob)


class FulcraSource:
    def __init__(self,config,get=get_json,token_provider=None):
        for k in ('owner_id','project_id'):uuid.UUID(config[k])
        if not re.fullmatch(r'https://[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.my\.fulcra\.ai',config['origin']):raise ValueError('Invalid Fulcra origin')
        if not re.fullmatch(r'MomentAnnotation/[a-f0-9-]{36}',config['annotation_id']):raise ValueError('Invalid annotation')
        if not Path(config['cli']).is_absolute():raise ValueError('Explicit CLI path required')
        self.config=config
        self.binding={k:config[k] for k in ('owner_id','project_id','origin','annotation_id')}
        self.get=get
        self.token_provider=token_provider or self.cli_token
        self.token=None
    def cli_token(self):
        result=subprocess.run([self.config['cli'],'auth','print-access-token'],stdin=subprocess.DEVNULL,capture_output=True,text=True,timeout=20)
        value=result.stdout.strip()
        if result.returncode or not re.fullmatch(r'[A-Za-z0-9_.-]{1,20000}',value):raise ValueError('CLI sign-in required')
        return value
    def connect(self):
        self.token=None
        token=self.token_provider()
        if not isinstance(token,str) or not re.fullmatch(r'[A-Za-z0-9_.-]{1,20000}',token):raise ValueError('Invalid CLI token')
        headers={'Authorization':'Bearer '+token}
        user=self.get(PLATFORM+'/user/v1alpha1/info',headers)
        if not isinstance(user,dict) or user.get('userid')!=self.binding['owner_id']:raise ValueError('Owner changed')
        project=self.get(PLATFORM+'/user/v1/deploy/project/'+self.binding['project_id'],headers)
        if not isinstance(project,dict) or project.get('id')!=self.binding['project_id'] or 'https://'+str(project.get('domain'))!=self.binding['origin']:raise ValueError('Owned origin changed')
        self.token=token
    def summary(self):
        if not self.token:raise ValueError('Owner not verified')
        command=self.config.get('summary_command')
        if command:
            if not isinstance(command,list) or not command or any(not isinstance(arg,str) for arg in command) or not Path(command[0]).is_absolute():raise ValueError('Invalid summary command')
            # Only an explicitly configured trusted local reader is executed.
            # No shell, source text, credentials, or requests become arguments.
            env={k:os.environ[k] for k in ('HOME','TMPDIR','LANG') if k in os.environ}
            env['PATH']='/usr/bin:/bin:/opt/homebrew/bin'
            with tempfile.TemporaryFile() as output:
                child=subprocess.Popen(command,stdin=subprocess.DEVNULL,stdout=output,stderr=subprocess.DEVNULL,env=env)
                try:status=child.wait(timeout=35)
                except BaseException:
                    child.kill();child.wait();raise
                output.seek(0);blob=output.read(1024*1024+1)
            if status or len(blob)>1024*1024:raise ValueError('Local summary unavailable')
            return json.loads(blob)
        return self.get(self.binding['origin']+'/api/unblock/display',{'Cookie':'fulcra_access_token='+self.token,'Origin':self.binding['origin']})
    def updates(self,start,end):
        if not self.token:raise ValueError('Owner not verified')
        def iso(value):return datetime.fromtimestamp(value,timezone.utc).isoformat()
        query=urllib.parse.urlencode({'start_time':iso(start),'end_time':iso(end)})
        data=self.get(PLATFORM+'/data/v1/updates?'+query,{'Authorization':'Bearer '+self.token})
        if not isinstance(data,dict) or not isinstance(data.get('data_types'),dict) or not isinstance(data.get('file_changes'),list):raise ValueError('Invalid Fulcra update response')
        # The native API returns counts/files, while the CLI adds the requested
        # processing-time range to its envelope. Normalize to that same shape.
        for key,value in (('start_time',start),('end_time',end)):
            if key in data and abs(timestamp(data[key])-value)>1:raise ValueError('Update range mismatch')
        return {**data,'start_time':start,'end_time':end}
