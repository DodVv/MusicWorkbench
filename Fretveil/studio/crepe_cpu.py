"""Isolated CPU inference using existing desktop PyTorch. See models/LICENSE-torchcrepe."""
from pathlib import Path
from hashlib import sha256
import sys
import numpy as np
import torch
import torch.nn.functional as fn


@torch.inference_mode()
def predict(block,params):
    x=(block-block.mean(1,keepdim=True))/block.std(1,keepdim=True).clamp_min(1e-8)
    x=x[:,None,:]
    for i in range(1,7):
        name='conv'+str(i)
        bn=name+'_BN.'
        x=fn.pad(x,(254,254) if i==1 else (31,32))
        x=fn.conv1d(x,params[name+'.weight'].squeeze(-1),params[name+'.bias'],stride=4 if i==1 else 1)
        x=fn.batch_norm(x.relu(),params[bn+'running_mean'],params[bn+'running_var'],
                        params[bn+'weight'],params[bn+'bias'],eps=.001)
        x=fn.max_pool1d(x,2)
    x=fn.linear(x.transpose(1,2).flatten(1),params['classifier.weight'],params['classifier.bias']).sigmoid()
    peak,center=x.max(dim=1)
    bins=torch.arange(360)
    local=x*((bins-center[:,None]).abs()<=4)
    avg=(local*bins).sum(1)/local.sum(1).clamp_min(1e-9)
    pitch=69+12*np.log2(10/440)+(1997.3794084376191+20*avg)/100
    return torch.stack((pitch,peak),dim=1).numpy().astype('<f4')


if __name__=='__main__':
    torch.set_num_threads(min(4,torch.get_num_threads()))
    path=Path(__file__).resolve().parents[1]/'models'/'crepe-tiny.pth'
    if sha256(path.read_bytes()).hexdigest()!='d4993eea36ed1a0ad9ac549c740dae5265b049ce72004f00c2f59e01c0be8432':
        raise ValueError('Invalid CREPE weights')
    params=torch.load(path,map_location='cpu',weights_only=True)
    x=torch.from_numpy(np.frombuffer(sys.stdin.buffer.read(),dtype='<f4').copy())
    windows=fn.pad(x,(512,512)).unfold(0,1024,200)
    for block in windows.split(192):
        sys.stdout.buffer.write(predict(block,params).tobytes())
