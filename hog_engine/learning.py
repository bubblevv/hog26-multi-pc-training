"""Small NumPy actor and separate critic. All training runs on CPU."""
import numpy as np

from .env import MOVES
from .features import INPUTS
from . import replays

WIDTH = 64


def network(rng, outputs=MOVES):
    return dict(w=rng.normal(0, INPUTS**-.5, (INPUTS, WIDTH)).astype("f4"),
                b=np.zeros(WIDTH, "f4"), u=rng.normal(0, .01, (WIDTH, outputs)).astype("f4"),
                c=np.zeros(outputs, "f4"))


def forward(model, x):
    h = np.tanh(x @ model["w"] + model["b"])
    return h @ model["u"] + model["c"], h


def backward(model, x, h, grad):
    dh = (grad @ model["u"].T) * (1-h*h)
    return dict(w=x.T @ dh, b=dh.sum(axis=0), u=h.T @ grad, c=grad.sum(axis=0))


def optimizer(model):
    return {prefix+k: np.zeros_like(v) for k, v in model.items() for prefix in ("m", "v")}


def adam(model, state, grads, step, lr):
    norm = np.sqrt(sum(float(np.sum(g*g)) for g in grads.values()))
    if not np.isfinite(norm):
        raise FloatingPointError("Non-finite gradient")
    scale = min(1., .5/max(norm, 1e-9))
    rate = lr * (1-.999**step)**.5 / (1-.9**step)
    for k, p in model.items():
        g = grads[k]*scale
        m, v = state["m"+k], state["v"+k]
        m[:] = .9*m + .1*g
        v[:] = .999*v + .001*g*g
        p -= rate*m/(np.sqrt(v)+1e-8)


def log_probs(logits):
    centered = logits - logits.max(axis=1, keepdims=True)
    return centered - np.log(np.exp(centered).sum(axis=1, keepdims=True))


def sample(logp, rng):
    # Inverse CDF in float64 avoids ever selecting a zero-probability tail.
    cdf = np.cumsum(np.exp(logp), axis=1, dtype=np.float64)
    return (cdf <= rng.random((len(logp), 1))*cdf[:, -1:]).sum(axis=1)


def imitate(actor, opt, train, val, rng, step):
    order = rng.permutation(len(train))
    for start in range(0, len(order), 512):
        x, labels, weights = replays.inputs(train[order[start:start+512]])
        logits, h = forward(actor, x)
        grad = np.exp(log_probs(logits))
        grad[np.arange(len(x)), labels] -= 1
        grad *= (weights/weights.sum())[:, None]
        step += 1
        adam(actor, opt, backward(actor, x, h, grad), step, .003)
    loss = correct = placement = 0.
    for start in range(0, len(val), 1024):
        x, labels, weights = replays.inputs(val[start:start+1024])
        logp = log_probs(forward(actor, x)[0])
        loss -= float(logp[np.arange(len(x)), labels] @ weights)
        # Card prediction conditional on a play. Sum over all six locations.
        cards = np.exp(logp[:, 1:]).reshape(-1, 8, 6).sum(axis=2)
        correct += int((cards.argmax(axis=1) == (labels-1)//6).sum())
        placement += int((logp[:, 1:].argmax(axis=1)+1 == labels).sum())
    plays = int((val[:, 10] > 0).sum())
    return step, dict(nll=loss/float(val[:, 11].sum()), card_accuracy=correct/plays,
                      action_accuracy=placement/plays)


def gae(rewards, values, done, gamma=.997, lam=.96):
    """Time by deal. Each rollout includes the last decision of every battle."""
    advantage = np.zeros_like(values)
    next_v = tail = 0.
    for t in reversed(range(len(rewards))):
        discount = gamma * (~done[t])
        delta = rewards[t] + discount*next_v - values[t]
        tail = delta + discount*lam*tail
        advantage[t] = tail
        next_v = values[t]
    return advantage, advantage+values


def surrogate(logits, chosen, old, advantages, reference, clip=.2, entropy=.003, anchor=.02):
    """Clipped PPO with exact KL(current || initial) on the legal support."""
    logp = log_probs(logits)
    p = np.exp(logp)
    take = (np.arange(len(p)), chosen)
    ratio = np.exp(logp[take]-old)
    clipped = np.clip(ratio, 1-clip, 1+clip)
    obj = np.minimum(ratio*advantages, clipped*advantages)
    active = (ratio-1)*np.sign(advantages) <= clip
    dlogp = -ratio*advantages*active
    grad = -p*dlogp[:, None]
    grad[take] += dlogp

    kl = (p*(logp-reference)).sum(axis=1)
    ent = -(p*logp).sum(axis=1)
    regularizer = anchor*(logp-reference) + entropy*logp
    grad += p*(regularizer-(p*regularizer).sum(axis=1, keepdims=True))
    loss = (-obj + anchor*kl - entropy*ent).mean()
    metrics = [loss, ent.mean(), kl.mean(), np.mean(np.abs(ratio-1)>clip)]
    return grad/len(p), metrics


def ppo(models, optimizers, step, batch, rng, epochs=3):
    actor, critic = models["actor"], models["critic"]
    x, bias, actions, old, rewards, done, valid = batch
    obs = x[valid]
    offset = bias[valid]
    values = np.zeros_like(rewards)
    values[valid] = forward(critic, obs)[0][:, 0]
    advantage, target = gae(rewards, values, done)
    adv = advantage[valid]
    adv = (adv-adv.mean()) / (adv.std()+1e-6)
    target, old, actions = target[valid], old[valid], actions[valid]
    ref = log_probs(forward(models["initial"], obs)[0]+offset)
    metrics = []
    for _ in range(epochs):
        order = rng.permutation(len(obs))
        for start in range(0, len(order), 512):
            ids = order[start:start+512]
            inp = obs[ids]
            logits, h = forward(actor, inp)
            grad, stats = surrogate(logits+offset[ids], actions[ids], old[ids], adv[ids], ref[ids])
            step += 1
            adam(actor, optimizers["actor"], backward(actor, inp, h, grad), step, .0006)
            v, h = forward(critic, inp)
            error = v[:, 0] - target[ids]
            grads = backward(critic, inp, h, error[:, None]/len(ids))
            adam(critic, optimizers["critic"], grads, step, .001)
            metrics.append([*stats, .5*np.mean(error**2)])
    names = ("actor_loss", "entropy", "kl_initial", "clip_fraction", "value_loss")
    return step, dict(decisions=len(obs), **dict(zip(names, np.mean(metrics, axis=0).tolist())))
