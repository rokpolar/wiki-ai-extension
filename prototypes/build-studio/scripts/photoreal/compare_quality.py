"""Blender bundled python compare_quality.py baseline.png candidate.png [sheet.png]"""
import sys,json
import OpenImageIO as oi
import numpy as np

def read(path):
    src=oi.ImageInput.open(path)
    if not src: raise IOError(path)
    a=src.read_image(format=oi.UINT8)[:,:,:3].copy()
    src.close()
    return a

def box(x,k=11):
    for axis in (0,1):
        x=np.swapaxes(x,0,axis)
        s=np.pad(x,((1,0),(0,0))).cumsum(axis=0)
        x=np.swapaxes((s[k:]-s[:-k])/k,0,axis)
    return x

def ssim(a,b):
    w=np.array([.2126,.7152,.0722])
    x,y=a@w,b@w
    u,v=box(x),box(y)
    cov=box(x*y)-u*v
    var=box(x*x)+box(y*y)-u*u-v*v
    return float(np.mean((2*u*v+2.55**2)*(2*cov+7.65**2)/((u*u+v*v+2.55**2)*(var+7.65**2))))

def compare(ref,path,sheet=None):
    a,b=read(ref),read(path)
    assert a.shape==b.shape
    diff=np.abs(a.astype(np.float32)-b)
    d=diff.mean(2)
    mse=float(np.mean(diff**2))
    print(json.dumps(dict(file=path,PSNR=float(10*np.log10(65025/mse)) if mse else None,
        SSIM=ssim(a,b),mean=float(d.mean()),p95=float(np.percentile(d,95)),p99=float(np.percentile(d,99)))))
    if sheet:
        h,w=a.shape[:2]
        def column(x):
            r=h//2*2
            c=w//2*2
            thumb=x[:r,:c].reshape(r//2,2,c//2,2,3).mean((1,3)).astype('uint8')
            return np.vstack([thumb,*[x[int(h*y):int(h*y)+h//3,int(w*z):int(w*z)+c//2] for y,z in ((.22,.14),(.48,.34))]])
        out=np.hstack([column(x) for x in (a,b,np.minimum(diff*8,255).astype('uint8'))])
        dst=oi.ImageOutput.create(sheet)
        assert dst.open(sheet,oi.ImageSpec(out.shape[1],out.shape[0],3,oi.UINT8))
        assert dst.write_image(out)
        dst.close()

if __name__=='__main__':
    compare(*sys.argv[1:])
