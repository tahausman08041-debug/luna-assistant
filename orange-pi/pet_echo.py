import numpy as np
class AEC:
    """Removes the known song from the mic: partitioned frequency-domain adaptive filter, then a gentle suppressor"""
    def __init__(s,N=256,P=12,mu=.3,alpha=1.0,floor=.1):
        s.N,s.P,s.mu,s.alpha,s.floor=N,P,mu,alpha,floor
        s.W=np.zeros((P,N+1),complex); s.X=np.zeros((P,N+1),complex); s.xo=np.zeros(N)
        s.E=np.zeros(N+1); s.Y=np.zeros(N+1); s.win=np.hanning(2*N+1)[:-1]**.5; s.eo=np.zeros(N); s.yo=np.zeros(N); s.tail=np.zeros(N)
        s.reg=P*2*N*.003**2; s.usual=None
    def block(s,d,x):
        N=s.N; X=np.fft.rfft(np.concatenate([s.xo,x])); s.xo=x.copy()
        s.X=np.roll(s.X,1,0); s.X[0]=X
        y=np.fft.irfft((s.W*s.X).sum(0))[N:]; e=d-y
        pw=(np.abs(s.X)**2).sum(0); pe=float(np.mean(e*e))
        if pw.mean()>s.reg:
            s.usual=pe if s.usual is None else s.usual+(pe-s.usual)*(.02 if pe>s.usual else .1)
            mu=s.mu*min(1,2*s.usual/(pe+1e-12))     # learn slowly while somebody talks over the song
            E=np.fft.rfft(np.concatenate([np.zeros(N),e]))
            g=np.fft.irfft(mu*np.conj(s.X)*E/(pw+s.reg),axis=1); g[:,N:]=0; s.W+=np.fft.rfft(g,axis=1)
        Ef=np.fft.rfft(s.win*np.concatenate([s.eo,e])); Yf=np.fft.rfft(s.win*np.concatenate([s.yo,y])); s.eo,s.yo=e,y
        s.E=.6*s.E+.4*np.abs(Ef)**2; s.Y=.6*s.Y+.4*np.abs(Yf)**2
        g=np.clip(1-s.alpha*.3*s.Y/(s.E+1e-12),s.floor,1)**.5
        o=s.win*np.fft.irfft(g*Ef); out=o[:N]+s.tail; s.tail=o[N:]
        return e,out
