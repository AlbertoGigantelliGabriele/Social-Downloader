"""Frame boundaries in source time (including variable frame rate)."""
from bisect import bisect_left
import json, math
from dataclasses import dataclass

@dataclass(frozen=True)
class FrameIndex:
    times: tuple
    end: float
    @classmethod
    def parse(cls, raw, meta):
        data=json.loads(raw); offset=meta.get('origin',0.0)
        times=tuple(sorted(set(max(0.,float(f['best_effort_timestamp_time'])-offset) for f in data.get('frames',[]) if f.get('best_effort_timestamp_time') not in (None,'N/A'))))
        times=tuple(t for t in times if math.isfinite(t) and t<meta['duration'])
        if not times: raise ValueError('Timestamp dei fotogrammi non disponibili.')
        return cls(times,meta['duration'])
    @property
    def count(self): return len(self.times)
    def time(self,i): return self.end if i>=self.count else self.times[max(0,i)]
    def nearest(self,t):
        i=bisect_left(self.times,t)
        if i==self.count: return i if t-self.times[-1]>=self.end-t else i-1
        if i and t-self.times[i-1]<self.times[i]-t: return i-1
        return i
    def bounds(self,a,b):
        a=max(0,min(self.count-1,int(a))); b=max(a+1,min(self.count,int(b)))
        return a,b
