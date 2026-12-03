"""Small CPU pattern recognisers. Arrays are persisted as JSON, never Python objects."""
import numpy as np

WIDTH = 8
BARS = 16
CHANNELS = 5


def sigmoid(x):
    return 1 / (1 + np.exp(-np.clip(x, -40, 40)))


def candles(bars, atr):
    """Every channel is relative to prices and volume known by this close."""
    if len(bars) <= BARS or atr <= 0:
        raise ValueError('Pattern recognition needs a warmed-up window.')
    volume = max(1., float(np.mean([b.volume for b in bars[-BARS-1:-1]])))
    return np.asarray([[(p-prev.close)/atr for p in (b.open,b.high,b.low,b.close)]
                       + [np.log1p(b.volume/volume)] for prev,b in zip(bars[-BARS-1:-1],bars[-BARS:])]).clip(-12,12)


def layer_norm(x):
    centred = x-x.mean(axis=-1,keepdims=True)
    inv = 1 / np.sqrt(np.mean(centred**2,axis=-1,keepdims=True)+1e-5)
    y = centred*inv
    def backward(g):
        return inv*(g-g.mean(axis=-1,keepdims=True)-y*(g*y).mean(axis=-1,keepdims=True))
    return y,backward


def encode(x, w, architecture):
    if architecture == 'cnn':
        # One learned temporal convolution, with max over time for each channel.
        patches = np.concatenate((x[:,:-2],x[:,1:-1],x[:,2:]),axis=-1)
        hidden = np.tanh(patches @ w['kernel'] + w['bias'])
        indices = hidden.argmax(axis=1)
        batch = np.arange(len(x))[:,None]
        channels = np.arange(hidden.shape[-1])
        pooled = hidden[batch,indices,channels]
        def backward(g):
            dh = np.zeros_like(hidden)
            dh[batch,indices,channels] = g * (1-pooled**2)
            return dict(kernel=np.einsum('bti,btj->ij',patches,dh),bias=dh.sum(axis=(0,1)))
        return pooled,backward
    if architecture != 'transformer':
        raise ValueError('Unknown pattern architecture.')
    steps = np.arange(x.shape[1])[:,None] / 10000**(2*(np.arange(WIDTH)//2)/WIDTH)
    pos = np.where(np.arange(WIDTH)%2,np.cos(steps),np.sin(steps))
    h = x @ w['embed'] + pos
    q,k,v = (h @ w[name] for name in ('query','key','value'))
    scores = q @ k.transpose(0,2,1) / np.sqrt(WIDTH)
    att = np.exp(scores-scores.max(axis=-1,keepdims=True))
    att /= att.sum(axis=-1,keepdims=True)
    z, grad_norm1 = layer_norm(h + att @ v)
    ff = np.tanh(z @ w['ff1'])
    y, grad_norm2 = layer_norm(z + ff @ w['ff2'])
    def prod(a,b):
        return np.einsum('bti,btj->ij',a,b)
    def backward(g):
        dy = np.broadcast_to(g[:,None,:]/x.shape[1],y.shape)
        dz = grad_norm2(dy)
        dff = (dz @ w['ff2'].T)*(1-ff**2)
        dh = grad_norm1(dz + dff @ w['ff1'].T)
        dv = att.transpose(0,2,1) @ dh
        da = dh @ v.transpose(0,2,1)
        ds = att*(da-(da*att).sum(axis=-1,keepdims=True))/np.sqrt(WIDTH)
        dq,dk = ds @ k, ds.transpose(0,2,1) @ q
        dx = dh + dq @ w['query'].T + dk @ w['key'].T + dv @ w['value'].T
        return dict(embed=prod(x,dx),query=prod(h,dq),key=prod(h,dk),value=prod(h,dv),
                    ff1=prod(z,dff),ff2=prod(ff,dz))
    return y.mean(axis=1),backward


def fit(x, labels, architecture, *, epochs=10):
    x,y = np.asarray(x,float),np.asarray(labels,float)
    if x.ndim!=3 or x.shape[1:]!=(BARS,CHANNELS) or y.ndim!=2 or len(y)!=len(x) or not y.shape[1]:
        raise ValueError('Aligned candle windows and multi-label targets required.')
    rng = np.random.default_rng(837)
    def weight(a,b):
        return rng.normal(0,1/np.sqrt(a),size=(a,b))
    w = (dict(kernel=weight(3*CHANNELS,WIDTH),bias=np.zeros(WIDTH)) if architecture=='cnn' else
         dict(embed=weight(CHANNELS,WIDTH),query=weight(WIDTH,WIDTH),key=weight(WIDTH,WIDTH),
              value=weight(WIDTH,WIDTH),ff1=weight(WIDTH,2*WIDTH),ff2=weight(2*WIDTH,WIDTH)))
    w.update(head=weight(WIDTH,y.shape[1]),offset=np.zeros(y.shape[1]))
    # Jitter only the training windows. Shared price scale preserves within-bar ordering.
    for epoch in range(epochs):
        order = rng.permutation(len(x))
        for start in range(0,len(x),32):
            idx = order[start:start+32]
            batch = x[idx].copy()
            if epoch % 2:
                batch[:,:,:4] *= rng.uniform(.96,1.04,(len(idx),1,1))
                batch[:,:,4] *= rng.uniform(.96,1.04,(len(idx),1))
            pooled,back = encode(batch,w,architecture)
            err = (sigmoid(pooled @ w['head']+w['offset'])-y[idx])/len(idx)
            grads = back(err @ w['head'].T)
            grads.update(head=pooled.T @ err,offset=err.sum(axis=0))
            for name,g in grads.items():
                w[name] -= .08*np.clip(g,-2,2)
    return dict(architecture=architecture,weights={k:v.tolist() for k,v in w.items()})


def predict(model, x):
    w = {k:np.asarray(v,float) for k,v in model['weights'].items()}
    z,_ = encode(np.asarray(x,float),w,model['architecture'])
    return sigmoid(z @ w['head']+w['offset'])
