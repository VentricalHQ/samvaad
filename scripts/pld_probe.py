"""Probe (not used live): prompt-lookup decoding for Likho on mlx_lm, measured against plain greedy generation. Result: about 10% faster and 2 of 30 outputs differ (batched verification changes fp16 numerics), so it was not built into a server. Run with the .venv-mlx python."""
import json, time, sys, statistics as st
import mlx.core as mx
from mlx_lm import load, stream_generate
from mlx_lm.models import cache as C
from mlx_lm.sample_utils import make_logits_processors, make_sampler
ADAPTER="/Users/ashwinpandey/sse/platform/samvad-writer/adapters/samvad-writer-qwen3-1.7b-0.4.0-it400"
model, tok = load("mlx-community/Qwen3-1.7B-4bit", adapter_path=ADAPTER)
HARSH={'annoyance','not_interested','trust','price','price_total','callback','hurry','competitor'}
rows=[json.loads(l) for l in open('/Users/ashwinpandey/sse/platform/samvad-writer/data/rows6/eval60_pend.jsonl')]
rows=[r for r in rows if r['label'] in HARSH][:int(sys.argv[1]) if len(sys.argv)>1 else 30]
def prompt_ids(m):
    return tok.apply_chat_template(m, add_generation_prompt=True, enable_thinking=False, tokenize=True)
procs = make_logits_processors(repetition_penalty=1.15, repetition_context_size=40)
EOS = set(tok.eos_token_ids) if hasattr(tok,"eos_token_ids") else {tok.eos_token_id}
def baseline(ids, n=60):
    out=[]; 
    for r in stream_generate(model, tok, mx.array(ids), max_tokens=n, sampler=make_sampler(temp=0.0), logits_processors=procs):
        out.append(r.token)
    return out
def pld(ids, n=60, k=8, ngram=2):
    cache = C.make_prompt_cache(model)
    x = mx.array(ids)
    # prefill all but the last token, then feed the last token
    model(x[None, :-1], cache=cache); mx.eval([c.state for c in cache])
    seq = list(ids); gen = []; last = ids[-1]; accepted_draft = 0; passes = 0
    def pen(history, logits):
        for p in procs: logits = p(mx.array(history), logits)
        return logits
    while len(gen) < n:
        # draft: the longest recent n-gram of the sequence that occurred earlier in the PROMPT/sequence
        draft = []
        for g in (ngram, 1):
            if len(seq) > g:
                tail = seq[-g:]
                for i in range(len(seq) - g - 1, -1, -1):
                    if seq[i:i+g] == tail:
                        draft = seq[i+g:i+g+k]; break
            if draft: break
        inp = [last] + draft
        logits = model(mx.array(inp)[None], cache=cache)[0]  # (len(inp), vocab)
        passes += 1
        hist = list(seq); new = []
        for j in range(len(inp)):
            lj = pen(hist[-40:] if False else hist, logits[j][None])  # the processor reads its own context window
            t = int(mx.argmax(lj, axis=-1).item())
            new.append(t); hist.append(t)
            if j < len(draft) and t == draft[j]: continue
            break
        acc = len(new) - 1  # drafts accepted (the last token is the model's own)
        accepted_draft += max(0, acc if acc <= len(draft) else len(draft))
        rejected = len(inp) - len(new)
        if rejected > 0: C.trim_prompt_cache(cache, rejected)
        for t in new:
            gen.append(t); seq.append(t)
            if t in EOS or len(gen) >= n: break
        last = seq[-1]
        if gen and gen[-1] in EOS: break
    return gen, accepted_draft, passes
# warm
b=baseline(prompt_ids(rows[0]['messages'][:-1]),5); pld(prompt_ids(rows[0]['messages'][:-1]),5)
tb=[];tp=[];same=0;tot=0;acc=0;ps=0
for r in rows:
    ids=prompt_ids(r['messages'][:-1])
    t=time.perf_counter(); a=baseline(ids); tb.append(time.perf_counter()-t)
    t=time.perf_counter(); g,ac,p=pld(ids); tp.append(time.perf_counter()-t)
    a2=[x for x in a if x not in EOS]; g2=[x for x in g if x not in EOS]
    same+= a2==g2; tot+=1; acc+=ac; ps+=p
    if a2!=g2: print("DIFF at", next((i for i,(x,y) in enumerate(zip(a2,g2)) if x!=y), min(len(a2),len(g2))), "of", len(a2))
print(f"baseline p50 {st.median(tb):.2f}s mean {st.mean(tb):.2f} | prompt-lookup p50 {st.median(tp):.2f}s mean {st.mean(tp):.2f} | identical {same}/{tot} | drafted tokens accepted {acc}, forward passes {ps}")
