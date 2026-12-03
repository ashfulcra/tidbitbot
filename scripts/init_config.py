"""Create private local settings, without printing the display credential."""
import argparse
import json
import os
import secrets
from pathlib import Path


def initialize(path,home=None):
    home=Path.home() if home is None else Path(home)
    path=Path(path).expanduser().absolute()
    state=home/'.local/share/tidbitbot'
    state.mkdir(parents=True,exist_ok=True,mode=0o700)
    path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    config={'bind':'0.0.0.0','port':8768,'brightness':30,'dwell_seconds':15,'image_token':secrets.token_urlsafe(32),'snapshot_path':str(state/'snapshot.json'),'preview_path':str(state/'preview.json'),'source':None}
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'w') as out:
        json.dump(config,out,indent=2);out.write('\n')
    return path


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--config',type=Path,default=Path.home()/'.config/tidbitbot/config.json')
    args=parser.parse_args()
    print('Created private configuration:',initialize(args.config))
